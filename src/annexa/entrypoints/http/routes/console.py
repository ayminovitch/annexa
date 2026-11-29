import base64
import csv
import io
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time
from typing import Annotated, Any

import segno
from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from annexa.assessment.domain.entities import AssessmentStatus
from annexa.compliance.application.literacy import ModuleInput
from annexa.compliance.application.suppliers import SupplierDetails
from annexa.compliance.application.transparency import (
    BOOLEAN_FIELDS,
    TEXT_FIELDS,
    TransparencyAnswers,
    TransparencyView,
)
from annexa.compliance.application.trust import TrustPageInput
from annexa.compliance.domain.due_diligence import TOPIC_LABELS
from annexa.compliance.domain.frameworks import (
    SIGNAL_LABELS,
    SIGNAL_LINKS,
    STATUS_LABELS,
)
from annexa.compliance.domain.frameworks import Status as FrameworkStatus
from annexa.compliance.domain.incidents import IncidentSeverity, IncidentStatus
from annexa.compliance.domain.marking import SourceType
from annexa.compliance.domain.media import inspect_media
from annexa.compliance.domain.notices import Notice, NoticeLanguage
from annexa.compliance.domain.transparency import (
    MAX_TEXT,
    ContentType,
    MarkingMethod,
    check_disclosure,
)
from annexa.compliance.domain.trust import suggest_slug
from annexa.documents.infrastructure.exporters import answers_to_docx
from annexa.entrypoints import dashboard_view
from annexa.entrypoints import onboarding as onboarding_flow
from annexa.entrypoints.dashboard_view import RegisterEntry
from annexa.entrypoints.di import Container
from annexa.entrypoints.http.console_support import (
    ConsolePrincipal,
    ConsoleRenderer,
    Csrf,
    done,
    redirect,
    safe_next,
)
from annexa.entrypoints.http.deps import ContainerDep, client_ip, enforce_rate_limit
from annexa.entrypoints.http.downloads import (
    DocumentFormat,
    RegistrationFormat,
    csv_safe,
    disposition,
    document_response,
    learn_url,
    registration_docx_response,
    slug,
)
from annexa.entrypoints.http.routes.audit_packs import (
    check_pack,
    generate_pack,
    pack_response,
    read_pack_upload,
)
from annexa.entrypoints.http.routes.frameworks import report_csv
from annexa.entrypoints.http.routes.regulation import _frames
from annexa.entrypoints.http.routes.suppliers import questionnaire_url
from annexa.entrypoints.http.routes.transparency import marked_response, read_upload
from annexa.entrypoints.http.session import (
    REFRESH_COOKIE,
    clear_session_cookies,
    set_session_cookies,
)
from annexa.entrypoints.paths import TEMPLATES_DIR
from annexa.identity.application.services import TokenPair
from annexa.identity.domain.entities import Permission, Principal, Role
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.rules.application.engine import evaluate_obligations
from annexa.shared.domain.exceptions import AuthenticationError, DomainError
from annexa.shared.domain.ids import ApiKeyId, AssessmentId, IncidentId, SystemId, UserId

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.globals.update(
    tier_labels={t.value: label for t, label in dashboard_view.TIER_LABELS.items()},
    role_labels={r.value: label for r, label in dashboard_view.ROLE_LABELS.items()},
    state_labels={
        "draft": "Draft",
        "in_review": "In review",
        "approved": "Approved",
        "stale": "Needs re-review",
        "retired": "Retired",
    },
)
render = ConsoleRenderer(templates)
router = APIRouter(prefix="/console", include_in_schema=False)

STALE_AFTER_DAYS = 30
FieldStr = Annotated[str, Form()]
OptionalStr = Annotated[str, Form()]


def _secure(container: Container) -> bool:
    return container.settings.is_production


def _signed_in(container: Container, location: str, tokens: TokenPair) -> Response:
    response = redirect(location)
    set_session_cookies(response, tokens, secure=_secure(container))
    return response


def _freshness(system: AISystem, last: datetime | None, now: datetime) -> float | None:
    if last is None:
        return None
    age_days = max(0.0, (now - last).total_seconds() / 86400)
    score = max(0.0, 1.0 - age_days / STALE_AFTER_DAYS)
    if system.state == SystemState.STALE:
        score = min(score, 0.5)
    return round(score, 2)


def _qr_svg(uri: str) -> str:
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(buffer, kind="svg", scale=5, border=2, dark="#14120f")
    return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode()


def _countdown(container: Container) -> dict[str, Any] | None:
    today = container.clock.now().date()
    upcoming = [o for o in container.rulepack.obligations if o.applies_from > today]
    if not upcoming:
        return None
    day = min(o.applies_from for o in upcoming)
    due = [o for o in upcoming if o.applies_from == day]
    return {
        "day": day,
        "days": (day - today).days,
        "title": due[0].title,
        "article": due[0].article,
        "more": len(due) - 1,
    }


@router.get("/login", response_class=HTMLResponse)
async def login_page(
    request: Request, container: ContainerDep, next: str | None = None
) -> Response:
    return render.page(
        request,
        container,
        "console/login.html",
        {"next": safe_next(next), "countdown": _countdown(container)},
    )


@router.post("/login", dependencies=[Csrf])
async def login(
    request: Request,
    container: ContainerDep,
    email: FieldStr,
    password: FieldStr,
    next: Annotated[str, Form()] = "/console",
) -> Response:
    await enforce_rate_limit(
        container, f"login:{client_ip(request)}", container.settings.rate_limit_login_per_minute
    )
    target = safe_next(next)
    try:
        result = await container.auth.login(email, password)
    except AuthenticationError as exc:
        return render.page(
            request,
            container,
            "console/login.html",
            {
                "next": target,
                "email": email,
                "error": exc.detail,
                "countdown": _countdown(container),
            },
            status_code=401,
        )
    if result.tokens is None:
        return render.page(
            request,
            container,
            "console/mfa.html",
            {"next": target, "mfa_token": result.mfa_token},
        )
    return _signed_in(container, target, result.tokens)


@router.post("/demo", dependencies=[Csrf])
async def demo_login(request: Request, container: ContainerDep) -> Response:
    await enforce_rate_limit(
        container, f"login:{client_ip(request)}", container.settings.rate_limit_login_per_minute
    )
    tokens = await container.auth.demo_sign_in()
    return _signed_in(container, "/console", tokens)


@router.post("/login/mfa", dependencies=[Csrf])
async def login_mfa(
    request: Request,
    container: ContainerDep,
    mfa_token: FieldStr,
    code: FieldStr,
    next: Annotated[str, Form()] = "/console",
) -> Response:
    await enforce_rate_limit(
        container, f"login:{client_ip(request)}", container.settings.rate_limit_login_per_minute
    )
    target = safe_next(next)
    try:
        tokens = await container.auth.complete_mfa(mfa_token, code.replace(" ", ""))
    except AuthenticationError as exc:
        return render.page(
            request,
            container,
            "console/mfa.html",
            {"next": target, "mfa_token": mfa_token, "error": exc.detail},
            status_code=401,
        )
    return _signed_in(container, target, tokens)


@router.post("/sso", dependencies=[Csrf])
async def sso(organisation: FieldStr) -> Response:
    try:
        tenant = uuid.UUID(organisation.strip())
    except ValueError:
        return redirect("/console/login?sso=invalid")
    return redirect(f"/auth/oidc/{tenant}/login")


@router.get("/refresh")
async def refresh(request: Request, container: ContainerDep, next: str | None = None) -> Response:
    raw = request.cookies.get(REFRESH_COOKIE)
    target = safe_next(next)
    if raw:
        try:
            tokens = await container.auth.refresh(raw)
        except AuthenticationError:
            pass
        else:
            return _signed_in(container, target, tokens)
    response = redirect(f"/console/login?next={target}")
    clear_session_cookies(response)
    return response


@router.post("/logout", dependencies=[Csrf])
async def logout(request: Request, container: ContainerDep) -> Response:
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        await container.auth.logout(raw)
    response = redirect("/console/login")
    clear_session_cookies(response)
    return response


@router.get("/forgot", response_class=HTMLResponse)
async def forgot_page(request: Request, container: ContainerDep) -> Response:
    return render.page(request, container, "console/forgot.html", {})


@router.post("/forgot", dependencies=[Csrf])
async def forgot(request: Request, container: ContainerDep, email: FieldStr) -> Response:
    await enforce_rate_limit(
        container, f"reset:{client_ip(request)}", container.settings.rate_limit_login_per_minute
    )
    await container.auth.request_password_reset(email)
    return render.page(request, container, "console/forgot.html", {"sent": True})


@router.get("/reset", response_class=HTMLResponse)
async def reset_page(request: Request, container: ContainerDep, token: str = "") -> Response:
    return render.page(request, container, "console/reset.html", {"token": token})


@router.post("/reset", dependencies=[Csrf])
async def reset(
    request: Request, container: ContainerDep, token: FieldStr, new_password: FieldStr
) -> Response:
    try:
        await container.auth.reset_password(token, new_password)
    except DomainError as exc:
        return render.page(
            request,
            container,
            "console/reset.html",
            {"token": token, "error": exc.detail},
            status_code=422,
        )
    response = done(container, "/console/login", "Password changed. Sign in with the new one.")
    clear_session_cookies(response)
    return response


WORDS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")


def _count(n: int) -> str:
    return WORDS[n] if n < len(WORDS) else str(n)


def _headline(late: int, rest: int) -> str:
    if not late and not rest:
        return "All clear."
    if late and rest:
        return f"{_count(late)} late, {_count(rest).lower()} more to go."
    if late:
        return f"{_count(late)} late. Nothing else waiting."
    return f"{_count(rest)} to go, nothing late."


@router.get("", response_class=HTMLResponse)
async def home(request: Request, principal: ConsolePrincipal, container: ContainerDep) -> Response:
    view = await container.home.view(principal)
    late = sum(1 for c in view.cards if c.ranked.tone.value == "late")
    ring = 2 * 3.14159 * 46
    filled = min(1.0, view.done_today / view.goal) * ring if view.goal else 0
    tallest = max([w.count for w in view.momentum.weeks] + [4])
    return render.page(
        request,
        container,
        "console/home.html",
        {
            "home": view,
            "headline": _headline(late, len(view.cards) - late),
            "minutes": max(1, len(view.cards) * 3),
            "ring_dash": f"{filled:.1f} {ring:.1f}",
            "bar_scale": 90 / tallest,
            "best_week": view.momentum.this_week > view.momentum.best_previous > 0,
        },
        principal=principal,
        active="/console",
    )


@router.post("/home/snooze", dependencies=[Csrf])
async def home_snooze(
    principal: ConsolePrincipal, container: ContainerDep, key: FieldStr
) -> Response:
    try:
        await container.home.snooze(principal, key)
    except DomainError as exc:
        return done(container, "/console", exc.detail, "error")
    return done(container, "/console", "Back in your deck on Monday morning.")


@router.post("/home/dismiss", dependencies=[Csrf])
async def home_dismiss(
    principal: ConsolePrincipal, container: ContainerDep, key: FieldStr
) -> Response:
    try:
        await container.home.dismiss(principal, key)
    except DomainError as exc:
        return done(container, "/console", exc.detail, "error")
    return done(container, "/console", "Done. It's off your deck.")


@router.post("/home/hand-over", dependencies=[Csrf])
async def home_hand_over(
    principal: ConsolePrincipal,
    container: ContainerDep,
    key: FieldStr,
    assignee: Annotated[uuid.UUID, Form()],
) -> Response:
    try:
        person = await container.home.hand_over(principal, key, UserId(assignee))
    except DomainError as exc:
        return done(container, "/console", exc.detail, "error")
    return done(container, "/console", f"Handed to {person.name}. You'll see when it's closed.")


@router.get("/systems", response_class=HTMLResponse)
async def overview(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    state: SystemState | None = None,
    add: str | None = None,
) -> Response:
    page = await container.register.list_systems(principal, limit=200, offset=0, state=state)
    now = container.clock.now()
    last = (
        await container.evidence.last_recorded(principal, [s.id for s in page.items])
        if principal.can(Permission.EVIDENCE_READ)
        else {}
    )
    entries = [
        RegisterEntry(
            name=s.name,
            role=s.provider_role,
            tier=s.risk_tier,
            state=s.state,
            freshness=_freshness(s, last.get(s.id), now),
            href=f"/console/systems/{s.id}",
            article_6_3_exempt=s.article_6_3_exempt,
        )
        for s in page.items
        if s.state != SystemState.RETIRED or state == SystemState.RETIRED
    ]
    today = now.date()
    rows = dashboard_view.build_system_rows(entries, container.rulepack, today)
    onboarding = None
    if request.cookies.get(onboarding_flow.HIDE_COOKIE) != "hidden" and state is None:
        members = (
            len(await container.identity.list_users(principal, limit=2, offset=0))
            if principal.can(Permission.USERS_MANAGE)
            else None
        )
        flow = onboarding_flow.build_onboarding(
            principal,
            page.items,
            answered=await container.transparency.answered_systems(principal),
            has_evidence=any(last.values()),
            member_count=members,
        )
        onboarding = None if flow.finished else flow
    counts: dict[str, int] = {}
    for s in page.items:
        counts[s.state.value] = counts.get(s.state.value, 0) + 1
    return render.page(
        request,
        container,
        "console/overview.html",
        {
            "systems": rows,
            "milestones": dashboard_view.build_milestones(container.rulepack, today),
            "today_label": dashboard_view.format_day(today),
            "today_pos": dashboard_view.ruler_position(today),
            "years": dashboard_view.ruler_years(),
            "next_deadline": dashboard_view.soonest_upcoming(rows),
            "needs_review": sum(1 for r in rows if r.state == "stale"),
            "rulepack_version": container.rulepack.version,
            "counts": counts,
            "onboarding": onboarding,
            "catalog": container.catalog,
            "prefill": container.catalog.get(add) if add else None,
            "total": page.total,
            "state_filter": state.value if state else None,
            "states": list(SystemState),
        },
        principal=principal,
        active="/console/systems",
    )


@router.post("/onboarding/hide", dependencies=[Csrf])
async def hide_onboarding(principal: ConsolePrincipal, container: ContainerDep) -> Response:
    response = redirect("/console/systems")
    response.set_cookie(
        onboarding_flow.HIDE_COOKIE,
        "hidden",
        max_age=365 * 24 * 3600,
        httponly=True,
        secure=_secure(container),
        samesite="lax",
        path="/console",
    )
    return response


@router.post("/systems", dependencies=[Csrf])
async def create_system(
    principal: ConsolePrincipal,
    container: ContainerDep,
    name: FieldStr,
    description: FieldStr,
    repository: Annotated[str, Form()] = "",
    catalog_key: Annotated[str, Form()] = "",
) -> Response:
    try:
        if catalog_key:
            system = await container.suppliers.add_from_catalog(
                principal, catalog_key, name=name, description=description
            )
        else:
            system = await container.register.create_system(
                principal,
                name=name,
                description=description,
                repository=repository or None,
            )
    except DomainError as exc:
        return done(container, "/console/systems", exc.detail, "error")
    return done(container, f"/console/systems/{system.id}", "System added to the register.")


@router.get("/suppliers", response_class=HTMLResponse)
async def suppliers_page(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    views = await container.suppliers.overview(principal)
    return render.page(
        request,
        container,
        "console/suppliers.html",
        {"suppliers": views, "catalog": container.catalog},
        principal=principal,
        active="/console/suppliers",
    )


@router.post("/systems/{system_id}/supplier", dependencies=[Csrf])
async def save_supplier(
    system_id: uuid.UUID,
    principal: ConsolePrincipal,
    container: ContainerDep,
    supplier_name: FieldStr,
    version: Annotated[int, Form()],
    product: Annotated[str, Form()] = "",
    website: Annotated[str, Form()] = "",
    contact_email: Annotated[str, Form()] = "",
    contract_owner: Annotated[str, Form()] = "",
) -> Response:
    target = f"/console/systems/{system_id}#supplier-title"
    try:
        await container.suppliers.update(
            principal,
            SystemId(system_id),
            SupplierDetails(
                supplier_name=supplier_name,
                product=product,
                website=website or None,
                contact_email=contact_email or None,
                contract_owner=contract_owner,
            ),
            expected_version=version,
        )
    except DomainError as exc:
        return done(container, target, exc.detail, "error")
    return done(container, target, "Supplier details saved.")


@router.post(
    "/systems/{system_id}/supplier/questionnaire",
    dependencies=[Csrf],
    response_class=HTMLResponse,
)
async def send_supplier_questionnaire(
    system_id: uuid.UUID,
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    recipient_email: Annotated[str, Form()] = "",
) -> Response:
    try:
        sent = await container.suppliers.send_questionnaire(
            principal, SystemId(system_id), recipient_email=recipient_email or None
        )
    except DomainError as exc:
        return done(container, f"/console/systems/{system_id}#supplier-title", exc.detail, "error")
    context = await _system_context(container, principal, SystemId(system_id))
    context["questionnaire_link"] = questionnaire_url(container.settings.public_url, sent.token)
    return render.page(
        request,
        container,
        "console/system.html",
        context,
        principal=principal,
        active="/console/systems",
    )


@router.post("/systems/{system_id}/supplier/questionnaire/revoke", dependencies=[Csrf])
async def revoke_supplier_questionnaire(
    system_id: uuid.UUID, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    target = f"/console/systems/{system_id}#supplier-title"
    try:
        await container.suppliers.revoke_questionnaire(principal, SystemId(system_id))
    except DomainError as exc:
        return done(container, target, exc.detail, "error")
    return done(container, target, "Questionnaire link withdrawn.")


async def _literacy_page(
    request: Request, container: Container, principal: Principal, **extra: Any
) -> HTMLResponse:
    overview = await container.literacy.overview(principal)
    return render.page(
        request,
        container,
        "console/literacy.html",
        {"literacy": overview, "today": container.clock.now().date(), **extra},
        principal=principal,
        active="/console/literacy",
    )


def _module_input(form: Any) -> ModuleInput:
    renewal = str(form.get("renewal_months") or "").strip()
    groups = [g.strip() for g in str(form.get("groups") or "").split(",")]
    return ModuleInput(
        title=str(form.get("title") or ""),
        summary=str(form.get("summary") or ""),
        body=str(form.get("body") or ""),
        url=str(form.get("url") or "") or None,
        groups=tuple(g for g in groups if g),
        renewal_months=int(renewal) if renewal.isdigit() else None,
        active=form.get("active", "on") == "on",
    )


@router.get("/literacy", response_class=HTMLResponse)
async def literacy_page(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    return await _literacy_page(request, container, principal)


@router.post("/literacy/starter", dependencies=[Csrf])
async def literacy_starter(principal: ConsolePrincipal, container: ContainerDep) -> Response:
    try:
        added = await container.literacy.add_starter_modules(principal)
    except DomainError as exc:
        return done(container, "/console/literacy", exc.detail, "error")
    text = f"Added {added} starter modules." if added else "The starter modules are already here."
    return done(container, "/console/literacy", text)


@router.post("/literacy/modules", dependencies=[Csrf])
async def literacy_create_module(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    form = await request.form()
    try:
        await container.literacy.create_module(principal, _module_input(form))
    except DomainError as exc:
        return done(container, "/console/literacy#modules-title", exc.detail, "error")
    return done(container, "/console/literacy#modules-title", "Module added.")


@router.post("/literacy/modules/{module_id}", dependencies=[Csrf])
async def literacy_update_module(
    module_id: uuid.UUID, request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    form = await request.form()
    try:
        await container.literacy.update_module(
            principal,
            str(module_id),
            _module_input(form),
            expected_version=int(str(form.get("version") or "0")),
            retrain=form.get("retrain") == "on",
        )
    except DomainError as exc:
        return done(container, "/console/literacy#modules-title", exc.detail, "error")
    return done(container, "/console/literacy#modules-title", "Module saved.")


@router.post("/literacy/people", dependencies=[Csrf])
async def literacy_import(
    principal: ConsolePrincipal,
    container: ContainerDep,
    people: Annotated[str, Form(max_length=500_000)],
) -> Response:
    try:
        result = await container.literacy.import_learners(principal, people)
    except DomainError as exc:
        return done(container, "/console/literacy#people-title", exc.detail, "error")
    return done(
        container,
        "/console/literacy#people-title",
        f"Added {result.added} and updated {result.updated} people.",
    )


@router.post("/literacy/people/{learner_id}/active", dependencies=[Csrf])
async def literacy_set_active(
    learner_id: uuid.UUID,
    principal: ConsolePrincipal,
    container: ContainerDep,
    active: Annotated[str, Form()] = "",
) -> Response:
    try:
        await container.literacy.set_learner_active(principal, str(learner_id), active == "on")
    except DomainError as exc:
        return done(container, "/console/literacy#people-title", exc.detail, "error")
    return done(container, "/console/literacy#people-title", "Saved.")


@router.post("/literacy/links", dependencies=[Csrf], response_class=HTMLResponse)
async def literacy_links(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    learner_id: Annotated[str, Form()] = "",
) -> Response:
    try:
        issued = await container.literacy.issue_links(
            principal, [learner_id] if learner_id else None
        )
    except DomainError as exc:
        return done(container, "/console/literacy#people-title", exc.detail, "error")
    base = container.settings.public_url
    if learner_id:
        link = learn_url(base, issued[0].token)
        return await _literacy_page(
            request, container, principal, issued_link={"learner": issued[0].learner, "url": link}
        )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["name", "email", "group", "link"])
    for item in issued:
        writer.writerow(
            [
                csv_safe(item.learner.name),
                item.learner.email,
                csv_safe(item.learner.group),
                learn_url(base, item.token),
            ]
        )
    return Response(
        buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": disposition("ai-literacy-links.csv")},
    )


@router.post("/literacy/completions", dependencies=[Csrf])
async def literacy_record(
    principal: ConsolePrincipal,
    container: ContainerDep,
    learner_id: FieldStr,
    module_id: FieldStr,
    completed_on: Annotated[date, Form()],
    note: Annotated[str, Form(max_length=500)] = "",
) -> Response:
    try:
        await container.literacy.record_completion(
            principal,
            learner_id=learner_id,
            module_id=module_id,
            completed_at=datetime.combine(completed_on, time(12), tzinfo=UTC),
            note=note,
        )
    except DomainError as exc:
        return done(container, "/console/literacy#record-title", exc.detail, "error")
    return done(container, "/console/literacy#record-title", "Completion recorded.")


@router.get("/literacy/records.csv")
async def literacy_records(principal: ConsolePrincipal, container: ContainerDep) -> Response:
    rows = await container.literacy.completion_rows(principal)
    buffer = io.StringIO()
    fields = ["name", "email", "group", "module", "revision", "completed_at", "method", "note"]
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: csv_safe(str(v)) for k, v in row.items()})
    return Response(
        buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": disposition("ai-literacy-records.csv")},
    )


async def _trust_context(
    container: Container, principal: Principal, **extra: Any
) -> dict[str, Any]:
    settings = await container.trust.settings(principal)
    base = container.settings.public_url.rstrip("/")
    return {
        "trust": settings,
        "trust_base": f"{base}/trust/",
        "suggested_slug": suggest_slug(settings.organisation),
        "topic_labels": TOPIC_LABELS,
        **extra,
    }


@router.get("/trust", response_class=HTMLResponse)
async def trust_page(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    return render.page(
        request,
        container,
        "console/trust.html",
        await _trust_context(container, principal),
        principal=principal,
        active="/console/trust",
    )


@router.post("/trust", dependencies=[Csrf])
async def save_trust_page(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    form = await request.form()
    published = {str(v) for v in form.getlist("publish")}
    systems = {system_id: str(form.get(f"summary-{system_id}") or "") for system_id in published}
    try:
        await container.trust.update(
            principal,
            TrustPageInput(
                enabled=form.get("enabled") == "on",
                slug=str(form.get("slug") or ""),
                headline=str(form.get("headline") or ""),
                intro=str(form.get("intro") or ""),
                contact_email=str(form.get("contact_email") or "") or None,
                systems=systems,
            ),
            expected_version=int(str(form.get("version") or "0")),
        )
    except (DomainError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, DomainError) else "Reload the page and try again."
        return done(container, "/console/trust", detail, "error")
    return done(container, "/console/trust", "Trust page saved.")


@router.post("/trust/answers", dependencies=[Csrf], response_class=HTMLResponse)
async def draft_trust_answers(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    questions: Annotated[str, Form(max_length=70000)],
) -> Response:
    await enforce_rate_limit(
        container, f"llm:{principal.tenant_id}", container.settings.rate_limit_llm_per_minute
    )
    try:
        drafts = await container.trust.draft_answers(principal, questions)
        extra: dict[str, Any] = {"drafts": drafts, "questions": questions}
    except DomainError as exc:
        extra = {"draft_error": exc.detail, "questions": questions}
    return render.page(
        request,
        container,
        "console/trust.html",
        await _trust_context(container, principal, **extra),
        principal=principal,
        active="/console/trust",
    )


@router.post("/trust/answers/download", dependencies=[Csrf])
async def download_trust_answers(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    form = await request.form()
    questions = [str(v) for v in form.getlist("q")][:60]
    answers = [str(v) for v in form.getlist("a")][: len(questions)]
    pending = {str(v) for v in form.getlist("n")}
    items = [
        (q[:1000], a[:4000], str(i) in pending)
        for i, (q, a) in enumerate(zip(questions, answers, strict=False))
    ]
    settings = await container.trust.settings(principal)
    name = settings.organisation or "organisation"
    if form.get("format") == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["Question", "Draft answer", "Needs details"])
        for question, answer, needs in items:
            writer.writerow([csv_safe(question), csv_safe(answer), "yes" if needs else "no"])
        return Response(
            buffer.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": disposition(f"{slug(name)}-ai-due-diligence.csv")},
        )
    data = await run_in_threadpool(answers_to_docx, name, items)
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": disposition(f"{slug(name)}-ai-due-diligence.docx")},
    )


@router.post("/systems/{system_id}/monitoring", dependencies=[Csrf])
async def save_monitoring(
    system_id: uuid.UUID, request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    form = await request.form()
    outcomes = [str(v) for v in form.getlist("favourable")]
    extra = str(form.get("extra") or "")
    outcomes += [o for o in (x.strip() for x in extra.split(",")) if o]
    target = f"/console/systems/{system_id}#mon-title"
    try:
        await container.monitoring.set_favourable(principal, SystemId(system_id), outcomes)
    except DomainError as exc:
        return done(container, target, exc.detail, "error")
    return done(container, target, "Monitoring settings saved.")


async def _system_context(
    container: Container, principal: Principal, system_id: SystemId
) -> dict[str, Any]:
    system = await container.register.get_system(principal, system_id)
    today = container.clock.now().date()
    obligations = [
        {
            "id": o.id,
            "title": o.title,
            "article": o.article,
            "applies_from": o.applies_from,
            "in_force": o.applies_from <= today,
            "source": str(o.source),
            "note": o.note,
        }
        for o in evaluate_obligations(
            system.provider_role,
            system.risk_tier,
            container.rulepack,
            article_6_3_exempt=system.article_6_3_exempt,
        )
    ]
    assessments = await container.register.list_assessments(principal, system_id)
    pending = next((a for a in assessments if a.status == AssessmentStatus.PENDING_REVIEW), None)
    ledger: dict[str, Any] | None = None
    entries: list[Any] = []
    if principal.can(Permission.EVIDENCE_READ):
        report = await container.evidence.verify(principal, system_id)
        head = report.first_sequence + report.chain.entry_count - 1
        entries = list(
            reversed(
                await container.evidence.list_entries(
                    principal, system_id, after_sequence=max(0, head - 10), limit=10
                )
            )
        )
        ledger = {
            "valid": report.valid,
            "entries": report.chain.entry_count,
            "first_sequence": report.first_sequence,
            "merkle_root": report.chain.merkle_root,
            "head_hash": report.chain.head_hash,
            "broken_at": report.chain.broken_at_sequence,
            "reason": report.chain.reason,
            "checkpoints_verified": report.checkpoints_verified,
            "checkpoint_failures": report.checkpoint_failures,
        }
    incidents = [
        i for i in await container.compliance.list_incidents(principal) if i.system_id == system_id
    ]
    transparency = await container.transparency.view(principal, system_id)
    supplier = await container.suppliers.view(principal, system_id)
    monitoring = (
        await container.monitoring.view(principal, system_id)
        if principal.can(Permission.EVIDENCE_READ)
        else None
    )
    return {
        "monitoring": monitoring,
        "system": system,
        "supplier": supplier,
        "obligations": obligations,
        "assessments": assessments,
        "pending": pending,
        "ledger": ledger,
        "entries": entries,
        "incidents": incidents,
        "transparency": transparency,
        "now": container.clock.now(),
        "today": today,
        "tiers": [t for t in RiskTier if t != RiskTier.UNCLASSIFIED],
        "roles": list(ProviderRole),
        "severities": list(IncidentSeverity),
    }


@router.get("/systems/{system_id}", response_class=HTMLResponse)
async def system_detail(
    system_id: uuid.UUID, request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    context = await _system_context(container, principal, SystemId(system_id))
    return render.page(
        request,
        container,
        "console/system.html",
        context,
        principal=principal,
        active="/console/systems",
    )


@router.post("/systems/{system_id}/assessments", dependencies=[Csrf])
async def request_assessment(
    system_id: uuid.UUID, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    location = f"/console/systems/{system_id}"
    try:
        await container.register.request_assessment(principal, SystemId(system_id))
    except DomainError as exc:
        return done(container, location, exc.detail, "error")
    return done(container, location, "Screening finished. The proposal is waiting for review.")


@router.post("/systems/{system_id}/assessments/{assessment_id}/decision", dependencies=[Csrf])
async def decide(
    system_id: uuid.UUID,
    assessment_id: uuid.UUID,
    principal: ConsolePrincipal,
    container: ContainerDep,
    decision: FieldStr,
    note: FieldStr,
    risk_tier: Annotated[str, Form()] = "",
    provider_role: Annotated[str, Form()] = "",
    article_6_3_rationale: Annotated[str, Form()] = "",
    profiles_natural_persons: Annotated[str, Form()] = "",
) -> Response:
    location = f"/console/systems/{system_id}"
    try:
        await container.register.decide_assessment(
            principal,
            SystemId(system_id),
            AssessmentId(assessment_id),
            approve=decision == "approve",
            note=note,
            tier=RiskTier(risk_tier) if risk_tier else None,
            role=ProviderRole(provider_role) if provider_role else None,
            article_6_3_rationale=article_6_3_rationale or None,
            profiles_natural_persons=profiles_natural_persons == "on",
        )
    except (DomainError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, DomainError) else "Pick a valid option."
        return done(container, location, detail, "error")
    verb = "approved" if decision == "approve" else "rejected"
    return done(container, location, f"Assessment {verb}.")


@router.post("/systems/{system_id}/retire", dependencies=[Csrf])
async def retire(
    system_id: uuid.UUID, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    try:
        await container.register.retire_system(principal, SystemId(system_id))
    except DomainError as exc:
        return done(container, f"/console/systems/{system_id}", exc.detail, "error")
    return done(container, "/console/systems", "System retired. Its evidence stays in the ledger.")


@router.get("/systems/{system_id}/documents/{doc_type}")
async def document(
    system_id: uuid.UUID,
    doc_type: str,
    principal: ConsolePrincipal,
    container: ContainerDep,
    fmt: Annotated[DocumentFormat, Query(alias="format")] = DocumentFormat.DOCX,
) -> Response:
    generated = await container.documents.generate(principal, SystemId(system_id), doc_type)
    return await document_response(generated, fmt)


@router.get("/systems/{system_id}/registration")
async def registration(
    system_id: uuid.UUID,
    principal: ConsolePrincipal,
    container: ContainerDep,
    fmt: Annotated[RegistrationFormat, Query(alias="format")] = RegistrationFormat.DOCX,
) -> Response:
    data = await container.compliance.registration_export(principal, SystemId(system_id))
    if fmt == RegistrationFormat.DOCX:
        return await registration_docx_response(data, data["record"]["trade_name"])
    return Response(
        json.dumps(data, indent=2, default=str),
        media_type="application/json",
        headers={
            "Content-Disposition": disposition(
                f"{slug(data['record']['trade_name'])}-annex-viii.json"
            )
        },
    )


@router.post("/systems/{system_id}/incidents", dependencies=[Csrf])
async def open_incident(
    system_id: uuid.UUID,
    principal: ConsolePrincipal,
    container: ContainerDep,
    title: FieldStr,
    severity: FieldStr,
    occurred_at: FieldStr,
    aware_at: FieldStr,
    description: Annotated[str, Form()] = "",
) -> Response:
    location = f"/console/systems/{system_id}"
    try:
        await container.compliance.open_incident(
            principal,
            SystemId(system_id),
            title=title,
            description=description,
            severity=IncidentSeverity(severity),
            occurred_at=datetime.fromisoformat(occurred_at).replace(tzinfo=UTC),
            aware_at=datetime.fromisoformat(aware_at).replace(tzinfo=UTC),
        )
    except (DomainError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, DomainError) else "Enter valid dates."
        return done(container, location, detail, "error")
    return done(container, location, "Incident opened. The reporting clock is running.")


def _transparency_context(
    view: TransparencyView, notices: list[Notice], language: NoticeLanguage
) -> dict[str, Any]:
    return {
        "system": view.system,
        "profile": view.profile,
        "findings": view.findings,
        "gaps": view.gaps,
        "notices": notices,
        "language": language.value,
        "languages": [
            ("en", "English"),
            ("fr", "Français"),
            ("de", "Deutsch"),
            ("es", "Español"),
        ],
        "content_types": list(ContentType),
        "marking_methods": list(MarkingMethod),
    }


@router.get("/systems/{system_id}/transparency", response_class=HTMLResponse)
async def transparency_page(
    system_id: uuid.UUID,
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    language: NoticeLanguage = NoticeLanguage.EN,
) -> Response:
    view = await container.transparency.view(principal, SystemId(system_id))
    notices = await container.transparency.notices(principal, SystemId(system_id), language)
    return render.page(
        request,
        container,
        "console/transparency.html",
        _transparency_context(view, notices, language),
        principal=principal,
        active="/console/systems",
    )


@router.post("/systems/{system_id}/transparency", dependencies=[Csrf])
async def save_transparency(
    system_id: uuid.UUID, request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    form = await request.form()
    location = f"/console/systems/{system_id}/transparency"

    def flag(name: str) -> bool:
        return form.get(name) == "on"

    def text(name: str) -> str:
        value = form.get(name)
        return value if isinstance(value, str) else ""

    try:
        values: dict[str, Any] = {name: flag(name) for name in BOOLEAN_FIELDS}
        values.update({name: text(name) for name in TEXT_FIELDS})
        answers = TransparencyAnswers(
            **values,
            content_types=frozenset(ContentType(str(c)) for c in form.getlist("content_types")),
            marking_method=MarkingMethod(text("marking_method") or "none"),
        )
        await container.transparency.update(
            principal,
            SystemId(system_id),
            answers,
            expected_version=int(text("version") or "0"),
        )
    except (DomainError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, DomainError) else "Pick valid options."
        return done(container, location, detail, "error")
    return done(container, location, "Article 50 answers saved.")


@router.post(
    "/systems/{system_id}/transparency/check", dependencies=[Csrf], response_class=HTMLResponse
)
async def check_transparency_text(
    system_id: uuid.UUID,
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    text: FieldStr,
) -> Response:
    view = await container.transparency.view(principal, SystemId(system_id))
    notices = await container.transparency.notices(
        principal, SystemId(system_id), NoticeLanguage.EN
    )
    context = _transparency_context(view, notices, NoticeLanguage.EN)
    context["disclosure"] = {"text": text, "result": check_disclosure(text[:MAX_TEXT])}
    return render.page(
        request, container, "console/transparency.html", context, principal=principal
    )


@router.post("/transparency/inspect-media", dependencies=[Csrf], response_class=HTMLResponse)
async def inspect_media_console(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    system_id: Annotated[uuid.UUID, Form()],
    file: Annotated[UploadFile, File()],
) -> Response:
    data = await read_upload(file)
    view = await container.transparency.view(principal, SystemId(system_id))
    notices = await container.transparency.notices(
        principal, SystemId(system_id), NoticeLanguage.EN
    )
    context = _transparency_context(view, notices, NoticeLanguage.EN)
    context["media"] = {"filename": file.filename, "result": inspect_media(data)}
    return render.page(
        request, container, "console/transparency.html", context, principal=principal
    )


@router.post("/transparency/mark-media", dependencies=[Csrf])
async def mark_media_console(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    system_id: Annotated[uuid.UUID, Form()],
    file: Annotated[UploadFile, File()],
    source: Annotated[SourceType, Form()] = SourceType.CREATED,
) -> Response:
    try:
        marked = await container.marking.mark(
            principal,
            await read_upload(file),
            source=source,
            system_id=SystemId(system_id),
            title=file.filename or "",
        )
    except DomainError as exc:
        return done(
            container, f"/console/systems/{system_id}/transparency#mark-title", exc.detail, "error"
        )
    return marked_response(marked, file.filename)


@router.get("/systems/{system_id}/audit-pack")
async def audit_pack_download(
    system_id: uuid.UUID, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    try:
        pack = await generate_pack(container, principal, SystemId(system_id))
    except DomainError as exc:
        return done(container, f"/console/systems/{system_id}#pack-title", exc.detail, "error")
    return pack_response(pack)


@router.get("/audit-packs/check", response_class=HTMLResponse)
async def audit_pack_check(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    return render.page(
        request, container, "console/audit_pack.html", {"report": None}, principal=principal
    )


@router.post("/audit-packs/verify", dependencies=[Csrf], response_class=HTMLResponse)
async def audit_pack_verify(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    file: Annotated[UploadFile, File()],
) -> Response:
    try:
        report = await check_pack(container, await read_pack_upload(file))
    except DomainError as exc:
        return done(container, "/console/audit-packs/check", exc.detail, "error")
    return render.page(
        request,
        container,
        "console/audit_pack.html",
        {"report": report, "filename": file.filename or "Audit pack"},
        principal=principal,
    )


@router.get("/frameworks", response_class=HTMLResponse)
async def frameworks_page(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    framework: Annotated[str | None, Query(max_length=40)] = None,
) -> Response:
    overview = await container.frameworks.overview(principal)
    report = next((r for r in overview if r.framework.key == framework), overview[0])
    return render.page(
        request,
        container,
        "console/frameworks.html",
        {
            "overview": overview,
            "report": report,
            "statuses": list(FrameworkStatus),
            "status_labels": STATUS_LABELS,
            "signal_labels": SIGNAL_LABELS,
            "signal_links": SIGNAL_LINKS,
        },
        principal=principal,
        active="/console/frameworks",
    )


@router.get("/frameworks/{key}.csv")
async def framework_csv(key: str, principal: ConsolePrincipal, container: ContainerDep) -> Response:
    report = await container.frameworks.report(principal, key)
    return report_csv(report, f"{container.clock.now():%Y%m%d}")


@router.get("/regulation-watch", response_class=HTMLResponse)
async def regulation_watch_page(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    sources, changes = await container.regulation_watch.overview(principal)
    return render.page(
        request,
        container,
        "console/regulation_watch.html",
        {"sources": sources, "changes": changes},
        principal=principal,
        active="/console/regulation-watch",
    )


@router.get("/incidents", response_class=HTMLResponse)
async def incidents(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    status: IncidentStatus | None = None,
) -> Response:
    items = await container.compliance.list_incidents(principal, status=status)
    names = {
        s.id: s.name
        for s in (await container.register.list_systems(principal, limit=200, offset=0)).items
    }
    return render.page(
        request,
        container,
        "console/incidents.html",
        {
            "incidents": items,
            "names": names,
            "now": container.clock.now(),
            "status_filter": status.value if status else None,
            "statuses": list(IncidentStatus),
        },
        principal=principal,
        active="/console/incidents",
    )


@router.post("/incidents/{incident_id}/report", dependencies=[Csrf])
async def report_incident(
    incident_id: uuid.UUID,
    principal: ConsolePrincipal,
    container: ContainerDep,
    authority: FieldStr,
    reference: FieldStr,
    back: Annotated[str, Form()] = "/console/incidents",
) -> Response:
    location = safe_next(back)
    try:
        await container.compliance.report_incident(
            principal, IncidentId(incident_id), authority=authority, reference=reference
        )
    except DomainError as exc:
        return done(container, location, exc.detail, "error")
    return done(container, location, "Incident marked as reported.")


@router.post("/incidents/{incident_id}/close", dependencies=[Csrf])
async def close_incident(
    incident_id: uuid.UUID,
    principal: ConsolePrincipal,
    container: ContainerDep,
    resolution: FieldStr,
    back: Annotated[str, Form()] = "/console/incidents",
) -> Response:
    location = safe_next(back)
    try:
        await container.compliance.close_incident(
            principal, IncidentId(incident_id), resolution=resolution
        )
    except DomainError as exc:
        return done(container, location, exc.detail, "error")
    return done(container, location, "Incident closed.")


@router.get("/reviews", response_class=HTMLResponse)
async def reviews(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    page = await container.register.list_systems(
        principal, limit=200, offset=0, state=SystemState.IN_REVIEW
    )
    queue: list[dict[str, Any]] = []
    for system in page.items:
        assessments = await container.register.list_assessments(principal, system.id)
        pending = next(
            (a for a in assessments if a.status == AssessmentStatus.PENDING_REVIEW), None
        )
        if pending is not None:
            queue.append({"system": system, "assessment": pending})
    queue.sort(key=lambda item: item["assessment"].created_at)
    impact = await container.compliance.rulepack_impact(principal)
    return render.page(
        request,
        container,
        "console/reviews.html",
        {"queue": queue, "impact": impact, "rulepack_version": container.rulepack.version},
        principal=principal,
        active="/console/reviews",
    )


@router.get("/ask", response_class=HTMLResponse)
async def ask_page(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    return render.page(
        request, container, "console/ask.html", {}, principal=principal, active="/console/ask"
    )


@router.post("/ask/stream", dependencies=[Csrf])
async def ask_stream(
    principal: ConsolePrincipal, container: ContainerDep, question: FieldStr
) -> StreamingResponse:
    await enforce_rate_limit(
        container, f"llm:{principal.tenant_id}", container.settings.rate_limit_llm_per_minute
    )
    events = await container.regulation.ask(principal, question[:2000])

    async def frames() -> AsyncIterator[str]:
        async for frame in _frames(events):
            yield frame

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/audit", response_class=HTMLResponse)
async def audit(
    request: Request,
    principal: ConsolePrincipal,
    container: ContainerDep,
    before: datetime | None = None,
    action: Annotated[str | None, Query(max_length=60)] = None,
) -> Response:
    records = await container.compliance.audit_log(
        principal, before=before, limit=50, action_prefix=action or None, target_id=None
    )
    return render.page(
        request,
        container,
        "console/audit.html",
        {
            "records": records,
            "action": action or "",
            "older": records[-1].occurred_at.isoformat() if len(records) == 50 else None,
        },
        principal=principal,
        active="/console/audit",
    )


async def _settings_context(container: Container, principal: Principal) -> dict[str, Any]:
    users = (
        await container.identity.list_users(principal, 200, 0)
        if principal.can(Permission.USERS_MANAGE)
        else []
    )
    keys = (
        await container.identity.list_api_keys(principal)
        if principal.can(Permission.API_KEYS_MANAGE)
        else []
    )
    mfa_enabled = await container.auth.mfa_enabled(principal)
    return {
        "users": users,
        "keys": [k for k in keys if k.is_active],
        "roles": [r for r in Role if r != Role.OWNER],
        "mfa_enabled": mfa_enabled,
        "tenant_id": principal.tenant_id,
        "scopes": [p for p in Permission if principal.can(p)],
    }


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    context = await _settings_context(container, principal)
    return render.page(
        request,
        container,
        "console/settings.html",
        context,
        principal=principal,
        active="/console/settings",
    )


@router.post("/settings/password", dependencies=[Csrf])
async def change_password(
    principal: ConsolePrincipal,
    container: ContainerDep,
    current_password: FieldStr,
    new_password: FieldStr,
) -> Response:
    try:
        await container.auth.change_password(principal, current_password, new_password)
    except DomainError as exc:
        return done(container, "/console/settings", exc.detail, "error")
    response = done(container, "/console/login", "Password changed. Sign in again.")
    clear_session_cookies(response)
    return response


@router.post("/settings/mfa/setup", dependencies=[Csrf], response_class=HTMLResponse)
async def mfa_setup(
    request: Request, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    setup = await container.auth.start_mfa_setup(principal)
    context = await _settings_context(container, principal)
    context.update({"mfa_setup": {"secret": setup.secret, "qr": _qr_svg(setup.otpauth_uri)}})
    return render.page(
        request,
        container,
        "console/settings.html",
        context,
        principal=principal,
        active="/console/settings",
    )


@router.post("/settings/mfa/enable", dependencies=[Csrf], response_class=HTMLResponse)
async def mfa_enable(
    request: Request, principal: ConsolePrincipal, container: ContainerDep, code: FieldStr
) -> Response:
    try:
        codes = await container.auth.enable_mfa(principal, code.replace(" ", ""))
    except DomainError as exc:
        return done(container, "/console/settings", exc.detail, "error")
    context = await _settings_context(container, principal)
    context["recovery_codes"] = codes
    return render.page(
        request,
        container,
        "console/settings.html",
        context,
        principal=principal,
        active="/console/settings",
    )


@router.post("/settings/mfa/disable", dependencies=[Csrf])
async def mfa_disable(
    principal: ConsolePrincipal, container: ContainerDep, code: FieldStr
) -> Response:
    try:
        await container.auth.disable_mfa(principal, code.replace(" ", ""))
    except DomainError as exc:
        return done(container, "/console/settings", exc.detail, "error")
    return done(container, "/console/settings", "Two-step sign-in turned off.")


@router.post("/settings/users", dependencies=[Csrf])
async def add_user(
    principal: ConsolePrincipal,
    container: ContainerDep,
    email: FieldStr,
    role: FieldStr,
    password: FieldStr,
) -> Response:
    try:
        await container.identity.create_user(
            principal, email=email, role=Role(role), password=password
        )
    except (DomainError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, DomainError) else "Pick a valid role."
        return done(container, "/console/settings", detail, "error")
    return done(container, "/console/settings", f"{email} can now sign in.")


@router.post("/settings/users/{user_id}/deactivate", dependencies=[Csrf])
async def deactivate_user(
    user_id: uuid.UUID, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    try:
        await container.identity.deactivate_user(principal, UserId(user_id))
    except DomainError as exc:
        return done(container, "/console/settings", exc.detail, "error")
    return done(container, "/console/settings", "User deactivated and signed out.")


@router.post("/settings/api-keys", dependencies=[Csrf], response_class=HTMLResponse)
async def create_api_key(
    request: Request, principal: ConsolePrincipal, container: ContainerDep, name: FieldStr
) -> Response:
    form = await request.form()
    try:
        scopes = {Permission(str(s)) for s in form.getlist("scopes")}
        created = await container.identity.create_api_key(principal, name=name, scopes=scopes)
    except (DomainError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, DomainError) else "Pick valid scopes."
        return done(container, "/console/settings", detail, "error")
    context = await _settings_context(container, principal)
    context["new_key"] = {"name": created.key.name, "plaintext": created.plaintext}
    return render.page(
        request,
        container,
        "console/settings.html",
        context,
        principal=principal,
        active="/console/settings",
    )


@router.post("/settings/api-keys/{key_id}/revoke", dependencies=[Csrf])
async def revoke_api_key(
    key_id: uuid.UUID, principal: ConsolePrincipal, container: ContainerDep
) -> Response:
    try:
        await container.identity.revoke_api_key(principal, ApiKeyId(key_id))
    except DomainError as exc:
        return done(container, "/console/settings", exc.detail, "error")
    return done(container, "/console/settings", "API key revoked.")
