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
    first_sequence: int
    merkle_root: str
    head_hash: str
    broken_at_sequence: int | None
    reason: str | None
    checkpoints_verified: int
    checkpoint_failures: list[str]


class CheckpointOut(BaseModel):
    sequence_no: int
    head_hash: str
    merkle_root: str
    created_at: datetime
    key_id: str
    signature: str


class LedgerKeyOut(BaseModel):
    algorithm: str
    key_id: str
    public_key: str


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
    report = await container.evidence.verify(principal, SystemId(system_id))
    return VerifyLedgerResponse(
        valid=report.valid,
        entry_count=report.chain.entry_count,
        first_sequence=report.first_sequence,
        merkle_root=report.chain.merkle_root,
        head_hash=report.chain.head_hash,
        broken_at_sequence=report.chain.broken_at_sequence,
        reason=report.chain.reason,
        checkpoints_verified=report.checkpoints_verified,
        checkpoint_failures=report.checkpoint_failures,
    )


@router.get("/systems/{system_id}/ledger/checkpoints", response_model=list[CheckpointOut])
async def ledger_checkpoints(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> list[CheckpointOut]:
    items = await container.evidence.checkpoints(principal, SystemId(system_id))
    return [
        CheckpointOut(
            sequence_no=c.sequence_no,
            head_hash=c.head_hash,
            merkle_root=c.merkle_root,
            created_at=c.created_at,
            key_id=c.key_id,
            signature=c.signature,
        )
        for c in items
    ]


@router.get("/.well-known/annexa-ledger-key", response_model=LedgerKeyOut)
async def ledger_key(container: ContainerDep) -> LedgerKeyOut:
    return LedgerKeyOut(
        algorithm="Ed25519",
        key_id=container.signer.key_id,
        public_key=container.signer.public_key,
    )
