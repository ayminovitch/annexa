import uuid
from typing import Self

import pytest
from httpx import ASGITransport, AsyncClient

from annexa.config.settings import settings
from annexa.entrypoints.api import app
from annexa.entrypoints.di import Container, get_container
from annexa.evidence.application.service import EvidenceRepository
from annexa.evidence.domain.ledger import GENESIS_HASH, EvidenceEntry
from annexa.identity.application.security import create_access_token
from annexa.identity.domain.entities import Role, User
from annexa.shared.domain.ids import SystemId, TenantId, UserId
from annexa.shared.domain.time import SystemClock


class InMemoryEvidenceRepo(EvidenceRepository):
    def __init__(self) -> None:
        self.entries: list[EvidenceEntry] = []

    async def find_by_idempotency_key(
        self, tenant_id: TenantId, idempotency_key: str
    ) -> EvidenceEntry | None:
        for entry in self.entries:
            if (
                entry.tenant_id == tenant_id
                and entry.idempotency_key == idempotency_key
            ):
                return entry
        return None

    async def get_latest_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> EvidenceEntry | None:
        matches = [
            e
            for e in self.entries
            if e.tenant_id == tenant_id and e.system_id == system_id
        ]
        return matches[-1] if matches else None

    async def list_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> list[EvidenceEntry]:
        return [
            e
            for e in self.entries
            if e.tenant_id == tenant_id and e.system_id == system_id
        ]

    async def append(self, entry: EvidenceEntry) -> None:
        self.entries.append(entry)


class FakeEvidenceUnitOfWork:
    def __init__(self, repo: InMemoryEvidenceRepo) -> None:
        self._repo = repo
        self.committed = False

    @property
    def evidence(self) -> EvidenceRepository:
        return self._repo

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: object, exc_val: object, tb: object) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        return None


def _auth_header() -> dict[str, str]:
    clock = SystemClock()
    user = User(
        id=UserId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        email="sdk-service@annexa.eu",
        role=Role.ENGINEER,
        created_at=clock.now(),
    )
    token = create_access_token(
        user, clock, settings.jwt_secret, settings.jwt_algorithm, 15
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_ingest_evidence_is_idempotent_and_verifiable() -> None:
    shared_repo = InMemoryEvidenceRepo()
    fake_container = Container()
    fake_container.evidence_uow_factory = lambda: FakeEvidenceUnitOfWork(shared_repo)
    app.dependency_overrides[get_container] = lambda: fake_container

    headers = _auth_header()
    system_id = str(uuid.uuid4())
    body = {
        "system_id": system_id,
        "model": "gemini-2.5-flash",
        "model_version": "2026-01",
        "latency_ms": 95,
        "tokens_used": 250,
        "decision_outcome": "shortlisted",
        "human_override": False,
        "payload": {"prompt_redacted": "Screen [EMAIL]"},
    }

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        first = await client.post(
            "/evidence",
            json=body,
            headers={**headers, "Idempotency-Key": "evt-001"},
        )
        replay = await client.post(
            "/evidence",
            json=body,
            headers={**headers, "Idempotency-Key": "evt-001"},
        )
        second = await client.post(
            "/evidence",
            json=body,
            headers={**headers, "Idempotency-Key": "evt-002"},
        )
        verify = await client.get(
            f"/systems/{system_id}/ledger/verify",
            headers=headers,
        )

    app.dependency_overrides.clear()

    assert first.status_code == 201
    assert first.json()["deduplicated"] is False
    assert first.json()["sequence_no"] == 1
    assert first.json()["prev_hash"] == GENESIS_HASH

    assert replay.status_code == 200
    assert replay.json()["deduplicated"] is True
    assert replay.json()["entry_hash"] == first.json()["entry_hash"]

    assert second.status_code == 201
    assert second.json()["sequence_no"] == 2
    assert second.json()["prev_hash"] == first.json()["entry_hash"]

    assert verify.status_code == 200
    assert verify.json()["valid"] is True
    assert verify.json()["entry_count"] == 2
    assert len(verify.json()["merkle_root"]) == 64


@pytest.mark.asyncio
async def test_ingest_evidence_requires_auth_and_idempotency_key() -> None:
    transport = ASGITransport(app=app)
    payload = {
        "system_id": str(uuid.uuid4()),
        "model": "gemini-2.5-flash",
        "model_version": "2026-01",
        "latency_ms": 50,
        "tokens_used": 100,
        "decision_outcome": "ok",
    }

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        unauth = await client.post(
            "/evidence",
            json=payload,
            headers={"Idempotency-Key": "evt-unauth"},
        )
        missing_key = await client.post(
            "/evidence",
            json=payload,
            headers=_auth_header(),
        )

    assert unauth.status_code == 401
    assert missing_key.status_code == 422
