import asyncio
from dataclasses import dataclass
from typing import Any

from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from annexa.config.settings import settings
from annexa.notifications.application.outbox import OutboxRelayService
from annexa.notifications.infrastructure.orm import (
    HttpNotificationSender,
    SqlAlchemyOutboxRepository,
)
from annexa.shared.domain.time import SystemClock
from annexa.shared.infrastructure.logging import setup_logging

celery_app = Celery("annexa", broker=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "relay-outbox-every-10s": {
            "task": "annexa.notifications.relay_outbox",
            "schedule": 10.0,
        }
    },
)


@dataclass
class _WorkerRuntime:
    loop: asyncio.AbstractEventLoop | None = None
    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None


_runtime = _WorkerRuntime()


@worker_process_init.connect
def _init_worker_process(**_kwargs: Any) -> None:
    setup_logging()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    engine = create_async_engine(settings.database_url, echo=False)
    _runtime.loop = loop
    _runtime.engine = engine
    _runtime.session_factory = async_sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )


@worker_process_shutdown.connect
def _shutdown_worker_process(**_kwargs: Any) -> None:
    if _runtime.loop is not None and _runtime.engine is not None:
        _runtime.loop.run_until_complete(_runtime.engine.dispose())
    if _runtime.loop is not None:
        _runtime.loop.close()
    _runtime.loop = None
    _runtime.engine = None
    _runtime.session_factory = None


async def run_outbox_dispatch(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, int]:
    async with session_factory() as session:
        repo = SqlAlchemyOutboxRepository(session)
        sender = HttpNotificationSender()
        relay = OutboxRelayService(repo=repo, sender=sender, clock=SystemClock())
        summary = await relay.dispatch_pending()
        await session.commit()

    return {
        "claimed": summary.claimed,
        "sent": summary.sent,
        "retried": summary.retried,
        "failed": summary.failed,
    }


@celery_app.task(name="annexa.notifications.relay_outbox")
def relay_outbox_task() -> dict[str, int]:
    if _runtime.loop is None or _runtime.session_factory is None:
        _init_worker_process()
    assert _runtime.loop is not None
    assert _runtime.session_factory is not None
    return _runtime.loop.run_until_complete(
        run_outbox_dispatch(_runtime.session_factory)
    )
