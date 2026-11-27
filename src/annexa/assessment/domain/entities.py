from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.shared.domain.exceptions import ConflictError, InvalidInputError
from annexa.shared.domain.ids import AssessmentId, SystemId, TenantId, UserId


class ScreeningMethod(StrEnum):
    KEYWORD = "keyword"
    LLM = "llm"


class AssessmentStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass(frozen=True, kw_only=True)
class Screening:
    risk_tier: RiskTier
    provider_role: ProviderRole
    justification: str
    references: tuple[str, ...] = ()
    confidence: float | None = None
    method: ScreeningMethod = ScreeningMethod.KEYWORD


@dataclass(kw_only=True)
class Assessment:
    id: AssessmentId
    tenant_id: TenantId
    system_id: SystemId
    screening: Screening
    rulepack_version: str
    requested_by: UserId | None
    created_at: datetime
    status: AssessmentStatus = AssessmentStatus.PENDING_REVIEW
    final_tier: RiskTier | None = None
    final_role: ProviderRole | None = None
    decision_note: str | None = None
    decided_by: UserId | None = None
    decided_at: datetime | None = None
    overridden: bool = field(default=False)
    article_6_3_rationale: str | None = None

    def approve(
        self,
        *,
        tier: RiskTier,
        role: ProviderRole,
        note: str,
        reviewer: UserId,
        now: datetime,
        article_6_3_rationale: str | None = None,
    ) -> None:
        self._ensure_pending()
        if article_6_3_rationale is not None:
            if self.screening.risk_tier != RiskTier.HIGH_RISK:
                raise InvalidInputError(
                    "Article 6(3) only applies when the system was screened as high risk."
                )
            if len(article_6_3_rationale.strip()) < 40:
                raise InvalidInputError(
                    "Document why the system does not pose a significant risk "
                    "(at least 40 characters)."
                )
        self.article_6_3_rationale = (
            article_6_3_rationale.strip() if article_6_3_rationale else None
        )
        self.status = AssessmentStatus.APPROVED
        self.final_tier = tier
        self.final_role = role
        self.decision_note = note
        self.decided_by = reviewer
        self.decided_at = now
        self.overridden = tier != self.screening.risk_tier or role != self.screening.provider_role

    def reject(self, *, note: str, reviewer: UserId, now: datetime) -> None:
        self._ensure_pending()
        self.status = AssessmentStatus.REJECTED
        self.decision_note = note
        self.decided_by = reviewer
        self.decided_at = now

    def _ensure_pending(self) -> None:
        if self.status != AssessmentStatus.PENDING_REVIEW:
            raise ConflictError(
                f"Assessment is already {self.status.value}.",
                code="ASSESSMENT_DECIDED",
                title="Assessment already decided",
            )
