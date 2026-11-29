import hashlib
import hmac
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlencode

import httpx
import pytest
from httpx import AsyncClient

from annexa.entrypoints.di import Container
from annexa.identity.domain.entities import Role
from annexa.notifications.infrastructure.senders import ChannelRouter
from annexa.notifications.infrastructure.slack_app import SlackAppSender, SlackClient
from tests.integration.conftest import Org
from tests.integration.test_register import create_system

SIGNING_SECRET = "slack-signing-secret"


class FakeSlack:
    def __init__(self, emails: dict[str, str]) -> None:
        self.emails = emails
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.responses: list[dict[str, Any]] = []

    async def call(self, token: str, method: str, body: dict[str, Any]) -> dict[str, Any]:
        assert token == "xoxb-bot"
        self.calls.append((method, body))
        return {"ok": True}

    async def user_email(self, token: str, user_id: str) -> str | None:
        return self.emails.get(user_id)

    async def respond(self, response_url: str, body: dict[str, Any]) -> None:
        self.responses.append(body)


def signed(payload: dict[str, Any], secret: str = SIGNING_SECRET) -> tuple[bytes, dict[str, str]]:
    body = urlencode({"payload": json.dumps(payload)}).encode()
    ts = str(int(time.time()))
    digest = hmac.new(secret.encode(), b"v0:" + ts.encode() + b":" + body, hashlib.sha256)
    return body, {
        "X-Slack-Request-Timestamp": ts,
        "X-Slack-Signature": "v0=" + digest.hexdigest(),
        "Content-Type": "application/x-www-form-urlencoded",
    }


async def setup(
    client: AsyncClient, container: Container, org: Org
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    created = await client.post(
        "/integrations/notification-targets",
        json={
            "channel": "slack_app",
            "destination": "C0123ABCDEF",
            "event_types": ["assessment.requested"],
            "secrets": {"bot_token": "xoxb-bot", "signing_secret": SIGNING_SECRET},
        },
        headers=org.owner_headers,
    )
    assert created.status_code == 201, created.text
    target_id = created.json()["id"]
    system = await create_system(client, org.owner_headers, name="Candidate Screener")
    requested = await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    assert requested.status_code == 201

    posted: list[dict[str, Any]] = []

    def slack_api(request: httpx.Request) -> httpx.Response:
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "ts": "1700000000.000100"})

    slack_client = SlackClient(transport=httpx.MockTransport(slack_api))
    relay = type(container.outbox_relay)(
        lambda: container.uow(bypass=True),
        ChannelRouter(
            container.outbox_relay._sender,
            container.outbox_relay._sender,
            None,
            SlackAppSender(container.cipher, "https://annexa.example.com", slack_client),
        ),
        container.clock,
    )
    assert (await relay.dispatch_due()).sent == 1
    message = posted[0]
    assert message["channel"] == "C0123ABCDEF"
    actions = next(b for b in message["blocks"] if b["type"] == "actions")
    return target_id, message, actions


def click(action: dict[str, Any], user: str, message: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "block_actions",
        "user": {"id": user, "name": "alex"},
        "trigger_id": "trigger-1",
        "response_url": "https://hooks.slack.com/actions/T1/1/abc",
        "actions": [{"action_id": action["action_id"], "value": action["value"]}],
        "message": {"text": message["text"], "blocks": message["blocks"]},
    }


def submit(view: dict[str, Any], user: str, note: str) -> dict[str, Any]:
    return {
        "type": "view_submission",
        "user": {"id": user, "name": "alex"},
        "view": {
            "callback_id": view["callback_id"],
            "private_metadata": view["private_metadata"],
            "state": {"values": {"note": {"note_input": {"value": note}}}},
        },
    }


async def test_approve_from_slack(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org = await make_org("Acme")
    target_id, message, actions = await setup(client, container, org)
    fake = FakeSlack({"U_OWNER": "owner@acme.test"})
    monkeypatch.setattr(container.slack_approvals, "_slack", fake)
    url = f"/integrations/slack/{target_id}/interactions"

    approve = actions["elements"][0]
    body, headers = signed(click(approve, "U_OWNER", message))
    opened = await client.post(url, content=body, headers=headers)
    assert opened.status_code == 200
    method, sent = fake.calls[0]
    assert method == "views.open" and sent["trigger_id"] == "trigger-1"
    view = sent["view"]
    assert "Candidate Screener" in json.dumps(view)

    body, headers = signed(submit(view, "U_OWNER", "   "))
    empty = await client.post(url, content=body, headers=headers)
    assert empty.json()["response_action"] == "errors"

    body, headers = signed(submit(view, "U_OWNER", "Matches Annex III point 4."))
    done = await client.post(url, content=body, headers=headers)
    assert done.status_code == 200 and not done.content

    ids = json.loads(approve["value"])
    system = (await client.get(f"/systems/{ids['system_id']}", headers=org.owner_headers)).json()
    assert system["state"] == "approved"
    assessments = (
        await client.get(f"/systems/{ids['system_id']}/assessments", headers=org.owner_headers)
    ).json()
    assert assessments[0]["decision_note"] == "Matches Annex III point 4."
    update = fake.responses[-1]
    assert update["replace_original"] is True
    assert "Approved by alex" in json.dumps(update["blocks"])
    assert not any(b["type"] == "actions" for b in update["blocks"])

    body, headers = signed(click(approve, "U_OWNER", message))
    await client.post(url, content=body, headers=headers)
    assert "already been decided" in fake.responses[-1]["text"]


async def test_slack_requests_are_verified_and_reviewers_checked(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org = await make_org("Acme")
    await make_user(org, Role.ENGINEER)
    target_id, message, actions = await setup(client, container, org)
    engineer_email = next(
        u["email"]
        for u in (await client.get("/users", headers=org.owner_headers)).json()
        if u["role"] == "engineer"
    )
    fake = FakeSlack({"U_ENG": engineer_email})
    monkeypatch.setattr(container.slack_approvals, "_slack", fake)
    url = f"/integrations/slack/{target_id}/interactions"
    approve = actions["elements"][0]

    body, headers = signed(click(approve, "U_ENG", message), secret="wrong")
    assert (await client.post(url, content=body, headers=headers)).status_code == 401

    body, stale = signed(click(approve, "U_ENG", message))
    stale["X-Slack-Request-Timestamp"] = str(int(time.time()) - 600)
    assert (await client.post(url, content=body, headers=stale)).status_code == 401

    body, headers = signed(click(approve, "U_ENG", message))
    unknown = "/integrations/slack/00000000-0000-0000-0000-000000000000/interactions"
    assert (await client.post(unknown, content=body, headers=headers)).status_code == 404

    assert (await client.post(url, content=body, headers=headers)).status_code == 200
    assert not fake.calls
    assert "can approve classifications" in fake.responses[0]["text"]

    body, headers = signed(click(approve, "U_STRANGER", message))
    await client.post(url, content=body, headers=headers)
    assert len(fake.responses) == 2 and not fake.calls
