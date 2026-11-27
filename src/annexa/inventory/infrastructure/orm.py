import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    select,
    text,
    update,
)
from sqlalchemy.orm import Mapped, mapped_column

from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.exceptions import StaleSystemVersionError
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.shared.domain.ids import SystemId, TenantId, UserId
from annexa.shared.infrastructure.database import Base, TenantScoped, values_enum


class AISystemModel(Base):
    __tablename__ = "ai_systems"
    __table_args__ = (
        Index(
            "uq_ai_systems_tenant_lower_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    repository: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    state: Mapped[SystemState] = mapped_column(values_enum(SystemState, "system_state"))
    provider_role: Mapped[ProviderRole] = mapped_column(values_enum(ProviderRole, "provider_role"))
    risk_tier: Mapped[RiskTier] = mapped_column(values_enum(RiskTier, "risk_tier"))
    article_6_3_exempt: Mapped[bool] = mapped_column(Boolean, server_default="false")
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column()
    updated_at: Mapped[datetime] = mapped_column()


def to_domain(row: AISystemModel) -> AISystem:
    return AISystem.restore(
        id=SystemId(row.id),
        tenant_id=TenantId(row.tenant_id),
        name=row.name,
        description=row.description,
        owner_id=UserId(row.owner_id),
        repository=row.repository,
        provider_role=row.provider_role,
        risk_tier=row.risk_tier,
        version=row.version,
        state=row.state,
        article_6_3_exempt=row.article_6_3_exempt,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemySystemRepository(TenantScoped, SystemRepository):
    async def add(self, system: AISystem) -> None:
        self._session.add(
            AISystemModel(
                id=system.id,
                tenant_id=system.tenant_id,
                name=system.name,
                description=system.description,
                owner_id=system.owner_id,
                repository=system.repository,
                state=system.state,
                provider_role=system.provider_role,
                risk_tier=system.risk_tier,
                article_6_3_exempt=system.article_6_3_exempt,
                version=system.version,
                created_at=system.created_at,
                updated_at=system.updated_at,
            )
        )
        await self._session.flush()

    async def get(self, system_id: SystemId, *, for_update: bool = False) -> AISystem | None:
        stmt = self._scope(
            select(AISystemModel).where(AISystemModel.id == system_id),
            AISystemModel.tenant_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return to_domain(row) if row is not None else None

    async def list_all(
        self, *, limit: int, offset: int, state: SystemState | None = None
    ) -> list[AISystem]:
        stmt = self._scope(
            select(AISystemModel).order_by(AISystemModel.created_at, AISystemModel.id),
            AISystemModel.tenant_id,
        )
        if state is not None:
            stmt = stmt.where(AISystemModel.state == state)
        result = await self._session.execute(stmt.limit(limit).offset(offset))
        return [to_domain(r) for r in result.scalars()]

    async def count(self, *, state: SystemState | None = None) -> int:
        stmt = self._scope(select(func.count()).select_from(AISystemModel), AISystemModel.tenant_id)
        if state is not None:
            stmt = stmt.where(AISystemModel.state == state)
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def save(self, system: AISystem) -> None:
        result = await self._session.execute(
            update(AISystemModel)
            .where(
                AISystemModel.id == system.id,
                AISystemModel.tenant_id == system.tenant_id,
                AISystemModel.version == system.version,
            )
            .values(
                name=system.name,
                description=system.description,
                repository=system.repository,
                state=system.state,
                provider_role=system.provider_role,
                risk_tier=system.risk_tier,
                article_6_3_exempt=system.article_6_3_exempt,
                version=system.version + 1,
                updated_at=system.updated_at,
            )
            .returning(AISystemModel.version)
        )
        new_version = result.scalar_one_or_none()
        if new_version is None:
            raise StaleSystemVersionError()
        system.version = new_version

    async def name_exists(self, name: str, *, exclude: SystemId | None = None) -> bool:
        stmt = self._scope(
            select(AISystemModel.id).where(func.lower(AISystemModel.name) == name.lower()),
            AISystemModel.tenant_id,
        )
        if exclude is not None:
            stmt = stmt.where(AISystemModel.id != exclude)
        result = await self._session.execute(stmt.limit(1))
        return result.first() is not None

    async def find_by_repository(self, repository: str) -> list[AISystem]:
        result = await self._session.execute(
            self._scope(
                select(AISystemModel).where(
                    func.lower(AISystemModel.repository) == repository.lower()
                ),
                AISystemModel.tenant_id,
            )
        )
        return [to_domain(r) for r in result.scalars()]
