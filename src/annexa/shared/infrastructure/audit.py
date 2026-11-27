import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Index, String, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.shared.application.audit import AuditEvent, AuditLog, AuditRecord
from annexa.shared.application.request_context import current_request_meta
from annexa.shared.domain.actor import Actor
from annexa.shared.domain.time import Clock
from annexa.shared.infrastructure.database import Base, TenantScoped


class AuditEventModel(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_tenant_time", "tenant_id", "occurred_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column()
    occurred_at: Mapped[datetime] = mapped_column()
    actor_type: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str] = mapped_column(String(50))
    target_id: Mapped[str] = mapped_column(String(100))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SqlAlchemyAuditLog(TenantScoped, AuditLog):
    def __init__(self, session: AsyncSession, tenant_id: Any | None, clock: Clock) -> None:
        super().__init__(session, tenant_id)
        self._clock = clock

    async def record(self, event: AuditEvent) -> None:
        meta = current_request_meta()
        self._session.add(
            AuditEventModel(
                id=uuid.uuid4(),
                tenant_id=event.tenant_id,
                occurred_at=self._clock.now(),
                actor_type=event.actor.kind,
                actor_id=event.actor.id,
                action=event.action,
                target_type=event.target_type,
                target_id=event.target_id,
                details=event.details,
                ip=meta.ip,
                request_id=meta.request_id,
            )
        )
        await self._session.flush()

    async def list_page(
        self,
        *,
        before: datetime | None,
        limit: int,
        action_prefix: str | None = None,
        target_id: str | None = None,
    ) -> list[AuditRecord]:
        m = AuditEventModel
        stmt = self._scope(select(m), m.tenant_id).order_by(m.occurred_at.desc(), m.id.desc())
        if before is not None:
            stmt = stmt.where(m.occurred_at < before)
        if action_prefix:
            stmt = stmt.where(m.action.startswith(action_prefix))
        if target_id:
            stmt = stmt.where(m.target_id == target_id)
        result = await self._session.execute(stmt.limit(limit))
        return [
            AuditRecord(
                id=str(r.id),
                occurred_at=r.occurred_at,
                actor=Actor(kind=r.actor_type, id=r.actor_id),
                action=r.action,
                target_type=r.target_type,
                target_id=r.target_id,
                details=r.details,
                ip=r.ip,
                request_id=r.request_id,
            )
            for r in result.scalars()
        ]
