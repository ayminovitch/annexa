from typing import TypedDict


class AssessmentState(TypedDict, total=False):
    system_id: str
    description: str
    role: str
    risk_tier: str
    justification: str
    references: list[str]
    confidence: float | None
    method: str
