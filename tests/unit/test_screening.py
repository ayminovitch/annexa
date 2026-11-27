import pytest
from langchain_core.runnables.config import RunnableConfig

from annexa.assessment.application.keyword_classifier import classify_by_keywords
from annexa.assessment.application.llm_classifier import LlmClassifier, parse_screening
from annexa.assessment.application.workflow import compile_for_review, screen_use_case
from annexa.assessment.domain.entities import ScreeningMethod
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from tests.fakes import FakeModels


@pytest.mark.parametrize(
    ("description", "tier"),
    [
        ("Example chatbot for our website", RiskTier.TRANSPARENCY_RISK),
        ("Lets users resume cooking where they stopped", RiskTier.MINIMAL_RISK),
        ("Tracks ad credits per campaign", RiskTier.MINIMAL_RISK),
        ("Chatbot that screens job applications for HR", RiskTier.HIGH_RISK),
        ("CV model detecting scratches on phone screens", RiskTier.MINIMAL_RISK),
        ("Social scoring of citizens", RiskTier.PROHIBITED_PRACTICE),
    ],
)
def test_keyword_classifier_uses_word_boundaries(description: str, tier: RiskTier) -> None:
    assert classify_by_keywords(description).risk_tier == tier


def test_no_match_is_low_confidence() -> None:
    result = classify_by_keywords("Route optimisation for vans")
    assert result.risk_tier == RiskTier.MINIMAL_RISK
    assert result.confidence is not None and result.confidence < 0.5


async def test_llm_classifier_parses_structured_output() -> None:
    models = FakeModels(
        json_reply={
            "risk_tier": "high_risk",
            "provider_role": "deployer",
            "justification": "Hiring decisions",
            "references": ["Annex III(4)"],
            "confidence": 1.7,
        }
    )
    result = await LlmClassifier(models).classify("whatever")
    assert result.risk_tier == RiskTier.HIGH_RISK
    assert result.provider_role == ProviderRole.DEPLOYER
    assert result.confidence == 1.0
    assert result.method == ScreeningMethod.LLM


async def test_llm_classifier_falls_back_to_keywords() -> None:
    result = await LlmClassifier(FakeModels(fail=True)).classify("Ranks job candidates")
    assert result.method == ScreeningMethod.KEYWORD
    assert result.risk_tier == RiskTier.HIGH_RISK
    assert "unavailable" in result.justification


def test_parse_rejects_unknown_tier() -> None:
    with pytest.raises(ValueError):
        parse_screening({"risk_tier": "spicy", "provider_role": "provider", "justification": ""})


async def test_graph_pauses_for_human_review_and_resumes_with_override() -> None:
    classifier = LlmClassifier(FakeModels(fail=True))
    graph = compile_for_review(classifier)
    config: RunnableConfig = {"configurable": {"thread_id": "t1"}}
    async for _ in graph.astream({"description": "biometric gate access"}, config):
        pass
    state = await graph.aget_state(config)
    assert state.next == ("human_review",)
    assert state.values["risk_tier"] == "high_risk"
    await graph.aupdate_state(config, {"risk_tier": "prohibited_practice"})
    async for _ in graph.astream(None, config):
        pass
    final = await graph.aget_state(config)
    assert not final.next
    assert final.values["risk_tier"] == "prohibited_practice"


async def test_screen_use_case_returns_domain_screening() -> None:
    result = await screen_use_case(LlmClassifier(FakeModels(fail=True)), "deepfake ads", "x")
    assert result.risk_tier == RiskTier.TRANSPARENCY_RISK
