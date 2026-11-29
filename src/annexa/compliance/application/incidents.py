from typing import Protocol

from annexa.compliance.domain.incidents import Incident, IncidentStatus
from annexa.shared.domain.ids import IncidentId, SystemId


class IncidentRepository(Protocol):
    async def add(self, incident: Incident) -> None: ...

    async def get(self, incident_id: IncidentId) -> Incident | None: ...

    async def save(self, incident: Incident) -> None: ...

    async def list_all(
        self, *, status: IncidentStatus | None = None, system_id: SystemId | None = None
    ) -> list[Incident]: ...
