from dataclasses import dataclass, field
from datetime import datetime
from typing import Self

from annexa.inventory.domain.exceptions import InvalidStateTransitionError
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.shared.domain.entity import BaseEntity
from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import SystemId, TenantId, UserId

MAX_NAME_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 5000


def _validate_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidInputError(f"System name must be between 1 and {MAX_NAME_LENGTH} characters.")
    return cleaned


def _validate_description(description: str) -> str:
    cleaned = description.strip()
    if len(cleaned) > MAX_DESCRIPTION_LENGTH:
        raise InvalidInputError(f"Description must be at most {MAX_DESCRIPTION_LENGTH} characters.")
    return cleaned


@dataclass(kw_only=True)
class AISystem(BaseEntity):
    id: SystemId
    tenant_id: TenantId
    name: str
    description: str
    owner_id: UserId
    repository: str | None = None
    provider_role: ProviderRole = ProviderRole.NOT_APPLICABLE
    risk_tier: RiskTier = RiskTier.UNCLASSIFIED
    article_6_3_exempt: bool = False
    version: int = 1
    _state: SystemState = field(default=SystemState.DRAFT, init=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.name = _validate_name(self.name)
        self.description = _validate_description(self.description)

    @classmethod
    def restore(
        cls,
        *,
        id: SystemId,
        tenant_id: TenantId,
        name: str,
        description: str,
        owner_id: UserId,
        repository: str | None,
        provider_role: ProviderRole,
        risk_tier: RiskTier,
        version: int,
        state: SystemState,
        article_6_3_exempt: bool = False,
        created_at: datetime,
        updated_at: datetime,
    ) -> Self:
        system = cls(
            id=id,
            tenant_id=tenant_id,
            name=name,
            description=description,
            owner_id=owner_id,
            repository=repository,
            provider_role=provider_role,
            risk_tier=risk_tier,
            article_6_3_exempt=article_6_3_exempt,
            version=version,
            created_at=created_at,
        )
        system._state = state
        system.updated_at = updated_at
        return system

    @property
    def state(self) -> SystemState:
        return self._state

    def rename(self, name: str, now: datetime) -> None:
        self.name = _validate_name(name)
        self.touch(now)

    def describe(self, description: str, now: datetime) -> None:
        self.description = _validate_description(description)
        self.touch(now)

    def link_repository(self, repository: str | None, now: datetime) -> None:
        self.repository = repository
        self.touch(now)

    def submit_for_review(self, now: datetime) -> None:
        if self._state not in (SystemState.DRAFT, SystemState.STALE):
            raise InvalidStateTransitionError(self._state.value, SystemState.IN_REVIEW.value)
        self._state = SystemState.IN_REVIEW
        self.touch(now)

    def approve(
        self,
        risk_tier: RiskTier,
        provider_role: ProviderRole,
        now: datetime,
        *,
        article_6_3_exempt: bool = False,
    ) -> None:
        if self._state != SystemState.IN_REVIEW:
            raise InvalidStateTransitionError(self._state.value, SystemState.APPROVED.value)
        if risk_tier == RiskTier.UNCLASSIFIED:
            raise InvalidInputError("An approved system needs a risk tier.")
        if article_6_3_exempt and risk_tier in (
            RiskTier.HIGH_RISK,
            RiskTier.HIGH_RISK_PRODUCT,
            RiskTier.PROHIBITED_PRACTICE,
        ):
            raise InvalidInputError("An Article 6(3) exemption needs a non-high-risk tier.")
        self.risk_tier = risk_tier
        self.provider_role = provider_role
        self.article_6_3_exempt = article_6_3_exempt
        self._state = SystemState.APPROVED
        self.touch(now)

    def return_to_draft(self, now: datetime) -> None:
        if self._state != SystemState.IN_REVIEW:
            raise InvalidStateTransitionError(self._state.value, SystemState.DRAFT.value)
        self._state = SystemState.DRAFT
        self.touch(now)

    def mark_stale(self, now: datetime) -> None:
        if self._state != SystemState.APPROVED:
            raise InvalidStateTransitionError(self._state.value, SystemState.STALE.value)
        self._state = SystemState.STALE
        self.touch(now)

    def retire(self, now: datetime) -> None:
        if self._state == SystemState.RETIRED:
            raise InvalidStateTransitionError(self._state.value, SystemState.RETIRED.value)
        self._state = SystemState.RETIRED
        self.touch(now)
