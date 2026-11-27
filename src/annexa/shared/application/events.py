from typing import Any, Protocol

from annexa.shared.domain.ids import TenantId


class EventPublisher(Protocol):
    async def publish(
        self, tenant_id: TenantId, event_type: str, payload: dict[str, Any]
    ) -> None: ...
