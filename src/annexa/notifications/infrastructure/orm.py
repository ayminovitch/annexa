import ipaddress
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import httpx
import structlog
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.notifications.application.outbox import (
    NotificationSender,
    OutboxRepository,
)
from annexa.notifications.domain.outbox import (
    NotificationChannel,
    OutboxMessage,
    OutboxStatus,
)
from annexa.shared.domain.ids import OutboxId, TenantId
from annexa.shared.infrastructure.database import Base

logger = structlog.get_logger()


class OutboxMessageModel(Base):
    __tablename__ = "outbox_messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    channel: Mapped[NotificationChannel] = mapped_column(nullable=False)
    recipient: Mapped[str] = mapped_column(String(500), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[OutboxStatus] = mapped_column(nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


def _to_domain(row: OutboxMessageModel) -> OutboxMessage:
    return OutboxMessage(
        id=OutboxId(row.id),
        tenant_id=TenantId(row.tenant_id),
        event_type=row.event_type,
        channel=row.channel,
        recipient=row.recipient,
        payload=row.payload,
        status=row.status,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        next_attempt_at=row.next_attempt_at,
        created_at=row.created_at,
        sent_at=row.sent_at,
        last_error=row.last_error,
    )


class SqlAlchemyOutboxRepository(OutboxRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, message: OutboxMessage) -> None:
        row = OutboxMessageModel(
            id=message.id,
            tenant_id=message.tenant_id,
            event_type=message.event_type,
            channel=message.channel,
            recipient=message.recipient,
            payload=message.payload,
            status=message.status,
            attempts=message.attempts,
            max_attempts=message.max_attempts,
            next_attempt_at=message.next_attempt_at,
            created_at=message.created_at,
            sent_at=message.sent_at,
            last_error=message.last_error,
        )
        self._session.add(row)
        await self._session.flush()

    async def claim_pending(
        self, now: datetime, limit: int = 50
    ) -> list[OutboxMessage]:
        stmt = (
            select(OutboxMessageModel)
            .where(
                OutboxMessageModel.status == OutboxStatus.PENDING,
                OutboxMessageModel.next_attempt_at <= now,
            )
            .order_by(OutboxMessageModel.next_attempt_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(row) for row in result.scalars().all()]

    async def save(self, message: OutboxMessage) -> None:
        row = await self._session.get(OutboxMessageModel, message.id)
        if row is None:
            return
        row.status = message.status
        row.attempts = message.attempts
        row.next_attempt_at = message.next_attempt_at
        row.sent_at = message.sent_at
        row.last_error = message.last_error
        await self._session.flush()


def validate_webhook_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError(f"Webhook URL must use HTTPS: {url}")

    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith((".local", ".internal")):
        raise ValueError(f"Blocked internal webhook host: {host}")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise ValueError(f"Blocked non-public webhook IP: {host}")


class HttpNotificationSender(NotificationSender):
    def __init__(self, timeout_seconds: float = 5.0) -> None:
        self._timeout = timeout_seconds

    async def send(self, message: OutboxMessage) -> None:
        if message.channel == NotificationChannel.EMAIL:
            logger.info(
                "email_notification_dispatched",
                tenant_id=str(message.tenant_id),
                event_type=message.event_type,
                recipient=message.recipient,
            )
            return

        validate_webhook_url(message.recipient)
        body = {
            "event_type": message.event_type,
            "tenant_id": str(message.tenant_id),
            "payload": message.payload,
        }
        async with httpx.AsyncClient(
            timeout=self._timeout, follow_redirects=False
        ) as client:
            response = await client.post(message.recipient, json=body)
            response.raise_for_status()
