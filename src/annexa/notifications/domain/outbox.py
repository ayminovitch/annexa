from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from annexa.shared.domain.ids import OutboxId, TenantId


class OutboxStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class NotificationChannel(StrEnum):
    EMAIL = "email"
    SLACK = "slack"
    TEAMS = "teams"


@dataclass(kw_only=True)
class OutboxMessage:
    id: OutboxId
    tenant_id: TenantId
    event_type: str
    channel: NotificationChannel
    recipient: str
    payload: dict[str, Any]
    status: OutboxStatus = OutboxStatus.PENDING
    attempts: int = 0
    max_attempts: int = 5
    next_attempt_at: datetime
    created_at: datetime
    sent_at: datetime | None = None
    last_error: str | None = None

    def mark_sent(self, now: datetime) -> None:
        self.status = OutboxStatus.SENT
        self.sent_at = now
        self.last_error = None

    def record_failure(self, error: str, now: datetime) -> None:
        self.attempts += 1
        self.last_error = error[:500]
        if self.attempts >= self.max_attempts:
            self.status = OutboxStatus.FAILED
            return

        backoff_seconds = (2**self.attempts) * 10
        self.next_attempt_at = now + timedelta(seconds=backoff_seconds)
