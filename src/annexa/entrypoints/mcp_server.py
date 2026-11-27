from pathlib import Path
from typing import Any

from langchain_core.runnables.config import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from mcp.server import MCPServer

from annexa.assessment.application.workflow import build_assessment_graph
from annexa.assessment.domain.state import AssessmentState
from annexa.identity.application.security import verify_secret
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.rules.application.engine import evaluate_obligations, load_rulepack
from annexa_scanner.cli import scan_directory

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RULEPACK_PATH = REPO_ROOT / "rulepacks" / "ai_act_omnibus_2026.yaml"

_REGULATION_CATALOG: tuple[dict[str, str], ...] = (
    {
        "article": "Article 5",
        "version": "2024/1689",
        "effective_date": "2025-02-02",
        "summary": (
            "Prohibited AI practices including manipulative techniques, "
            "social scoring, and certain real-time biometric identification."
        ),
    },
    {
        "article": "Article 17 & Annex III",
        "version": "2026/1744 (AI Omnibus)",
        "effective_date": "2027-12-02",
        "summary": (
            "High-risk stand-alone AI systems (employment, credit, biometrics) "
            "require a quality management system and Annex IV documentation."
        ),
    },
    {
        "article": "Article 27",
        "version": "2024/1689",
        "effective_date": "2027-12-02",
        "summary": (
            "Deployers of certain high-risk AI systems must perform a "
            "Fundamental Rights Impact Assessment (FRIA) prior to deployment."
        ),
    },
    {
        "article": "Article 50",
        "version": "2024/1689",
        "effective_date": "2026-08-02",
        "summary": (
            "Transparency obligations for AI systems interacting with natural "
            "persons, emotion recognition, and synthetic content marking."
        ),
    },
    {
        "article": "Article 53",
        "version": "2024/1689",
        "effective_date": "2025-08-02",
        "summary": (
            "General-Purpose AI (GPAI) model providers must maintain technical "
            "documentation, copyright policies, and training data summaries."
        ),
    },
)

mcp = MCPServer("Annexa")


def verify_mcp_api_key(presented_key: str, expected_hash: str) -> bool:
    """Verify scoped CI/MCP API keys using Argon2id."""
    return verify_secret(expected_hash, presented_key)


@mcp.tool()
def search_regulation(query: str, limit: int = 5) -> dict[str, Any]:
    needle = query.lower().strip()
    matches = [
        item
        for item in _REGULATION_CATALOG
        if needle in item["article"].lower() or needle in item["summary"].lower()
    ][:limit]
    return {"query": query, "count": len(matches), "results": matches}


@mcp.tool()
def explain_article(article: str) -> dict[str, Any]:
    needle = article.lower().strip()
    for item in _REGULATION_CATALOG:
        if needle in item["article"].lower():
            return {"found": True, **item}
    return {
        "found": False,
        "article": article,
        "message": "Article not found in local catalog.",
    }


@mcp.tool()
def classify_use_case(
    description: str, provider_role: str = "provider"
) -> dict[str, Any]:
    graph = build_assessment_graph().compile(
        checkpointer=MemorySaver(), interrupt_before=["human_review"]
    )
    thread: RunnableConfig = {"configurable": {"thread_id": "mcp-preview"}}
    initial: AssessmentState = {
        "system_id": "mcp-preview",
        "description": description,
    }
    for _event in graph.stream(initial, thread):
        pass

    state = graph.get_state(thread)
    tier = state.values.get("risk_tier", RiskTier.UNCLASSIFIED)
    return {
        "provider_role": provider_role,
        "risk_tier": str(tier),
        "justification": str(state.values.get("justification", "")),
        "requires_human_approval": True,
        "disclaimer": "Decision support only; not legal advice.",
    }


@mcp.tool()
def get_system_obligations(role: str, risk_tier: str) -> dict[str, Any]:
    rulepack = load_rulepack(DEFAULT_RULEPACK_PATH)
    obs = evaluate_obligations(ProviderRole(role), RiskTier(risk_tier), rulepack)
    return {
        "rulepack_version": rulepack.version,
        "count": len(obs),
        "obligations": [
            {
                "id": item.id,
                "title": item.title,
                "article": item.article,
                "deadline": item.deadline.isoformat(),
            }
            for item in obs
        ],
    }


@mcp.tool()
def latest_scan_summary(path: str = ".") -> dict[str, Any]:
    target = Path(path)
    if not target.exists() or not target.is_dir():
        return {"error": f"Invalid directory: {path}", "sdks": []}
    sdks = sorted(scan_directory(target))
    return {"path": str(target), "count": len(sdks), "sdks": sdks}


if __name__ == "__main__":
    mcp.run()
