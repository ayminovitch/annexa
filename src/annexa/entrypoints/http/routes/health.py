from datetime import datetime

import structlog
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from annexa.entrypoints.http.deps import ContainerDep

router = APIRouter(tags=["Platform"])
logger = structlog.get_logger()


class HealthResponse(BaseModel):
    status: str
    timestamp: datetime


@router.get("/health", response_model=HealthResponse)
@router.get("/health/live", response_model=HealthResponse)
async def live(container: ContainerDep) -> HealthResponse:
    return HealthResponse(status="ok", timestamp=container.clock.now())


@router.get("/health/ready")
async def ready(container: ContainerDep) -> JSONResponse:
    checks: dict[str, str] = {}
    try:
        async with container.database.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        logger.warning("readiness_database_failed", error=type(exc).__name__)
        checks["database"] = "unavailable"
    try:
        await container.redis.ping()
        checks["redis"] = "ok"
    except Exception as exc:
        logger.warning("readiness_redis_failed", error=type(exc).__name__)
        checks["redis"] = "unavailable"
    healthy = all(v == "ok" for v in checks.values())
    return JSONResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks},
        status_code=200 if healthy else 503,
    )
