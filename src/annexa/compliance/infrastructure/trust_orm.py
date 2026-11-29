import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from annexa.compliance.application.trust import TrustRepository
from annexa.compliance.domain.trust import TrustPage
from annexa.shared.domain.exceptions import ConflictError
from annexa.shared.domain.ids import TenantId, UserId
from annexa.shared.infrastructure.database import Base, TenantScoped


class TrustPageModel(Base):
    __tablename__ = "trust_pages"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    slug: Mapped[str] = mapped_column(String(48), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    headline: Mapped[str] = mapped_column(String(200))
    intro: Mapped[str] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    systems: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column()
    version: Mapped[int] = mapped_column(Integer)


def _page(row: TrustPageModel) -> TrustPage:
    return TrustPage(
        tenant_id=TenantId(row.tenant_id),
        slug=row.slug,
        enabled=row.enabled,
        headline=row.headline,
        intro=row.intro,
        contact_email=row.contact_email,
        systems={str(k): str(v) for k, v in row.systems.items()},
        version=row.version,
        updated_by=UserId(row.updated_by) if row.updated_by else None,
        updated_at=row.updated_at,
    )


class SqlAlchemyTrustRepository(TenantScoped, TrustRepository):
    async def get(self) -> TrustPage | None:
        if self._tenant is None:
            return None
        row = await self._session.get(TrustPageModel, self._tenant)
        return _page(row) if row is not None else None

    async def get_by_slug(self, slug: str) -> TrustPage | None:
        result = await self._session.execute(
            self._scope(
                select(TrustPageModel).where(TrustPageModel.slug == slug),
                TrustPageModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _page(row) if row is not None else None

    async def save(self, page: TrustPage) -> None:
        values = {
            "slug": page.slug,
            "enabled": page.enabled,
            "headline": page.headline,
            "intro": page.intro,
            "contact_email": page.contact_email,
            "systems": dict(page.systems),
            "updated_by": page.updated_by,
            "updated_at": page.updated_at,
            "version": page.version,
        }
        statement = (
            insert(TrustPageModel)
            .values(tenant_id=page.tenant_id, **values)
            .on_conflict_do_update(
                index_elements=[TrustPageModel.tenant_id],
                set_=values,
                where=TrustPageModel.version == page.version - 1,
            )
            .returning(TrustPageModel.version)
        )
        try:
            async with self._session.begin_nested():
                result = await self._session.execute(statement)
                saved = result.scalar_one_or_none()
        except IntegrityError as exc:
            raise ConflictError("Another organisation already uses that page address.") from exc
        if saved is None:
            raise ConflictError("Someone else changed the trust page. Reload and try again.")
