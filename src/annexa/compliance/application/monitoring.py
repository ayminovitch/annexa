from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

import structlog

from annexa.compliance.domain.monitoring import (
    BASELINE,
    RECENT,
    WEEKS,
    MonitoringReport,
    Observation,
    build_report,
)
from annexa.evidence.application.service import EvidenceObservation, EvidenceRepository
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import SystemState
from annexa.shared.application.audit import AuditEvent, AuditLog
from annexa.shared.application.events import EventPublisher
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.actor import SYSTEM_ACTOR
from annexa.shared.domain.exceptions import InvalidInputError, NotFoundError
from annexa.shared.domain.ids import SystemId, TenantId
from annexa.shared.domain.time import Clock

logger = structlog.get_logger()
MAX_OBSERVATIONS = 50_000
MAX_FAVOURABLE = 20


@dataclass(frozen=True, kw_only=True)
class MonitoringSettings:
    tenant_id: TenantId
    system_id: SystemId
    favourable_outcomes: tuple[str, ...] = ()
    last_alert_signature: str | None = None
    last_checked_at: datetime | None = None


class MonitoringSettingsRepository(Protocol):
    async def get(self, system_id: SystemId) -> MonitoringSettings | None: ...

    async def save(self, settings: MonitoringSettings) -> None: ...


class MonitoringUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def evidence(self) -> EvidenceRepository: ...

    @property
    def monitoring(self) -> MonitoringSettingsRepository: ...

    @property
    def audit(self) -> AuditLog: ...

    @property
    def events(self) -> EventPublisher: ...


@dataclass(frozen=True, kw_only=True)
class MonitoringView:
    system: AISystem
    settings: MonitoringSettings
    report: MonitoringReport
    outcomes: list[str]


@dataclass(frozen=True, kw_only=True)
class CheckSummary:
    checked: int
    alerted: int


def _observations(rows: list[EvidenceObservation]) -> list[Observation]:
    return [
        Observation(
            at=r.recorded_at,
            outcome=r.decision_outcome,
            override=r.human_override,
            latency_ms=r.latency_ms,
            group=r.group,
        )
        for r in rows
    ]


class MonitoringService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], MonitoringUnitOfWork],
        system_uow: Callable[[], MonitoringUnitOfWork],
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._system_uow = system_uow
        self._clock = clock

    async def view(self, actor: Principal, system_id: SystemId) -> MonitoringView:
        require(actor, Permission.EVIDENCE_READ)
        now = self._clock.now()
        async with self._uow_factory(actor) as uow:
            system = await uow.systems.get(system_id)
            if system is None:
                raise NotFoundError("AI system not found.")
            settings = await uow.monitoring.get(system_id) or MonitoringSettings(
                tenant_id=actor.tenant_id, system_id=system_id
            )
            report = await self._report(uow, system_id, settings, now)
        return MonitoringView(
            system=system,
            settings=settings,
            report=report,
            outcomes=sorted(set(report.top_outcomes) | set(settings.favourable_outcomes)),
        )

    async def set_favourable(
        self, actor: Principal, system_id: SystemId, outcomes: list[str]
    ) -> MonitoringView:
        require(actor, Permission.SYSTEMS_WRITE)
        cleaned = tuple(sorted({o.strip()[:100] for o in outcomes if o.strip()}))
        if len(cleaned) > MAX_FAVOURABLE:
            raise InvalidInputError(f"Choose at most {MAX_FAVOURABLE} favourable outcomes.")
        async with self._uow_factory(actor) as uow:
            if await uow.systems.get(system_id) is None:
                raise NotFoundError("AI system not found.")
            current = await uow.monitoring.get(system_id) or MonitoringSettings(
                tenant_id=actor.tenant_id, system_id=system_id
            )
            await uow.monitoring.save(replace(current, favourable_outcomes=cleaned))
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="system.monitoring_updated",
                    target_type="ai_system",
                    target_id=str(system_id),
                    details={"favourable_outcomes": list(cleaned)},
                )
            )
            await uow.commit()
        return await self.view(actor, system_id)

    async def check_all(self) -> CheckSummary:
        now = self._clock.now()
        checked = alerted = 0
        async with self._system_uow() as uow:
            systems = await uow.systems.list_all(limit=100_000, offset=0)
            for system in systems:
                if system.state == SystemState.RETIRED:
                    continue
                settings = await uow.monitoring.get(system.id) or MonitoringSettings(
                    tenant_id=system.tenant_id, system_id=system.id
                )
                report = await self._report(uow, system.id, settings, now)
                if report.total == 0:
                    continue
                checked += 1
                signature = "|".join(sorted(a.signature for a in report.alerts)) or None
                if signature and signature != settings.last_alert_signature:
                    alerted += 1
                    await uow.events.publish(
                        system.tenant_id,
                        "monitoring.alert",
                        {
                            "system_id": str(system.id),
                            "system_name": system.name,
                            "alerts": [a.message for a in report.alerts],
                        },
                    )
                    await uow.audit.record(
                        AuditEvent(
                            tenant_id=system.tenant_id,
                            actor=SYSTEM_ACTOR,
                            action="system.monitoring_alert",
                            target_type="ai_system",
                            target_id=str(system.id),
                            details={"alerts": [a.kind.value for a in report.alerts]},
                        )
                    )
                await uow.monitoring.save(
                    replace(settings, last_alert_signature=signature, last_checked_at=now)
                )
            await uow.commit()
        logger.info("monitoring_checked", systems=checked, alerted=alerted)
        return CheckSummary(checked=checked, alerted=alerted)

    async def _report(
        self,
        uow: MonitoringUnitOfWork,
        system_id: SystemId,
        settings: MonitoringSettings,
        now: datetime,
    ) -> MonitoringReport:
        since = now - max(timedelta(weeks=WEEKS), RECENT + BASELINE)
        rows = await uow.evidence.observations(system_id, since, MAX_OBSERVATIONS)
        return build_report(
            _observations(rows),
            now,
            favourable=frozenset(settings.favourable_outcomes),
        )
