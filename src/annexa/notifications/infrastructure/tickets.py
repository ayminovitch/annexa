import base64
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from annexa.notifications.application.outbox import NotificationSender, PermanentDeliveryError
from annexa.notifications.domain.outbox import NotificationChannel, OutboxMessage
from annexa.notifications.infrastructure.senders import EVENT_TITLES, summarise
from annexa.shared.application.secrets import SecretCipher
from annexa.shared.infrastructure.safe_http import UnsafeDestinationError, post_json_safely

GITHUB_API = "https://api.github.com"
LINEAR_API = "https://api.linear.app/graphql"
LINEAR_MUTATION = (
    "mutation IssueCreate($input: IssueCreateInput!) "
    "{ issueCreate(input: $input) { success issue { identifier url } } }"
)

Post = Callable[[httpx.AsyncClient, str, dict[str, Any], dict[str, str]], Awaitable[httpx.Response]]


async def _post_safely(
    client: httpx.AsyncClient, url: str, body: dict[str, Any], headers: dict[str, str]
) -> httpx.Response:
    return await post_json_safely(client, url, body, headers=headers)


@dataclass(frozen=True, kw_only=True)
class Ticket:
    title: str
    body: str


def build_ticket(message: OutboxMessage, public_url: str) -> Ticket:
    title = EVENT_TITLES.get(message.event_type, message.event_type)
    name = message.payload.get("system_name") or message.payload.get("source")
    lines = [summarise(message), ""]
    system_id = message.payload.get("system_id")
    if system_id:
        lines.append(f"Open in Annexa: {public_url.rstrip('/')}/console/systems/{system_id}")
    elif message.event_type == "regulation.changed":
        lines.append(f"Regulation watch: {public_url.rstrip('/')}/console/regulation-watch")
    lines.append("")
    lines.append(f"Created by Annexa for the {message.event_type} event ({message.id}).")
    return Ticket(
        title=f"[Annexa] {title}: {name}" if name else f"[Annexa] {title}", body="\n".join(lines)
    )


class TicketSender(NotificationSender):
    def __init__(
        self,
        cipher: SecretCipher,
        public_url: str,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
        post: Post = _post_safely,
    ) -> None:
        self._cipher = cipher
        self._public_url = public_url
        self._timeout = httpx.Timeout(timeout_seconds)
        self._transport = transport
        self._post = post

    def _secrets(self, message: OutboxMessage) -> dict[str, str]:
        if not message.credentials:
            raise PermanentDeliveryError("The target has no credentials.")
        try:
            data = json.loads(self._cipher.decrypt(message.credentials))
        except ValueError as exc:
            raise PermanentDeliveryError("The target's credentials can't be decrypted.") from exc
        return {str(k): str(v) for k, v in data.items()}

    async def send(self, message: OutboxMessage) -> None:
        secrets = self._secrets(message)
        ticket = build_ticket(message, self._public_url)
        if message.channel == NotificationChannel.GITHUB:
            url = f"{GITHUB_API}/repos/{message.recipient}/issues"
            labels = [
                label.strip()
                for label in message.options.get("labels", "annexa").split(",")
                if label.strip()
            ]
            body: dict[str, Any] = {"title": ticket.title, "body": ticket.body, "labels": labels}
            headers = {
                "Authorization": f"Bearer {secrets['token']}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
        elif message.channel == NotificationChannel.JIRA:
            url = f"{message.recipient}/rest/api/2/issue"
            body = {
                "fields": {
                    "project": {"key": message.options["project"]},
                    "issuetype": {"name": message.options.get("issue_type", "Task")},
                    "summary": ticket.title[:250],
                    "description": ticket.body,
                    "labels": ["annexa"],
                }
            }
            basic = base64.b64encode(
                f"{message.options['email']}:{secrets['token']}".encode()
            ).decode()
            headers = {"Authorization": f"Basic {basic}", "Accept": "application/json"}
        elif message.channel == NotificationChannel.LINEAR:
            url = LINEAR_API
            body = {
                "query": LINEAR_MUTATION,
                "variables": {
                    "input": {
                        "teamId": message.recipient,
                        "title": ticket.title,
                        "description": ticket.body,
                    }
                },
            }
            headers = {"Authorization": secrets["api_key"]}
        else:
            raise PermanentDeliveryError(f"{message.channel.value} is not a ticket channel.")
        headers = {"User-Agent": "Annexa", "Content-Type": "application/json", **headers}
        async with httpx.AsyncClient(
            timeout=self._timeout,
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        ) as client:
            try:
                response = await self._post(client, url, body, headers)
            except UnsafeDestinationError as exc:
                raise PermanentDeliveryError(str(exc)) from exc
        if 400 <= response.status_code < 500 and response.status_code not in (408, 429):
            raise PermanentDeliveryError(
                f"{message.channel.value} rejected the ticket with {response.status_code}"
            )
        if response.status_code >= 400:
            raise RuntimeError(
                f"{message.channel.value} answered {response.status_code}; retrying later"
            )
        if message.channel == NotificationChannel.LINEAR:
            result = response.json()
            created = ((result.get("data") or {}).get("issueCreate") or {}).get("success")
            if result.get("errors") or not created:
                raise PermanentDeliveryError("Linear didn't create the issue.")
