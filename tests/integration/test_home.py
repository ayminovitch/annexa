import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from annexa.entrypoints.di import Container
from annexa.identity.domain.entities import Role
from annexa.shared.domain.ids import TenantId
from tests.fakes import FakeClock
from tests.integration.conftest import Org
from tests.integration.test_console import HTML, csrf_of, sign_in
from tests.integration.test_register import create_system


async def deck(client: AsyncClient) -> str:
    response = await client.get("/console", headers=HTML)
    assert response.status_code == 200
    return response.text


async def test_a_new_organisation_starts_with_its_first_system(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    await sign_in(client, "owner@acme.test")
    page = await deck(client)
    assert "Add your first AI system" in page
    assert 'href="/console/systems#add-title"' in page
    assert "Set up AI literacy training" in page
    assert 'aria-current="page">Home<' in page


async def test_the_deck_follows_the_register_and_can_be_snoozed(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, name="Ava")
    token = await sign_in(client, "owner@acme.test")
    page = await deck(client)
    assert "Screen Ava against the AI Act" in page
    assert "Answer the Article 50 questions for Ava" in page

    await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    page = await deck(client)
    assert "Decide how Ava is classified" in page
    assert "Screen Ava against the AI Act" not in page

    snoozed = await client.post(
        "/console/home/snooze", data={"csrf": token, "key": f"article50:{system['id']}"}
    )
    assert snoozed.status_code == 303
    page = await deck(client)
    assert "Back in your deck on Monday" in page
    assert "Answer the Article 50 questions for Ava" not in page

    owner = await container.auth.principal_for_email(
        TenantId(uuid.UUID(org.tenant_id)), "owner@acme.test"
    )
    assert owner is not None
    view = await container.home.view(owner)
    assert view.ready.total >= 3 and 0 <= view.ready.percent < 90
    assert [s.name for s in view.stages] == ["Registered", "Classified", "Evidenced", "Audit-ready"]


async def test_hand_over_moves_a_task_to_a_colleague(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    await make_user(org, Role.COMPLIANCE_OFFICER)
    officer = next(
        u
        for u in (await client.get("/users", headers=org.owner_headers)).json()
        if u["role"] == "compliance_officer"
    )
    system = await create_system(client, org.owner_headers, name="Ava")
    await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    assessments = (
        await client.get(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    ).json()
    key = f"review:{assessments[0]['id']}"

    token = await sign_in(client, "owner@acme.test")
    bad = await client.post(
        "/console/home/hand-over",
        data={"csrf": token, "key": key, "assignee": "00000000-0000-0000-0000-000000000000"},
    )
    assert bad.status_code == 303
    assert "active member of your organisation" in await deck(client)

    handed = await client.post(
        "/console/home/hand-over", data={"csrf": token, "key": key, "assignee": officer["id"]}
    )
    assert handed.status_code == 303
    page = await deck(client)
    assert "Handed to" in page
    assert "With teammates" in page

    log = await client.get("/audit-events", params={"action": "task."}, headers=org.owner_headers)
    assert log.json()[0]["action"] == "task.assigned"

    await client.post("/console/logout", data={"csrf": csrf_of(page)})
    await sign_in(client, officer["email"])
    theirs = await deck(client)
    assert "Decide how Ava is classified" in theirs
    assert "Handed to you" in theirs


async def test_milestones_can_be_checked_off_for_everyone(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(container.home, "_clock", FakeClock(datetime(2026, 11, 29, 9, tzinfo=UTC)))
    await make_org("Acme")
    token = await sign_in(client, "owner@acme.test")
    page = await deck(client)
    assert "Check your systems before 2 December" in page
    assert "Road to 2 Dec 2026" in page

    checked = await client.post(
        "/console/home/dismiss", data={"csrf": token, "key": "milestone:OBL-ART5-GENAI"}
    )
    assert checked.status_code == 303
    assert "Check your systems before 2 December" not in await deck(client)


async def test_finished_work_fills_the_daily_goal(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    await sign_in(client, "owner@acme.test")
    before = await deck(client)
    assert "0 of 3 done today" in before
    await create_system(client, org.owner_headers, name="Ava")
    after = await deck(client)
    assert "1 of 3 done today" in after
    assert "2 more for today" in after


async def test_auditors_get_a_read_only_deck(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    await make_user(org, Role.AUDITOR)
    auditor = next(
        u
        for u in (await client.get("/users", headers=org.owner_headers)).json()
        if u["role"] == "auditor"
    )
    system = await create_system(client, org.owner_headers, name="Ava")
    await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    await sign_in(client, auditor["email"])
    page = await deck(client)
    assert "Decide how Ava is classified" not in page
    assert "Answer the Article 50 questions" not in page
