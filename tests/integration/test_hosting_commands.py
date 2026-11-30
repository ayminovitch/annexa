import uuid

import pytest
import typer
from httpx import AsyncClient

from annexa.entrypoints.cli import JOBS, _run_jobs, run_jobs
from annexa.entrypoints.demo_seed import OFFICER_EMAIL, reset_demo, seed_demo
from annexa.entrypoints.di import Container
from annexa.shared.domain.ids import TenantId
from tests.integration.test_console import HTML, sign_in


async def test_reset_demo_replaces_the_demo_organisation(
    client: AsyncClient, container: Container
) -> None:
    first = await seed_demo(container, "demo-password-2026")
    second = await reset_demo(container, "demo-password-2027")
    assert second.tenant_id != first.tenant_id
    assert second.systems == 4

    async with container.uow(bypass=True) as uow:
        assert await uow.tenants.get(TenantId(uuid.UUID(first.tenant_id))) is None

    await sign_in(client, OFFICER_EMAIL, "demo-password-2027")
    overview = (await client.get("/console/systems", headers=HTML)).text
    assert overview.count("Candidate Screener") >= 1


async def test_reset_demo_creates_the_organisation_when_missing(container: Container) -> None:
    result = await reset_demo(container, "demo-password-2026")
    assert result.systems == 4


async def test_run_jobs_reports_every_job(
    container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(container.settings, "regulation_watch_enabled", False)
    await seed_demo(container, "demo-password-2026")
    lines = await _run_jobs(container, JOBS)
    assert [line.split(":")[0] for line in lines] == list(JOBS)
    assert lines[3] == "regulation: switched off"
    assert lines[1].startswith("checkpoints: ")


async def test_run_jobs_can_run_a_subset(container: Container) -> None:
    lines = await _run_jobs(container, ("outbox", "checkpoints"))
    assert [line.split(":")[0] for line in lines] == ["outbox", "checkpoints"]


def test_run_jobs_refuses_unknown_jobs() -> None:
    with pytest.raises(typer.Exit) as raised:
        run_jobs(only=["backups"])
    assert raised.value.exit_code == 2
