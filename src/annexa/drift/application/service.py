import hashlib
import hmac
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

import structlog

from annexa.drift.domain.bom import BomSnapshot, diff_boms
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import SystemState
from annexa.shared.application.audit import AuditEvent, AuditTrail
from annexa.shared.application.events import EventPublisher
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.actor import Actor
from annexa.shared.domain.exceptions import AuthenticationError, NotFoundError
from annexa.shared.domain.ids import TenantId
from annexa.shared.domain.time import Clock

logger = structlog.get_logger()


class CiEventKind(StrEnum):
    PULL_REQUEST = "pull_request"
    PUSH = "push"


class BaselineStore(Protocol):
    async def get(self, repository: str) -> BomSnapshot | None: ...

    async def put(
        self, tenant_id: TenantId, repository: str, bom: BomSnapshot, commit_sha: str
    ) -> None: ...


class DeliveryLog(Protocol):
    async def record(self, tenant_id: TenantId, delivery_id: str) -> bool: ...


class WebhookSecrets(Protocol):
    async def secret_for(self, tenant_id: TenantId) -> str | None: ...


class PullRequestReporter(Protocol):
    async def report(
        self,
        *,
        repository: str,
        pr_number: int,
        head_sha: str,
        comment: str,
        has_drift: bool,
    ) -> None: ...


class DriftUnitOfWork(UnitOfWork, Protocol):
    @property
    def baselines(self) -> BaselineStore: ...

    @property
    def deliveries(self) -> DeliveryLog: ...

    @property
    def systems(self) -> SystemRepository: ...

    @property
    def events(self) -> EventPublisher: ...

    @property
    def audit(self) -> AuditTrail: ...


@dataclass(frozen=True, kw_only=True)
class CiEvent:
    kind: CiEventKind
    repository: str
    head_sha: str
    bom: BomSnapshot
    pr_number: int | None = None


@dataclass(frozen=True, kw_only=True)
class DriftResult:
    duplicate: bool
    has_drift: bool
    added: int
    removed: int
    changed: int
    stale_systems: list[str]
    affected_systems: list[str]
    baseline_updated: bool


def signature_matches(body: bytes, header: str | None, secret: str) -> bool:
    if not header or not header.startswith("sha256=") or not secret:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


class DriftService:
    def __init__(
        self,
        uow_factory: Callable[[TenantId], DriftUnitOfWork],
        secrets: WebhookSecrets,
        reporter: PullRequestReporter,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._secrets = secrets
        self._reporter = reporter
        self._clock = clock

    async def authenticate(self, tenant_id: TenantId, body: bytes, signature: str | None) -> None:
        secret = await self._secrets.secret_for(tenant_id)
        if secret is None:
            raise NotFoundError("Unknown tenant.")
        if not signature_matches(body, signature, secret):
            raise AuthenticationError("Webhook signature verification failed.")

    async def handle(self, tenant_id: TenantId, delivery_id: str, event: CiEvent) -> DriftResult:
        now = self._clock.now()
        async with self._uow_factory(tenant_id) as uow:
            if not await uow.deliveries.record(tenant_id, delivery_id):
                return DriftResult(
                    duplicate=True,
                    has_drift=False,
                    added=0,
                    removed=0,
                    changed=0,
                    stale_systems=[],
                    affected_systems=[],
                    baseline_updated=False,
                )
            baseline = await uow.baselines.get(event.repository) or BomSnapshot(components=())
            diff = diff_boms(baseline, event.bom)
            linked = await uow.systems.find_by_repository(event.repository)
            affected = [s.name for s in linked if s.state == SystemState.APPROVED]
            stale: list[str] = []
            baseline_updated = False

            if event.kind == CiEventKind.PUSH:
                await uow.baselines.put(tenant_id, event.repository, event.bom, event.head_sha)
                baseline_updated = True
                if diff.has_drift:
                    for system in linked:
                        if system.state != SystemState.APPROVED:
                            continue
                        system.mark_stale(now)
                        await uow.systems.save(system)
                        stale.append(system.name)
                        await uow.audit.record(
                            AuditEvent(
                                tenant_id=tenant_id,
                                actor=Actor(kind="ci", id=event.repository),
                                action="system.marked_stale",
                                target_type="ai_system",
                                target_id=str(system.id),
                                details={"commit": event.head_sha, **diff.summary()},
                            )
                        )
                        await uow.events.publish(
                            tenant_id,
                            "system.stale",
                            {
                                "system_id": str(system.id),
                                "system_name": system.name,
                                "repository": event.repository,
                                "commit": event.head_sha,
                                **diff.summary(),
                            },
                        )
                    await uow.events.publish(
                        tenant_id,
                        "drift.detected",
                        {
                            "repository": event.repository,
                            "commit": event.head_sha,
                            **diff.summary(),
                        },
                    )
            await uow.commit()

        if event.kind == CiEventKind.PULL_REQUEST and event.pr_number is not None:
            try:
                await self._reporter.report(
                    repository=event.repository,
                    pr_number=event.pr_number,
                    head_sha=event.head_sha,
                    comment=diff.format_pr_comment(affected),
                    has_drift=diff.has_drift,
                )
            except Exception as exc:
                logger.warning(
                    "pull_request_report_failed",
                    repository=event.repository,
                    pr_number=event.pr_number,
                    error=f"{type(exc).__name__}: {exc}",
                )

        return DriftResult(
            duplicate=False,
            has_drift=diff.has_drift,
            added=len(diff.added),
            removed=len(diff.removed),
            changed=len(diff.changed),
            stale_systems=stale,
            affected_systems=affected,
            baseline_updated=baseline_updated,
        )
