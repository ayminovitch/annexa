import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep, enforce_rate_limit
from annexa.identity.domain.entities import Permission
from annexa.identity.domain.policies import require
from annexa.regulation.application.services import AnswerEvent

router = APIRouter(tags=["Regulation"])
logger = structlog.get_logger()


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class SearchHit(BaseModel):
    reference: str
    heading: str
    text: str
    score: float


def sse_frame(event: str, data: str) -> str:
    lines = "".join(f"data: {line}\n" for line in data.splitlines() or [""])
    return f"event: {event}\n{lines}\n"


async def _frames(events: AsyncIterator[AnswerEvent]) -> AsyncIterator[str]:
    try:
        async for event in events:
            yield sse_frame(event.kind, event.data)
    except Exception as exc:
        logger.warning("ask_stream_failed", error=type(exc).__name__)
        yield sse_frame("error", json.dumps({"detail": "The answer stream failed."}))


@router.post(
    "/ask-the-act",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def ask_the_act(
    body: AskRequest, principal: PrincipalDep, container: ContainerDep
) -> StreamingResponse:
    await enforce_rate_limit(
        container,
        f"llm:{principal.tenant_id}",
        container.settings.rate_limit_llm_per_minute,
    )
    events = await container.regulation.ask(principal, body.question)
    return StreamingResponse(
        _frames(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/regulation/search", response_model=list[SearchHit])
async def search_regulation(
    principal: PrincipalDep,
    container: ContainerDep,
    q: Annotated[str, Query(min_length=2, max_length=500)],
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> list[SearchHit]:
    require(principal, Permission.REGULATION_ASK)
    hits = await container.regulation.search(q, limit)
    return [
        SearchHit(
            reference=h.chunk.reference,
            heading=h.chunk.heading,
            text=h.chunk.text,
            score=round(1 - h.distance, 4),
        )
        for h in hits
    ]


class WatchSourceOut(BaseModel):
    key: str
    name: str
    url: str
    description: str
    checked_at: datetime | None
    changed_at: datetime | None
    last_error: str | None


class WatchChangeOut(BaseModel):
    source: str
    name: str
    url: str
    detected_at: datetime
    added: list[str]
    removed: list[str]


class WatchOut(BaseModel):
    sources: list[WatchSourceOut]
    changes: list[WatchChangeOut]


@router.get(
    "/regulation/watch",
    response_model=WatchOut,
    description="The AI Act sources Annexa watches, when each was last checked, and what changed.",
)
async def regulation_watch(
    principal: PrincipalDep,
    container: ContainerDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> WatchOut:
    statuses, changes = await container.regulation_watch.overview(principal, limit)
    return WatchOut(
        sources=[
            WatchSourceOut(
                key=s.source.key,
                name=s.source.name,
                url=s.source.url,
                description=s.source.description,
                checked_at=s.snapshot.checked_at if s.snapshot else None,
                changed_at=s.snapshot.changed_at if s.snapshot else None,
                last_error=s.snapshot.last_error if s.snapshot else None,
            )
            for s in statuses
        ],
        changes=[
            WatchChangeOut(
                source=c.source_key,
                name=c.source_name,
                url=c.url,
                detected_at=c.detected_at,
                added=list(c.added),
                removed=list(c.removed),
            )
            for c in changes
        ],
    )
