from pathlib import Path
from typing import Any

from mcp.server import MCPServer

from annexa.entrypoints.di import Container
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.rules.application.engine import evaluate_obligations
from annexa.shared.domain.exceptions import DomainError
from annexa_scanner.scanner import scan_project

mcp = MCPServer("Annexa")
_container: Container | None = None


def container() -> Container:
    global _container
    if _container is None:
        _container = Container()
    return _container


def _error(message: str) -> dict[str, Any]:
    return {"error": message}


@mcp.tool(description="Semantic search over the ingested EU AI Act text.")
async def search_regulation(query: str, limit: int = 5) -> dict[str, Any]:
    if not query.strip() or len(query) > 500:
        return _error("Query must be 1 to 500 characters.")
    try:
        hits = await container().regulation.search(query, max(1, min(limit, 10)))
    except DomainError as exc:
        return _error(exc.detail)
    return {
        "query": query,
        "results": [
            {
                "reference": h.chunk.reference,
                "heading": h.chunk.heading,
                "text": h.chunk.text,
                "score": round(1 - h.distance, 4),
            }
            for h in hits
        ],
    }


@mcp.tool(description="Return the full ingested text of an article or annex, e.g. 'Article 50'.")
async def explain_article(reference: str) -> dict[str, Any]:
    chunks = await container().regulation.article(reference)
    if not chunks:
        return _error(f"{reference} is not in the ingested text.")
    return {
        "reference": chunks[0].reference,
        "heading": chunks[0].heading,
        "text": "\n\n".join(c.text for c in chunks),
    }


@mcp.tool(description="Screen an AI use case and propose a risk tier. A human must confirm it.")
async def classify_use_case(description: str) -> dict[str, Any]:
    try:
        screening = await container().register.preview(description[:5000])
    except DomainError as exc:
        return _error(exc.detail)
    return {
        "risk_tier": screening.risk_tier.value,
        "provider_role": screening.provider_role.value,
        "justification": screening.justification,
        "references": list(screening.references),
        "method": screening.method.value,
        "requires_human_approval": True,
        "disclaimer": "Decision support only; not legal advice.",
    }


@mcp.tool(description="List obligations for a role and risk tier from the active rule pack.")
def get_obligations(role: str, risk_tier: str) -> dict[str, Any]:
    try:
        parsed_role, parsed_tier = ProviderRole(role), RiskTier(risk_tier)
    except ValueError:
        return _error(
            "Unknown role or tier. Roles: "
            + ", ".join(r.value for r in ProviderRole)
            + ". Tiers: "
            + ", ".join(t.value for t in RiskTier)
        )
    rulepack = container().rulepack
    return {
        "rulepack_version": rulepack.version,
        "obligations": [
            {
                "id": o.id,
                "title": o.title,
                "article": o.article,
                "applies_from": o.applies_from.isoformat(),
                "source": str(o.source),
            }
            for o in evaluate_obligations(parsed_role, parsed_tier, rulepack)
        ],
    }


@mcp.tool(description="Scan a directory under the configured root for AI SDK usage.")
def scan_repository(path: str = ".") -> dict[str, Any]:
    root = container().settings.mcp_scan_root
    if root is None:
        return _error("Scanning is disabled. Set MCP_SCAN_ROOT to allow it.")
    base = root.resolve()
    target = (base / path).resolve()
    if not target.is_relative_to(base) or not target.is_dir():
        return _error("Path must be a directory inside MCP_SCAN_ROOT.")
    result = scan_project(Path(target))
    return {
        "path": str(target.relative_to(base)),
        "components": [
            {
                "name": c.name,
                "version": c.version,
                "category": c.category,
                "locations": [f"{loc.path}:{loc.line}" for loc in c.locations[:20]],
            }
            for c in result.components
        ],
    }


if __name__ == "__main__":
    mcp.run()
