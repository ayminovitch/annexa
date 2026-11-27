from typing import Any, Self

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from annexa.shared.domain.ids import TenantId


class SqlAlchemyUnitOfWork:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        tenant_id: TenantId | None = None,
        bypass_tenant_isolation: bool = False,
    ) -> None:
        self._session_factory = session_factory
        self._tenant_id = tenant_id
        self._bypass = bypass_tenant_isolation
        self._session: AsyncSession | None = None

    @property
    def session(self) -> AsyncSession:
        if self._session is None:
            raise RuntimeError("Unit of work used outside its context")
        return self._session

    @property
    def tenant_id(self) -> TenantId | None:
        return self._tenant_id

    async def _apply_scope(self) -> None:
        await self.session.execute(
            text(
                "SELECT set_config('app.current_tenant', :tenant, true), "
                "set_config('app.rls_bypass', :bypass, true)"
            ),
            {
                "tenant": str(self._tenant_id) if self._tenant_id else "",
                "bypass": "on" if self._bypass else "off",
            },
        )

    async def __aenter__(self) -> Self:
        self._session = self._session_factory()
        await self._apply_scope()
        self._on_enter()
        return self

    def _on_enter(self) -> None:
        return None

    async def __aexit__(self, exc_type: Any, exc_val: Any, traceback: Any) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None:
                await self._session.rollback()
        finally:
            await self._session.close()
            self._session = None

    async def commit(self) -> None:
        await self.session.commit()
        await self._apply_scope()

    async def rollback(self) -> None:
        await self.session.rollback()
        await self._apply_scope()
