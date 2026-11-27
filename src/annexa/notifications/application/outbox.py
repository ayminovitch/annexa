from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from annexa.notifications.domain.outbox import (
    NotificationChannel,
    OutboxMessage,
)
from annexa.shared.domain.ids import OutboxId, TenantId, generate_uuid
from annexa.shared.domain.time import Clock


class OutboxRepository(Protocol):
    async def add(self, message: OutboxMessage) -> None: ...

    async def claim_pending(
        self, now: datetime, limit: int = 50
    ) -> list[OutboxMessage]: ...

    async def save(self, message: OutboxMessage) -> None: ...


class NotificationSender(Protocol):
    async def send(self, message: OutboxMessage) -> None: ...


@dataclass(frozen=True, kw_only=True)
class DispatchSummary:
    claimed: int
    sent: int
    retried: int
    failed: int


class OutboxRelayService:
    def __init__(
        self,
        repo: OutboxRepository,
        sender: NotificationSender,
        clock: Clock,
    ) -> None:
        self._repo = repo
        self._sender = sender
        self._clock = clock

    async def enqueue(
        self,
        *,
        tenant_id: TenantId,
        event_type: str,
        channel: NotificationChannel,
        recipient: str,
        payload: dict[str, Any],
        max_attempts: int = 5,
    ) -> OutboxMessage:
        now = self._clock.now()
        message = OutboxMessage(
            id=OutboxId(generate_uuid()),
            tenant_id=tenant_id,
            event_type=event_type,
            channel=channel,
            recipient=recipient,
            payload=payload,
            max_attempts=max_attempts,
            next_attempt_at=now,
            created_at=now,
        )
        await self._repo.add(message)
        return message

    async def dispatch_pending(self, limit: int = 50) -> DispatchSummary:
        now = self._clock.now()
        messages = await self._repo.claim_pending(now=now, limit=limit)
        sent = 0
        retried = 0
        failed = 0

        for msg in messages:
            try:
                await self._sender.send(msg)
            except Exception as exc:
                msg.record_failure(str(exc), now)
                await self._repo.save(msg)
                if msg.status.value == "failed":
                    failed += 1
                else:
                    retried += 1
            else:
                msg.mark_sent(now)
                await self._repo.save(msg)
                sent += 1

        return DispatchSummary(
            claimed=len(messages),
            sent=sent,
            retried=retried,
            failed=failed,
        )
