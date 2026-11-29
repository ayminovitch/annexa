import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any

import anyio
import httpx

from annexa.notifications.application.outbox import (
    NotificationSender,
    PermanentDeliveryError,
)
from annexa.notifications.domain.outbox import (
    TICKET_CHANNELS,
    NotificationChannel,
    OutboxMessage,
)
from annexa.shared.infrastructure.safe_http import (
    UnsafeDestinationError,
    post_json_safely,
)

EVENT_TITLES = {
    "auth.password_reset": "Reset your Annexa password",
    "assessment.requested": "AI Act assessment waiting for review",
    "assessment.rejected": "AI Act assessment sent back",
    "system.approved": "AI system approved",
    "system.retired": "AI system retired",
    "system.stale": "AI system needs re-review",
    "drift.detected": "AI components changed",
    "incident.opened": "Serious incident opened",
    "supplier.responded": "Supplier answered the AI questionnaire",
    "monitoring.alert": "Post-market monitoring alert",
    "regulation.changed": "An AI Act source changed",
}


def summarise(message: OutboxMessage) -> str:
    if message.event_type == "auth.password_reset":
        return (
            "Someone asked to reset the password for this Annexa account.\n"
            f"Open this link within 30 minutes to choose a new one: {message.payload['url']}\n"
            "If it wasn't you, ignore this e-mail."
        )
    title = EVENT_TITLES.get(message.event_type, message.event_type)
    if message.event_type == "regulation.changed":
        lines = [f"{title}: {message.payload.get('source')}", str(message.payload.get("url"))]
        lines += [f"+ {line}" for line in message.payload.get("added", [])]
        lines += [f"- {line}" for line in message.payload.get("removed", [])]
        return "\n".join(lines)
    name = message.payload.get("system_name")
    lines = [f"{title}: {name}" if name else title]
    for key in (
        "risk_tier",
        "proposed_tier",
        "repository",
        "pr_number",
        "severity",
        "report_due_at",
        "respondent",
        "missing",
        "alerts",
    ):
        if key in message.payload:
            lines.append(f"{key.replace('_', ' ')}: {message.payload[key]}")
    return "\n".join(lines)


def build_body(message: OutboxMessage) -> dict[str, Any]:
    if message.channel in (NotificationChannel.SLACK, NotificationChannel.TEAMS):
        return {"text": summarise(message)}
    return {
        "id": str(message.id),
        "event_type": message.event_type,
        "tenant_id": str(message.tenant_id),
        "created_at": message.created_at.isoformat(),
        "data": message.payload,
    }


class HttpNotificationSender(NotificationSender):
    def __init__(self, timeout_seconds: float = 5.0, user_agent: str = "Annexa") -> None:
        self._timeout = httpx.Timeout(timeout_seconds)
        self._user_agent = user_agent

    async def send(self, message: OutboxMessage) -> None:
        async with httpx.AsyncClient(
            timeout=self._timeout, follow_redirects=False, trust_env=False
        ) as client:
            try:
                response = await post_json_safely(
                    client,
                    message.recipient,
                    build_body(message),
                    headers={
                        "User-Agent": self._user_agent,
                        "Idempotency-Key": str(message.id),
                        "X-Annexa-Event": message.event_type,
                    },
                )
            except UnsafeDestinationError as exc:
                raise PermanentDeliveryError(str(exc)) from exc
        if 400 <= response.status_code < 500 and response.status_code not in (408, 429):
            raise PermanentDeliveryError(f"Destination rejected with {response.status_code}")
        response.raise_for_status()


@dataclass(frozen=True, kw_only=True)
class SmtpConfig:
    host: str
    port: int
    username: str | None
    password: str | None
    sender: str
    starttls: bool


class SmtpNotificationSender(NotificationSender):
    def __init__(self, config: SmtpConfig | None, timeout_seconds: float = 10.0) -> None:
        self._config = config
        self._timeout = timeout_seconds

    async def send(self, message: OutboxMessage) -> None:
        if self._config is None:
            raise PermanentDeliveryError("E-mail delivery is not configured (SMTP_HOST).")
        email = EmailMessage()
        email["From"] = self._config.sender
        email["To"] = message.recipient
        email["Subject"] = EVENT_TITLES.get(message.event_type, message.event_type)
        email["Message-ID"] = f"<{message.id}@annexa>"
        email.set_content(summarise(message))
        await anyio.to_thread.run_sync(self._deliver, email)

    def _deliver(self, email: EmailMessage) -> None:
        assert self._config is not None
        with smtplib.SMTP(self._config.host, self._config.port, timeout=self._timeout) as smtp:
            if self._config.starttls:
                smtp.starttls()
            if self._config.username and self._config.password:
                smtp.login(self._config.username, self._config.password)
            smtp.send_message(email)


class ChannelRouter(NotificationSender):
    def __init__(
        self,
        http: NotificationSender,
        email: NotificationSender,
        tickets: NotificationSender | None = None,
        slack_app: NotificationSender | None = None,
    ) -> None:
        self._http = http
        self._email = email
        self._tickets = tickets
        self._slack_app = slack_app

    async def send(self, message: OutboxMessage) -> None:
        if message.channel == NotificationChannel.EMAIL:
            await self._email.send(message)
        elif message.channel in TICKET_CHANNELS:
            if self._tickets is None:
                raise PermanentDeliveryError("Ticket delivery is not configured.")
            await self._tickets.send(message)
        elif message.channel == NotificationChannel.SLACK_APP:
            if self._slack_app is None:
                raise PermanentDeliveryError("Slack app delivery is not configured.")
            await self._slack_app.send(message)
        else:
            await self._http.send(message)
