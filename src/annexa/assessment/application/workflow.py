from typing import Any

from langchain_core.runnables.config import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from annexa.assessment.domain.entities import Screening, ScreeningMethod
from annexa.assessment.domain.ports import UseCaseClassifier
from annexa.assessment.domain.state import AssessmentState
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier


def build_assessment_graph(
    classifier: UseCaseClassifier,
) -> StateGraph[AssessmentState]:
    async def screen(state: AssessmentState) -> dict[str, Any]:
        result = await classifier.classify(state.get("description", ""))
        return {
            "risk_tier": result.risk_tier.value,
            "role": result.provider_role.value,
            "justification": result.justification,
            "references": list(result.references),
            "confidence": result.confidence,
            "method": result.method.value,
        }

    def human_review(state: AssessmentState) -> dict[str, Any]:
        return {}

    builder = StateGraph(AssessmentState)
    builder.add_node("screen", screen)
    builder.add_node("human_review", human_review)
    builder.add_edge(START, "screen")
    builder.add_edge("screen", "human_review")
    builder.add_edge("human_review", END)
    return builder


def compile_for_review(
    classifier: UseCaseClassifier,
) -> CompiledStateGraph[AssessmentState]:
    return build_assessment_graph(classifier).compile(
        checkpointer=MemorySaver(), interrupt_before=["human_review"]
    )


async def screen_use_case(
    classifier: UseCaseClassifier, description: str, thread_id: str
) -> Screening:
    graph = compile_for_review(classifier)
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    async for _ in graph.astream({"system_id": thread_id, "description": description}, config):
        pass
    values = (await graph.aget_state(config)).values
    return Screening(
        risk_tier=RiskTier(values["risk_tier"]),
        provider_role=ProviderRole(values["role"]),
        justification=values.get("justification", ""),
        references=tuple(values.get("references") or ()),
        confidence=values.get("confidence"),
        method=ScreeningMethod(values.get("method", ScreeningMethod.KEYWORD.value)),
    )
