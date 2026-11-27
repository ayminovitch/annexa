import json
from collections.abc import AsyncIterator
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
