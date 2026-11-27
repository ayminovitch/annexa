from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from annexa.entrypoints.api import app
from annexa.evals.runner import run_classification_eval


def test_golden_eval_dataset_meets_accuracy_threshold() -> None:
    dataset_path = Path("evals/datasets/golden_use_cases.yaml")
    report = run_classification_eval(dataset_path, min_accuracy=0.85)

    assert report.total == 12
    assert report.passed is True
    assert report.accuracy >= 0.85
    assert report.per_tier["high_risk"].recall == 1.0
    assert report.confusion_matrix["high_risk"]["high_risk"] == 4


@pytest.mark.asyncio
async def test_dashboard_and_htmx_classify_escape_xss() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        page = await client.get("/dashboard")
        partial = await client.post(
            "/dashboard/classify",
            data={"description": "Automated resume ranker <script>alert(1)</script>"},
        )

    assert page.status_code == 200
    assert "NordHR GmbH" in page.text
    assert "Candidate Screener" in page.text

    assert partial.status_code == 200
    assert "high_risk" in partial.text
    assert "OBL-003" in partial.text
    assert "<script>alert(1)</script>" not in partial.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in partial.text
