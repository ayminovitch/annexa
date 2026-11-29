import os
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from annexa.config.settings import Settings
from annexa.entrypoints.di import Container, LanguageModels
from annexa.entrypoints.http.app import create_app
from annexa.identity.domain.entities import Role
from annexa.shared.infrastructure.ratelimit import InMemoryRateLimiter
from tests.fakes import FakeModels

APP_URL = os.environ.get("TEST_DATABASE_URL")
OWNER_URL = os.environ.get("TEST_MIGRATION_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.postgres

TABLES = (
    "task_snoozes, task_states, "
    "audit_events, monitoring_settings, literacy_completions, literacy_learners, literacy_modules, "
    "trust_pages, "
    "transparency_profiles, supplier_questionnaires, supplier_records, "
    "incidents, "
    "ledger_checkpoints, auth_tokens, "
    "oidc_configs, "
    "webhook_deliveries, drift_baselines, notification_targets, outbox_messages, "
    "evidence_entries, assessments, ai_systems, api_keys, users, tenants, regulation_chunks, "
    "regulation_watch_snapshots, regulation_watch_changes"
)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "integration" in str(item.fspath):
            item.add_marker(pytest.mark.postgres)
            if not (APP_URL and OWNER_URL):
                item.add_marker(pytest.mark.skip(reason="TEST_DATABASE_URL not set"))


def _plain(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    if not (APP_URL and OWNER_URL):
        return
    env = {**os.environ, "MIGRATION_DATABASE_URL": OWNER_URL}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
    )


@pytest.fixture(autouse=True)
async def clean_tables() -> AsyncIterator[None]:
    if OWNER_URL:
        conn = await asyncpg.connect(_plain(OWNER_URL))
        try:
            await conn.execute(f"TRUNCATE {TABLES} CASCADE")
        finally:
            await conn.close()
    yield


@pytest.fixture
def models() -> FakeModels:
    return FakeModels()


@pytest.fixture
async def container(models: FakeModels) -> AsyncIterator[Container]:
    assert APP_URL is not None
    settings = Settings(
        environment="test",
        database_url=APP_URL,
        jwt_secret=SecretStr("integration-test-secret-with-enough-length"),
        llm_provider="none",
        dashboard_demo_enabled=True,
        rate_limit_login_per_minute=5,
    )
    built = Container(
        settings,
        models=LanguageModels(llm=models, embeddings=models),
        rate_limiter=InMemoryRateLimiter(),
    )
    yield built
    await built.aclose()


@pytest.fixture
async def client(container: Container) -> AsyncIterator[AsyncClient]:
    app = create_app(lambda: container)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as http:
        yield http


@dataclass
class Org:
    tenant_id: str
    owner_headers: dict[str, str]
    webhook_secret: str


PASSWORD = "correct-horse-battery"


@pytest.fixture
def make_org(container: Container, client: AsyncClient) -> Callable[[str], Awaitable[Org]]:
    async def create(name: str) -> Org:
        result = await container.identity.bootstrap(
            tenant_name=name, owner_email=f"owner@{name.lower()}.test", owner_password=PASSWORD
        )
        response = await client.post(
            "/auth/token", json={"email": f"owner@{name.lower()}.test", "password": PASSWORD}
        )
        token = response.json()["access_token"]
        return Org(
            tenant_id=str(result.tenant.id),
            owner_headers={"Authorization": f"Bearer {token}"},
            webhook_secret=result.webhook_secret,
        )

    return create


@pytest.fixture
def make_user(client: AsyncClient) -> Callable[[Org, Role], Awaitable[dict[str, str]]]:
    counter = {"n": 0}

    async def create(org: Org, role: Role) -> dict[str, str]:
        counter["n"] += 1
        email = f"{role.value}{counter['n']}@{org.tenant_id[:8]}.test"
        response = await client.post(
            "/users",
            json={"email": email, "role": role.value, "password": PASSWORD},
            headers=org.owner_headers,
        )
        assert response.status_code == 201, response.text
        login = await client.post("/auth/token", json={"email": email, "password": PASSWORD})
        return {"Authorization": f"Bearer {login.json()['access_token']}"}

    return create
