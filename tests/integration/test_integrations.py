import hashlib
import hmac
import json
import uuid
from collections.abc import Awaitable, Callable

import pytest
from httpx import AsyncClient

from annexa.entrypoints.di import Container
from annexa.notifications.domain.outbox import OutboxMessage, OutboxStatus
from annexa.regulation.domain.parsing import parse_plain_text
from tests.integration.conftest import Org
from tests.integration.test_register import create_system


def signed(secret: str, body: dict[str, object]) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {
        "X-Annexa-Signature-256": signature,
        "X-Annexa-Delivery": str(uuid.uuid4()),
        "Content-Type": "application/json",
    }


def ci_event(
    kind: str, components: list[dict[str, str]], pr: int | None = None
) -> dict[str, object]:
    return {
        "event": kind,
        "repository": "acme/hr-app",
        "head_sha": "a1b2c3d4e5f6",
        "pr_number": pr,
        "ai_bom": {"bomFormat": "CycloneDX", "components": components},
    }


async def approve(client: AsyncClient, org: Org, system_id: str) -> None:
    assessment = (
        await client.post(f"/systems/{system_id}/assessments", headers=org.owner_headers)
    ).json()
    response = await client.post(
        f"/systems/{system_id}/assessments/{assessment['id']}/decision",
        json={"approve": True, "note": "Reviewed"},
        headers=org.owner_headers,
    )
    assert response.status_code == 200


async def test_drift_marks_linked_systems_stale_and_notifies(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    target = await client.post(
        "/integrations/notification-targets",
        json={
            "channel": "slack",
            "destination": "https://hooks.slack.com/services/x",
            "event_types": ["system.stale"],
        },
        headers=org.owner_headers,
    )
    assert target.status_code == 201
    system = await create_system(client, org.owner_headers, repository="acme/hr-app")
    url = f"/webhooks/ci/{org.tenant_id}"

    raw, headers = signed(
        org.webhook_secret, ci_event("push", [{"name": "openai", "version": "1.0"}])
    )
    first = await client.post(url, content=raw, headers=headers)
    assert first.status_code == 200 and first.json()["baseline_updated"] is True
    duplicate = await client.post(url, content=raw, headers=headers)
    assert duplicate.json()["duplicate"] is True

    await approve(client, org, system["id"])

    raw, headers = signed(
        org.webhook_secret, ci_event("pull_request", [{"name": "openai", "version": "1.5"}], pr=7)
    )
    preview = (await client.post(url, content=raw, headers=headers)).json()
    assert preview["has_drift"] is True and preview["affected_systems"] == ["Candidate Screener"]
    assert preview["stale_systems"] == []

    raw, headers = signed(
        org.webhook_secret, ci_event("push", [{"name": "openai", "version": "1.5"}])
    )
    merged = (await client.post(url, content=raw, headers=headers)).json()
    assert merged["stale_systems"] == ["Candidate Screener"]
    state = (await client.get(f"/systems/{system['id']}", headers=org.owner_headers)).json()[
        "state"
    ]
    assert state == "stale"

    async with container.uow(bypass=True) as uow:
        claimed = await uow.outbox.claim_due(container.clock.now(), container.clock.now(), 50)
    assert [m.event_type for m in claimed] == ["system.stale"]


async def test_webhook_rejects_bad_signature_and_bad_body(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    url = f"/webhooks/ci/{org.tenant_id}"
    raw, headers = signed("wrong-secret", ci_event("push", []))
    assert (await client.post(url, content=raw, headers=headers)).status_code == 401
    raw, headers = signed(org.webhook_secret, {"event": "push"})
    assert (await client.post(url, content=raw, headers=headers)).status_code == 422
    raw = b"not json"
    _, headers = signed(org.webhook_secret, {})
    headers["X-Annexa-Signature-256"] = (
        "sha256=" + hmac.new(org.webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    )
    assert (await client.post(url, content=raw, headers=headers)).status_code == 422
    other = await client.post(f"/webhooks/ci/{uuid.uuid4()}", content=raw, headers=headers)
    assert other.status_code == 404


async def test_rotating_the_secret_invalidates_the_old_one(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    rotated = await client.post("/integrations/ci/secret", headers=org.owner_headers)
    new_secret = rotated.json()["secret"]
    url = f"/webhooks/ci/{org.tenant_id}"
    raw, headers = signed(org.webhook_secret, ci_event("push", []))
    assert (await client.post(url, content=raw, headers=headers)).status_code == 401
    raw, headers = signed(new_secret, ci_event("push", []))
    assert (await client.post(url, content=raw, headers=headers)).status_code == 200


class RecordingSender:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[OutboxMessage] = []

    async def send(self, message: OutboxMessage) -> None:
        if self.fail:
            raise ConnectionError("down")
        self.sent.append(message)


@pytest.mark.parametrize("fail", [False, True])
async def test_outbox_relay_delivers_or_backs_off(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    fail: bool,
) -> None:
    org = await make_org("Acme")
    await client.post(
        "/integrations/notification-targets",
        json={"channel": "webhook", "destination": "https://example.com/hook"},
        headers=org.owner_headers,
    )
    system = await create_system(client, org.owner_headers)
    await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)

    sender = RecordingSender(fail=fail)
    relay = type(container.outbox_relay)(
        lambda: container.uow(bypass=True), sender, container.clock
    )
    summary = await relay.dispatch_due()
    assert summary.claimed == 1
    if fail:
        assert summary.retried == 1
        again = await relay.dispatch_due()
        assert again.claimed == 0
    else:
        assert summary.sent == 1
        assert sender.sent[0].event_type == "assessment.requested"
    async with container.uow(bypass=True) as uow:
        from sqlalchemy import select

        from annexa.notifications.infrastructure.orm import OutboxMessageModel

        status = (await uow.session.execute(select(OutboxMessageModel.status))).scalar_one()
    assert status == (OutboxStatus.PENDING if fail else OutboxStatus.SENT)


async def test_ask_the_act_streams_grounded_answer(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    not_ready = await client.post(
        "/ask-the-act", json={"question": "chatbots?"}, headers=org.owner_headers
    )
    assert not_ready.status_code == 409

    sections = parse_plain_text(
        "Article 50\nTransparency obligations\n"
        "Deployers of chatbots shall inform people they interact with AI.\n"
        "Article 9\nRisk management system\n"
        "Providers of high-risk systems shall run risk management.\n"
    )
    report = await container.regulation.ingest(sections)
    assert report.chunks == 2

    hits = await client.get(
        "/regulation/search?q=inform people chatbots", headers=org.owner_headers
    )
    assert hits.json()[0]["reference"] == "Article 50"

    response = await client.post(
        "/ask-the-act", json={"question": "Must chatbots inform people?"}, headers=org.owner_headers
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    text = response.text
    assert text.startswith("event: sources\n")
    assert '"reference": "Article 50"' in text
    assert 'event: token\ndata: "inform people [Article 50].\\nSecond line"\n' in text
    assert text.rstrip().endswith("event: done\ndata: {}")


async def test_ticket_targets_keep_secrets_encrypted(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    created = await client.post(
        "/integrations/notification-targets",
        json={
            "channel": "github",
            "destination": "acme/compliance",
            "event_types": ["assessment.requested"],
            "options": {"labels": "annexa"},
            "secrets": {"token": "ghp_secret_value"},
        },
        headers=org.owner_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["has_secrets"] is True and "ghp_secret_value" not in created.text

    missing = await client.post(
        "/integrations/notification-targets",
        json={
            "channel": "jira",
            "destination": "https://acme.atlassian.net",
            "secrets": {"token": "t"},
        },
        headers=org.owner_headers,
    )
    assert missing.status_code == 422

    system = await create_system(client, org.owner_headers)
    await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)

    from sqlalchemy import select

    from annexa.notifications.infrastructure.orm import (
        NotificationTargetModel,
        OutboxMessageModel,
    )

    async with container.uow(bypass=True) as uow:
        stored = (await uow.session.execute(select(NotificationTargetModel))).scalar_one()
        queued = (await uow.session.execute(select(OutboxMessageModel))).scalar_one()
    assert stored.credentials_encrypted and "ghp_secret_value" not in stored.credentials_encrypted
    assert queued.credentials_encrypted == stored.credentials_encrypted
    assert json.loads(container.cipher.decrypt(queued.credentials_encrypted)) == {
        "token": "ghp_secret_value"
    }

    sender = RecordingSender(fail=False)
    relay = type(container.outbox_relay)(
        lambda: container.uow(bypass=True), sender, container.clock
    )
    assert (await relay.dispatch_due()).sent == 1
    assert sender.sent[0].channel.value == "github"
    assert sender.sent[0].options == {"labels": "annexa"}
