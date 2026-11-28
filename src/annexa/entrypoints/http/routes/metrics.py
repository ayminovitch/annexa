import hmac
from datetime import timedelta

from fastapi import APIRouter, Request
from fastapi.responses import Response
from sqlalchemy import func, select

from annexa.compliance.domain.incidents import REPORTING_WINDOW, IncidentStatus
from annexa.compliance.infrastructure.orm import IncidentModel
from annexa.entrypoints.di import Container
from annexa.entrypoints.http.deps import ContainerDep
from annexa.inventory.domain.value_objects import SystemState
from annexa.inventory.infrastructure.orm import AISystemModel
from annexa.notifications.domain.outbox import OutboxStatus
from annexa.notifications.infrastructure.orm import OutboxMessageModel
from annexa.shared.domain.exceptions import AuthenticationError, NotFoundError
from annexa.shared.infrastructure import metrics

router = APIRouter(include_in_schema=False)


def _authorize(request: Request, container: Container) -> None:
    token = container.settings.metrics_token
    if token is None:
        if container.settings.is_production:
            raise NotFoundError("Not found.")
        return
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied.encode(), token.get_secret_value().encode()):
        raise AuthenticationError("A valid metrics token is required.")


async def _refresh_business_gauges(container: Container) -> None:
    now = container.clock.now()
    async with container.uow(bypass=True) as uow:
        session = uow.session
        pending = (
            await session.execute(
                select(func.count(), func.min(OutboxMessageModel.created_at)).where(
                    OutboxMessageModel.status.in_([OutboxStatus.PENDING, OutboxStatus.IN_FLIGHT])
                )
            )
        ).one()
        failed = await session.scalar(
            select(func.count()).where(OutboxMessageModel.status == OutboxStatus.FAILED)
        )
        stale = await session.scalar(
            select(func.count()).where(AISystemModel.state == SystemState.STALE)
        )
        open_incidents = (
            await session.execute(
                select(IncidentModel.severity, IncidentModel.aware_at).where(
                    IncidentModel.status == IncidentStatus.OPEN
                )
            )
        ).all()
    metrics.OUTBOX_PENDING.set(pending[0])
    metrics.OUTBOX_OLDEST.set((now - pending[1]).total_seconds() if pending[1] else 0)
    metrics.OUTBOX_FAILED.set(failed or 0)
    metrics.SYSTEMS_STALE.set(stale or 0)
    metrics.INCIDENTS_OVERDUE.set(
        sum(
            1
            for severity, aware_at in open_incidents
            if now > aware_at + REPORTING_WINDOW.get(severity, timedelta(days=15))
        )
    )


@router.get("/metrics")
async def prometheus_metrics(request: Request, container: ContainerDep) -> Response:
    _authorize(request, container)
    await _refresh_business_gauges(container)
    body, content_type = metrics.render_metrics()
    return Response(body, media_type=content_type)
