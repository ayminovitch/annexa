import json
from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from annexa.identity.domain.entities import Role
from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in

PEOPLE = ("name,email,group", "Sam Lee, sam@acme.example, HR", "Ana Ruiz, ana@acme.example, Sales")


def token_of(url: str) -> str:
    return url.rsplit("/learn/", 1)[1]


async def setup(client: AsyncClient, org: Org) -> dict[str, Any]:
    starter = await client.post("/literacy/modules/starter", headers=org.owner_headers)
    assert starter.json()["added"] == 3
    again = await client.post("/literacy/modules/starter", headers=org.owner_headers)
    assert again.json()["added"] == 0
    imported = await client.post(
        "/literacy/people/import",
        json={"people": "\n".join(PEOPLE)},
        headers=org.owner_headers,
    )
    assert imported.json() == {"added": 2, "updated": 0}
    overview: dict[str, Any] = (await client.get("/literacy", headers=org.owner_headers)).json()
    return overview


async def test_people_complete_training_through_their_link(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    overview = await setup(client, org)
    assert overview["percent_complete"] == 0 and overview["people_active"] == 2
    sam = next(p for p in overview["people"] if p["email"] == "sam@acme.example")
    ana = next(p for p in overview["people"] if p["email"] == "ana@acme.example")
    assert len(sam["items"]) == 3 and len(ana["items"]) == 2

    links = (
        await client.post(
            "/literacy/links", json={"learner_ids": [ana["id"]]}, headers=org.owner_headers
        )
    ).json()
    token = token_of(links[0]["url"])
    page = await client.get(f"/learn/{token}", headers=HTML)
    assert "AI training for Ana Ruiz" in page.text and "2 of 2 modules need" in page.text

    for item in ana["items"]:
        module_page = await client.get(f"/learn/{token}/modules/{item['module_id']}", headers=HTML)
        assert "I have read and understood" in module_page.text
        csrf = client.cookies.get("annexa_csrf") or ""
        attested = await client.post(
            f"/learn/{token}/modules/{item['module_id']}",
            data={"csrf": csrf},
            headers={"Sec-Fetch-Site": "same-origin"},
        )
        assert attested.status_code == 200 and "that's recorded" in attested.text
    assert "You're up to date" in (await client.get(f"/learn/{token}", headers=HTML)).text

    hr_only = next(
        i["module_id"]
        for i in sam["items"]
        if i["module_id"] not in {x["module_id"] for x in ana["items"]}
    )
    csrf = client.cookies.get("annexa_csrf") or ""
    refused = await client.post(
        f"/learn/{token}/modules/{hr_only}",
        data={"csrf": csrf},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert refused.status_code == 404

    after = (await client.get("/literacy", headers=org.owner_headers)).json()
    assert after["percent_complete"] == 50 and after["people_complete"] == 1

    renewed = await client.post(
        "/literacy/links", json={"learner_ids": [ana["id"]]}, headers=org.owner_headers
    )
    assert (await client.get(f"/learn/{token}", headers=HTML)).status_code == 404
    assert token_of(renewed.json()[0]["url"]) != token


async def test_modules_can_be_revised_and_completions_recorded(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    overview = await setup(client, org)
    module = overview["modules"][0]
    sam = next(p for p in overview["people"] if p["email"] == "sam@acme.example")

    recorded = await client.post(
        "/literacy/completions",
        json={
            "learner_id": sam["id"],
            "module_id": module["id"],
            "completed_at": "2026-11-01T10:00:00Z",
            "note": "Workshop",
        },
        headers=org.owner_headers,
    )
    assert recorded.status_code == 201
    future = await client.post(
        "/literacy/completions",
        json={
            "learner_id": sam["id"],
            "module_id": module["id"],
            "completed_at": "2030-01-01T00:00:00Z",
        },
        headers=org.owner_headers,
    )
    assert future.status_code == 422

    def status(data: dict[str, Any]) -> str:
        person = next(p for p in data["people"] if p["id"] == sam["id"])
        return str(next(i["status"] for i in person["items"] if i["module_id"] == module["id"]))

    assert status((await client.get("/literacy", headers=org.owner_headers)).json()) == "done"

    body = {
        k: module[k]
        for k in ("title", "summary", "body", "url", "groups", "renewal_months", "active")
    }
    stale = await client.put(
        f"/literacy/modules/{module['id']}",
        json={**body, "expected_version": 99},
        headers=org.owner_headers,
    )
    assert stale.status_code == 409
    revised = await client.put(
        f"/literacy/modules/{module['id']}",
        json={**body, "expected_version": module["version"], "retrain": True},
        headers=org.owner_headers,
    )
    assert revised.json()["revision"] == 2
    assert status((await client.get("/literacy", headers=org.owner_headers)).json()) == "due"

    csv_text = (await client.get("/literacy/completions.csv", headers=org.owner_headers)).text
    assert "Sam Lee" in csv_text and "recorded" in csv_text and "Workshop" in csv_text

    deactivated = await client.patch(
        f"/literacy/people/{sam['id']}", json={"active": False}, headers=org.owner_headers
    )
    assert deactivated.status_code == 204
    assert (await client.get("/literacy", headers=org.owner_headers)).json()["people_active"] == 1

    export = await client.get("/tenant/export", headers=org.owner_headers)
    kinds = {json.loads(line)["type"] for line in export.text.splitlines() if line}
    assert {"literacy_module", "literacy_person", "literacy_completion"} <= kinds


async def test_permissions_and_isolation(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[..., Awaitable[dict[str, str]]],
) -> None:
    acme = await make_org("Acme")
    rival = await make_org("Rival")
    overview = await setup(client, acme)
    engineer = await make_user(acme, Role.ENGINEER)
    assert (await client.get("/literacy", headers=engineer)).status_code == 200
    assert (await client.post("/literacy/modules/starter", headers=engineer)).status_code == 403
    rival_view = (await client.get("/literacy", headers=rival.owner_headers)).json()
    assert rival_view["people"] == [] and rival_view["modules"] == []
    sam = overview["people"][0]
    assert (
        await client.post(
            "/literacy/links", json={"learner_ids": [sam["id"]]}, headers=rival.owner_headers
        )
    ).status_code == 404


async def test_literacy_feeds_questionnaires_and_trust_page(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    await setup(client, org)
    answers = (
        await client.post(
            "/trust/answers",
            json={"questions": "How do you train employees on AI?"},
            headers=org.owner_headers,
        )
    ).json()["answers"]
    assert answers[0]["topic"] == "literacy" and answers[0]["needs_input"] is False
    assert "0% of the 2 people" in answers[0]["answer"]
    await client.put(
        "/trust-page",
        json={"expected_version": 0, "enabled": True, "slug": "acme"},
        headers=org.owner_headers,
    )
    assert "trained for their role" in (await client.get("/trust/acme", headers=HTML)).text


async def test_console_literacy_workflow(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    token = await sign_in(client, "owner@acme.test")
    empty = (await client.get("/console/literacy", headers=HTML)).text
    assert "Add starter modules" in empty and "No people yet" in empty

    assert (await client.post("/console/literacy/starter", data={"csrf": token})).status_code == 303
    added = await client.post(
        "/console/literacy/people",
        data={"csrf": token, "people": "Sam Lee, sam@acme.example, HR"},
    )
    assert added.status_code == 303
    page = (await client.get("/console/literacy", headers=HTML)).text
    assert "Sam Lee" in page and "3 to do" in page and "0%" in page

    created = await client.post(
        "/console/literacy/modules",
        data={
            "csrf": token,
            "title": "Prompting safely",
            "body": "Be careful.",
            "groups": "HR",
            "renewal_months": "24",
        },
    )
    assert created.status_code == 303
    assert "Prompting safely" in (await client.get("/console/literacy", headers=HTML)).text

    sheet = await client.post("/console/literacy/links", data={"csrf": token})
    assert sheet.status_code == 200 and "/learn/" in sheet.text
    assert sheet.text.splitlines()[0].lstrip("﻿") == "name,email,group,link"
