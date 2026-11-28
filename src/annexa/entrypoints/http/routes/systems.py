import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field

from annexa.assessment.application.services import UNSET
from annexa.assessment.domain.entities import Assessment, Screening
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep, enforce_rate_limit
from annexa.entrypoints.http.downloads import DocumentFormat, document_response
from annexa.identity.domain.entities import Permission
from annexa.identity.domain.policies import require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.rules.application.engine import evaluate_obligations
from annexa.shared.domain.ids import AssessmentId, SystemId

router = APIRouter(tags=["AI systems"])


class SystemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    repository: str | None = Field(default=None, max_length=200)


class SystemUpdate(BaseModel):
    version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    repository: str | None = Field(default=None, max_length=200)


class SystemOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    repository: str | None
    state: SystemState
    provider_role: ProviderRole
    risk_tier: RiskTier
    article_6_3_exempt: bool
    owner_id: uuid.UUID
    version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, s: AISystem) -> "SystemOut":
        return cls(
            id=s.id,
            name=s.name,
            description=s.description,
            repository=s.repository,
            state=s.state,
            provider_role=s.provider_role,
            risk_tier=s.risk_tier,
            article_6_3_exempt=s.article_6_3_exempt,
            owner_id=s.owner_id,
            version=s.version,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )


class SystemPageOut(BaseModel):
    items: list[SystemOut]
    total: int
    limit: int
    offset: int


class ScreeningOut(BaseModel):
    risk_tier: RiskTier
    provider_role: ProviderRole
    justification: str
    references: list[str]
    confidence: float | None
    method: str

    @classmethod
    def of(cls, s: Screening) -> "ScreeningOut":
        return cls(
            risk_tier=s.risk_tier,
            provider_role=s.provider_role,
            justification=s.justification,
            references=list(s.references),
            confidence=s.confidence,
            method=s.method.value,
        )


class AssessmentOut(BaseModel):
    id: uuid.UUID
    system_id: uuid.UUID
    status: str
    proposal: ScreeningOut
    rulepack_version: str
    requested_by: uuid.UUID | None
    created_at: datetime
    final_tier: RiskTier | None
    final_role: ProviderRole | None
    decision_note: str | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    overridden: bool
    article_6_3_rationale: str | None

    @classmethod
    def of(cls, a: Assessment) -> "AssessmentOut":
        return cls(
            id=a.id,
            system_id=a.system_id,
            status=a.status.value,
            proposal=ScreeningOut.of(a.screening),
            rulepack_version=a.rulepack_version,
            requested_by=a.requested_by,
            created_at=a.created_at,
            final_tier=a.final_tier,
            final_role=a.final_role,
            decision_note=a.decision_note,
            decided_by=a.decided_by,
            decided_at=a.decided_at,
            overridden=a.overridden,
            article_6_3_rationale=a.article_6_3_rationale,
        )


class DecisionIn(BaseModel):
    approve: bool
    note: str = Field(min_length=1, max_length=4000)
    risk_tier: RiskTier | None = None
    provider_role: ProviderRole | None = None
    article_6_3_rationale: str | None = Field(default=None, max_length=4000)
    profiles_natural_persons: bool = False


class ScreeningRequest(BaseModel):
    description: str = Field(min_length=3, max_length=5000)


class ObligationOut(BaseModel):
    id: str
    title: str
    article: str
    applies_from: date
    in_force: bool
    source: str
    note: str | None


class ObligationsOut(BaseModel):
    rulepack_version: str
    risk_tier: RiskTier
    provider_role: ProviderRole
    obligations: list[ObligationOut]


@router.post("/screenings", response_model=ScreeningOut)
async def screen(
    body: ScreeningRequest, principal: PrincipalDep, container: ContainerDep
) -> ScreeningOut:
    require(principal, Permission.SYSTEMS_READ)
    await enforce_rate_limit(
        container,
        f"llm:{principal.tenant_id}",
        container.settings.rate_limit_llm_per_minute,
    )
    return ScreeningOut.of(await container.register.preview(body.description))


@router.post("/systems", response_model=SystemOut, status_code=status.HTTP_201_CREATED)
async def create_system(
    body: SystemCreate,
    principal: PrincipalDep,
    container: ContainerDep,
    response: Response,
) -> SystemOut:
    system = await container.register.create_system(
        principal,
        name=body.name,
        description=body.description,
        repository=body.repository,
    )
    response.headers["Location"] = f"/systems/{system.id}"
    return SystemOut.of(system)


@router.get("/systems", response_model=SystemPageOut)
async def list_systems(
    principal: PrincipalDep,
    container: ContainerDep,
    state: SystemState | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SystemPageOut:
    page = await container.register.list_systems(principal, limit=limit, offset=offset, state=state)
    return SystemPageOut(
        items=[SystemOut.of(s) for s in page.items],
        total=page.total,
        limit=limit,
        offset=offset,
    )


@router.get("/systems/{system_id}", response_model=SystemOut)
async def get_system(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> SystemOut:
    return SystemOut.of(await container.register.get_system(principal, SystemId(system_id)))


@router.patch("/systems/{system_id}", response_model=SystemOut)
async def update_system(
    system_id: uuid.UUID,
    body: SystemUpdate,
    principal: PrincipalDep,
    container: ContainerDep,
) -> SystemOut:
    repository: str | None | object = (
        body.repository if "repository" in body.model_fields_set else UNSET
    )
    system = await container.register.update_system(
        principal,
        SystemId(system_id),
        expected_version=body.version,
        name=body.name,
        description=body.description,
        repository=repository,
    )
    return SystemOut.of(system)


@router.post("/systems/{system_id}/retire", response_model=SystemOut)
async def retire_system(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> SystemOut:
    return SystemOut.of(await container.register.retire_system(principal, SystemId(system_id)))


@router.post(
    "/systems/{system_id}/assessments",
    response_model=AssessmentOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Assessments"],
)
async def request_assessment(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> AssessmentOut:
    await enforce_rate_limit(
        container,
        f"llm:{principal.tenant_id}",
        container.settings.rate_limit_llm_per_minute,
    )
    assessment = await container.register.request_assessment(principal, SystemId(system_id))
    return AssessmentOut.of(assessment)


@router.get(
    "/systems/{system_id}/assessments",
    response_model=list[AssessmentOut],
    tags=["Assessments"],
)
async def list_assessments(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> list[AssessmentOut]:
    items = await container.register.list_assessments(principal, SystemId(system_id))
    return [AssessmentOut.of(a) for a in items]


@router.post(
    "/systems/{system_id}/assessments/{assessment_id}/decision",
    response_model=AssessmentOut,
    tags=["Assessments"],
)
async def decide(
    system_id: uuid.UUID,
    assessment_id: uuid.UUID,
    body: DecisionIn,
    principal: PrincipalDep,
    container: ContainerDep,
) -> AssessmentOut:
    assessment = await container.register.decide_assessment(
        principal,
        SystemId(system_id),
        AssessmentId(assessment_id),
        approve=body.approve,
        note=body.note,
        tier=body.risk_tier,
        role=body.provider_role,
        article_6_3_rationale=body.article_6_3_rationale,
        profiles_natural_persons=body.profiles_natural_persons,
    )
    return AssessmentOut.of(assessment)


@router.get(
    "/systems/{system_id}/obligations",
    response_model=ObligationsOut,
    tags=["Obligations"],
)
async def system_obligations(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> ObligationsOut:
    system = await container.register.get_system(principal, SystemId(system_id))
    today = container.clock.now().date()
    items = evaluate_obligations(
        system.provider_role,
        system.risk_tier,
        container.rulepack,
        article_6_3_exempt=system.article_6_3_exempt,
    )
    return ObligationsOut(
        rulepack_version=container.rulepack.version,
        risk_tier=system.risk_tier,
        provider_role=system.provider_role,
        obligations=[
            ObligationOut(
                id=o.id,
                title=o.title,
                article=o.article,
                applies_from=o.applies_from,
                in_force=o.applies_from <= today,
                source=str(o.source),
                note=o.note,
            )
            for o in items
        ],
    )


@router.get(
    "/systems/{system_id}/documents/{doc_type}",
    response_class=Response,
    tags=["Documents"],
    description="Draft a compliance document as Markdown, Word or PDF.",
    responses={
        200: {
            "content": {
                "text/markdown": {},
                "application/pdf": {},
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {},
            }
        }
    },
)
async def generate_document(
    system_id: uuid.UUID,
    doc_type: str,
    principal: PrincipalDep,
    container: ContainerDep,
    fmt: Annotated[DocumentFormat, Query(alias="format")] = DocumentFormat.MARKDOWN,
) -> Response:
    document = await container.documents.generate(principal, SystemId(system_id), doc_type)
    return await document_response(document, fmt)
