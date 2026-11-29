import json
from typing import Any
from urllib.parse import urlsplit

import httpx

from annexa.notifications.application.outbox import NotificationSender, PermanentDeliveryError
from annexa.notifications.domain.outbox import OutboxMessage
from annexa.notifications.domain.slack import message_blocks
from annexa.notifications.infrastructure.senders import summarise
from annexa.shared.application.secrets import SecretCipher

SLACK_API = "https://slack.com/api"
PERMANENT_ERRORS = frozenset(
    {
        "invalid_auth",
        "not_authed",
        "account_inactive",
        "token_revoked",
        "channel_not_found",
        "not_in_channel",
        "is_archived",
        "missing_scope",
        "invalid_blocks",
    }
)


class SlackApiError(Exception):
    def __init__(self, error: str) -> None:
        super().__init__(error)
        self.error = error


class SlackClient:
    def __init__(
        self, *, timeout_seconds: float = 5.0, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._timeout = httpx.Timeout(timeout_seconds)
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self._timeout,
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        )

    async def call(self, token: str, method: str, body: dict[str, Any]) -> dict[str, Any]:
        async with self._client() as client:
            response = await client.post(
                f"{SLACK_API}/{method}",
                json=body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
            )
        if response.status_code == 429 or response.status_code >= 500:
            raise SlackApiError(f"http_{response.status_code}")
        data: dict[str, Any] = response.json()
        if not data.get("ok"):
            raise SlackApiError(str(data.get("error", "unknown_error")))
        return data

    async def user_email(self, token: str, user_id: str) -> str | None:
        async with self._client() as client:
            response = await client.post(
                f"{SLACK_API}/users.info",
                data={"user": user_id},
                headers={"Authorization": f"Bearer {token}"},
            )
        data = response.json() if response.status_code == 200 else {}
        if not data.get("ok"):
            return None
        email = ((data.get("user") or {}).get("profile") or {}).get("email")
        return str(email).lower() if email else None

    async def respond(self, response_url: str, body: dict[str, Any]) -> None:
        host = (urlsplit(response_url).hostname or "").lower()
        if not response_url.startswith("https://") or not (
            host == "slack.com" or host.endswith(".slack.com")
        ):
            return
        async with self._client() as client:
            await client.post(response_url, json=body)


class SlackAppSender(NotificationSender):
    def __init__(self, cipher: SecretCipher, public_url: str, client: SlackClient) -> None:
        self._cipher = cipher
        self._public_url = public_url.rstrip("/")
        self._client = client

    async def send(self, message: OutboxMessage) -> None:
        if not message.credentials:
            raise PermanentDeliveryError("The Slack target has no credentials.")
        try:
            secrets = json.loads(self._cipher.decrypt(message.credentials))
        except ValueError as exc:
            raise PermanentDeliveryError("The Slack credentials can't be decrypted.") from exc
        summary = summarise(message)
        system_id = message.payload.get("system_id")
        link = f"{self._public_url}/console/systems/{system_id}" if system_id else None
        try:
            await self._client.call(
                str(secrets["bot_token"]),
                "chat.postMessage",
                {
                    "channel": message.recipient,
                    "text": summary,
                    "blocks": message_blocks(summary, message.payload, link),
                    "unfurl_links": False,
                },
            )
        except SlackApiError as exc:
            if exc.error in PERMANENT_ERRORS:
                raise PermanentDeliveryError(f"Slack refused the message: {exc.error}") from exc
            raise
