import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from annexa.notifications.application.outbox import PermanentDeliveryError
from annexa.notifications.domain.outbox import NotificationChannel, OutboxMessage
from annexa.notifications.domain.slack import (
    decided_blocks,
    decision_view,
    message_blocks,
    verify_signature,
)
from annexa.notifications.infrastructure.slack_app import SlackApiError, SlackAppSender, SlackClient
from annexa.shared.domain.ids import OutboxId, TenantId, generate_uuid

NOW = datetime(2026, 11, 29, tzinfo=UTC)


def test_signature() -> None:
    body = b"payload=%7B%7D"
    ts = "1700000000"
    good = "v0=" + hmac.new(b"s", b"v0:" + ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    assert verify_signature("s", ts, body, good, 1700000100)
    assert not verify_signature("s", ts, body, good, 1700000400)
    assert not verify_signature("other", ts, body, good, 1700000100)
    assert not verify_signature("s", "nan", body, good, 1700000100)


def test_blocks() -> None:
    payload = {"system_id": "s", "assessment_id": "a", "proposed_tier": "high_risk"}
    blocks = message_blocks(
        "Review waiting: <Bot>\nproposed tier: high_risk", payload, "https://x/s"
    )
    assert blocks[0]["text"]["text"] == "*<https://x/s|Review waiting: &lt;Bot&gt;>*"
    assert blocks[-1]["type"] == "actions"
    assert json.loads(blocks[-1]["elements"][0]["value"]) == {
        "assessment_id": "a",
        "system_id": "s",
    }
    assert all(b["type"] != "actions" for b in message_blocks("x", {"system_id": "s"}, None))
    done = decided_blocks(blocks, approve=False, reviewer="sam", note="Needs <more>")
    assert done[-1]["elements"][0]["text"] == "Sent back by sam: Needs &lt;more&gt;"
    view = decision_view(
        approve=True, system_name="A", proposed_tier="high_risk", metadata={"k": 1}
    )
    assert view["private_metadata"] == '{"k": 1}' and len(view["title"]["text"]) <= 24


class PlainCipher:
    def encrypt(self, plaintext: str) -> str:
        return plaintext

    def decrypt(self, token: str) -> str:
        return token


def message(**kwargs: Any) -> OutboxMessage:
    return OutboxMessage(
        id=OutboxId(generate_uuid()),
        tenant_id=TenantId(generate_uuid()),
        event_type="incident.opened",
        channel=NotificationChannel.SLACK_APP,
        recipient="C0123ABCDEF",
        payload={"system_id": "s-1", "system_name": "Ava", "severity": "high"},
        next_attempt_at=NOW,
        created_at=NOW,
        **kwargs,
    )


def sender(handler: Any) -> SlackAppSender:
    return SlackAppSender(
        PlainCipher(),
        "https://annexa.example.com/",
        SlackClient(transport=httpx.MockTransport(handler)),
    )


async def test_sender_posts_with_the_bot_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    await sender(handler).send(
        message(credentials='{"bot_token": "xoxb-1", "signing_secret": "s"}')
    )
    assert seen[0].url == "https://slack.com/api/chat.postMessage"
    assert seen[0].headers["Authorization"] == "Bearer xoxb-1"
    body = json.loads(seen[0].content)
    assert "https://annexa.example.com/console/systems/s-1" in json.dumps(body["blocks"])


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (
            httpx.Response(200, json={"ok": False, "error": "channel_not_found"}),
            PermanentDeliveryError,
        ),
        (httpx.Response(200, json={"ok": False, "error": "ratelimited"}), SlackApiError),
        (httpx.Response(503), SlackApiError),
    ],
)
async def test_sender_errors(response: httpx.Response, error: type[Exception]) -> None:
    with pytest.raises(error):
        await sender(lambda request: response).send(
            message(credentials='{"bot_token": "x", "signing_secret": "s"}')
        )
    with pytest.raises(PermanentDeliveryError):
        await sender(lambda request: response).send(message())


async def test_client_only_answers_slack_response_urls() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"ok": True})

    client = SlackClient(transport=httpx.MockTransport(handler))
    await client.respond("https://evil.example.com/hook", {"text": "x"})
    await client.respond("https://hooks.slack.com/actions/1", {"text": "x"})
    assert seen == ["https://hooks.slack.com/actions/1"]
    assert await client.user_email("t", "U1") is None
