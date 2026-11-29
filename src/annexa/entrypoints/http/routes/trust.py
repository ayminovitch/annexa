import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from annexa.compliance.application.trust import TrustPageInput, TrustSettings
from annexa.compliance.domain.due_diligence import MAX_QUESTION, MAX_QUESTIONS, TOPIC_LABELS
from annexa.compliance.domain.trust import MAX_INTRO, MAX_SUMMARY
from annexa.entrypoints.http.deps import (
    ContainerDep,
    PrincipalDep,
    client_ip,
    enforce_rate_limit,
)
from annexa.entrypoints.http.routes.console import render
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState

router = APIRouter(tags=["Trust page"])
public_router = APIRouter(include_in_schema=False)


class CandidateOut(BaseModel):
    system_id: uuid.UUID
    name: str
    state: SystemState
    risk_tier: RiskTier
    published: bool
    publishable: bool
    summary: str


class TrustPageOut(BaseModel):
    enabled: bool
    slug: str
    url: str | None
    headline: str
    intro: str
    contact_email: str | None
    version: int
    updated_at: datetime | None
    systems: list[CandidateOut]

    @classmethod
    def of(cls, s: TrustSettings, base: str) -> "TrustPageOut":
        page = s.page
        return cls(
            enabled=page.enabled,
            slug=page.slug,
            url=f"{base.rstrip('/')}/trust/{page.slug}" if page.slug else None,
            headline=page.headline,
            intro=page.intro,
            contact_email=page.contact_email,
            version=page.version,
            updated_at=page.updated_at,
            systems=[
                CandidateOut(
                    system_id=c.system.id,
                    name=c.system.name,
                    state=c.system.state,
                    risk_tier=c.system.risk_tier,
                    published=c.published,
                    publishable=c.publishable,
                    summary=c.summary,
                )
                for c in s.candidates
            ],
        )


class TrustPageIn(BaseModel):
    expected_version: int = Field(ge=0)
    enabled: bool
    slug: Annotated[str, Field(max_length=48)]
    headline: Annotated[str, Field(max_length=200)] = ""
    intro: Annotated[str, Field(max_length=MAX_INTRO)] = ""
    contact_email: Annotated[str, Field(max_length=254)] | None = None
    systems: dict[uuid.UUID, Annotated[str, Field(max_length=MAX_SUMMARY)]] = {}


class AnswersIn(BaseModel):
    questions: Annotated[str, Field(max_length=MAX_QUESTIONS * (MAX_QUESTION + 2))]


class DraftOut(BaseModel):
    question: str
    topic: str
    topic_label: str
    answer: str
    needs_input: bool
    basis: list[str]


class DraftSetOut(BaseModel):
    mode: str
    answers: list[DraftOut]


class PublicSystemOut(BaseModel):
    name: str
    summary: str
    risk_tier: str
    built_in_house: bool
    supplier: str | None
    transparency_covered: bool


class PublicPageOut(BaseModel):
    organisation: str
    headline: str
    intro: str
    contact_email: str | None
    updated_at: datetime | None
    human_review_of_every_classification: bool
    two_person_approval: bool
    signed_evidence_ledger: bool
    ai_literacy_training: bool
    rule_pack: str
    systems: list[PublicSystemOut]


@router.get("/trust-page", response_model=TrustPageOut)
async def get_trust_page(principal: PrincipalDep, container: ContainerDep) -> TrustPageOut:
    settings = await container.trust.settings(principal)
    return TrustPageOut.of(settings, container.settings.public_url)


@router.put("/trust-page", response_model=TrustPageOut)
async def put_trust_page(
    body: TrustPageIn, principal: PrincipalDep, container: ContainerDep
) -> TrustPageOut:
    await container.trust.update(
        principal,
        TrustPageInput(
            enabled=body.enabled,
            slug=body.slug,
            headline=body.headline,
            intro=body.intro,
            contact_email=body.contact_email,
            systems={str(k): v for k, v in body.systems.items()},
        ),
        expected_version=body.expected_version,
    )
    settings = await container.trust.settings(principal)
    return TrustPageOut.of(settings, container.settings.public_url)


@router.post("/trust/answers", response_model=DraftSetOut)
async def draft_answers(
    body: AnswersIn, principal: PrincipalDep, container: ContainerDep
) -> DraftSetOut:
    await enforce_rate_limit(
        container, f"llm:{principal.tenant_id}", container.settings.rate_limit_llm_per_minute
    )
    drafts = await container.trust.draft_answers(principal, body.questions)
    return DraftSetOut(
        mode=drafts.mode,
        answers=[
            DraftOut(
                question=a.question,
                topic=a.topic,
                topic_label=TOPIC_LABELS.get(a.topic, a.topic),
                answer=a.answer,
                needs_input=a.needs_input,
                basis=list(a.basis),
            )
            for a in drafts.answers
        ],
    )


@public_router.get("/trust/{slug}", response_class=HTMLResponse)
async def public_page(slug: str, request: Request, container: ContainerDep) -> Response:
    await enforce_rate_limit(container, f"trust:{client_ip(request)}", 120)
    page = await container.trust.public(slug)
    if page is None:
        return render.page(request, container, "trust/page.html", {"page": None}, status_code=404)
    return render.page(request, container, "trust/page.html", {"page": page})


@public_router.get("/trust/{slug}/feed.json")
async def public_feed(slug: str, request: Request, container: ContainerDep) -> Response:
    await enforce_rate_limit(container, f"trust:{client_ip(request)}", 120)
    page = await container.trust.public(slug)
    if page is None:
        return JSONResponse({"detail": "Not found"}, status_code=404)
    body = PublicPageOut(
        organisation=page.organisation,
        headline=page.headline,
        intro=page.intro,
        contact_email=page.contact_email,
        updated_at=page.updated_at,
        human_review_of_every_classification=True,
        two_person_approval=page.four_eyes,
        signed_evidence_ledger=page.signed_evidence,
        ai_literacy_training=page.literacy,
        rule_pack=page.rulepack_version,
        systems=[
            PublicSystemOut(
                name=s.name,
                summary=s.summary,
                risk_tier=s.tier,
                built_in_house=s.supplier is None and s.role == ProviderRole.PROVIDER,
                supplier=s.supplier,
                transparency_covered=s.transparency_covered,
            )
            for s in page.systems
        ],
    )
    return JSONResponse(body.model_dump(mode="json"), headers={"Access-Control-Allow-Origin": "*"})
