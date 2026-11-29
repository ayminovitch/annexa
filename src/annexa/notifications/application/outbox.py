import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

import structlog

from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.notifications.domain.outbox import (
    NotificationChannel,
    NotificationTarget,
    OutboxMessage,
    OutboxStatus,
)
from annexa.shared.application.audit import AuditEvent, AuditTrail
from annexa.shared.application.events import EventPublisher
from annexa.shared.application.secrets import SecretCipher
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import InvalidInputError, NotFoundError
from annexa.shared.domain.ids import (
    NotificationTargetId,
    OutboxId,
    TenantId,
    generate_uuid,
)
from annexa.shared.domain.time import Clock

logger = structlog.get_logger()

LEASE_DURATION = timedelta(minutes=5)
SENSITIVE_EVENT_PREFIX = "auth."
KNOWN_EVENTS = frozenset(
    {
        "*",
        "assessment.requested",
        "assessment.rejected",
        "system.approved",
        "system.retired",
        "system.stale",
        "drift.detected",
        "incident.opened",
        "supplier.responded",
        "monitoring.alert",
        "regulation.changed",
    }
)


class PermanentDeliveryError(Exception):
    pass


class OutboxRepository(Protocol):
    async def add(self, message: OutboxMessage) -> None: ...

    async def claim_due(
        self, now: datetime, lease_until: datetime, limit: int
    ) -> list[OutboxMessage]: ...

    async def save(self, message: OutboxMessage) -> None: ...


class NotificationTargetRepository(Protocol):
    async def add(self, target: NotificationTarget) -> None: ...

    async def get(self, target_id: NotificationTargetId) -> NotificationTarget | None: ...

    async def list_all(self) -> list[NotificationTarget]: ...

    async def delete(self, target_id: NotificationTargetId) -> bool: ...


class NotificationSender(Protocol):
    async def send(self, message: OutboxMessage) -> None: ...


class OutboxUnitOfWork(UnitOfWork, Protocol):
    @property
    def outbox(self) -> OutboxRepository: ...


class BroadcastUnitOfWork(OutboxUnitOfWork, Protocol):
    @property
    def notification_targets(self) -> NotificationTargetRepository: ...


class TargetsUnitOfWork(UnitOfWork, Protocol):
    @property
    def notification_targets(self) -> NotificationTargetRepository: ...

    @property
    def audit(self) -> AuditTrail: ...


@dataclass(frozen=True, kw_only=True)
class DispatchSummary:
    claimed: int
    sent: int
    retried: int
    failed: int


class OutboxEventPublisher(EventPublisher):
    def __init__(
        self,
        targets: NotificationTargetRepository,
        outbox: OutboxRepository,
        clock: Clock,
    ) -> None:
        self._targets = targets
        self._outbox = outbox
        self._clock = clock
        self._cache: list[NotificationTarget] | None = None

    async def publish(self, tenant_id: TenantId, event_type: str, payload: dict[str, Any]) -> None:
        if self._cache is None:
            self._cache = await self._targets.list_all()
        now = self._clock.now()
        for target in self._cache:
            if target.tenant_id != tenant_id or not target.wants(event_type):
                continue
            await self._outbox.add(
                OutboxMessage(
                    id=OutboxId(generate_uuid()),
                    tenant_id=tenant_id,
                    event_type=event_type,
                    channel=target.channel,
                    recipient=target.destination,
                    payload=payload,
                    next_attempt_at=now,
                    created_at=now,
                    options=dict(target.options),
                    credentials=target.credentials,
                )
            )


async def broadcast(
    uow_factory: Callable[[], BroadcastUnitOfWork],
    clock: Clock,
    event_type: str,
    payload: dict[str, Any],
) -> int:
    now = clock.now()
    queued = 0
    async with uow_factory() as uow:
        for target in await uow.notification_targets.list_all():
            if not target.wants(event_type):
                continue
            await uow.outbox.add(
                OutboxMessage(
                    id=OutboxId(generate_uuid()),
                    tenant_id=target.tenant_id,
                    event_type=event_type,
                    channel=target.channel,
                    recipient=target.destination,
                    payload=payload,
                    next_attempt_at=now,
                    created_at=now,
                    options=dict(target.options),
                    credentials=target.credentials,
                )
            )
            queued += 1
        await uow.commit()
    return queued


class OutboxRelayService:
    def __init__(
        self,
        uow_factory: Callable[[], OutboxUnitOfWork],
        sender: NotificationSender,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._sender = sender
        self._clock = clock

    async def dispatch_due(self, limit: int = 50) -> DispatchSummary:
        now = self._clock.now()
        async with self._uow_factory() as uow:
            messages = await uow.outbox.claim_due(now, now + LEASE_DURATION, limit)
            await uow.commit()

        sent = retried = failed = 0
        for msg in messages:
            try:
                await self._sender.send(msg)
            except PermanentDeliveryError as exc:
                msg.record_failure(str(exc), self._clock.now(), permanent=True)
            except Exception as exc:
                msg.record_failure(f"{type(exc).__name__}: {exc}", self._clock.now())
            else:
                msg.mark_sent(self._clock.now())

            if msg.event_type.startswith(SENSITIVE_EVENT_PREFIX) and msg.status in (
                OutboxStatus.SENT,
                OutboxStatus.FAILED,
            ):
                msg.payload = {}
            if msg.status == OutboxStatus.SENT:
                sent += 1
            elif msg.status == OutboxStatus.FAILED:
                failed += 1
                logger.warning(
                    "outbox_message_dead_lettered",
                    message_id=str(msg.id),
                    event_type=msg.event_type,
                    error=msg.last_error,
                )
            else:
                retried += 1
            async with self._uow_factory() as uow:
                await uow.outbox.save(msg)
                await uow.commit()

        return DispatchSummary(claimed=len(messages), sent=sent, retried=retried, failed=failed)


REPOSITORY = re.compile(r"^(?!\.)[A-Za-z0-9_.-]{1,100}/(?!\.)[A-Za-z0-9_.-]{1,100}$")
JIRA_PROJECT = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")
LINEAR_TEAM = re.compile(r"^[A-Za-z0-9-]{1,64}$")
SLACK_CHANNEL = re.compile(r"^[CG][A-Z0-9]{6,20}$")
REQUIRED_SECRETS: dict[NotificationChannel, tuple[str, ...]] = {
    NotificationChannel.GITHUB: ("token",),
    NotificationChannel.JIRA: ("token",),
    NotificationChannel.LINEAR: ("api_key",),
    NotificationChannel.SLACK_APP: ("bot_token", "signing_secret"),
}
ALLOWED_OPTIONS: dict[NotificationChannel, frozenset[str]] = {
    NotificationChannel.GITHUB: frozenset({"labels"}),
    NotificationChannel.JIRA: frozenset({"email", "project", "issue_type"}),
    NotificationChannel.LINEAR: frozenset(),
    NotificationChannel.SLACK_APP: frozenset(),
}


def validate_options(channel: NotificationChannel, options: dict[str, str]) -> dict[str, str]:
    allowed = ALLOWED_OPTIONS.get(channel, frozenset())
    unknown = set(options) - allowed
    if unknown:
        raise InvalidInputError(
            f"Unknown options for {channel.value}: {', '.join(sorted(unknown))}."
        )
    cleaned = {k: v.strip() for k, v in options.items() if v and v.strip()}
    if any(len(v) > 200 or any(c in v for c in "\r\n") for v in cleaned.values()):
        raise InvalidInputError("Options must be single lines of at most 200 characters.")
    if channel == NotificationChannel.JIRA:
        if "@" not in cleaned.get("email", ""):
            raise InvalidInputError(
                "Jira needs the e-mail address of the account that owns the token."
            )
        if not JIRA_PROJECT.match(cleaned.get("project", "")):
            raise InvalidInputError("Give the Jira project key, such as COMP.")
        cleaned.setdefault("issue_type", "Task")
    return cleaned


def validate_secrets(channel: NotificationChannel, secrets: dict[str, str]) -> dict[str, str]:
    required = REQUIRED_SECRETS.get(channel, ())
    if not required:
        if secrets:
            raise InvalidInputError(f"{channel.value} targets don't take secrets.")
        return {}
    cleaned = {k: v.strip() for k, v in secrets.items() if k in required and v and v.strip()}
    missing = [k for k in required if k not in cleaned]
    if missing:
        raise InvalidInputError(f"{channel.value} targets need: {', '.join(missing)}.")
    if any(len(v) > 500 for v in cleaned.values()):
        raise InvalidInputError("Secrets must be at most 500 characters.")
    return cleaned


def validate_destination(channel: NotificationChannel, destination: str) -> str:
    cleaned = destination.strip()
    if channel == NotificationChannel.GITHUB:
        if not REPOSITORY.match(cleaned):
            raise InvalidInputError("Give the GitHub repository as owner/name.")
        return cleaned
    if channel == NotificationChannel.SLACK_APP:
        if not SLACK_CHANNEL.match(cleaned):
            raise InvalidInputError("Give the Slack channel ID, such as C0123ABCDEF.")
        return cleaned
    if channel == NotificationChannel.LINEAR:
        if not LINEAR_TEAM.match(cleaned):
            raise InvalidInputError("Give the Linear team ID.")
        return cleaned
    if channel == NotificationChannel.JIRA:
        cleaned = cleaned.rstrip("/")
    if channel == NotificationChannel.EMAIL:
        if "@" not in cleaned or len(cleaned) > 255 or any(c in cleaned for c in "\r\n,;"):
            raise InvalidInputError("Give a single valid e-mail address.")
        return cleaned
    if not cleaned.startswith("https://") or len(cleaned) > 500:
        raise InvalidInputError("Webhook destinations must be HTTPS URLs.")
    return cleaned


class NotificationTargetService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], TargetsUnitOfWork],
        clock: Clock,
        cipher: SecretCipher,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._cipher = cipher

    async def add(
        self,
        actor: Principal,
        *,
        channel: NotificationChannel,
        destination: str,
        event_types: set[str],
        options: dict[str, str] | None = None,
        secrets: dict[str, str] | None = None,
    ) -> NotificationTarget:
        require(actor, Permission.INTEGRATIONS_MANAGE)
        unknown = event_types - KNOWN_EVENTS
        if unknown or not event_types:
            raise InvalidInputError(
                "Unknown or missing event types. Use any of: " + ", ".join(sorted(KNOWN_EVENTS))
            )
        target = NotificationTarget(
            id=NotificationTargetId(generate_uuid()),
            tenant_id=actor.tenant_id,
            channel=channel,
            destination=validate_destination(channel, destination),
            event_types=frozenset(event_types),
            created_at=self._clock.now(),
            options=validate_options(channel, options or {}),
        )
        cleaned_secrets = validate_secrets(channel, secrets or {})
        if cleaned_secrets:
            target.credentials = self._cipher.encrypt(json.dumps(cleaned_secrets))
        async with self._uow_factory(actor) as uow:
            await uow.notification_targets.add(target)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="integration.target_added",
                    target_type="notification_target",
                    target_id=str(target.id),
                    details={"channel": target.channel.value},
                )
            )
            await uow.commit()
        return target

    async def list_targets(self, actor: Principal) -> list[NotificationTarget]:
        require(actor, Permission.INTEGRATIONS_MANAGE)
        async with self._uow_factory(actor) as uow:
            return await uow.notification_targets.list_all()

    async def remove(self, actor: Principal, target_id: NotificationTargetId) -> None:
        require(actor, Permission.INTEGRATIONS_MANAGE)
        async with self._uow_factory(actor) as uow:
            if not await uow.notification_targets.delete(target_id):
                raise NotFoundError("Notification target not found.")
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="integration.target_removed",
                    target_type="notification_target",
                    target_id=str(target_id),
                )
            )
            await uow.commit()
