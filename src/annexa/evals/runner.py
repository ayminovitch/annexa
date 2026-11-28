import os
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel

from annexa.assessment.domain.ports import UseCaseClassifier
from annexa.inventory.domain.value_objects import RiskTier

GOLDEN_DATASET = Path("evals") / "datasets" / "golden_use_cases.yaml"


def default_dataset() -> Path:
    candidates = [
        Path(os.environ["ANNEXA_EVALS_DIR"]) / "datasets" / GOLDEN_DATASET.name
        if os.environ.get("ANNEXA_EVALS_DIR")
        else None,
        Path.cwd() / GOLDEN_DATASET,
        Path(__file__).resolve().parents[3] / GOLDEN_DATASET,
    ]
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Could not find evals/datasets/golden_use_cases.yaml. "
        "Run from the project root, set ANNEXA_EVALS_DIR or pass --dataset."
    )


KEYWORD_BASELINE_MIN_ACCURACY = 0.80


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
class Miss:
    case_id: str
    expected: str
    predicted: str


@dataclass(frozen=True, kw_only=True)
class EvalReport:
    total: int
    correct: int
    accuracy: float
    per_tier: dict[str, TierMetrics]
    confusion_matrix: dict[str, dict[str, int]]
    misses: list[Miss]
    under_classified: int
    passed: bool


SEVERITY = {
    RiskTier.MINIMAL_RISK: 0,
    RiskTier.TRANSPARENCY_RISK: 1,
    RiskTier.GPAI_MODEL: 2,
    RiskTier.HIGH_RISK: 3,
    RiskTier.HIGH_RISK_PRODUCT: 3,
    RiskTier.PROHIBITED_PRACTICE: 4,
}


def load_dataset(path: Path) -> GoldenDataset:
    with open(path, encoding="utf-8") as f:
        return GoldenDataset.model_validate(yaml.safe_load(f))


async def run_classification_eval(
    classifier: UseCaseClassifier,
    dataset_path: Path | None = None,
    min_accuracy: float = KEYWORD_BASELINE_MIN_ACCURACY,
) -> EvalReport:
    dataset = load_dataset(dataset_path or default_dataset())
    matrix: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    tp: dict[str, int] = defaultdict(int)
    fp: dict[str, int] = defaultdict(int)
    fn: dict[str, int] = defaultdict(int)
    support: dict[str, int] = defaultdict(int)
    misses: list[Miss] = []
    under = 0

    for case in dataset.cases:
        predicted_tier = (await classifier.classify(case.description)).risk_tier
        predicted, expected = predicted_tier.value, case.expected_tier.value
        matrix[expected][predicted] += 1
        support[expected] += 1
        if predicted == expected:
            tp[expected] += 1
            continue
        fp[predicted] += 1
        fn[expected] += 1
        misses.append(Miss(case_id=case.id, expected=expected, predicted=predicted))
        if SEVERITY.get(predicted_tier, 0) < SEVERITY.get(case.expected_tier, 0):
            under += 1

    per_tier: dict[str, TierMetrics] = {}
    for tier in sorted(set(support) | set(fp)):
        prec_d, rec_d = tp[tier] + fp[tier], tp[tier] + fn[tier]
        per_tier[tier] = TierMetrics(
            precision=round(tp[tier] / prec_d, 4) if prec_d else 0.0,
            recall=round(tp[tier] / rec_d, 4) if rec_d else 0.0,
            support=support[tier],
        )
    total = len(dataset.cases)
    correct = sum(tp.values())
    accuracy = round(correct / total, 4) if total else 0.0
    return EvalReport(
        total=total,
        correct=correct,
        accuracy=accuracy,
        per_tier=per_tier,
        confusion_matrix={k: dict(v) for k, v in matrix.items()},
        misses=misses,
        under_classified=under,
        passed=accuracy >= min_accuracy,
    )


def format_report(report: EvalReport, label: str) -> str:
    lines = [
        f"{label}: {report.correct}/{report.total} correct, accuracy {report.accuracy:.1%}",
        f"Under-classified (predicted a less severe tier): {report.under_classified}",
    ]
    lines.extend(
        f"  {tier:<20} precision {m.precision:.2f}  recall {m.recall:.2f}  n={m.support}"
        for tier, m in report.per_tier.items()
    )
    lines.extend(
        f"  miss {miss.case_id}: expected {miss.expected}, got {miss.predicted}"
        for miss in report.misses
    )
    return "\n".join(lines)
