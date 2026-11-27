import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from mcp import Client

from annexa.documents.domain.builder import (
    AnnexIVTechnicalDocBuilder,
    Art27FriaBuilder,
    Art50TransparencyBuilder,
    DocumentContext,
    EvidenceLink,
)
from annexa.entrypoints.mcp_server import mcp, verify_mcp_api_key
from annexa.identity.application.security import hash_secret
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId, UserId


def _approved_system(now: datetime, *, mark_stale: bool = False) -> AISystem:
    system = AISystem(
        id=SystemId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        name="Candidate Screener",
        description="Ranks job applications.",
        owner_id=UserId(uuid.uuid4()),
        provider_role=ProviderRole.PROVIDER,
        created_at=now,
    )
    system.submit_for_review(now)
    system.approve(RiskTier.HIGH_RISK, now)
    if mark_stale:
        system.mark_stale(now)
    return system


def test_builders_produce_versioned_docs_with_freshness_scores() -> None:
    now = datetime(2026, 11, 27, 10, 0, 0, tzinfo=UTC)
    evidence = (
        EvidenceLink(
            evidence_id=EvidenceId(uuid.uuid4()),
            summary="Model evaluation run",
            recorded_at=now - timedelta(days=3),
        ),
    )

    annex_iv = AnnexIVTechnicalDocBuilder().build(
        DocumentContext(
            system=_approved_system(now),
            evidence=evidence,
            generated_at=now,
            version=2,
        )
    )
    stale_fria = Art27FriaBuilder().build(
        DocumentContext(
            system=_approved_system(now, mark_stale=True),
            evidence=evidence,
            generated_at=now,
        )
    )
    notice = Art50TransparencyBuilder().build(
        DocumentContext(
            system=_approved_system(now),
            evidence=(),
            generated_at=now,
        )
    )

    assert annex_iv.overall_freshness == 0.9
    assert "Version:** v2" in annex_iv.to_markdown()
    assert "Decision Support Only" in annex_iv.to_markdown()
    assert stale_fria.overall_freshness == 0.5
    assert notice.overall_freshness == 0.0


@pytest.mark.asyncio
async def test_mcp_server_exposes_and_executes_all_five_tools(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text("import openai\n", encoding="utf-8")

    hashed = hash_secret("annexa_mcp_key_123")
    assert verify_mcp_api_key("annexa_mcp_key_123", hashed) is True
    assert verify_mcp_api_key("wrong", hashed) is False

    async with Client(mcp, raise_exceptions=True) as client:
        tools = await client.list_tools()
        names = {tool.name for tool in tools.tools}
        assert names == {
            "search_regulation",
            "explain_article",
            "classify_use_case",
            "get_system_obligations",
            "latest_scan_summary",
        }

        reg_res = await client.call_tool("search_regulation", {"query": "biometric"})
        assert reg_res.structured_content is not None
        assert reg_res.structured_content["count"] >= 1

        art_res = await client.call_tool("explain_article", {"article": "Article 50"})
        assert art_res.structured_content is not None
        assert art_res.structured_content["found"] is True

        cls_res = await client.call_tool(
            "classify_use_case", {"description": "Biometric categorization tool"}
        )
        assert cls_res.structured_content is not None
        assert cls_res.structured_content["risk_tier"] == "high_risk"

        obs_res = await client.call_tool(
            "get_system_obligations",
            {"role": "provider", "risk_tier": "high_risk"},
        )
        assert obs_res.structured_content is not None
        assert obs_res.structured_content["count"] == 1

        scan_res = await client.call_tool(
            "latest_scan_summary", {"path": str(tmp_path)}
        )
        assert scan_res.structured_content is not None
        assert scan_res.structured_content["sdks"] == ["openai"]
