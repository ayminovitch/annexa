import csv
import io
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Request, status
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from annexa.compliance.application.literacy import LiteracyOverview, ModuleInput
from annexa.compliance.domain.literacy import (
    MAX_BODY,
    LearnerProgress,
    LearnerStatus,
    TrainingModule,
)
from annexa.entrypoints.http.console_support import Csrf
from annexa.entrypoints.http.deps import (
    ContainerDep,
    PrincipalDep,
    client_ip,
    enforce_rate_limit,
)
from annexa.entrypoints.http.downloads import csv_safe, disposition, learn_url
from annexa.entrypoints.http.routes.console import render
from annexa.shared.domain.exceptions import NotFoundError

router = APIRouter(tags=["AI literacy"])
public_router = APIRouter(prefix="/learn", include_in_schema=False)


class ModuleOut(BaseModel):
    id: uuid.UUID
    title: str
    summary: str
    body: str
    url: str | None
    groups: list[str]
    renewal_months: int | None
    revision: int
    active: bool
    version: int

    @classmethod
    def of(cls, m: TrainingModule) -> "ModuleOut":
        return cls(
            id=uuid.UUID(m.id),
            title=m.title,
            summary=m.summary,
            body=m.body,
            url=m.url,
            groups=list(m.groups),
            renewal_months=m.renewal_months,
            revision=m.revision,
            active=m.active,
            version=m.version,
        )


class ModuleIn(BaseModel):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    summary: Annotated[str, Field(max_length=500)] = ""
    body: Annotated[str, Field(max_length=MAX_BODY)] = ""
    url: Annotated[str, Field(max_length=500)] | None = None
    groups: list[Annotated[str, Field(max_length=60)]] = []
    renewal_months: Annotated[int, Field(ge=1, le=60)] | None = 12
    active: bool = True

    def data(self) -> ModuleInput:
        return ModuleInput(
            title=self.title,
            summary=self.summary,
            body=self.body,
            url=self.url,
            groups=tuple(self.groups),
            renewal_months=self.renewal_months,
            active=self.active,
        )


class ModuleUpdateIn(ModuleIn):
    expected_version: int = Field(ge=1)
    retrain: bool = False


class ItemOut(BaseModel):
    module_id: uuid.UUID
    status: LearnerStatus
    completed_at: datetime | None
    expires_at: datetime | None


class PersonOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    group: str
    active: bool
    has_link: bool
    complete: bool
    items: list[ItemOut]

    @classmethod
    def of(cls, p: LearnerProgress) -> "PersonOut":
        return cls(
            id=uuid.UUID(p.learner.id),
            name=p.learner.name,
            email=p.learner.email,
            group=p.learner.group,
            active=p.learner.active,
            has_link=p.learner.token_hash is not None,
            complete=p.complete,
            items=[
                ItemOut(
                    module_id=uuid.UUID(i.module.id),
                    status=i.status,
                    completed_at=i.completed_at,
                    expires_at=i.expires_at,
                )
                for i in p.items
            ],
        )


class CoverageOut(BaseModel):
    module_id: uuid.UUID
    required: int
    done: int


class OverviewOut(BaseModel):
    percent_complete: int | None
    people_complete: int
    people_active: int
    modules: list[ModuleOut]
    coverage: list[CoverageOut]
    people: list[PersonOut]

    @classmethod
    def of(cls, o: LiteracyOverview) -> "OverviewOut":
        return cls(
            percent_complete=o.percent,
            people_complete=o.complete,
            people_active=len(o.active_people),
            modules=[ModuleOut.of(m) for m in o.modules],
            coverage=[
                CoverageOut(module_id=uuid.UUID(c.module.id), required=c.required, done=c.done)
                for c in o.coverage
            ],
            people=[PersonOut.of(p) for p in o.people],
        )


class PersonIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    email: Annotated[str, Field(max_length=254)]
    group: Annotated[str, Field(max_length=60)] = ""


class ImportIn(BaseModel):
    people: Annotated[str, Field(max_length=500_000)]


class ImportOut(BaseModel):
    added: int
    updated: int


class ActiveIn(BaseModel):
    active: bool


class LinksIn(BaseModel):
    learner_ids: list[uuid.UUID] | None = None


class LinkOut(BaseModel):
    learner_id: uuid.UUID
    name: str
    email: str
    url: str


class CompletionIn(BaseModel):
    learner_id: uuid.UUID
    module_id: uuid.UUID
    completed_at: datetime
    note: Annotated[str, Field(max_length=500)] = ""


@router.get("/literacy", response_model=OverviewOut)
async def overview(principal: PrincipalDep, container: ContainerDep) -> OverviewOut:
    return OverviewOut.of(await container.literacy.overview(principal))


@router.post("/literacy/modules/starter", response_model=ImportOut)
async def starter(principal: PrincipalDep, container: ContainerDep) -> ImportOut:
    added = await container.literacy.add_starter_modules(principal)
    return ImportOut(added=added, updated=0)


@router.post("/literacy/modules", response_model=ModuleOut, status_code=status.HTTP_201_CREATED)
async def create_module(
    body: ModuleIn, principal: PrincipalDep, container: ContainerDep
) -> ModuleOut:
    return ModuleOut.of(await container.literacy.create_module(principal, body.data()))


@router.put("/literacy/modules/{module_id}", response_model=ModuleOut)
async def update_module(
    module_id: uuid.UUID, body: ModuleUpdateIn, principal: PrincipalDep, container: ContainerDep
) -> ModuleOut:
    module = await container.literacy.update_module(
        principal,
        str(module_id),
        body.data(),
        expected_version=body.expected_version,
        retrain=body.retrain,
    )
    return ModuleOut.of(module)


@router.post("/literacy/people", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
async def add_person(body: PersonIn, principal: PrincipalDep, container: ContainerDep) -> ImportOut:
    await container.literacy.add_learner(
        principal, name=body.name, email=body.email, group=body.group
    )
    return ImportOut(added=1, updated=0)


@router.post("/literacy/people/import", response_model=ImportOut)
async def import_people(
    body: ImportIn, principal: PrincipalDep, container: ContainerDep
) -> ImportOut:
    result = await container.literacy.import_learners(principal, body.people)
    return ImportOut(added=result.added, updated=result.updated)


@router.patch("/literacy/people/{learner_id}", status_code=status.HTTP_204_NO_CONTENT)
async def set_active(
    learner_id: uuid.UUID, body: ActiveIn, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.literacy.set_learner_active(principal, str(learner_id), body.active)


@router.post("/literacy/links", response_model=list[LinkOut])
async def issue_links(
    body: LinksIn, principal: PrincipalDep, container: ContainerDep
) -> list[LinkOut]:
    ids = [str(i) for i in body.learner_ids] if body.learner_ids is not None else None
    issued = await container.literacy.issue_links(principal, ids)
    base = container.settings.public_url
    return [
        LinkOut(
            learner_id=uuid.UUID(i.learner.id),
            name=i.learner.name,
            email=i.learner.email,
            url=learn_url(base, i.token),
        )
        for i in issued
    ]


@router.post("/literacy/completions", status_code=status.HTTP_201_CREATED)
async def record_completion(
    body: CompletionIn, principal: PrincipalDep, container: ContainerDep
) -> dict[str, str]:
    completion = await container.literacy.record_completion(
        principal,
        learner_id=str(body.learner_id),
        module_id=str(body.module_id),
        completed_at=body.completed_at,
        note=body.note,
    )
    return {"id": completion.id}


@router.get("/literacy/completions.csv", response_class=Response)
async def completions_csv(principal: PrincipalDep, container: ContainerDep) -> Response:
    rows = await container.literacy.completion_rows(principal)
    buffer = io.StringIO()
    fields = ["name", "email", "group", "module", "revision", "completed_at", "method", "note"]
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: csv_safe(str(v)) for k, v in row.items()})
    return Response(
        buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": disposition("ai-literacy-records.csv")},
    )


def _invalid(request: Request, container: ContainerDep) -> HTMLResponse:
    return render.page(request, container, "learn/page.html", {"page": None}, status_code=404)


@public_router.get("/{token}", response_class=HTMLResponse)
async def learn(token: str, request: Request, container: ContainerDep) -> Response:
    await enforce_rate_limit(container, f"learn:{client_ip(request)}", 60)
    try:
        page = await container.literacy.learner_page(token)
    except NotFoundError:
        return _invalid(request, container)
    return render.page(request, container, "learn/page.html", {"page": page, "token": token})


@public_router.get("/{token}/modules/{module_id}", response_class=HTMLResponse)
async def learn_module(
    token: str, module_id: str, request: Request, container: ContainerDep
) -> Response:
    await enforce_rate_limit(container, f"learn:{client_ip(request)}", 60)
    try:
        page = await container.literacy.learner_page(token)
    except NotFoundError:
        return _invalid(request, container)
    item = next((i for i in page.progress.items if i.module.id == module_id), None)
    if item is None:
        return _invalid(request, container)
    return render.page(
        request, container, "learn/module.html", {"page": page, "item": item, "token": token}
    )


@public_router.post(
    "/{token}/modules/{module_id}", response_class=HTMLResponse, dependencies=[Csrf]
)
async def attest(token: str, module_id: str, request: Request, container: ContainerDep) -> Response:
    await enforce_rate_limit(container, f"learn:{client_ip(request)}", 30)
    try:
        page = await container.literacy.attest(token, module_id)
    except NotFoundError:
        return _invalid(request, container)
    return render.page(
        request,
        container,
        "learn/page.html",
        {"page": page, "token": token, "done_module": module_id},
    )
