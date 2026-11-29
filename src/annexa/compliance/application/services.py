import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from annexa.assessment.domain.entities import AssessmentStatus
from annexa.assessment.domain.ports import AssessmentRepository
from annexa.compliance.application.literacy import (
    CompletionRepository,
    LearnerRepository,
    ModuleRepository,
)
from annexa.compliance.application.suppliers import (
    RECORD_FIELDS,
    QuestionnaireRepository,
    SupplierRepository,
)
from annexa.compliance.application.transparency import (
    BOOLEAN_FIELDS,
    TEXT_FIELDS,
    TransparencyRepository,
)
from annexa.compliance.application.trust import TrustRepository
from annexa.compliance.domain.incidents import Incident, IncidentSeverity, IncidentStatus
from annexa.evidence.application.service import EvidenceRepository
from annexa.identity.application.ports import TenantRepository, UserRepository
from annexa.identity.domain.entities import Permission, Principal, Role
from annexa.identity.domain.policies import actor_of, require
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import RiskTier, SystemState
from annexa.rules.application.engine import evaluate_obligations
from annexa.rules.domain.models import RulePack
from annexa.shared.application.audit import AuditEvent, AuditLog
from annexa.shared.application.events import EventPublisher
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from annexa.shared.domain.ids import IncidentId, SystemId, generate_uuid
from annexa.shared.domain.time import Clock

TRANSPARENCY_FIELDS = (*BOOLEAN_FIELDS, *TEXT_FIELDS)


class IncidentRepository(Protocol):
    async def add(self, incident: Incident) -> None: ...

    async def get(self, incident_id: IncidentId) -> Incident | None: ...

    async def save(self, incident: Incident) -> None: ...

    async def list_all(
        self, *, status: IncidentStatus | None = None, system_id: SystemId | None = None
    ) -> list[Incident]: ...


class ComplianceUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def assessments(self) -> AssessmentRepository: ...

    @property
    def evidence(self) -> EvidenceRepository: ...

    @property
    def incidents(self) -> IncidentRepository: ...

    @property
    def transparency(self) -> TransparencyRepository: ...

    @property
    def suppliers(self) -> SupplierRepository: ...

    @property
    def questionnaires(self) -> QuestionnaireRepository: ...

    @property
    def trust(self) -> TrustRepository: ...

    @property
    def literacy_modules(self) -> ModuleRepository: ...

    @property
    def learners(self) -> LearnerRepository: ...

    @property
    def completions(self) -> CompletionRepository: ...

    @property
    def users(self) -> UserRepository: ...

    @property
    def tenants(self) -> TenantRepository: ...

    @property
    def audit(self) -> AuditLog: ...

    @property
    def events(self) -> EventPublisher: ...


@dataclass(frozen=True, kw_only=True)
class RulepackImpact:
    system_id: str
    system_name: str
    decided_under: str
    current_version: str
    obligation_count: int


class ComplianceService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], ComplianceUnitOfWork],
        clock: Clock,
        rulepack: RulePack,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._rulepack = rulepack

    async def open_incident(
        self,
        actor: Principal,
        system_id: SystemId,
        *,
        title: str,
        description: str,
        severity: IncidentSeverity,
        occurred_at: datetime,
        aware_at: datetime,
    ) -> Incident:
        require(actor, Permission.SYSTEMS_WRITE)
        now = self._clock.now()
        if aware_at > now:
            raise InvalidInputError("Awareness time cannot be in the future.")
        async with self._uow_factory(actor) as uow:
            system = await uow.systems.get(system_id)
            if system is None:
                raise NotFoundError("AI system not found.")
            incident = Incident(
                id=IncidentId(generate_uuid()),
                tenant_id=actor.tenant_id,
                system_id=system_id,
                title=title.strip(),
                description=description.strip(),
                severity=severity,
                occurred_at=occurred_at,
                aware_at=aware_at,
                created_by=actor.user_id,
                created_at=now,
            )
            await uow.incidents.add(incident)
            await uow.events.publish(
                actor.tenant_id,
                "incident.opened",
                {
                    "system_id": str(system.id),
                    "system_name": system.name,
                    "incident_id": str(incident.id),
                    "severity": severity.value,
                    "report_due_at": incident.report_due_at.isoformat(),
                },
            )
            await self._audit(
                uow, actor, "incident.opened", incident.id, {"severity": severity.value}
            )
            await uow.commit()
        return incident

    async def list_incidents(
        self, actor: Principal, *, status: IncidentStatus | None = None
    ) -> list[Incident]:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            return await uow.incidents.list_all(status=status)

    async def report_incident(
        self, actor: Principal, incident_id: IncidentId, *, authority: str, reference: str
    ) -> Incident:
        require(actor, Permission.SYSTEMS_APPROVE)
        async with self._uow_factory(actor) as uow:
            incident = await self._incident(uow, incident_id)
            incident.mark_reported(authority=authority, reference=reference, now=self._clock.now())
            await uow.incidents.save(incident)
            await self._audit(
                uow, actor, "incident.reported", incident.id, {"authority": authority}
            )
            await uow.commit()
        return incident

    async def close_incident(
        self, actor: Principal, incident_id: IncidentId, *, resolution: str
    ) -> Incident:
        require(actor, Permission.SYSTEMS_APPROVE)
        async with self._uow_factory(actor) as uow:
            incident = await self._incident(uow, incident_id)
            incident.close(resolution=resolution, now=self._clock.now())
            await uow.incidents.save(incident)
            await self._audit(uow, actor, "incident.closed", incident.id)
            await uow.commit()
        return incident

    async def registration_export(self, actor: Principal, system_id: SystemId) -> dict[str, Any]:
        require(actor, Permission.DOCUMENTS_READ)
        async with self._uow_factory(actor) as uow:
            system = await uow.systems.get(system_id)
            if system is None:
                raise NotFoundError("AI system not found.")
            tenant = await uow.tenants.get(actor.tenant_id)
            owner = await uow.users.get(system.owner_id)
            approved = next(
                (
                    a
                    for a in await uow.assessments.list_for_system(system_id)
                    if a.status == AssessmentStatus.APPROVED
                ),
                None,
            )
        high_risk = system.risk_tier in (RiskTier.HIGH_RISK, RiskTier.HIGH_RISK_PRODUCT)
        section = "B" if system.article_6_3_exempt else "A"
        record: dict[str, Any] = {
            "annex_viii_section": section,
            "provider_name": tenant.name if tenant else None,
            "provider_address": None,
            "contact_email": owner.email if owner else None,
            "authorised_representative": None,
            "trade_name": system.name,
            "unambiguous_reference": str(system.id),
            "intended_purpose": system.description or None,
            "annex_iii_area": list(approved.screening.references) if approved else [],
            "status": "on the market" if system.state == SystemState.APPROVED else None,
            "member_states": [],
            "certificate": None,
            "eu_declaration_of_conformity": None,
            "electronic_instructions_url": None,
            "article_6_3_rationale": approved.article_6_3_rationale if approved else None,
        }
        required = (
            ["provider_address", "member_states", "certificate", "eu_declaration_of_conformity"]
            if high_risk and section == "A"
            else ["provider_address", "member_states"]
        )
        missing = [k for k in required if not record.get(k)]
        if not record["intended_purpose"]:
            missing.append("intended_purpose")
        return {
            "applicable": high_risk or system.article_6_3_exempt,
            "generated_at": self._clock.now().isoformat(),
            "record": record,
            "missing": missing,
        }

    async def record_audit_pack(
        self, actor: Principal, system_id: SystemId, *, manifest_sha256: str, files: int
    ) -> None:
        require(actor, Permission.DOCUMENTS_READ)
        async with self._uow_factory(actor) as uow:
            if await uow.systems.get(system_id) is None:
                raise NotFoundError("AI system not found.")
            await self._audit(
                uow,
                actor,
                "audit_pack.generated",
                system_id,
                {"manifest_sha256": manifest_sha256, "files": files},
            )
            await uow.commit()

    async def rulepack_impact(self, actor: Principal) -> list[RulepackImpact]:
        require(actor, Permission.SYSTEMS_READ)
        impacts: list[RulepackImpact] = []
        async with self._uow_factory(actor) as uow:
            systems = await uow.systems.list_all(limit=10_000, offset=0, state=SystemState.APPROVED)
            for system in systems:
                approved = next(
                    (
                        a
                        for a in await uow.assessments.list_for_system(system.id)
                        if a.status == AssessmentStatus.APPROVED
                    ),
                    None,
                )
                if approved is None or approved.rulepack_version == self._rulepack.version:
                    continue
                impacts.append(
                    RulepackImpact(
                        system_id=str(system.id),
                        system_name=system.name,
                        decided_under=approved.rulepack_version,
                        current_version=self._rulepack.version,
                        obligation_count=len(
                            evaluate_obligations(
                                system.provider_role,
                                system.risk_tier,
                                self._rulepack,
                                article_6_3_exempt=system.article_6_3_exempt,
                            )
                        ),
                    )
                )
        return impacts

    async def audit_log(
        self,
        actor: Principal,
        *,
        before: datetime | None,
        limit: int,
        action_prefix: str | None = None,
        target_id: str | None = None,
    ) -> list[Any]:
        require(actor, Permission.AUDIT_READ)
        async with self._uow_factory(actor) as uow:
            return await uow.audit.list_page(
                before=before, limit=limit, action_prefix=action_prefix, target_id=target_id
            )

    async def export_tenant(self, actor: Principal) -> AsyncIterator[bytes]:
        if actor.role != Role.OWNER:
            raise PermissionDeniedError("Only the owner can export all organisation data.")
        async with self._uow_factory(actor) as uow:
            await self._audit(uow, actor, "tenant.exported", actor.tenant_id)
            await uow.commit()
        return self._stream_export(actor)

    async def _stream_export(self, actor: Principal) -> AsyncIterator[bytes]:
        def line(kind: str, data: dict[str, Any]) -> bytes:
            return (json.dumps({"type": kind, "data": data}, default=str) + "\n").encode()

        async with self._uow_factory(actor) as uow:
            tenant = await uow.tenants.get(actor.tenant_id)
            if tenant is not None:
                yield line("tenant", {"id": str(tenant.id), "name": tenant.name})
            for module in await uow.literacy_modules.list_all():
                yield line(
                    "literacy_module",
                    {
                        "id": module.id,
                        "title": module.title,
                        "groups": list(module.groups),
                        "renewal_months": module.renewal_months,
                        "revision": module.revision,
                        "active": module.active,
                    },
                )
            for learner in await uow.learners.list_all():
                yield line(
                    "literacy_person",
                    {
                        "id": learner.id,
                        "name": learner.name,
                        "email": learner.email,
                        "group": learner.group,
                        "active": learner.active,
                    },
                )
            for completion in await uow.completions.list_all():
                yield line(
                    "literacy_completion",
                    {
                        "person_id": completion.learner_id,
                        "module_id": completion.module_id,
                        "revision": completion.revision,
                        "completed_at": completion.completed_at,
                        "method": completion.method.value,
                        "note": completion.note,
                    },
                )
            trust_page = await uow.trust.get()
            if trust_page is not None:
                yield line(
                    "trust_page",
                    {
                        "slug": trust_page.slug,
                        "enabled": trust_page.enabled,
                        "headline": trust_page.headline,
                        "intro": trust_page.intro,
                        "contact_email": trust_page.contact_email,
                        "systems": trust_page.systems,
                        "version": trust_page.version,
                        "updated_at": trust_page.updated_at,
                    },
                )
            for user in await uow.users.list_all(10_000, 0):
                yield line(
                    "user",
                    {
                        "id": str(user.id),
                        "email": user.email,
                        "role": user.role.value,
                        "active": user.is_active,
                        "mfa_enabled": user.mfa_enabled,
                        "created_at": user.created_at,
                    },
                )
            systems = await uow.systems.list_all(limit=100_000, offset=0)
            for system in systems:
                yield line(
                    "ai_system",
                    {
                        "id": str(system.id),
                        "name": system.name,
                        "description": system.description,
                        "repository": system.repository,
                        "state": system.state.value,
                        "risk_tier": system.risk_tier.value,
                        "provider_role": system.provider_role.value,
                        "article_6_3_exempt": system.article_6_3_exempt,
                    },
                )
                profile = await uow.transparency.get(system.id)
                if profile is not None:
                    yield line(
                        "transparency_profile",
                        {
                            "system_id": str(system.id),
                            "version": profile.version,
                            "updated_at": profile.updated_at,
                            **{name: getattr(profile, name) for name in TRANSPARENCY_FIELDS},
                            "content_types": sorted(c.value for c in profile.content_types),
                            "marking_method": profile.marking_method.value,
                        },
                    )
                supplier = await uow.suppliers.get(system.id)
                if supplier is not None:
                    yield line(
                        "supplier_record",
                        {
                            "system_id": str(system.id),
                            "version": supplier.version,
                            "updated_at": supplier.updated_at,
                            **{name: getattr(supplier, name) for name in RECORD_FIELDS},
                            "catalog_key": supplier.catalog_key,
                        },
                    )
                questionnaire = await uow.questionnaires.latest_for(system.id)
                if questionnaire is not None and questionnaire.answered_at is not None:
                    yield line(
                        "supplier_questionnaire",
                        {
                            "id": questionnaire.id,
                            "system_id": str(system.id),
                            "tier": questionnaire.tier,
                            "respondent": questionnaire.respondent,
                            "answered_at": questionnaire.answered_at,
                            "answers": questionnaire.answers,
                        },
                    )
                for assessment in await uow.assessments.list_for_system(system.id):
                    yield line(
                        "assessment",
                        {
                            "id": str(assessment.id),
                            "system_id": str(system.id),
                            "status": assessment.status.value,
                            "proposed_tier": assessment.screening.risk_tier.value,
                            "final_tier": assessment.final_tier,
                            "decision_note": assessment.decision_note,
                            "decided_by": assessment.decided_by,
                            "decided_at": assessment.decided_at,
                        },
                    )
                async for entry in uow.evidence.iterate(system.id):
                    yield line(
                        "evidence",
                        {
                            "id": str(entry.id),
                            "system_id": str(system.id),
                            "sequence_no": entry.sequence_no,
                            "recorded_at": entry.recorded_at,
                            "decision_outcome": entry.fields.decision_outcome,
                            "payload": dict(entry.payload),
                            "entry_hash": entry.entry_hash,
                        },
                    )
            for incident in await uow.incidents.list_all():
                yield line(
                    "incident",
                    {
                        "id": str(incident.id),
                        "system_id": str(incident.system_id),
                        "title": incident.title,
                        "severity": incident.severity.value,
                        "status": incident.status.value,
                        "aware_at": incident.aware_at,
                    },
                )
            before: datetime | None = None
            while True:
                page = await uow.audit.list_page(before=before, limit=1000)
                for record in page:
                    yield line(
                        "audit_event",
                        {
                            "occurred_at": record.occurred_at,
                            "actor": f"{record.actor.kind}:{record.actor.id}",
                            "action": record.action,
                            "target": f"{record.target_type}:{record.target_id}",
                            "details": record.details,
                        },
                    )
                if len(page) < 1000:
                    break
                before = page[-1].occurred_at

    async def delete_tenant(self, actor: Principal, confirm_name: str) -> None:
        if actor.role != Role.OWNER:
            raise PermissionDeniedError("Only the owner can delete the organisation.")
        async with self._uow_factory(actor) as uow:
            tenant = await uow.tenants.get(actor.tenant_id)
            if tenant is None:
                raise NotFoundError("Organisation not found.")
            if confirm_name.strip() != tenant.name:
                raise InvalidInputError("Type the organisation's exact name to confirm.")
            await uow.tenants.delete(actor.tenant_id)
            await uow.commit()

    async def _incident(self, uow: ComplianceUnitOfWork, incident_id: IncidentId) -> Incident:
        incident = await uow.incidents.get(incident_id)
        if incident is None:
            raise NotFoundError("Incident not found.")
        return incident

    async def _audit(
        self,
        uow: ComplianceUnitOfWork,
        actor: Principal,
        action: str,
        target_id: object,
        details: dict[str, Any] | None = None,
    ) -> None:
        await uow.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor_of(actor),
                action=action,
                target_type=action.split(".")[0],
                target_id=str(target_id),
                details=details or {},
            )
        )
