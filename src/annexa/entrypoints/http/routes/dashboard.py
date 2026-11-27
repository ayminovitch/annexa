from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from annexa.entrypoints import dashboard_view
from annexa.entrypoints.http.deps import ContainerDep, client_ip, enforce_rate_limit
from annexa.entrypoints.paths import TEMPLATES_DIR
from annexa.rules.application.engine import evaluate_obligations
from annexa.shared.domain.exceptions import NotFoundError

router = APIRouter(tags=["Dashboard"], include_in_schema=False)
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _ensure_enabled(container: ContainerDep) -> None:
    if not container.settings.demo_dashboard:
        raise NotFoundError("The demo dashboard is disabled.")


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request, container: ContainerDep) -> HTMLResponse:
    _ensure_enabled(container)
    rulepack = container.rulepack
    today = container.clock.now().date()
    rows = dashboard_view.build_system_rows(dashboard_view.DEMO_SYSTEMS, rulepack, today)
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "org_name": "NordHR GmbH",
            "rulepack_version": rulepack.version,
            "today_label": dashboard_view.format_day(today),
            "today_pos": dashboard_view.ruler_position(today),
            "systems": rows,
            "milestones": dashboard_view.build_milestones(rulepack, today),
            "years": dashboard_view.ruler_years(),
            "next_deadline": dashboard_view.soonest_upcoming(rows),
            "needs_review": sum(1 for r in rows if r.state == "stale"),
        },
    )


@router.post("/dashboard/classify", response_class=HTMLResponse)
async def dashboard_classify(
    request: Request,
    container: ContainerDep,
    description: Annotated[str, Form(min_length=3, max_length=2000)],
) -> HTMLResponse:
    _ensure_enabled(container)
    await enforce_rate_limit(container, f"dashboard:{client_ip(request)}", 20)
    screening = await container.register.preview(description)
    obligations = evaluate_obligations(
        screening.provider_role, screening.risk_tier, container.rulepack
    )
    today = container.clock.now().date()
    return templates.TemplateResponse(
        request=request,
        name="classify_result.html",
        context={
            "description": description,
            "risk_tier": screening.risk_tier.value,
            "tier_label": dashboard_view.TIER_LABELS[screening.risk_tier],
            "role_label": dashboard_view.ROLE_LABELS[screening.provider_role],
            "justification": screening.justification,
            "method": screening.method.value,
            "obligations": dashboard_view.obligation_rows(obligations, today),
            "rulepack_version": container.rulepack.version,
        },
    )
