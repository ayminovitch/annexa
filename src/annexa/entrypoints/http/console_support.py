import base64
import hashlib
import hmac
import json
import secrets
from typing import Annotated, Any
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from annexa.entrypoints.di import Container
from annexa.entrypoints.http.deps import get_container
from annexa.entrypoints.http.errors import _domain_error, status_for
from annexa.entrypoints.http.session import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE
from annexa.entrypoints.paths import TEMPLATES_DIR
from annexa.identity.domain.entities import Permission, Principal
from annexa.shared.domain.exceptions import (
    AuthenticationError,
    DomainError,
    PermissionDeniedError,
)

FLASH_COOKIE = "annexa_flash"

NAV: tuple[
    tuple[str, str, Permission | None, tuple[tuple[str, str, Permission | None], ...]], ...
] = (
    ("Home", "/console", None, ()),
    (
        "Systems",
        "/console/systems",
        None,
        (
            ("Register", "/console/systems", None),
            ("Reviews", "/console/reviews", Permission.SYSTEMS_APPROVE),
            ("Incidents", "/console/incidents", None),
        ),
    ),
    (
        "People",
        "/console/literacy",
        None,
        (
            ("AI literacy", "/console/literacy", None),
            ("Suppliers", "/console/suppliers", None),
        ),
    ),
    (
        "Reports",
        "/console/frameworks",
        None,
        (
            ("Frameworks", "/console/frameworks", None),
            ("Trust page", "/console/trust", None),
            ("Regulation watch", "/console/regulation-watch", None),
            ("Audit log", "/console/audit", Permission.AUDIT_READ),
        ),
    ),
    ("Ask the Act", "/console/ask", Permission.REGULATION_ASK, ()),
    ("Settings", "/console/settings", None, ()),
)


class ConsoleRedirect(Exception):
    def __init__(self, location: str) -> None:
        super().__init__(location)
        self.location = location


def safe_next(value: str | None) -> str:
    if not value:
        return "/console"
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or not parts.path.startswith("/console"):
        return "/console"
    return value


def redirect(location: str) -> RedirectResponse:
    return RedirectResponse(location, status_code=303)


async def _console_redirect(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ConsoleRedirect)
    if request.headers.get("hx-request"):
        return Response(status_code=204, headers={"HX-Redirect": exc.location})
    return redirect(exc.location)


def _wants_html(request: Request) -> bool:
    return request.url.path.startswith("/console") and "text/html" in request.headers.get(
        "accept", ""
    )


def install(app: FastAPI) -> None:
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    async def domain_error(request: Request, exc: Exception) -> Response:
        assert isinstance(exc, DomainError)
        if not _wants_html(request):
            return await _domain_error(request, exc)
        return templates.TemplateResponse(
            request,
            "console/error.html",
            {"title": exc.title, "detail": exc.detail, "nav": [], "principal": None},
            status_code=status_for(exc),
        )

    app.add_exception_handler(ConsoleRedirect, _console_redirect)
    app.add_exception_handler(DomainError, domain_error)


async def console_principal(
    request: Request, container: Annotated[Container, Depends(get_container)]
) -> Principal:
    token = request.cookies.get(ACCESS_COOKIE)
    if token:
        try:
            return await container.auth.authenticate_access_token(token)
        except AuthenticationError:
            pass
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if request.cookies.get(REFRESH_COOKIE):
        raise ConsoleRedirect(f"/console/refresh?next={quote(target)}")
    raise ConsoleRedirect(f"/console/login?next={quote(target)}")


ConsolePrincipal = Annotated[Principal, Depends(console_principal)]


def _same_origin(request: Request) -> bool:
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site in {"same-origin", "none"}
    origin = request.headers.get("origin")
    if origin is None or origin == "null":
        return True
    return urlsplit(origin).netloc == request.headers.get("host", "")


async def verify_csrf(request: Request) -> None:
    expected = request.cookies.get(CSRF_COOKIE)
    supplied: Any = request.headers.get("x-csrf-token")
    if supplied is None:
        form = await request.form()
        supplied = form.get("csrf")
    if (
        not expected
        or not isinstance(supplied, str)
        or not hmac.compare_digest(expected, supplied)
        or not _same_origin(request)
    ):
        raise PermissionDeniedError("This form has expired. Reload the page and try again.")


Csrf = Depends(verify_csrf)


def _sign(container: Container, value: bytes) -> str:
    key = b"annexa-flash:" + container.token_settings.secret.encode()
    return hmac.new(key, value, hashlib.sha256).hexdigest()[:32]


def set_flash(container: Container, response: Response, kind: str, text: str) -> None:
    raw = base64.urlsafe_b64encode(json.dumps({"k": kind, "t": text}).encode())
    response.set_cookie(
        FLASH_COOKIE,
        f"{raw.decode()}.{_sign(container, raw)}",
        max_age=60,
        httponly=True,
        secure=container.settings.is_production,
        samesite="lax",
        path="/console",
    )


def read_flash(container: Container, request: Request) -> dict[str, str] | None:
    cookie = request.cookies.get(FLASH_COOKIE)
    if not cookie or "." not in cookie:
        return None
    raw, signature = cookie.rsplit(".", 1)
    if not hmac.compare_digest(_sign(container, raw.encode()), signature):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(raw.encode()))
    except ValueError:
        return None
    return {"kind": str(data.get("k", "info")), "text": str(data.get("t", ""))}


def done(container: Container, location: str, text: str, kind: str = "ok") -> RedirectResponse:
    response = redirect(location)
    set_flash(container, response, kind, text)
    return response


class ConsoleRenderer:
    def __init__(self, templates: Jinja2Templates) -> None:
        self._templates = templates

    def page(
        self,
        request: Request,
        container: Container,
        name: str,
        context: dict[str, Any],
        *,
        principal: Principal | None = None,
        active: str | None = None,
        status_code: int = 200,
    ) -> HTMLResponse:
        csrf = request.cookies.get(CSRF_COOKIE) or secrets.token_urlsafe(32)

        def allowed(permission: Permission | None) -> bool:
            return principal is not None and (permission is None or principal.can(permission))

        nav = []
        subnav = []
        for label, href, needed, children in NAV:
            if not allowed(needed):
                continue
            hrefs = {href} | {c[1] for c in children}
            current = active in hrefs
            kids = [
                {"label": c[0], "href": c[1], "active": c[1] == active}
                for c in children
                if allowed(c[2])
            ]
            nav.append({"label": label, "href": href, "active": current, "children": kids})
            if current and kids:
                subnav = kids
        response = self._templates.TemplateResponse(
            request,
            name,
            {
                **context,
                "csrf": csrf,
                "nav": nav,
                "subnav": subnav,
                "principal": principal,
                "flash": read_flash(container, request),
                "can": (lambda p: principal is not None and principal.can(Permission(p))),
                "demo_login": container.auth.demo_available,
                "c2pa_enabled": container.marking.c2pa_enabled,
            },
            status_code=status_code,
        )
        if CSRF_COOKIE not in request.cookies:
            response.set_cookie(
                CSRF_COOKIE,
                csrf,
                httponly=True,
                secure=container.settings.is_production,
                samesite="lax",
                path="/",
            )
        if FLASH_COOKIE in request.cookies:
            response.delete_cookie(FLASH_COOKIE, path="/console")
        return response
