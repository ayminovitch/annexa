import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from annexa.assessment.application.workflow import screen_use_case
from annexa.assessment.domain.entities import Assessment, Screening
from annexa.assessment.domain.ports import AssessmentRepository, UseCaseClassifier
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.exceptions import SystemNameTakenError
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.shared.application.audit import AuditEvent, AuditTrail
from annexa.shared.application.events import EventPublisher
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from annexa.shared.domain.ids import AssessmentId, SystemId, UserId, generate_uuid
from annexa.shared.domain.time import Clock

REPOSITORY_PATTERN = re.compile(r"^(?!\.)[A-Za-z0-9_.-]{1,100}/(?!\.)[A-Za-z0-9_.-]{1,100}$")
UNSET: object = object()


class RegisterUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def assessments(self) -> AssessmentRepository: ...

    @property
    def events(self) -> EventPublisher: ...

    @property
    def audit(self) -> AuditTrail: ...


@dataclass(frozen=True, kw_only=True)
class SystemPage:
    items: list[AISystem]
    total: int


def validate_repository(repository: str | None) -> str | None:
    if repository is None:
        return None
    cleaned = repository.strip()
    if not cleaned:
        return None
    if not REPOSITORY_PATTERN.match(cleaned):
        raise InvalidInputError("Repository must look like 'owner/name'.")
    return cleaned


def _require_user(principal: Principal) -> UserId:
    if principal.user_id is None:
        raise PermissionDeniedError("This action must be performed by a user.")
    return principal.user_id


class RegisterService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], RegisterUnitOfWork],
        clock: Clock,
        classifier: UseCaseClassifier,
        rulepack_version: str,
        *,
        require_four_eyes: bool = False,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._classifier = classifier
        self._rulepack_version = rulepack_version
        self._four_eyes = require_four_eyes

    async def preview(self, description: str) -> Screening:
        cleaned = description.strip()
        if len(cleaned) < 3:
            raise InvalidInputError("Describe the use case in at least 3 characters.")
        return await screen_use_case(self._classifier, cleaned, "preview")

    async def create_system(
        self,
        actor: Principal,
        *,
        name: str,
        description: str,
        repository: str | None = None,
    ) -> AISystem:
        require(actor, Permission.SYSTEMS_WRITE)
        owner = _require_user(actor)
        system = AISystem(
            id=SystemId(generate_uuid()),
            tenant_id=actor.tenant_id,
            name=name,
            description=description,
            owner_id=owner,
            repository=validate_repository(repository),
            created_at=self._clock.now(),
        )
        async with self._uow_factory(actor) as uow:
            if await uow.systems.name_exists(system.name):
                raise SystemNameTakenError(system.name)
            await uow.systems.add(system)
            await self._audit(
                uow, actor, "system.created", "ai_system", system.id, {"name": system.name}
            )
            await uow.commit()
        return system

    async def list_systems(
        self,
        actor: Principal,
        *,
        limit: int,
        offset: int,
        state: SystemState | None = None,
    ) -> SystemPage:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            items = await uow.systems.list_all(limit=limit, offset=offset, state=state)
            total = await uow.systems.count(state=state)
        return SystemPage(items=items, total=total)

    async def get_system(self, actor: Principal, system_id: SystemId) -> AISystem:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            return await self._load(uow, system_id)

    async def update_system(
        self,
        actor: Principal,
        system_id: SystemId,
        *,
        expected_version: int,
        name: str | None = None,
        description: str | None = None,
        repository: str | None | object = UNSET,
    ) -> AISystem:
        require(actor, Permission.SYSTEMS_WRITE)
        now = self._clock.now()
        async with self._uow_factory(actor) as uow:
            system = await self._load(uow, system_id, for_update=True)
            if system.version != expected_version:
                raise ConflictError(
                    "The AI system changed since you loaded it.",
                    code="STALE_VERSION",
                    title="System was modified concurrently",
                )
            if system.state == SystemState.RETIRED:
                raise ConflictError("Retired systems cannot be edited.")
            if name is not None and name.strip() != system.name:
                if await uow.systems.name_exists(name.strip(), exclude=system.id):
                    raise SystemNameTakenError(name.strip())
                system.rename(name, now)
            if description is not None:
                system.describe(description, now)
            if repository is not UNSET:
                system.link_repository(
                    validate_repository(repository if isinstance(repository, str) else None),
                    now,
                )
            await uow.systems.save(system)
            await self._audit(
                uow, actor, "system.updated", "ai_system", system.id, {"version": system.version}
            )
            await uow.commit()
        return system

    async def request_assessment(self, actor: Principal, system_id: SystemId) -> Assessment:
        require(actor, Permission.SYSTEMS_WRITE)
        async with self._uow_factory(actor) as uow:
            snapshot = await self._load(uow, system_id)
        screening = await screen_use_case(self._classifier, snapshot.description, str(snapshot.id))
        now = self._clock.now()
        async with self._uow_factory(actor) as uow:
            system = await self._load(uow, system_id, for_update=True)
            if system.version != snapshot.version:
                raise ConflictError(
                    "The AI system changed while it was being screened. Retry.",
                    code="STALE_VERSION",
                    title="System was modified concurrently",
                )
            if await uow.assessments.pending_for_system(system.id) is not None:
                raise ConflictError(
                    "This system already has an assessment waiting for review.",
                    code="ASSESSMENT_PENDING",
                    title="Assessment already pending",
                )
            system.submit_for_review(now)
            assessment = Assessment(
                id=AssessmentId(generate_uuid()),
                tenant_id=system.tenant_id,
                system_id=system.id,
                screening=screening,
                rulepack_version=self._rulepack_version,
                requested_by=actor.user_id,
                created_at=now,
            )
            await uow.systems.save(system)
            await uow.assessments.add(assessment)
            await uow.events.publish(
                system.tenant_id,
                "assessment.requested",
                {
                    "system_id": str(system.id),
                    "system_name": system.name,
                    "assessment_id": str(assessment.id),
                    "proposed_tier": screening.risk_tier.value,
                },
            )
            await self._audit(
                uow,
                actor,
                "assessment.requested",
                "ai_system",
                system.id,
                {"assessment_id": str(assessment.id), "proposed": screening.risk_tier.value},
            )
            await uow.commit()
        return assessment

    async def decide_assessment(
        self,
        actor: Principal,
        system_id: SystemId,
        assessment_id: AssessmentId,
        *,
        approve: bool,
        note: str,
        tier: RiskTier | None = None,
        role: ProviderRole | None = None,
        article_6_3_rationale: str | None = None,
        profiles_natural_persons: bool = False,
    ) -> Assessment:
        require(actor, Permission.SYSTEMS_APPROVE)
        reviewer = _require_user(actor)
        cleaned_note = note.strip()
        if not cleaned_note:
            raise InvalidInputError("Explain the decision in the note.")
        now = self._clock.now()
        async with self._uow_factory(actor) as uow:
            system = await self._load(uow, system_id, for_update=True)
            assessment = await uow.assessments.get(assessment_id)
            if assessment is None or assessment.system_id != system.id:
                raise NotFoundError("Assessment not found.")
            if self._four_eyes and assessment.requested_by == reviewer:
                raise PermissionDeniedError(
                    "Someone other than the requester must review this assessment."
                )
            if approve:
                final_tier = tier or assessment.screening.risk_tier
                final_role = role or assessment.screening.provider_role
                if article_6_3_rationale is not None and profiles_natural_persons:
                    raise InvalidInputError(
                        "Systems that profile natural persons are always high risk "
                        "(Article 6(3), last subparagraph)."
                    )
                assessment.approve(
                    tier=final_tier,
                    role=final_role,
                    note=cleaned_note,
                    reviewer=reviewer,
                    now=now,
                    article_6_3_rationale=article_6_3_rationale,
                )
                system.approve(
                    final_tier,
                    final_role,
                    now,
                    article_6_3_exempt=article_6_3_rationale is not None,
                )
                event = "system.approved"
            else:
                assessment.reject(note=cleaned_note, reviewer=reviewer, now=now)
                system.return_to_draft(now)
                event = "assessment.rejected"
            await uow.assessments.save(assessment)
            await uow.systems.save(system)
            await uow.events.publish(
                system.tenant_id,
                event,
                {
                    "system_id": str(system.id),
                    "system_name": system.name,
                    "assessment_id": str(assessment.id),
                    "risk_tier": system.risk_tier.value,
                    "overridden": assessment.overridden,
                },
            )
            await self._audit(
                uow,
                actor,
                "assessment.approved" if approve else "assessment.rejected",
                "ai_system",
                system.id,
                {
                    "assessment_id": str(assessment.id),
                    "risk_tier": system.risk_tier.value,
                    "overridden": assessment.overridden,
                },
            )
            await uow.commit()
        return assessment

    async def list_assessments(self, actor: Principal, system_id: SystemId) -> list[Assessment]:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            await self._load(uow, system_id)
            return await uow.assessments.list_for_system(system_id)

    async def retire_system(self, actor: Principal, system_id: SystemId) -> AISystem:
        require(actor, Permission.SYSTEMS_APPROVE)
        now = self._clock.now()
        async with self._uow_factory(actor) as uow:
            system = await self._load(uow, system_id, for_update=True)
            system.retire(now)
            await uow.systems.save(system)
            await uow.events.publish(
                system.tenant_id,
                "system.retired",
                {"system_id": str(system.id), "system_name": system.name},
            )
            await self._audit(uow, actor, "system.retired", "ai_system", system.id)
            await uow.commit()
        return system

    async def _audit(
        self,
        uow: RegisterUnitOfWork,
        actor: Principal,
        action: str,
        target_type: str,
        target_id: object,
        details: dict[str, object] | None = None,
    ) -> None:
        await uow.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor_of(actor),
                action=action,
                target_type=target_type,
                target_id=str(target_id),
                details=dict(details or {}),
            )
        )

    async def _load(
        self, uow: RegisterUnitOfWork, system_id: SystemId, *, for_update: bool = False
    ) -> AISystem:
        system = await uow.systems.get(system_id, for_update=for_update)
        if system is None:
            raise NotFoundError("AI system not found.")
        return system
