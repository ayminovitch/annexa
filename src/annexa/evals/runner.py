import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import yaml
from langchain_core.runnables.config import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel

from annexa.assessment.application.workflow import build_assessment_graph
from annexa.assessment.domain.state import AssessmentState
from annexa.inventory.domain.value_objects import RiskTier


class GoldenCase(BaseModel):
    id: str
    description: str
    expected_tier: RiskTier
    article_ref: str


class GoldenDataset(BaseModel):
    version: str
    cases: list[GoldenCase]


@dataclass(frozen=True, kw_only=True)
class TierMetrics:
    precision: float
    recall: float
    support: int


@dataclass(frozen=True, kw_only=True)
class EvalReport:
    total: int
    correct: int
    accuracy: float
    per_tier: dict[str, TierMetrics]
    confusion_matrix: dict[str, dict[str, int]]
    passed: bool


def run_classification_eval(
    dataset_path: Path, min_accuracy: float = 0.85
) -> EvalReport:
    with open(dataset_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    dataset = GoldenDataset.model_validate(raw)

    graph = build_assessment_graph().compile(
        checkpointer=MemorySaver(), interrupt_before=["human_review"]
    )

    matrix: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    tp: dict[str, int] = defaultdict(int)
    fp: dict[str, int] = defaultdict(int)
    fn: dict[str, int] = defaultdict(int)
    support: dict[str, int] = defaultdict(int)
    correct = 0

    for case in dataset.cases:
        thread: RunnableConfig = {"configurable": {"thread_id": case.id}}
        initial: AssessmentState = {
            "system_id": case.id,
            "description": case.description,
        }
        for _event in graph.stream(initial, thread):
            pass

        state = graph.get_state(thread)
        predicted = RiskTier(state.values["risk_tier"]).value
        expected = case.expected_tier.value

        matrix[expected][predicted] += 1
        support[expected] += 1
        if predicted == expected:
            correct += 1
            tp[expected] += 1
        else:
            fp[predicted] += 1
            fn[expected] += 1

    all_tiers = sorted(set(support.keys()) | set(fp.keys()))
    per_tier: dict[str, TierMetrics] = {}
    for tier in all_tiers:
        prec_denom = tp[tier] + fp[tier]
        rec_denom = tp[tier] + fn[tier]
        precision = round(tp[tier] / prec_denom, 4) if prec_denom else 0.0
        recall = round(tp[tier] / rec_denom, 4) if rec_denom else 0.0
        per_tier[tier] = TierMetrics(
            precision=precision, recall=recall, support=support[tier]
        )

    total = len(dataset.cases)
    accuracy = round(correct / total, 4) if total else 0.0
    frozen_matrix = {k: dict(v) for k, v in matrix.items()}

    return EvalReport(
        total=total,
        correct=correct,
        accuracy=accuracy,
        per_tier=per_tier,
        confusion_matrix=frozen_matrix,
        passed=accuracy >= min_accuracy,
    )


if __name__ == "__main__":
    default_path = (
        Path(__file__).resolve().parents[3]
        / "evals"
        / "datasets"
        / "golden_use_cases.yaml"
    )
    report = run_classification_eval(default_path)
    print(
        f"Eval complete: {report.correct}/{report.total} "
        f"(accuracy={report.accuracy:.2%}, passed={report.passed})"
    )
    if not report.passed:
        sys.exit(1)
