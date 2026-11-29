import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from annexa.compliance.application.suppliers import SupplierDetails, SupplierView
from annexa.compliance.domain.catalog import CatalogEntry
from annexa.compliance.domain.suppliers import Question, QuestionnaireStatus
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep
from annexa.entrypoints.http.routes.systems import SystemOut
from annexa.inventory.domain.value_objects import RiskTier
from annexa.shared.domain.ids import SystemId

router = APIRouter(tags=["Suppliers"])

Name = Annotated[str, Field(max_length=200)]


class CatalogEntryOut(BaseModel):
    key: str
    name: str
    vendor: str
    website: str
    category: str
    description: str

    @classmethod
    def of(cls, e: CatalogEntry) -> "CatalogEntryOut":
        return cls(**{f: getattr(e, f) for f in cls.model_fields})


class CatalogOut(BaseModel):
    version: str
    tools: list[CatalogEntryOut]


class FromCatalogIn(BaseModel):
    catalog_key: str = Field(max_length=80)
    name: Name | None = None
    description: Annotated[str, Field(max_length=4000)] | None = None


class QuestionOut(BaseModel):
    key: str
    text: str
    help: str
    article: str | None
    kind: str

    @classmethod
    def of(cls, q: Question) -> "QuestionOut":
        return cls(key=q.key, text=q.text, help=q.help, article=q.article, kind=q.kind.value)


class QuestionnaireOut(BaseModel):
    id: uuid.UUID
    status: QuestionnaireStatus
    tier: RiskTier | None
    recipient_email: str | None
    created_at: datetime
    expires_at: datetime
    answered_at: datetime | None
    respondent: str
    answers: dict[str, str]


class SupplierOut(BaseModel):
    system_id: uuid.UUID
    supplier_name: str
    product: str
    website: str | None
    contact_email: str | None
    contract_owner: str
    catalog_key: str | None
    version: int
    questionnaire: QuestionnaireOut | None
    questions: list[QuestionOut]
    missing: list[str]
    review_due: datetime | None
    review_overdue: bool

    @classmethod
    def of(cls, v: SupplierView) -> "SupplierOut":
        q = v.questionnaire
        return cls(
            system_id=v.system.id,
            supplier_name=v.record.supplier_name,
            product=v.record.product,
            website=v.record.website,
            contact_email=v.record.contact_email,
            contract_owner=v.record.contract_owner,
            catalog_key=v.record.catalog_key,
            version=v.record.version,
            questionnaire=QuestionnaireOut(
                id=uuid.UUID(q.id),
                status=v.status or QuestionnaireStatus.SENT,
                tier=q.tier,
                recipient_email=q.recipient_email,
                created_at=q.created_at,
                expires_at=q.expires_at,
                answered_at=q.answered_at,
                respondent=q.respondent,
                answers=q.answers,
            )
            if q is not None
            else None,
            questions=[QuestionOut.of(x) for x in v.questions],
            missing=[x.key for x in v.missing],
            review_due=v.review_due,
            review_overdue=v.review_overdue,
        )


class SupplierIn(BaseModel):
    expected_version: int = Field(ge=0)
    supplier_name: Name
    product: Name = ""
    website: Annotated[str, Field(max_length=500)] | None = None
    contact_email: Annotated[str, Field(max_length=254)] | None = None
    contract_owner: Name = ""

    def details(self) -> SupplierDetails:
        return SupplierDetails(
            supplier_name=self.supplier_name,
            product=self.product,
            website=self.website,
            contact_email=self.contact_email,
            contract_owner=self.contract_owner,
        )


class QuestionnaireIn(BaseModel):
    recipient_email: Annotated[str, Field(max_length=254)] | None = None


class SentOut(BaseModel):
    id: uuid.UUID
    url: str
    expires_at: datetime


def questionnaire_url(base: str, token: str) -> str:
    return f"{base.rstrip('/')}/supplier/{token}"


@router.get("/catalog/ai-tools", response_model=CatalogOut)
async def catalog(principal: PrincipalDep, container: ContainerDep) -> CatalogOut:
    return CatalogOut(
        version=container.catalog.version,
        tools=[CatalogEntryOut.of(e) for e in container.catalog.entries],
    )


@router.post("/systems/from-catalog", response_model=SystemOut, status_code=status.HTTP_201_CREATED)
async def add_from_catalog(
    body: FromCatalogIn, principal: PrincipalDep, container: ContainerDep
) -> SystemOut:
    system = await container.suppliers.add_from_catalog(
        principal, body.catalog_key, name=body.name, description=body.description
    )
    return SystemOut.of(system)


@router.get("/suppliers", response_model=list[SupplierOut])
async def list_suppliers(principal: PrincipalDep, container: ContainerDep) -> list[SupplierOut]:
    return [SupplierOut.of(v) for v in await container.suppliers.overview(principal)]


@router.get("/systems/{system_id}/supplier", response_model=SupplierOut)
async def get_supplier(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> SupplierOut:
    return SupplierOut.of(await container.suppliers.view(principal, SystemId(system_id)))


@router.put("/systems/{system_id}/supplier", response_model=SupplierOut)
async def put_supplier(
    system_id: uuid.UUID, body: SupplierIn, principal: PrincipalDep, container: ContainerDep
) -> SupplierOut:
    view = await container.suppliers.update(
        principal, SystemId(system_id), body.details(), expected_version=body.expected_version
    )
    return SupplierOut.of(view)


@router.post(
    "/systems/{system_id}/supplier/questionnaire",
    response_model=SentOut,
    status_code=status.HTTP_201_CREATED,
)
async def send_questionnaire(
    system_id: uuid.UUID,
    body: QuestionnaireIn,
    principal: PrincipalDep,
    container: ContainerDep,
) -> SentOut:
    sent = await container.suppliers.send_questionnaire(
        principal, SystemId(system_id), recipient_email=body.recipient_email
    )
    return SentOut(
        id=uuid.UUID(sent.questionnaire.id),
        url=questionnaire_url(container.settings.public_url, sent.token),
        expires_at=sent.questionnaire.expires_at,
    )


@router.delete(
    "/systems/{system_id}/supplier/questionnaire", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_questionnaire(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.suppliers.revoke_questionnaire(principal, SystemId(system_id))
