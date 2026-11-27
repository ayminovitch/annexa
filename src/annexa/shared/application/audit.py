from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from annexa.shared.domain.actor import Actor
from annexa.shared.domain.ids import TenantId


@dataclass(frozen=True, kw_only=True)
class AuditEvent:
    tenant_id: TenantId
    actor: Actor
    action: str
    target_type: str
    target_id: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class AuditRecord:
    id: str
    occurred_at: datetime
    actor: Actor
    action: str
    target_type: str
    target_id: str
    details: dict[str, Any]
    ip: str | None
    request_id: str | None


class AuditTrail(Protocol):
    async def record(self, event: AuditEvent) -> None: ...


class AuditLog(AuditTrail, Protocol):
    async def list_page(
        self,
        *,
        before: datetime | None,
        limit: int,
        action_prefix: str | None = None,
        target_id: str | None = None,
    ) -> list[AuditRecord]: ...
