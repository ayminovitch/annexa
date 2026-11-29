from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from annexa.compliance.domain.notices import Notice, NoticeLanguage, build_notices
from annexa.compliance.domain.transparency import (
    Article50Finding,
    ContentType,
    MarkingMethod,
    TransparencyProfile,
    assess_article_50,
)
from annexa.identity.application.ports import TenantRepository
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.repository import SystemRepository
from annexa.shared.application.audit import AuditEvent, AuditLog
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import ConflictError, NotFoundError
from annexa.shared.domain.ids import SystemId
from annexa.shared.domain.time import Clock

BOOLEAN_FIELDS = (
    "interacts_with_people",
    "interaction_obvious",
    "disclosed_at_first_interaction",
    "generates_synthetic_content",
    "assistive_editing_only",
    "emotion_or_biometric",
    "exposed_persons_informed",
    "deepfakes",
    "deepfakes_labelled",
    "artistic_work",
    "public_interest_text",
    "public_interest_labelled",
    "editorial_review",
    "accessible_format",
)
TEXT_FIELDS = ("obvious_rationale", "disclosure_text", "marking_detail")


class TransparencyRepository(Protocol):
    async def get(self, system_id: SystemId) -> TransparencyProfile | None: ...

    async def save(self, profile: TransparencyProfile) -> None: ...

    async def answered_systems(self) -> set[SystemId]: ...


class TransparencyUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def tenants(self) -> TenantRepository: ...

    @property
    def transparency(self) -> TransparencyRepository: ...

    @property
    def audit(self) -> AuditLog: ...


@dataclass(frozen=True, kw_only=True)
class TransparencyView:
    system: AISystem
    profile: TransparencyProfile
    findings: list[Article50Finding]

    @property
    def gaps(self) -> int:
        return sum(1 for f in self.findings if f.status == "gap")


@dataclass(frozen=True, kw_only=True)
class TransparencyAnswers:
    interacts_with_people: bool = False
    interaction_obvious: bool = False
    obvious_rationale: str = ""
    disclosed_at_first_interaction: bool = False
    disclosure_text: str = ""
    generates_synthetic_content: bool = False
    content_types: frozenset[ContentType] = frozenset()
    assistive_editing_only: bool = False
    marking_method: MarkingMethod = MarkingMethod.NONE
    marking_detail: str = ""
    emotion_or_biometric: bool = False
    exposed_persons_informed: bool = False
    deepfakes: bool = False
    deepfakes_labelled: bool = False
    artistic_work: bool = False
    public_interest_text: bool = False
    public_interest_labelled: bool = False
    editorial_review: bool = False
    accessible_format: bool = False

    def changes(self) -> dict[str, Any]:
        values: dict[str, Any] = {name: getattr(self, name) for name in BOOLEAN_FIELDS}
        values.update({name: getattr(self, name).strip() for name in TEXT_FIELDS})
        values["content_types"] = self.content_types
        values["marking_method"] = self.marking_method
        return values


class TransparencyService:
    def __init__(
        self, uow_factory: Callable[[Principal], TransparencyUnitOfWork], clock: Clock
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def view(self, actor: Principal, system_id: SystemId) -> TransparencyView:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            system, profile = await self._load(uow, actor, system_id)
        return TransparencyView(system=system, profile=profile, findings=assess_article_50(profile))

    async def answered_systems(self, actor: Principal) -> set[SystemId]:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            return await uow.transparency.answered_systems()

    async def update(
        self,
        actor: Principal,
        system_id: SystemId,
        answers: TransparencyAnswers,
        *,
        expected_version: int,
    ) -> TransparencyView:
        require(actor, Permission.SYSTEMS_WRITE)
        async with self._uow_factory(actor) as uow:
            system, current = await self._load(uow, actor, system_id)
            if current.version != expected_version:
                raise ConflictError(
                    "Someone else changed these answers. Reload the page and try again."
                )
            changes = answers.changes()
            updated = current.revise(by=actor.user_id, at=self._clock.now(), **changes)
            await uow.transparency.save(updated)
            changed = sorted(k for k, v in changes.items() if getattr(current, k) != v)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="system.transparency_updated",
                    target_type="ai_system",
                    target_id=str(system_id),
                    details={"changed": changed, "version": updated.version},
                )
            )
            await uow.commit()
        return TransparencyView(system=system, profile=updated, findings=assess_article_50(updated))

    async def notices(
        self, actor: Principal, system_id: SystemId, language: NoticeLanguage
    ) -> list[Notice]:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            system, profile = await self._load(uow, actor, system_id)
            tenant = await uow.tenants.get(actor.tenant_id)
        return build_notices(
            profile,
            system_name=system.name,
            org_name=tenant.name if tenant else "our organisation",
            language=language,
        )

    async def _load(
        self, uow: TransparencyUnitOfWork, actor: Principal, system_id: SystemId
    ) -> tuple[AISystem, TransparencyProfile]:
        system = await uow.systems.get(system_id)
        if system is None:
            raise NotFoundError("AI system not found.")
        profile = await uow.transparency.get(system_id) or TransparencyProfile(
            tenant_id=actor.tenant_id, system_id=system_id
        )
        return system, profile
