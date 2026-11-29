import base64
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from annexa.notifications.application.outbox import (
    PermanentDeliveryError,
    validate_destination,
    validate_options,
    validate_secrets,
)
from annexa.notifications.domain.outbox import NotificationChannel, OutboxMessage
from annexa.notifications.infrastructure.tickets import TicketSender, build_ticket
from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import OutboxId, TenantId, generate_uuid

NOW = datetime(2026, 11, 29, tzinfo=UTC)


class PlainCipher:
    def encrypt(self, plaintext: str) -> str:
        return "enc:" + plaintext

    def decrypt(self, token: str) -> str:
        if not token.startswith("enc:"):
            raise ValueError("bad")
        return token[4:]


def message(channel: NotificationChannel, recipient: str, **kwargs: Any) -> OutboxMessage:
    return OutboxMessage(
        id=OutboxId(generate_uuid()),
        tenant_id=TenantId(generate_uuid()),
        event_type="assessment.requested",
        channel=channel,
        recipient=recipient,
        payload={
            "system_id": "s-1",
            "system_name": "Candidate Screener",
            "proposed_tier": "high_risk",
        },
        next_attempt_at=NOW,
        created_at=NOW,
        **kwargs,
    )


class Recorder:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    async def __call__(
        self, client: httpx.AsyncClient, url: str, body: dict[str, Any], headers: dict[str, str]
    ) -> httpx.Response:
        self.calls.append((url, body, headers))
        return self.response


def sender(recorder: Recorder) -> TicketSender:
    return TicketSender(PlainCipher(), "https://annexa.example.com/", post=recorder)


def test_ticket_text_links_back_to_annexa() -> None:
    ticket = build_ticket(message(NotificationChannel.GITHUB, "acme/app"), "https://a.example/")
    assert ticket.title == "[Annexa] AI Act assessment waiting for review: Candidate Screener"
    assert "https://a.example/console/systems/s-1" in ticket.body
    assert "proposed tier: high_risk" in ticket.body


async def test_github_issue() -> None:
    recorder = Recorder(httpx.Response(201, json={"number": 7}))
    await sender(recorder).send(
        message(
            NotificationChannel.GITHUB,
            "acme/app",
            credentials='enc:{"token": "ghp_x"}',
            options={"labels": "annexa, compliance"},
        )
    )
    url, body, headers = recorder.calls[0]
    assert url == "https://api.github.com/repos/acme/app/issues"
    assert body["labels"] == ["annexa", "compliance"]
    assert headers["Authorization"] == "Bearer ghp_x"


async def test_jira_issue() -> None:
    recorder = Recorder(httpx.Response(201, json={"key": "COMP-1"}))
    await sender(recorder).send(
        message(
            NotificationChannel.JIRA,
            "https://acme.atlassian.net",
            credentials='enc:{"token": "t0k"}',
            options={"email": "ops@acme.test", "project": "COMP", "issue_type": "Task"},
        )
    )
    url, body, headers = recorder.calls[0]
    assert url == "https://acme.atlassian.net/rest/api/2/issue"
    assert body["fields"]["project"] == {"key": "COMP"}
    assert body["fields"]["issuetype"] == {"name": "Task"}
    assert base64.b64decode(headers["Authorization"].split()[1]) == b"ops@acme.test:t0k"


async def test_linear_issue_and_graphql_errors() -> None:
    ok = Recorder(httpx.Response(200, json={"data": {"issueCreate": {"success": True}}}))
    await sender(ok).send(
        message(NotificationChannel.LINEAR, "team-1", credentials='enc:{"api_key": "lin_x"}')
    )
    url, body, headers = ok.calls[0]
    assert url == "https://api.linear.app/graphql"
    assert body["variables"]["input"]["teamId"] == "team-1"
    assert headers["Authorization"] == "lin_x"

    failing = Recorder(httpx.Response(200, json={"errors": [{"message": "bad team"}]}))
    with pytest.raises(PermanentDeliveryError, match="Linear"):
        await sender(failing).send(
            message(NotificationChannel.LINEAR, "team-1", credentials='enc:{"api_key": "x"}')
        )


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, PermanentDeliveryError), (404, PermanentDeliveryError), (503, RuntimeError)],
)
async def test_failures(status: int, error: type[Exception]) -> None:
    recorder = Recorder(httpx.Response(status))
    with pytest.raises(error):
        await sender(recorder).send(
            message(NotificationChannel.GITHUB, "acme/app", credentials='enc:{"token": "x"}')
        )


async def test_missing_or_unreadable_credentials_are_permanent() -> None:
    recorder = Recorder(httpx.Response(201))
    with pytest.raises(PermanentDeliveryError, match="no credentials"):
        await sender(recorder).send(message(NotificationChannel.GITHUB, "acme/app"))
    with pytest.raises(PermanentDeliveryError, match="decrypted"):
        await sender(recorder).send(
            message(NotificationChannel.GITHUB, "acme/app", credentials="garbage")
        )
    assert not recorder.calls


def test_validation() -> None:
    assert validate_destination(NotificationChannel.GITHUB, " acme/app ") == "acme/app"
    assert (
        validate_destination(NotificationChannel.JIRA, "https://acme.atlassian.net/")
        == "https://acme.atlassian.net"
    )
    with pytest.raises(InvalidInputError):
        validate_destination(NotificationChannel.GITHUB, "not a repo")
    with pytest.raises(InvalidInputError):
        validate_destination(NotificationChannel.JIRA, "http://acme.atlassian.net")
    assert validate_options(NotificationChannel.JIRA, {"email": "a@b.co", "project": "COMP"}) == {
        "email": "a@b.co",
        "project": "COMP",
        "issue_type": "Task",
    }
    with pytest.raises(InvalidInputError, match="project key"):
        validate_options(NotificationChannel.JIRA, {"email": "a@b.co", "project": "comp"})
    with pytest.raises(InvalidInputError, match="Unknown options"):
        validate_options(NotificationChannel.SLACK, {"x": "y"})
    with pytest.raises(InvalidInputError, match="need: token"):
        validate_secrets(NotificationChannel.GITHUB, {})
    with pytest.raises(InvalidInputError, match="don't take secrets"):
        validate_secrets(NotificationChannel.WEBHOOK, {"token": "x"})
    assert json.dumps(validate_secrets(NotificationChannel.LINEAR, {"api_key": " k "})) == (
        '{"api_key": "k"}'
    )
