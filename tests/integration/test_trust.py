import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from httpx import AsyncClient

from annexa.entrypoints.di import Container
from annexa.identity.domain.entities import Role
from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in
from tests.integration.test_register import create_system
from tests.integration.test_suppliers import add_from_catalog, approve

QUESTIONS = "1. Do you keep an inventory of AI systems?\n2. Is customer data used to train models?"


async def publish(client: AsyncClient, org: Org, version: int, **body: Any) -> Any:
    payload = {"expected_version": version, "enabled": True, "slug": "acme", **body}
    return await client.put("/trust-page", json=payload, headers=org.owner_headers)


async def test_trust_page_publishes_only_chosen_approved_systems(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    chatbot = await add_from_catalog(client, org.owner_headers, "intercom-fin")
    await approve(client, org.owner_headers, chatbot["id"], "transparency_risk")
    hidden = await create_system(client, org.owner_headers, name="Internal scorer")
    await approve(client, org.owner_headers, hidden["id"], "high_risk")
    draft = await create_system(client, org.owner_headers, name="Draft idea")
    await client.put(
        f"/systems/{chatbot['id']}/transparency",
        json={
            "expected_version": 0,
            "answers": {
                "interacts_with_people": True,
                "disclosed_at_first_interaction": True,
                "disclosure_text": "Hi, I'm Fin, an AI assistant for Acme.",
                "accessible_format": True,
            },
        },
        headers=org.owner_headers,
    )

    empty = (await client.get("/trust-page", headers=org.owner_headers)).json()
    assert empty["version"] == 0 and empty["enabled"] is False
    assert {s["name"]: s["publishable"] for s in empty["systems"]} == {
        "Fin": True,
        "Internal scorer": True,
        "Draft idea": False,
    }
    assert (await client.get("/trust/acme", headers=HTML)).status_code == 404

    saved = await publish(
        client,
        org,
        0,
        headline="AI at Acme",
        contact_email="ai@acme.example",
        systems={chatbot["id"]: "Answers customer questions in our chat.", draft["id"]: "x"},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["url"].endswith("/trust/acme") and body["version"] == 1
    assert {s["name"] for s in body["systems"] if s["published"]} == {"Fin"}

    page = await client.get("/trust/acme", headers=HTML)
    assert page.status_code == 200
    assert "AI at Acme" in page.text and "Provided by Intercom" in page.text
    assert "Answers customer questions in our chat." in page.text
    assert "People are told when they are dealing with this system" in page.text
    assert "Internal scorer" not in page.text and "Draft idea" not in page.text
    assert "ai@acme.example" in page.text

    feed = await client.get("/trust/acme/feed.json")
    assert feed.json()["systems"][0]["supplier"] == "Intercom"
    assert feed.headers["access-control-allow-origin"] == "*"

    assert (await publish(client, org, 0)).status_code == 409
    assert (await publish(client, org, 1, enabled=False)).status_code == 200
    assert (await client.get("/trust/acme", headers=HTML)).status_code == 404


async def test_slugs_are_unique_and_validated(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    acme = await make_org("Acme")
    rival = await make_org("Rival")
    assert (await publish(client, acme, 0)).status_code == 200
    taken = await publish(client, rival, 0)
    assert taken.status_code == 409 and "already uses" in taken.text
    assert (await publish(client, rival, 0, slug="Bad Slug")).status_code == 422
    assert (await publish(client, rival, 0, slug="rival")).status_code == 200
    rival_view = (await client.get("/trust-page", headers=rival.owner_headers)).json()
    assert rival_view["slug"] == "rival"


async def test_only_approvers_change_the_page(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[..., Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    engineer = await make_user(org, Role.ENGINEER)
    assert (await client.get("/trust-page", headers=engineer)).status_code == 200
    denied = await client.put(
        "/trust-page",
        json={"expected_version": 0, "enabled": True, "slug": "acme"},
        headers=engineer,
    )
    assert denied.status_code == 403


async def test_questionnaire_drafts_from_the_register(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    bot = await add_from_catalog(client, org.owner_headers, "intercom-fin")
    await approve(client, org.owner_headers, bot["id"], "transparency_risk")
    response = await client.post(
        "/trust/answers", json={"questions": QUESTIONS}, headers=org.owner_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "rules"
    inventory, data = body["answers"]
    assert inventory["topic"] == "inventory" and "1 bought from a supplier" in inventory["answer"]
    assert data["needs_input"] is True and "[Add details]" in data["answer"]
    empty = await client.post("/trust/answers", json={"questions": "  "}, headers=org.owner_headers)
    assert empty.status_code == 422


class FakeLLM:
    name = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.prompts: list[str] = []

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]:
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("down")
        return {
            "answers": [
                {"index": 0, "answer": "Polished inventory answer.", "needs_input": False},
                {"index": 1, "answer": "We need details. [Add details]", "needs_input": True},
            ]
        }


async def test_language_model_polishes_drafts_and_falls_back(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org = await make_org("Acme")
    fake = FakeLLM()
    monkeypatch.setattr(container.trust, "_llm", fake)
    body = (
        await client.post(
            "/trust/answers", json={"questions": QUESTIONS}, headers=org.owner_headers
        )
    ).json()
    assert body["mode"] == "llm"
    assert body["answers"][0]["answer"] == "Polished inventory answer."
    sent = json.loads(fake.prompts[0])
    assert sent["facts"]["organisation"] == "Acme" and len(sent["questions"]) == 2

    monkeypatch.setattr(container.trust, "_llm", FakeLLM(fail=True))
    fallback = (
        await client.post(
            "/trust/answers", json={"questions": QUESTIONS}, headers=org.owner_headers
        )
    ).json()
    assert fallback["mode"] == "rules"


async def test_console_trust_workflow(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    bot = await add_from_catalog(client, org.owner_headers, "intercom-fin")
    await approve(client, org.owner_headers, bot["id"], "transparency_risk")
    token = await sign_in(client, "owner@acme.test")

    page = (await client.get("/console/trust", headers=HTML)).text
    assert "Not published" in page and 'value="acme"' in page

    saved = await client.post(
        "/console/trust",
        data={
            "csrf": token,
            "version": "0",
            "enabled": "on",
            "slug": "acme",
            "headline": "",
            "intro": "We use AI with care.",
            "publish": bot["id"],
            f"summary-{bot['id']}": "Helps customers in chat.",
        },
    )
    assert saved.status_code == 303
    after = (await client.get("/console/trust", headers=HTML)).text
    assert "Published at" in after and "with 1 system" in after
    public = (await client.get("/trust/acme", headers=HTML)).text
    assert "How Acme uses AI" in public and "We use AI with care." in public

    drafted = await client.post(
        "/console/trust/answers", data={"csrf": token, "questions": QUESTIONS}, headers=HTML
    )
    assert drafted.status_code == 200 and "Draft answers" in drafted.text
    assert "Download as Word" in drafted.text

    word = await client.post(
        "/console/trust/answers/download",
        data={"csrf": token, "format": "docx", "q": ["Q1?", "Q2?"], "a": ["A1", "A2"], "n": "1"},
    )
    assert word.status_code == 200 and word.content[:2] == b"PK"
    assert "acme-ai-due-diligence.docx" in word.headers["content-disposition"]
    sheet = await client.post(
        "/console/trust/answers/download",
        data={"csrf": token, "format": "csv", "q": "=cmd()", "a": "Fine"},
    )
    text = sheet.content.decode("utf-8-sig")
    assert text.splitlines()[1].startswith("'=cmd()")

    export = await client.get("/tenant/export", headers=org.owner_headers)
    kinds = [json.loads(line)["type"] for line in export.text.splitlines() if line]
    assert "trust_page" in kinds
