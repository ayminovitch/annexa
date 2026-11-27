from langgraph.graph import END, START, StateGraph

from annexa.assessment.domain.state import AssessmentState
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier


def ai_screening_node(state: AssessmentState) -> dict[str, str]:
    desc = state.get("description", "").lower()

    if any(k in desc for k in ("social scoring", "subliminal", "exploit")):
        return {
            "risk_tier": RiskTier.PROHIBITED_PRACTICE,
            "role": ProviderRole.PROVIDER,
            "justification": "Triggers Article 5 prohibited practice signals.",
        }

    if any(
        k in desc for k in ("biometric", "resume", "cv ", "hiring", "credit", "exam")
    ):
        return {
            "risk_tier": RiskTier.HIGH_RISK,
            "role": ProviderRole.PROVIDER,
            "justification": "Matches Annex III high-risk domain signals.",
        }

    if any(k in desc for k in ("chatbot", "deepfake", "synthetic")):
        return {
            "risk_tier": RiskTier.TRANSPARENCY_RISK,
            "role": ProviderRole.DEPLOYER,
            "justification": "Triggers Article 50 transparency obligations.",
        }

    if any(k in desc for k in ("gpai", "foundation model")):
        return {
            "risk_tier": RiskTier.GPAI_MODEL,
            "role": ProviderRole.PROVIDER,
            "justification": "Matches Article 53 GPAI model provider scope.",
        }

    return {
        "risk_tier": RiskTier.MINIMAL_RISK,
        "role": ProviderRole.DEPLOYER,
        "justification": "General low-risk software without Annex III triggers.",
    }


def human_review_node(state: AssessmentState) -> dict[str, str]:
    return {}


def build_assessment_graph() -> StateGraph[AssessmentState]:
    builder = StateGraph(AssessmentState)

    builder.add_node("screen", ai_screening_node)
    builder.add_node("human_review", human_review_node)

    builder.add_edge(START, "screen")
    builder.add_edge("screen", "human_review")
    builder.add_edge("human_review", END)

    return builder
