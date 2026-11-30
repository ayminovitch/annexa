import re
from collections.abc import Awaitable, Callable

import pytest
from httpx import AsyncClient

from annexa.entrypoints.demo_seed import AUDITOR_EMAIL, OFFICER_EMAIL, OWNER_EMAIL, seed_demo
from annexa.entrypoints.di import Container
from tests.integration.conftest import PASSWORD, Org

HTML = {"Accept": "text/html"}


def csrf_of(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


async def sign_in(client: AsyncClient, email: str, password: str = PASSWORD) -> str:
    page = await client.get("/console/login", headers=HTML)
    token = csrf_of(page.text)
    response = await client.post(
        "/console/login",
        data={"csrf": token, "email": email, "password": password, "next": "/console"},
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/console"
    return csrf_of((await client.get("/console", headers=HTML)).text)


async def test_console_requires_session(client: AsyncClient) -> None:
    response = await client.get("/console/settings", headers=HTML)
    assert response.status_code == 303
    assert response.headers["location"] == "/console/login?next=/console/settings"


async def test_login_rejects_missing_or_wrong_csrf(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    await client.get("/console/login", headers=HTML)
    forged = await client.post(
        "/console/login",
        data={"csrf": "forged", "email": "owner@acme.test", "password": PASSWORD},
        headers=HTML,
    )
    assert forged.status_code == 403
    cross_site = await client.post(
        "/console/login",
        data={
            "csrf": client.cookies["annexa_csrf"],
            "email": "owner@acme.test",
            "password": PASSWORD,
        },
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert cross_site.status_code == 403


async def test_open_redirect_is_blocked(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    page = await client.get("/console/login", headers=HTML)
    response = await client.post(
        "/console/login",
        data={
            "csrf": csrf_of(page.text),
            "email": "owner@acme.test",
            "password": PASSWORD,
            "next": "https://evil.example/console",
        },
    )
    assert response.headers["location"] == "/console"


async def test_wrong_password_rerenders_form(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    page = await client.get("/console/login", headers=HTML)
    response = await client.post(
        "/console/login",
        data={"csrf": csrf_of(page.text), "email": "owner@acme.test", "password": "nope-nope"},
    )
    assert response.status_code == 401
    assert "Invalid e-mail or password." in response.text


async def test_register_workflow_through_the_console(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    token = await sign_in(client, "owner@acme.test")
    created = await client.post(
        "/console/systems",
        data={
            "csrf": token,
            "name": "CV ranker",
            "description": "Ranks job applicants and filters CVs for recruiters.",
            "repository": "acme/cv-ranker",
        },
    )
    assert created.status_code == 303
    detail_url = created.headers["location"]
    detail = await client.get(detail_url, headers=HTML)
    assert "System added to the register." in detail.text
    assert "CV ranker" in detail.text

    screened = await client.post(f"{detail_url}/assessments", data={"csrf": token})
    assert screened.status_code == 303
    page = (await client.get(detail_url, headers=HTML)).text
    assert "Proposed classification" in page
    decision_path = re.search(r'action="([^"]+/decision)"', page)
    assert decision_path
    decided = await client.post(
        decision_path.group(1),
        data={"csrf": token, "decision": "approve", "note": "Recruitment use, Annex III 4."},
    )
    assert decided.status_code == 303
    approved = (await client.get(detail_url, headers=HTML)).text
    assert "Assessment approved." in approved
    assert "Article 73" in approved

    assert f"{detail_url}/documents/annex_iv?format=pdf" in approved
    document = await client.get(f"{detail_url}/documents/annex_iv")
    assert document.status_code == 200
    assert document.content.startswith(b"PK")
    assert "cv-ranker-annex_iv.docx" in document.headers["content-disposition"]
    pdf = await client.get(f"{detail_url}/documents/annex_iv", params={"format": "pdf"})
    assert pdf.content.startswith(b"%PDF-")

    overview = (await client.get("/console/systems", headers=HTML)).text
    assert "CV ranker" in overview and "Next deadline" in overview


async def test_settings_create_key_and_member(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    token = await sign_in(client, "owner@acme.test")
    created = await client.post(
        "/console/settings/api-keys",
        data={"csrf": token, "name": "prod", "scopes": ["evidence:write"]},
    )
    assert created.status_code == 200
    key = re.search(r'class="secret copyable">([^<]+)<', created.text)
    assert key
    usable = await client.get("/systems", headers={"Authorization": f"Bearer {key.group(1)}"})
    assert usable.status_code == 403

    member = await client.post(
        "/console/settings/users",
        data={
            "csrf": token,
            "email": "new@acme.test",
            "role": "auditor",
            "password": "a-long-temporary-password",
        },
    )
    assert member.status_code == 303
    settings = (await client.get("/console/settings", headers=HTML)).text
    assert "new@acme.test can now sign in." in settings


async def test_mfa_enrolment_from_settings(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    from datetime import UTC, datetime

    from annexa.identity.application.security import totp_code

    await make_org("Acme")
    token = await sign_in(client, "owner@acme.test")
    setup = await client.post("/console/settings/mfa/setup", data={"csrf": token})
    assert 'src="data:image/svg+xml;base64,' in setup.text
    secret = re.search(r'Enter this key: <code class="copyable">([A-Z2-7]+)<', setup.text)
    assert secret
    enabled = await client.post(
        "/console/settings/mfa/enable",
        data={"csrf": token, "code": totp_code(secret.group(1), datetime.now(UTC))},
    )
    assert "Save your recovery codes" in enabled.text
    codes = re.findall(r"<li><code>([^<]+)</code></li>", enabled.text)
    assert len(codes) == 10

    await client.post("/console/logout", data={"csrf": token})
    page = await client.get("/console/login", headers=HTML)
    challenge = await client.post(
        "/console/login",
        data={"csrf": csrf_of(page.text), "email": "owner@acme.test", "password": PASSWORD},
    )
    assert "Enter your sign-in code" in challenge.text
    mfa_token = re.search(r'name="mfa_token" value="([^"]+)"', challenge.text)
    assert mfa_token
    verified = await client.post(
        "/console/login/mfa",
        data={
            "csrf": csrf_of(challenge.text),
            "mfa_token": mfa_token.group(1),
            "code": codes[0],
            "next": "/console/settings",
        },
    )
    assert verified.status_code == 303 and verified.headers["location"] == "/console/settings"


async def test_refresh_cookie_renews_expired_access(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    await sign_in(client, "owner@acme.test")
    client.cookies.delete("annexa_session")
    bounced = await client.get("/console/audit", headers=HTML)
    assert bounced.headers["location"] == "/console/refresh?next=/console/audit"
    renewed = await client.get(bounced.headers["location"])
    assert renewed.status_code == 303 and renewed.headers["location"] == "/console/audit"
    assert (await client.get("/console/audit", headers=HTML)).status_code == 200


async def test_role_limits_apply_in_console(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    created = await client.post(
        "/users",
        json={"email": "eng@acme.test", "role": "engineer", "password": PASSWORD},
        headers=org.owner_headers,
    )
    assert created.status_code == 201
    await sign_in(client, "eng@acme.test")
    page = (await client.get("/console/systems", headers=HTML)).text
    assert "Audit log" not in page and "Reviews" not in page
    denied = await client.get("/console/audit", headers=HTML)
    assert denied.status_code == 403
    assert "text/html" in denied.headers["content-type"]


async def test_seed_demo_populates_a_tenant(client: AsyncClient, container: Container) -> None:
    result = await seed_demo(container, "demo-password-2026")
    assert result.systems == 4
    await sign_in(client, OFFICER_EMAIL, "demo-password-2026")
    overview = (await client.get("/console/systems", headers=HTML)).text
    assert "Candidate Screener" in overview and "Needs re-review" in overview
    reviews = (await client.get("/console/reviews", headers=HTML)).text
    assert "Internal Email Summarizer" in reviews
    incidents = (await client.get("/console/incidents", headers=HTML)).text
    assert "Qualified applicants filtered out" in incidents


async def test_public_demo_signs_visitors_in_as_the_compliance_officer(
    client: AsyncClient, container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    login = (await client.get("/console/login", headers=HTML)).text
    assert "Explore the demo" not in login
    token = client.cookies.get("annexa_csrf") or ""
    refused = await client.post("/console/demo", data={"csrf": token})
    assert refused.status_code in (401, 303)
    assert "annexa_session" not in refused.cookies

    await seed_demo(container, "demo-password-2026")
    monkeypatch.setattr(container.auth, "_demo_email", OFFICER_EMAIL)
    login = (await client.get("/console/login", headers=HTML)).text
    assert "Explore the demo" in login
    assert "no password needed" in login
    entered = await client.post("/console/demo", data={"csrf": token})
    assert entered.status_code == 303
    home = (await client.get("/console", headers=HTML)).text
    assert 'class="who">Compliance officer' in home
    assert "Nothing needs you right now" not in home
    overview = (await client.get("/console/systems", headers=HTML)).text
    assert "Candidate Screener" in overview and "Add a system" in overview

    session_token = client.cookies.get("annexa_csrf") or ""
    mfa = await client.post(
        "/console/settings/mfa/setup", data={"csrf": session_token}, headers=HTML
    )
    assert mfa.status_code == 403
    assert "can&#39;t be changed" in mfa.text or "can't be changed" in mfa.text
    password = await client.post(
        "/console/settings/password",
        data={
            "csrf": session_token,
            "current_password": "demo-password-2026",
            "new_password": "another-demo-password-2027",
        },
        headers=HTML,
    )
    assert password.status_code == 303
    assert password.headers["location"].endswith("/console/settings")

    monkeypatch.setattr(container.auth, "_demo_email", AUDITOR_EMAIL)
    auditor = await client.post("/console/demo", data={"csrf": session_token})
    assert auditor.status_code == 303

    monkeypatch.setattr(container.auth, "_demo_email", OWNER_EMAIL)
    escalation = await client.post("/console/demo", data={"csrf": session_token})
    assert escalation.status_code != 303


async def test_demo_seed_fills_literacy_suppliers_and_trust_page(
    client: AsyncClient, container: Container
) -> None:
    await seed_demo(container, "demo-password-2026")
    await sign_in(client, OFFICER_EMAIL, "demo-password-2026")
    literacy = (await client.get("/console/literacy", headers=HTML)).text
    assert "Lena Vogt" in literacy and "No people yet" not in literacy
    suppliers = (await client.get("/console/suppliers", headers=HTML)).text
    assert "Helpwise AI GmbH" in suppliers and "Brieflet Ltd" in suppliers
    trust = (await client.get("/trust/nordhr", headers=HTML)).text
    assert "How NordHR uses AI" in trust and "HR Policy Chatbot" in trust


async def test_login_page_counts_down_to_the_next_ai_act_date(
    client: AsyncClient, container: Container
) -> None:
    today = container.clock.now().date()
    upcoming = sorted(
        o.applies_from for o in container.rulepack.obligations if o.applies_from > today
    )
    page = await client.get("/console/login", headers=HTML)
    assert page.status_code == 200
    if not upcoming:
        assert "Next AI Act date" not in page.text
        return
    days = (upcoming[0] - today).days
    assert "Next AI Act date" in page.text
    assert f"<span>{days}</span>" in page.text
    assert upcoming[0].strftime("%B %Y") in page.text
