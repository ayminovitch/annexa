import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    and_,
    delete,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.notifications.application.outbox import (
    NotificationTargetRepository,
    OutboxRepository,
)
from annexa.notifications.domain.outbox import (
    NotificationChannel,
    NotificationTarget,
    OutboxMessage,
    OutboxStatus,
)
from annexa.shared.domain.ids import NotificationTargetId, OutboxId, TenantId
from annexa.shared.infrastructure.database import Base, TenantScoped, values_enum


class OutboxMessageModel(Base):
    __tablename__ = "outbox_messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(100))
    channel: Mapped[NotificationChannel] = mapped_column(
        values_enum(NotificationChannel, "notification_channel")
    )
    recipient: Mapped[str] = mapped_column(String(500))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[OutboxStatus] = mapped_column(values_enum(OutboxStatus, "outbox_status"))
    attempts: Mapped[int] = mapped_column(Integer)
    max_attempts: Mapped[int] = mapped_column(Integer)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column()
    sent_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    options: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    credentials_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)


class NotificationTargetModel(Base):
    __tablename__ = "notification_targets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[NotificationChannel] = mapped_column(
        values_enum(NotificationChannel, "notification_channel")
    )
    destination: Mapped[str] = mapped_column(String(500))
    event_types: Mapped[list[str]] = mapped_column(ARRAY(String(100)))
    active: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column()
    options: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    credentials_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)


def _message(row: OutboxMessageModel) -> OutboxMessage:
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
        locked_until=row.locked_until,
        created_at=row.created_at,
        sent_at=row.sent_at,
        last_error=row.last_error,
        options=dict(row.options or {}),
        credentials=row.credentials_encrypted,
    )


def _target(r: NotificationTargetModel) -> NotificationTarget:
    return NotificationTarget(
        id=NotificationTargetId(r.id),
        tenant_id=TenantId(r.tenant_id),
        channel=r.channel,
        destination=r.destination,
        event_types=frozenset(r.event_types),
        active=r.active,
        created_at=r.created_at,
        options=dict(r.options or {}),
        credentials=r.credentials_encrypted,
    )


class SqlAlchemyOutboxRepository(OutboxRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, message: OutboxMessage) -> None:
        self._session.add(
            OutboxMessageModel(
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
                locked_until=message.locked_until,
                created_at=message.created_at,
                options=message.options,
                credentials_encrypted=message.credentials,
            )
        )
        await self._session.flush()

    async def enqueue_direct(
        self,
        *,
        tenant_id: TenantId,
        event_type: str,
        recipient: str,
        payload: dict[str, str],
    ) -> None:
        now = datetime.now(UTC)
        await self.add(
            OutboxMessage(
                id=OutboxId(uuid.uuid4()),
                tenant_id=tenant_id,
                event_type=event_type,
                channel=NotificationChannel.EMAIL,
                recipient=recipient,
                payload=dict(payload),
                next_attempt_at=now,
                created_at=now,
            )
        )

    async def claim_due(
        self, now: datetime, lease_until: datetime, limit: int
    ) -> list[OutboxMessage]:
        m = OutboxMessageModel
        due = (
            select(m.id)
            .where(
                or_(
                    and_(m.status == OutboxStatus.PENDING, m.next_attempt_at <= now),
                    and_(m.status == OutboxStatus.IN_FLIGHT, m.locked_until < now),
                )
            )
            .order_by(m.next_attempt_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        result = await self._session.execute(
            update(m)
            .where(m.id.in_(due))
            .values(status=OutboxStatus.IN_FLIGHT, locked_until=lease_until)
            .returning(m)
        )
        return [_message(row) for row in result.scalars()]

    async def save(self, message: OutboxMessage) -> None:
        await self._session.execute(
            update(OutboxMessageModel)
            .where(OutboxMessageModel.id == message.id)
            .values(
                status=message.status,
                attempts=message.attempts,
                next_attempt_at=message.next_attempt_at,
                locked_until=message.locked_until,
                sent_at=message.sent_at,
                last_error=message.last_error,
                payload=message.payload,
            )
        )


class SqlAlchemyNotificationTargetRepository(TenantScoped, NotificationTargetRepository):
    async def add(self, target: NotificationTarget) -> None:
        self._session.add(
            NotificationTargetModel(
                id=target.id,
                tenant_id=target.tenant_id,
                channel=target.channel,
                destination=target.destination,
                event_types=sorted(target.event_types),
                active=target.active,
                created_at=target.created_at,
                options=target.options,
                credentials_encrypted=target.credentials,
            )
        )
        await self._session.flush()

    async def get(self, target_id: NotificationTargetId) -> NotificationTarget | None:
        result = await self._session.execute(
            self._scope(
                select(NotificationTargetModel).where(NotificationTargetModel.id == target_id),
                NotificationTargetModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _target(row) if row is not None else None

    async def list_all(self) -> list[NotificationTarget]:
        result = await self._session.execute(
            self._scope(
                select(NotificationTargetModel).order_by(NotificationTargetModel.created_at),
                NotificationTargetModel.tenant_id,
            )
        )
        return [_target(r) for r in result.scalars()]

    async def delete(self, target_id: NotificationTargetId) -> bool:
        result = await self._session.execute(
            self._scope(
                delete(NotificationTargetModel).where(NotificationTargetModel.id == target_id),
                NotificationTargetModel.tenant_id,
            ).returning(NotificationTargetModel.id)
        )
        return result.first() is not None
