import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Response, status
from pydantic import BaseModel, Field

from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep
from annexa.evidence.application.service import IngestEvidenceCommand
from annexa.evidence.domain.ledger import EvidenceEntry
from annexa.shared.domain.ids import SystemId

router = APIRouter(tags=["Evidence"])


class IngestEvidenceRequest(BaseModel):
    system_id: uuid.UUID
    model: str = Field(min_length=1, max_length=100)
    model_version: str = Field(min_length=1, max_length=100)
    latency_ms: int = Field(ge=0, le=86_400_000)
    tokens_used: int = Field(ge=0, le=100_000_000)
    decision_outcome: str = Field(min_length=1, max_length=100)
    human_override: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)


class EvidenceOut(BaseModel):
    id: uuid.UUID
    system_id: uuid.UUID
    sequence_no: int
    recorded_at: datetime
    model: str
    model_version: str
    decision_outcome: str
    human_override: bool
    entry_hash: str
    prev_hash: str
    payload_hash: str

    @classmethod
    def of(cls, e: EvidenceEntry) -> "EvidenceOut":
        f = e.fields
        return cls(
            id=e.id,
            system_id=f.system_id,
            sequence_no=f.sequence_no,
            recorded_at=f.recorded_at,
            model=f.model,
            model_version=f.model_version,
            decision_outcome=f.decision_outcome,
            human_override=f.human_override,
            entry_hash=e.entry_hash,
            prev_hash=f.prev_hash,
            payload_hash=f.payload_hash,
        )


class IngestEvidenceResponse(EvidenceOut):
    deduplicated: bool


class VerifyLedgerResponse(BaseModel):
    valid: bool
    entry_count: int
    merkle_root: str
    head_hash: str
    broken_at_sequence: int | None
    reason: str | None


@router.post(
    "/evidence",
    response_model=IngestEvidenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_evidence(
    body: IngestEvidenceRequest,
    response: Response,
    principal: PrincipalDep,
    container: ContainerDep,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)],
) -> IngestEvidenceResponse:
    result = await container.evidence.ingest(
        principal,
        IngestEvidenceCommand(
            system_id=SystemId(body.system_id),
            idempotency_key=idempotency_key,
            model=body.model,
            model_version=body.model_version,
            latency_ms=body.latency_ms,
            tokens_used=body.tokens_used,
            decision_outcome=body.decision_outcome,
            human_override=body.human_override,
            payload=body.payload,
        ),
    )
    if result.deduplicated:
        response.status_code = status.HTTP_200_OK
    return IngestEvidenceResponse(
        **EvidenceOut.of(result.entry).model_dump(), deduplicated=result.deduplicated
    )


@router.get("/systems/{system_id}/evidence", response_model=list[EvidenceOut])
async def list_evidence(
    system_id: uuid.UUID,
    principal: PrincipalDep,
    container: ContainerDep,
    after_sequence: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[EvidenceOut]:
    entries = await container.evidence.list_entries(
        principal, SystemId(system_id), after_sequence=after_sequence, limit=limit
    )
    return [EvidenceOut.of(e) for e in entries]


@router.get("/systems/{system_id}/ledger/verify", response_model=VerifyLedgerResponse)
async def verify_ledger(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> VerifyLedgerResponse:
    result = await container.evidence.verify(principal, SystemId(system_id))
    return VerifyLedgerResponse(
        valid=result.valid,
        entry_count=result.entry_count,
        merkle_root=result.merkle_root,
        head_hash=result.head_hash,
        broken_at_sequence=result.broken_at_sequence,
        reason=result.reason,
    )
