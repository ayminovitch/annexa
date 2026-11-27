from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from annexa.shared.domain.exceptions import ConflictError, InvalidInputError
from annexa.shared.domain.ids import IncidentId, SystemId, TenantId, UserId


class IncidentSeverity(StrEnum):
    DEATH = "death"
    CRITICAL_INFRASTRUCTURE = "critical_infrastructure"
    WIDESPREAD_INFRINGEMENT = "widespread_infringement"
    SERIOUS = "serious"


class IncidentStatus(StrEnum):
    OPEN = "open"
    REPORTED = "reported"
    CLOSED = "closed"


REPORTING_WINDOW: dict[IncidentSeverity, timedelta] = {
    IncidentSeverity.DEATH: timedelta(days=10),
    IncidentSeverity.CRITICAL_INFRASTRUCTURE: timedelta(days=2),
    IncidentSeverity.WIDESPREAD_INFRINGEMENT: timedelta(days=2),
    IncidentSeverity.SERIOUS: timedelta(days=15),
}


@dataclass(kw_only=True)
class Incident:
    id: IncidentId
    tenant_id: TenantId
    system_id: SystemId
    title: str
    description: str
    severity: IncidentSeverity
    occurred_at: datetime
    aware_at: datetime
    created_by: UserId | None
    created_at: datetime
    status: IncidentStatus = IncidentStatus.OPEN
    authority: str | None = None
    authority_reference: str | None = None
    reported_at: datetime | None = None
    closed_at: datetime | None = None
    resolution: str | None = None

    def __post_init__(self) -> None:
        if not self.title.strip() or len(self.title) > 200:
            raise InvalidInputError("Incident title must be 1 to 200 characters.")
        if self.aware_at < self.occurred_at:
            raise InvalidInputError("You cannot become aware of an incident before it happens.")

    @property
    def report_due_at(self) -> datetime:
        return self.aware_at + REPORTING_WINDOW[self.severity]

    def is_overdue(self, now: datetime) -> bool:
        return self.status == IncidentStatus.OPEN and now > self.report_due_at

    def mark_reported(self, *, authority: str, reference: str, now: datetime) -> None:
        if self.status != IncidentStatus.OPEN:
            raise ConflictError("Only open incidents can be marked as reported.")
        if not authority.strip():
            raise InvalidInputError("Name the authority the incident was reported to.")
        self.status = IncidentStatus.REPORTED
        self.authority = authority.strip()
        self.authority_reference = reference.strip() or None
        self.reported_at = now

    def close(self, *, resolution: str, now: datetime) -> None:
        if self.status == IncidentStatus.CLOSED:
            raise ConflictError("The incident is already closed.")
        if not resolution.strip():
            raise InvalidInputError("Describe how the incident was resolved.")
        self.status = IncidentStatus.CLOSED
        self.resolution = resolution.strip()
        self.closed_at = now
