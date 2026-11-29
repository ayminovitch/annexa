import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from annexa.shared.domain.ids import NotificationTargetId, OutboxId, TenantId

MAX_BACKOFF_SECONDS = 3600


class OutboxStatus(StrEnum):
    PENDING = "pending"
    IN_FLIGHT = "in_flight"
    SENT = "sent"
    FAILED = "failed"


class NotificationChannel(StrEnum):
    EMAIL = "email"
    SLACK = "slack"
    TEAMS = "teams"
    WEBHOOK = "webhook"
    GITHUB = "github"
    JIRA = "jira"
    LINEAR = "linear"
    SLACK_APP = "slack_app"


TICKET_CHANNELS = frozenset(
    {NotificationChannel.GITHUB, NotificationChannel.JIRA, NotificationChannel.LINEAR}
)


@dataclass(kw_only=True)
class NotificationTarget:
    id: NotificationTargetId
    tenant_id: TenantId
    channel: NotificationChannel
    destination: str
    event_types: frozenset[str]
    created_at: datetime
    active: bool = True
    options: dict[str, str] = field(default_factory=dict)
    credentials: str | None = None

    def wants(self, event_type: str) -> bool:
        return self.active and ("*" in self.event_types or event_type in self.event_types)


@dataclass(kw_only=True)
class OutboxMessage:
    id: OutboxId
    tenant_id: TenantId
    event_type: str
    channel: NotificationChannel
    recipient: str
    payload: dict[str, Any]
    next_attempt_at: datetime
    created_at: datetime
    status: OutboxStatus = OutboxStatus.PENDING
    attempts: int = 0
    max_attempts: int = 8
    locked_until: datetime | None = None
    sent_at: datetime | None = None
    last_error: str | None = None
    options: dict[str, str] = field(default_factory=dict)
    credentials: str | None = None
    rng: random.Random = field(default_factory=random.Random, repr=False, compare=False)

    def mark_sent(self, now: datetime) -> None:
        self.status = OutboxStatus.SENT
        self.sent_at = now
        self.locked_until = None
        self.last_error = None

    def record_failure(self, error: str, now: datetime, *, permanent: bool = False) -> None:
        self.attempts += 1
        self.last_error = error[:500]
        self.locked_until = None
        if permanent or self.attempts >= self.max_attempts:
            self.status = OutboxStatus.FAILED
            return
        self.status = OutboxStatus.PENDING
        ceiling = min(MAX_BACKOFF_SECONDS, 10 * (2**self.attempts))
        self.next_attempt_at = now + timedelta(seconds=self.rng.uniform(ceiling / 2, ceiling))
