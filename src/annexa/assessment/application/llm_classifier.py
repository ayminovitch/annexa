from pathlib import Path
from typing import Any

import structlog

from annexa.assessment.application.keyword_classifier import classify_by_keywords
from annexa.assessment.domain.entities import Screening, ScreeningMethod
from annexa.assessment.domain.ports import UseCaseClassifier
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.shared.application.llm import LLMProvider

logger = structlog.get_logger()

SYSTEM_PROMPT = (Path(__file__).with_name("prompts") / "screening_system.txt").read_text(
    encoding="utf-8"
)

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "risk_tier": {
            "type": "string",
            "enum": [t.value for t in RiskTier if t != RiskTier.UNCLASSIFIED],
        },
        "provider_role": {
            "type": "string",
            "enum": [r.value for r in ProviderRole if r != ProviderRole.NOT_APPLICABLE],
        },
        "justification": {"type": "string"},
        "references": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},
    },
    "required": [
        "risk_tier",
        "provider_role",
        "justification",
        "references",
        "confidence",
    ],
}


class LlmClassifier(UseCaseClassifier):
    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    async def classify(self, description: str) -> Screening:
        try:
            raw = await self._provider.generate_json(
                f"Use case description:\n<description>\n{description}\n</description>",
                schema=RESPONSE_SCHEMA,
                system=SYSTEM_PROMPT,
            )
            return parse_screening(raw)
        except Exception as exc:
            logger.warning(
                "llm_screening_failed",
                provider=self._provider.name,
                error=type(exc).__name__,
            )
            fallback = classify_by_keywords(description)
            return Screening(
                risk_tier=fallback.risk_tier,
                provider_role=fallback.provider_role,
                justification=(
                    f"{fallback.justification} The language model was unavailable, "
                    "so keyword screening was used."
                ),
                references=fallback.references,
                method=ScreeningMethod.KEYWORD,
            )


def parse_screening(raw: dict[str, Any]) -> Screening:
    tier = RiskTier(str(raw["risk_tier"]))
    if tier == RiskTier.UNCLASSIFIED:
        raise ValueError("model returned unclassified")
    confidence_raw = raw.get("confidence")
    confidence = (
        min(1.0, max(0.0, float(confidence_raw)))
        if isinstance(confidence_raw, int | float)
        else None
    )
    references = raw.get("references") or []
    return Screening(
        risk_tier=tier,
        provider_role=ProviderRole(str(raw["provider_role"])),
        justification=str(raw["justification"]).strip()[:2000],
        references=tuple(str(r)[:100] for r in references[:10]),
        confidence=confidence,
        method=ScreeningMethod.LLM,
    )
