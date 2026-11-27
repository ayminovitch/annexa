import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient

from annexa.config.settings import settings
from annexa.drift.domain.bom import BomSnapshot, diff_boms
from annexa.drift.infrastructure.github import (
    InMemoryDriftStores,
    verify_github_signature,
)
from annexa.entrypoints.api import app
from annexa.entrypoints.di import Container, get_container
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import RiskTier, SystemState
from annexa.shared.domain.ids import SystemId, TenantId, UserId


def _sign(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_diff_boms_detects_added_removed_and_changed() -> None:
    baseline = BomSnapshot.from_cyclonedx(
        {
            "components": [
                {"type": "library", "name": "openai", "version": "1.50.0"},
                {"type": "library", "name": "scikit-learn", "version": "1.5.0"},
            ]
        }
    )
    candidate = BomSnapshot.from_cyclonedx(
        {
            "components": [
                {"type": "library", "name": "openai", "version": "2.0.0"},
                {"type": "library", "name": "langchain", "version": "0.3.0"},
            ]
        }
    )

    diff = diff_boms(baseline, candidate)

    assert diff.has_drift is True
    assert [c.name for c in diff.added] == ["langchain"]
    assert [c.name for c in diff.removed] == ["scikit-learn"]
    assert len(diff.changed) == 1
    assert diff.changed[0][0].version == "1.50.0"
    assert diff.changed[0][1].version == "2.0.0"
    assert "Drift Detected" in diff.format_pr_comment()


def test_verify_github_signature_rejects_tampering() -> None:
    body = b'{"pr_number": 7}'
    sig = _sign(body, "my-secret")

    assert verify_github_signature(body, sig, "my-secret") is True
    assert verify_github_signature(b'{"pr_number": 8}', sig, "my-secret") is False
    assert verify_github_signature(body, "sha256=deadbeef", "my-secret") is False
    assert verify_github_signature(body, None, "my-secret") is False


@pytest.mark.asyncio
async def test_github_webhook_marks_approved_system_stale_and_alerts() -> None:
    tenant_id = TenantId(uuid.uuid4())
    system_id = SystemId(uuid.uuid4())
    now = datetime(2026, 11, 27, 10, 0, 0, tzinfo=UTC)

    system = AISystem(
        id=system_id,
        tenant_id=tenant_id,
        name="Candidate Screener",
        description="Ranks applicants.",
        owner_id=UserId(uuid.uuid4()),
        created_at=now,
    )
    system.submit_for_review(now)
    system.approve(RiskTier.HIGH_RISK, now)

    stores = InMemoryDriftStores()
    stores.baselines[(tenant_id, "acme/hr-app")] = BomSnapshot.from_cyclonedx(
        {"components": [{"name": "scikit-learn", "version": "1.5.0"}]}
    )
    stores.systems[(tenant_id, system_id)] = system

    fake_container = Container()
    fake_container.drift_baselines = stores
    fake_container.drift_systems = stores
    fake_container.drift_alerts = stores
    app.dependency_overrides[get_container] = lambda: fake_container

    raw_body = json.dumps(
        {
            "tenant_id": str(tenant_id),
            "system_id": str(system_id),
            "repository": "acme/hr-app",
            "pr_number": 42,
            "head_sha": "abcdef1234567",
            "ai_bom": {
                "bomFormat": "CycloneDX",
                "specVersion": "1.6",
                "components": [
                    {"name": "scikit-learn", "version": "1.5.0"},
                    {"name": "openai", "version": "1.60.0"},
                ],
            },
        }
    ).encode("utf-8")
    sig = _sign(raw_body, settings.github_webhook_secret)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        ok_resp = await client.post(
            "/webhooks/github",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": sig,
            },
        )
        bad_resp = await client.post(
            "/webhooks/github",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=bad",
            },
        )

    app.dependency_overrides.clear()

    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["has_drift"] is True
    assert data["marked_stale"] is True
    assert data["added_count"] == 1
    assert system.state == SystemState.STALE
    assert len(stores.alerts) == 1
    assert bad_resp.status_code == 401
