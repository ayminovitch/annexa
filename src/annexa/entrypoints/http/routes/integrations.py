import json
import re
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError, field_validator

from annexa.drift.application.service import CiEvent, CiEventKind
from annexa.drift.domain.bom import BomSnapshot
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep
from annexa.notifications.domain.outbox import NotificationChannel, NotificationTarget
from annexa.shared.domain.exceptions import InvalidInputError, PayloadTooLargeError
from annexa.shared.domain.ids import NotificationTargetId, TenantId

router = APIRouter(tags=["Integrations"])

REPOSITORY = re.compile(r"^(?!\.)[A-Za-z0-9_.-]{1,100}/(?!\.)[A-Za-z0-9_.-]{1,100}$")


class CiEventPayload(BaseModel):
    event: CiEventKind
    repository: str
    head_sha: str = Field(pattern=r"^[0-9a-f]{7,64}$")
    pr_number: int | None = Field(default=None, ge=1)
    ai_bom: dict[str, Any]

    @field_validator("repository")
    @classmethod
    def _repository(cls, value: str) -> str:
        if not REPOSITORY.match(value):
            raise ValueError("repository must look like 'owner/name'")
        return value


class DriftResponse(BaseModel):
    duplicate: bool
    has_drift: bool
    added: int
    removed: int
    changed: int
    stale_systems: list[str]
    affected_systems: list[str]
    baseline_updated: bool


class WebhookSecretOut(BaseModel):
    secret: str
    url_path: str


class TargetIn(BaseModel):
    channel: NotificationChannel
    destination: str = Field(min_length=3, max_length=500)
    event_types: list[str] = Field(default_factory=lambda: ["*"], min_length=1)
    options: dict[str, str] = Field(default_factory=dict, max_length=10)
    secrets: dict[str, str] = Field(default_factory=dict, max_length=5)


class TargetOut(BaseModel):
    id: uuid.UUID
    channel: NotificationChannel
    destination: str
    event_types: list[str]
    active: bool
    created_at: datetime
    options: dict[str, str]
    has_secrets: bool

    @classmethod
    def of(cls, t: NotificationTarget) -> "TargetOut":
        return cls(
            id=t.id,
            channel=t.channel,
            destination=t.destination,
            event_types=sorted(t.event_types),
            active=t.active,
            created_at=t.created_at,
            options=dict(t.options),
            has_secrets=t.credentials is not None,
        )


@router.post("/webhooks/ci/{tenant_id}", response_model=DriftResponse)
async def ci_webhook(
    tenant_id: uuid.UUID,
    request: Request,
    container: ContainerDep,
    signature: Annotated[str | None, Header(alias="X-Annexa-Signature-256")] = None,
    delivery_id: Annotated[str | None, Header(alias="X-Annexa-Delivery", max_length=100)] = None,
) -> DriftResponse:
    limit = container.settings.max_webhook_bytes
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise PayloadTooLargeError(f"Webhook payload exceeds {limit} bytes.")
        chunks.append(chunk)
    raw = b"".join(chunks)

    tenant = TenantId(tenant_id)
    await container.drift.authenticate(tenant, raw, signature)
    if not delivery_id:
        raise InvalidInputError("X-Annexa-Delivery header is required.")
    try:
        payload = CiEventPayload.model_validate(json.loads(raw))
        bom = BomSnapshot.from_cyclonedx(payload.ai_bom)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InvalidInputError("Body is not valid JSON.") from exc
    except (ValidationError, ValueError) as exc:
        raise InvalidInputError(f"Invalid CI event: {exc}") from exc
    if payload.event == CiEventKind.PULL_REQUEST and payload.pr_number is None:
        raise InvalidInputError("pull_request events need pr_number.")

    result = await container.drift.handle(
        tenant,
        delivery_id,
        CiEvent(
            kind=payload.event,
            repository=payload.repository,
            head_sha=payload.head_sha,
            pr_number=payload.pr_number,
            bom=bom,
        ),
    )
    return DriftResponse(**result.__dict__)


@router.post("/integrations/ci/secret", response_model=WebhookSecretOut)
async def rotate_ci_secret(principal: PrincipalDep, container: ContainerDep) -> WebhookSecretOut:
    secret = await container.identity.rotate_webhook_secret(principal)
    return WebhookSecretOut(secret=secret, url_path=f"/webhooks/ci/{principal.tenant_id}")


@router.post(
    "/integrations/notification-targets",
    response_model=TargetOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_target(body: TargetIn, principal: PrincipalDep, container: ContainerDep) -> TargetOut:
    target = await container.notification_targets.add(
        principal,
        channel=body.channel,
        destination=body.destination,
        event_types=set(body.event_types),
        options=body.options,
        secrets=body.secrets,
    )
    return TargetOut.of(target)


@router.get("/integrations/notification-targets", response_model=list[TargetOut])
async def list_targets(principal: PrincipalDep, container: ContainerDep) -> list[TargetOut]:
    return [TargetOut.of(t) for t in await container.notification_targets.list_targets(principal)]


@router.delete(
    "/integrations/notification-targets/{target_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_target(
    target_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.notification_targets.remove(principal, NotificationTargetId(target_id))


@router.post(
    "/integrations/slack/{target_id}/interactions",
    include_in_schema=False,
)
async def slack_interactions(
    target_id: uuid.UUID,
    request: Request,
    container: ContainerDep,
    timestamp: Annotated[str, Header(alias="X-Slack-Request-Timestamp", max_length=20)] = "",
    signature: Annotated[str, Header(alias="X-Slack-Signature", max_length=100)] = "",
) -> Response:
    reply = await container.slack_approvals.handle(
        NotificationTargetId(target_id),
        timestamp=timestamp,
        signature=signature,
        body=await request.body(),
    )
    if reply.body is not None:
        return JSONResponse(reply.body, status_code=reply.status)
    return Response(status_code=reply.status)
