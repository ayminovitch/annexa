import uuid
from datetime import UTC, datetime, timedelta

import pytest

from annexa.notifications.application.outbox import (
    NotificationSender,
    OutboxRelayService,
)
from annexa.notifications.domain.outbox import (
    NotificationChannel,
    OutboxMessage,
    OutboxStatus,
)
from annexa.shared.domain.ids import TenantId


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class InMemoryOutboxRepository:
    def __init__(self) -> None:
        self.messages: dict[uuid.UUID, OutboxMessage] = {}

    async def add(self, message: OutboxMessage) -> None:
        self.messages[message.id] = message

    async def claim_pending(
        self, now: datetime, limit: int = 50
    ) -> list[OutboxMessage]:
        due = [
            msg
            for msg in self.messages.values()
            if msg.status == OutboxStatus.PENDING and msg.next_attempt_at <= now
        ]
        return due[:limit]

    async def save(self, message: OutboxMessage) -> None:
        self.messages[message.id] = message


class FakeNotificationSender(NotificationSender):
    def __init__(self, *, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.delivered: list[OutboxMessage] = []

    async def send(self, message: OutboxMessage) -> None:
        if self.should_fail:
            raise TimeoutError("Slack webhook timed out")
        self.delivered.append(message)


@pytest.mark.asyncio
async def test_outbox_relay_sends_pending_message() -> None:
    repo = InMemoryOutboxRepository()
    sender = FakeNotificationSender()
    clock = FakeClock(datetime(2026, 11, 27, 9, 0, 0, tzinfo=UTC))
    relay = OutboxRelayService(repo=repo, sender=sender, clock=clock)

    msg = await relay.enqueue(
        tenant_id=TenantId(uuid.uuid4()),
        event_type="drift.detected",
        channel=NotificationChannel.SLACK,
        recipient="https://hooks.slack.com/services/T00/B00/XXX",
        payload={"system": "HR Screener", "pr": 42},
    )

    summary = await relay.dispatch_pending()

    assert summary.claimed == 1
    assert summary.sent == 1
    assert summary.retried == 0
    assert summary.failed == 0
    assert len(sender.delivered) == 1
    assert repo.messages[msg.id].status == OutboxStatus.SENT
    assert repo.messages[msg.id].sent_at == clock.current


@pytest.mark.asyncio
async def test_outbox_retries_with_backoff_then_dead_letters() -> None:
    repo = InMemoryOutboxRepository()
    sender = FakeNotificationSender(should_fail=True)
    clock = FakeClock(datetime(2026, 11, 27, 9, 0, 0, tzinfo=UTC))
    relay = OutboxRelayService(repo=repo, sender=sender, clock=clock)

    msg = await relay.enqueue(
        tenant_id=TenantId(uuid.uuid4()),
        event_type="obligation.due",
        channel=NotificationChannel.EMAIL,
        recipient="dpo@company.eu",
        payload={"article": "Article 17"},
        max_attempts=2,
    )

    first = await relay.dispatch_pending()
    assert first.retried == 1
    assert first.failed == 0
    assert repo.messages[msg.id].status == OutboxStatus.PENDING
    assert repo.messages[msg.id].next_attempt_at == clock.current + timedelta(
        seconds=20
    )

    # Not due yet 10 seconds later
    clock.current += timedelta(seconds=10)
    early = await relay.dispatch_pending()
    assert early.claimed == 0

    # Due after 20 seconds: second failure hits max_attempts=2 -> FAILED
    clock.current += timedelta(seconds=15)
    second = await relay.dispatch_pending()
    assert second.failed == 1
    assert repo.messages[msg.id].status == OutboxStatus.FAILED
    assert repo.messages[msg.id].last_error == "Slack webhook timed out"
