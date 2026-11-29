import asyncio
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown
from sqlalchemy import delete, text

from annexa.config.settings import get_settings
from annexa.drift.infrastructure.github import WebhookDeliveryModel
from annexa.entrypoints.di import Container
from annexa.entrypoints.telemetry import setup_sentry, setup_tracing
from annexa.shared.infrastructure.audit import AuditEventModel
from annexa.shared.infrastructure.logging import setup_logging

settings = get_settings()

celery_app = Celery("annexa", broker=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=300,
    task_soft_time_limit=240,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "relay-outbox": {
            "task": "annexa.notifications.relay_outbox",
            "schedule": 10.0,
            "options": {"expires": 9},
        },
        "purge-webhook-deliveries": {
            "task": "annexa.drift.purge_deliveries",
            "schedule": 86400.0,
        },
        "sign-ledger-checkpoints": {
            "task": "annexa.evidence.checkpoint",
            "schedule": 3600.0,
        },
        "check-monitoring": {
            "task": "annexa.monitoring.check",
            "schedule": 86400.0,
        },
        "watch-regulation": {
            "task": "annexa.regulation.watch",
            "schedule": 86400.0,
        },
        "apply-retention": {
            "task": "annexa.retention.apply",
            "schedule": 86400.0,
        },
    },
)


@dataclass
class _Runtime:
    loop: asyncio.AbstractEventLoop | None = None
    container: Container | None = None


_runtime = _Runtime()


@worker_process_init.connect
def _init_worker_process(**_kwargs: Any) -> None:
    setup_logging(settings.log_level)
    setup_sentry(settings, component="worker")
    setup_tracing(settings, service="annexa-worker")
    _runtime.loop = asyncio.new_event_loop()
    asyncio.set_event_loop(_runtime.loop)
    _runtime.container = Container(settings)


@worker_process_shutdown.connect
def _shutdown_worker_process(**_kwargs: Any) -> None:
    if _runtime.loop is not None and _runtime.container is not None:
        _runtime.loop.run_until_complete(_runtime.container.aclose())
    if _runtime.loop is not None:
        _runtime.loop.close()
    _runtime.loop = None
    _runtime.container = None


def _ensure_runtime() -> tuple[asyncio.AbstractEventLoop, Container]:
    if _runtime.loop is None or _runtime.container is None:
        _init_worker_process()
    assert _runtime.loop is not None and _runtime.container is not None
    return _runtime.loop, _runtime.container


async def relay_outbox(container: Container) -> dict[str, int]:
    summary = await container.outbox_relay.dispatch_due()
    return {
        "claimed": summary.claimed,
        "sent": summary.sent,
        "retried": summary.retried,
        "failed": summary.failed,
    }


async def purge_deliveries(container: Container, retention_days: int = 30) -> int:
    cutoff = container.clock.now() - timedelta(days=retention_days)
    async with container.uow(bypass=True) as uow:
        result = await uow.session.execute(
            delete(WebhookDeliveryModel)
            .where(WebhookDeliveryModel.received_at < cutoff)
            .returning(WebhookDeliveryModel.delivery_id)
        )
        removed = len(result.all())
        await uow.commit()
    return removed


@celery_app.task(name="annexa.notifications.relay_outbox")
def relay_outbox_task() -> dict[str, int]:
    loop, container = _ensure_runtime()
    return loop.run_until_complete(relay_outbox(container))


@celery_app.task(name="annexa.drift.purge_deliveries")
def purge_deliveries_task() -> int:
    loop, container = _ensure_runtime()
    return loop.run_until_complete(purge_deliveries(container))


async def apply_retention(container: Container) -> dict[str, int]:
    removed = {"evidence": 0, "audit_events": 0}
    if container.settings.evidence_retention_days:
        await container.evidence.create_checkpoints()
        removed["evidence"] = await container.evidence.purge_expired(
            timedelta(days=container.settings.evidence_retention_days)
        )
    if container.settings.audit_retention_days:
        cutoff = container.clock.now() - timedelta(days=container.settings.audit_retention_days)
        async with container.uow(bypass=True) as uow:
            await uow.session.execute(
                text("SELECT set_config('app.allow_audit_purge', 'on', true)")
            )
            result = await uow.session.execute(
                delete(AuditEventModel)
                .where(AuditEventModel.occurred_at < cutoff)
                .returning(AuditEventModel.id)
            )
            removed["audit_events"] = len(result.all())
            await uow.commit()
    return removed


@celery_app.task(name="annexa.evidence.checkpoint")
def checkpoint_task() -> int:
    loop, container = _ensure_runtime()
    return loop.run_until_complete(container.evidence.create_checkpoints())


@celery_app.task(name="annexa.retention.apply")
def retention_task() -> dict[str, int]:
    loop, container = _ensure_runtime()
    return loop.run_until_complete(apply_retention(container))


@celery_app.task(name="annexa.monitoring.check")
def check_monitoring_task() -> dict[str, int]:
    loop, container = _ensure_runtime()
    summary = loop.run_until_complete(container.monitoring.check_all())
    return {"checked": summary.checked, "alerted": summary.alerted}


@celery_app.task(name="annexa.regulation.watch")
def watch_regulation_task() -> dict[str, int]:
    loop, container = _ensure_runtime()
    if not container.settings.regulation_watch_enabled:
        return {"checked": 0, "changed": 0, "failed": 0, "notified": 0}
    summary = loop.run_until_complete(container.regulation_watch.check_all())
    return {
        "checked": summary.checked,
        "changed": summary.changed,
        "failed": summary.failed,
        "notified": summary.notified,
    }
