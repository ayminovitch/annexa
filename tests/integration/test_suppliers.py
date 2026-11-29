import json
from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in


async def add_from_catalog(client: AsyncClient, headers: dict[str, str], key: str) -> Any:
    response = await client.post(
        "/systems/from-catalog", json={"catalog_key": key}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def approve(client: AsyncClient, headers: dict[str, str], system_id: str, tier: str) -> None:
    assessment = (await client.post(f"/systems/{system_id}/assessments", headers=headers)).json()
    decided = await client.post(
        f"/systems/{system_id}/assessments/{assessment['id']}/decision",
        json={
            "approve": True,
            "note": "Checked the use.",
            "risk_tier": tier,
            "provider_role": "deployer",
        },
        headers=headers,
    )
    assert decided.status_code == 200, decided.text


def token_of(url: str) -> str:
    return url.rsplit("/supplier/", 1)[1]


async def public_answer(client: AsyncClient, token: str, **fields: str) -> Any:
    page = await client.get(f"/supplier/{token}", headers=HTML)
    assert page.status_code == 200
    csrf = client.cookies.get("annexa_csrf") or ""
    return await client.post(
        f"/supplier/{token}",
        data={"csrf": csrf, **fields},
        headers={"Sec-Fetch-Site": "same-origin"},
    )


async def test_catalogue_and_supplier_details(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    catalog = (await client.get("/catalog/ai-tools", headers=org.owner_headers)).json()
    assert any(t["key"] == "hirevue" for t in catalog["tools"])

    system = await add_from_catalog(client, org.owner_headers, "hirevue")
    assert system["name"] == "HireVue" and system["state"] == "draft"
    url = f"/systems/{system['id']}/supplier"
    supplier = (await client.get(url, headers=org.owner_headers)).json()
    assert supplier["supplier_name"] == "HireVue" and supplier["version"] == 1
    assert supplier["catalog_key"] == "hirevue" and supplier["questionnaire"] is None

    saved = await client.put(
        url,
        json={
            "expected_version": 1,
            "supplier_name": "HireVue",
            "product": "HireVue Assessments",
            "contact_email": "trust@hirevue.example",
            "contract_owner": "Head of Talent",
        },
        headers=org.owner_headers,
    )
    assert saved.status_code == 200 and saved.json()["version"] == 2
    stale = await client.put(
        url, json={"expected_version": 1, "supplier_name": "X"}, headers=org.owner_headers
    )
    assert stale.status_code == 409
    bad = await client.put(
        url,
        json={"expected_version": 2, "supplier_name": "X", "website": "nope"},
        headers=org.owner_headers,
    )
    assert bad.status_code == 422

    unknown = await client.post(
        "/systems/from-catalog", json={"catalog_key": "nope"}, headers=org.owner_headers
    )
    assert unknown.status_code == 404


async def test_questionnaire_round_trip(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await add_from_catalog(client, org.owner_headers, "hirevue")
    await approve(client, org.owner_headers, system["id"], "high_risk")
    base = f"/systems/{system['id']}/supplier"

    sent = await client.post(f"{base}/questionnaire", json={}, headers=org.owner_headers)
    assert sent.status_code == 201, sent.text
    token = token_of(sent.json()["url"])

    page = await client.get(f"/supplier/{token}", headers=HTML)
    assert "Acme asks about HireVue" in page.text
    assert "Where are the instructions for use?" in page.text
    assert 'name="robots" content="noindex' in page.text

    bad = await public_answer(client, token, respondent="Sam", instructions_url="the manual")
    assert bad.status_code == 422 and "https://" in bad.text

    answered = await public_answer(
        client,
        token,
        respondent="Sam Lee, Trust lead",
        ai_features="Scores recorded interviews.",
        models="Our own models.",
        instructions_url="https://docs.hirevue.example/ifu",
        incident_contact="incidents@hirevue.example",
    )
    assert answered.status_code == 200, answered.text
    assert "Your answers were sent to Acme" in answered.text

    again = await client.get(f"/supplier/{token}", headers=HTML)
    assert "was answered by Sam Lee" in again.text

    view = (await client.get(base, headers=org.owner_headers)).json()
    q = view["questionnaire"]
    assert q["status"] == "answered" and q["respondent"] == "Sam Lee, Trust lead"
    assert q["answers"]["instructions_url"] == "https://docs.hirevue.example/ifu"
    assert "logging" in view["missing"] and "instructions_url" not in view["missing"]
    assert view["review_overdue"] is False

    events = (await client.get("/audit-events", headers=org.owner_headers)).json()
    items = events["items"] if isinstance(events, dict) else events
    answered_events = [e for e in items if e["action"] == "system.supplier_questionnaire_answered"]
    assert answered_events and answered_events[0]["actor"].startswith("supplier")

    overview = (await client.get("/suppliers", headers=org.owner_headers)).json()
    assert [s["supplier_name"] for s in overview] == ["HireVue"]

    export = await client.get("/tenant/export", headers=org.owner_headers)
    kinds = [json.loads(line)["type"] for line in export.text.splitlines() if line]
    assert "supplier_record" in kinds and "supplier_questionnaire" in kinds
    assert token not in export.text


async def test_links_can_be_withdrawn_and_are_not_guessable(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await add_from_catalog(client, org.owner_headers, "intercom-fin")
    base = f"/systems/{system['id']}/supplier/questionnaire"

    first = token_of((await client.post(base, json={}, headers=org.owner_headers)).json()["url"])
    second = token_of((await client.post(base, json={}, headers=org.owner_headers)).json()["url"])
    assert "withdrawn" in (await client.get(f"/supplier/{first}", headers=HTML)).text

    assert (await client.delete(base, headers=org.owner_headers)).status_code == 204
    closed = await public_answer(client, second, respondent="Sam", ai_features="Chat")
    assert closed.status_code == 422 and "closed" in closed.text
    assert (await client.delete(base, headers=org.owner_headers)).status_code == 404

    missing = await client.get("/supplier/not-a-real-token", headers=HTML)
    assert missing.status_code == 404 and "not valid" in missing.text


async def test_suppliers_are_isolated_between_tenants(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    acme = await make_org("Acme")
    rival = await make_org("Rival")
    system = await add_from_catalog(client, acme.owner_headers, "deepl")
    url = f"/systems/{system['id']}/supplier"
    assert (await client.get(url, headers=rival.owner_headers)).status_code == 404
    assert (
        await client.post(f"{url}/questionnaire", json={}, headers=rival.owner_headers)
    ).status_code == 404
    assert (await client.get("/suppliers", headers=rival.owner_headers)).json() == []


async def test_a_questionnaire_needs_supplier_details(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    created = await client.post(
        "/systems",
        json={"name": "In-house model", "description": "Ours."},
        headers=org.owner_headers,
    )
    response = await client.post(
        f"/systems/{created.json()['id']}/supplier/questionnaire",
        json={},
        headers=org.owner_headers,
    )
    assert response.status_code == 422


async def test_console_supplier_workflow(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    token = await sign_in(client, "owner@acme.test")

    prefilled = (
        await client.get("/console/systems", params={"add": "zendesk-ai-agents"}, headers=HTML)
    ).text
    assert 'name="catalog_key" value="zendesk-ai-agents"' in prefilled
    assert "Starting from Zendesk AI agents by Zendesk" in prefilled

    created = await client.post(
        "/console/systems",
        data={
            "csrf": token,
            "name": "Support bot",
            "catalog_key": "zendesk-ai-agents",
            "description": "Answers customer e-mails and chats.",
        },
    )
    assert created.status_code == 303
    system_url = created.headers["location"]
    page = (await client.get(system_url, headers=HTML)).text
    assert "from <strong>Zendesk</strong>" in page and "No questionnaire sent yet" in page

    sent = await client.post(
        f"{system_url}/supplier/questionnaire",
        data={"csrf": token, "recipient_email": "trust@zendesk.example"},
        headers=HTML,
    )
    assert sent.status_code == 200
    assert "/supplier/" in sent.text and "It is shown once" in sent.text
    after = (await client.get(system_url, headers=HTML)).text
    assert "to trust@zendesk.example" in after

    revoked = await client.post(f"{system_url}/supplier/questionnaire/revoke", data={"csrf": token})
    assert revoked.status_code == 303

    saved = await client.post(
        f"{system_url}/supplier",
        data={
            "csrf": token,
            "version": "1",
            "supplier_name": "Zendesk Inc.",
            "product": "AI agents",
        },
    )
    assert saved.status_code == 303

    suppliers = (await client.get("/console/suppliers", headers=HTML)).text
    assert "Zendesk Inc." in suppliers and "Withdrawn" in suppliers
    assert 'href="/console/suppliers"' in suppliers

    in_house = await client.post(
        "/console/systems", data={"csrf": token, "name": "Ours", "description": "Built here."}
    )
    in_house_page = (await client.get(in_house.headers["location"], headers=HTML)).text
    assert "Bought from a supplier? Record who provides it" in in_house_page
