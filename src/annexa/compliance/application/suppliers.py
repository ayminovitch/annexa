from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from annexa.compliance.domain.catalog import Catalog
from annexa.compliance.domain.suppliers import (
    QUESTIONNAIRE_LIFETIME,
    Question,
    Questionnaire,
    QuestionnaireStatus,
    SupplierRecord,
    missing_answers,
    questions_for,
    validate_email,
)
from annexa.identity.application.ports import TenantRepository
from annexa.identity.application.security import hash_token, new_opaque_token
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import SystemState
from annexa.shared.application.audit import AuditEvent, AuditLog
from annexa.shared.application.events import EventPublisher
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.actor import Actor
from annexa.shared.domain.exceptions import ConflictError, InvalidInputError, NotFoundError
from annexa.shared.domain.ids import SystemId, TenantId, generate_uuid
from annexa.shared.domain.time import Clock

RECORD_FIELDS = ("supplier_name", "product", "website", "contact_email", "contract_owner")
_DECIDED = {SystemState.APPROVED, SystemState.STALE}


class SupplierRepository(Protocol):
    async def get(self, system_id: SystemId) -> SupplierRecord | None: ...

    async def save(self, record: SupplierRecord) -> None: ...

    async def list_all(self) -> list[SupplierRecord]: ...


class QuestionnaireRepository(Protocol):
    async def add(self, questionnaire: Questionnaire) -> None: ...

    async def save(self, questionnaire: Questionnaire) -> None: ...

    async def latest_for(self, system_id: SystemId) -> Questionnaire | None: ...

    async def latest_by_system(self) -> dict[SystemId, Questionnaire]: ...

    async def get_by_token_hash(self, token_hash: str) -> Questionnaire | None: ...


class SupplierUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def suppliers(self) -> SupplierRepository: ...

    @property
    def questionnaires(self) -> QuestionnaireRepository: ...

    @property
    def tenants(self) -> TenantRepository: ...

    @property
    def audit(self) -> AuditLog: ...

    @property
    def events(self) -> EventPublisher: ...


@dataclass(frozen=True, kw_only=True)
class SupplierDetails:
    supplier_name: str
    product: str = ""
    website: str | None = None
    contact_email: str | None = None
    contract_owner: str = ""

    def changes(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in RECORD_FIELDS}


@dataclass(frozen=True, kw_only=True)
class SupplierView:
    system: AISystem
    record: SupplierRecord
    questionnaire: Questionnaire | None
    status: QuestionnaireStatus | None
    questions: list[Question]
    missing: list[Question]
    review_due: datetime | None
    review_overdue: bool

    @property
    def is_bought(self) -> bool:
        return self.record.version > 0


@dataclass(frozen=True, kw_only=True)
class SentQuestionnaire:
    questionnaire: Questionnaire
    token: str


@dataclass(frozen=True, kw_only=True)
class PublicQuestionnaire:
    organisation: str
    system_name: str
    supplier_name: str
    product: str
    questions: list[Question]
    status: QuestionnaireStatus
    expires_at: datetime
    answers: dict[str, str]
    respondent: str


def tier_of(system: AISystem) -> str | None:
    return system.risk_tier.value if system.state in _DECIDED else None


class SupplierService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], SupplierUnitOfWork],
        public_uow: Callable[[TenantId | None], SupplierUnitOfWork],
        clock: Clock,
        catalog: Catalog,
        create_system: Callable[..., Awaitable[AISystem]],
    ) -> None:
        self._uow_factory = uow_factory
        self._public_uow = public_uow
        self._clock = clock
        self.catalog = catalog
        self._create_system = create_system

    async def view(self, actor: Principal, system_id: SystemId) -> SupplierView:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            system = await self._system(uow, system_id)
            record = await uow.suppliers.get(system_id) or SupplierRecord(
                tenant_id=actor.tenant_id, system_id=system_id
            )
            questionnaire = await uow.questionnaires.latest_for(system_id)
        return self._view(system, record, questionnaire)

    async def overview(self, actor: Principal) -> list[SupplierView]:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            records = await uow.suppliers.list_all()
            latest = await uow.questionnaires.latest_by_system()
            views = []
            for record in records:
                system = await uow.systems.get(record.system_id)
                if system is None or system.state == SystemState.RETIRED:
                    continue
                views.append(self._view(system, record, latest.get(record.system_id)))
        return sorted(views, key=lambda v: (v.record.supplier_name.lower(), v.system.name.lower()))

    async def update(
        self,
        actor: Principal,
        system_id: SystemId,
        details: SupplierDetails,
        *,
        expected_version: int,
    ) -> SupplierView:
        require(actor, Permission.SYSTEMS_WRITE)
        async with self._uow_factory(actor) as uow:
            system = await self._system(uow, system_id)
            current = await uow.suppliers.get(system_id) or SupplierRecord(
                tenant_id=actor.tenant_id, system_id=system_id
            )
            if current.version != expected_version:
                raise ConflictError(
                    "Someone else changed the supplier details. Reload the page and try again."
                )
            updated = current.revise(by=actor.user_id, at=self._clock.now(), **details.changes())
            await uow.suppliers.save(updated)
            await self._audit(
                uow,
                actor,
                "system.supplier_updated",
                system_id,
                {"supplier": updated.supplier_name, "version": updated.version},
            )
            questionnaire = await uow.questionnaires.latest_for(system_id)
            await uow.commit()
        return self._view(system, updated, questionnaire)

    async def add_from_catalog(
        self,
        actor: Principal,
        key: str,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> AISystem:
        require(actor, Permission.SYSTEMS_WRITE)
        entry = self.catalog.get(key)
        if entry is None:
            raise NotFoundError("That tool is not in the catalogue.")
        system: AISystem = await self._create_system(
            actor,
            name=(name or "").strip() or entry.name,
            description=(description or "").strip() or entry.description,
        )
        async with self._uow_factory(actor) as uow:
            record = SupplierRecord(
                tenant_id=actor.tenant_id, system_id=system.id, catalog_key=entry.key
            ).revise(
                by=actor.user_id,
                at=self._clock.now(),
                supplier_name=entry.vendor,
                product=entry.name,
                website=entry.website,
            )
            await uow.suppliers.save(record)
            await self._audit(
                uow, actor, "system.supplier_updated", system.id, {"catalog": entry.key}
            )
            await uow.commit()
        return system

    async def send_questionnaire(
        self, actor: Principal, system_id: SystemId, *, recipient_email: str | None = None
    ) -> SentQuestionnaire:
        require(actor, Permission.SYSTEMS_WRITE)
        email = validate_email(recipient_email)
        now = self._clock.now()
        token = new_opaque_token()
        async with self._uow_factory(actor) as uow:
            system = await self._system(uow, system_id)
            record = await uow.suppliers.get(system_id)
            if record is None or record.version == 0:
                raise InvalidInputError(
                    "Add the supplier's details before sending a questionnaire."
                )
            previous = await uow.questionnaires.latest_for(system_id)
            if previous is not None and previous.is_open(now):
                previous.revoke(now)
                await uow.questionnaires.save(previous)
            questionnaire = Questionnaire(
                id=str(generate_uuid()),
                tenant_id=actor.tenant_id,
                system_id=system_id,
                token_hash=hash_token(token),
                tier=tier_of(system),
                recipient_email=email or record.contact_email,
                created_by=actor.user_id,
                created_at=now,
                expires_at=now + QUESTIONNAIRE_LIFETIME,
            )
            await uow.questionnaires.add(questionnaire)
            await self._audit(
                uow,
                actor,
                "system.supplier_questionnaire_sent",
                system_id,
                {"questionnaire_id": questionnaire.id, "tier": tier_of(system)},
            )
            await uow.commit()
        return SentQuestionnaire(questionnaire=questionnaire, token=token)

    async def revoke_questionnaire(self, actor: Principal, system_id: SystemId) -> None:
        require(actor, Permission.SYSTEMS_WRITE)
        now = self._clock.now()
        async with self._uow_factory(actor) as uow:
            await self._system(uow, system_id)
            questionnaire = await uow.questionnaires.latest_for(system_id)
            if questionnaire is None or not questionnaire.is_open(now):
                raise NotFoundError("There is no open questionnaire for this system.")
            questionnaire.revoke(now)
            await uow.questionnaires.save(questionnaire)
            await self._audit(
                uow,
                actor,
                "system.supplier_questionnaire_revoked",
                system_id,
                {"questionnaire_id": questionnaire.id},
            )
            await uow.commit()

    async def open_public(self, token: str) -> PublicQuestionnaire:
        questionnaire = await self._find(token)
        async with self._public_uow(questionnaire.tenant_id) as uow:
            return await self._public_view(uow, questionnaire)

    async def answer_public(
        self, token: str, *, respondent: str, answers: dict[str, Any]
    ) -> PublicQuestionnaire:
        found = await self._find(token)
        now = self._clock.now()
        async with self._public_uow(found.tenant_id) as uow:
            questionnaire = await uow.questionnaires.get_by_token_hash(found.token_hash)
            if questionnaire is None:
                raise NotFoundError("This questionnaire link is not valid.")
            questionnaire.answer(respondent=respondent, answers=answers, at=now)
            await uow.questionnaires.save(questionnaire)
            system = await self._system(uow, questionnaire.system_id)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=questionnaire.tenant_id,
                    actor=Actor(kind="supplier", id=questionnaire.id),
                    action="system.supplier_questionnaire_answered",
                    target_type="ai_system",
                    target_id=str(questionnaire.system_id),
                    details={
                        "respondent": questionnaire.respondent,
                        "missing": [q.key for q in questionnaire.missing()],
                    },
                )
            )
            await uow.events.publish(
                questionnaire.tenant_id,
                "supplier.responded",
                {
                    "system_id": str(system.id),
                    "system_name": system.name,
                    "respondent": questionnaire.respondent,
                    "missing": len(questionnaire.missing()),
                },
            )
            view = await self._public_view(uow, questionnaire)
            await uow.commit()
        return view

    async def _find(self, token: str) -> Questionnaire:
        if not token or len(token) > 200:
            raise NotFoundError("This questionnaire link is not valid.")
        async with self._public_uow(None) as uow:
            questionnaire = await uow.questionnaires.get_by_token_hash(hash_token(token))
        if questionnaire is None:
            raise NotFoundError("This questionnaire link is not valid.")
        return questionnaire

    async def _public_view(
        self, uow: SupplierUnitOfWork, questionnaire: Questionnaire
    ) -> PublicQuestionnaire:
        system = await self._system(uow, questionnaire.system_id)
        record = await uow.suppliers.get(questionnaire.system_id)
        tenant = await uow.tenants.get(questionnaire.tenant_id)
        return PublicQuestionnaire(
            organisation=tenant.name if tenant else "Your customer",
            system_name=system.name,
            supplier_name=record.supplier_name if record else "",
            product=record.product if record else "",
            questions=questions_for(questionnaire.tier),
            status=questionnaire.status(self._clock.now()),
            expires_at=questionnaire.expires_at,
            answers=dict(questionnaire.answers),
            respondent=questionnaire.respondent,
        )

    def _view(
        self, system: AISystem, record: SupplierRecord, questionnaire: Questionnaire | None
    ) -> SupplierView:
        now = self._clock.now()
        tier = tier_of(system)
        answered = questionnaire is not None and questionnaire.answered_at is not None
        review_due = questionnaire.review_due() if questionnaire else None
        missing = (
            missing_answers(tier, questionnaire.answers)
            if questionnaire is not None and answered
            else []
        )
        return SupplierView(
            system=system,
            record=record,
            questionnaire=questionnaire,
            status=questionnaire.status(now) if questionnaire else None,
            questions=questions_for(tier),
            missing=missing,
            review_due=review_due,
            review_overdue=review_due is not None and review_due <= now,
        )

    async def _system(self, uow: SupplierUnitOfWork, system_id: SystemId) -> AISystem:
        system = await uow.systems.get(system_id)
        if system is None:
            raise NotFoundError("AI system not found.")
        return system

    async def _audit(
        self,
        uow: SupplierUnitOfWork,
        actor: Principal,
        action: str,
        system_id: SystemId,
        details: dict[str, Any],
    ) -> None:
        await uow.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor_of(actor),
                action=action,
                target_type="ai_system",
                target_id=str(system_id),
                details=details,
            )
        )
