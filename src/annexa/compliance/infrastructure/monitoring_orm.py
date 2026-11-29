import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Mapped, mapped_column

from annexa.compliance.application.monitoring import (
    MonitoringSettings,
    MonitoringSettingsRepository,
)
from annexa.shared.domain.ids import SystemId, TenantId
from annexa.shared.infrastructure.database import Base, TenantScoped


class MonitoringSettingsModel(Base):
    __tablename__ = "monitoring_settings"

    system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_systems.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    favourable_outcomes: Mapped[list[str]] = mapped_column(ARRAY(String(100)))
    last_alert_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(nullable=True)


class SqlAlchemyMonitoringSettingsRepository(TenantScoped, MonitoringSettingsRepository):
    async def get(self, system_id: SystemId) -> MonitoringSettings | None:
        row = await self._session.get(MonitoringSettingsModel, system_id)
        if row is None or (self._tenant is not None and row.tenant_id != self._tenant):
            return None
        return MonitoringSettings(
            tenant_id=TenantId(row.tenant_id),
            system_id=SystemId(row.system_id),
            favourable_outcomes=tuple(row.favourable_outcomes),
            last_alert_signature=row.last_alert_signature,
            last_checked_at=row.last_checked_at,
        )

    async def save(self, settings: MonitoringSettings) -> None:
        values = {
            "tenant_id": settings.tenant_id,
            "favourable_outcomes": list(settings.favourable_outcomes),
            "last_alert_signature": settings.last_alert_signature,
            "last_checked_at": settings.last_checked_at,
        }
        await self._session.execute(
            insert(MonitoringSettingsModel)
            .values(system_id=settings.system_id, **values)
            .on_conflict_do_update(index_elements=[MonitoringSettingsModel.system_id], set_=values)
        )
