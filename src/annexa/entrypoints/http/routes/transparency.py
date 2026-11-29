import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from annexa.compliance.application.marking import MarkedMedia
from annexa.compliance.application.transparency import (
    TransparencyAnswers,
    TransparencyView,
)
from annexa.compliance.domain.marking import SourceType
from annexa.compliance.domain.media import MAX_MEDIA_BYTES, inspect_media
from annexa.compliance.domain.notices import NoticeLanguage
from annexa.compliance.domain.transparency import (
    MAX_TEXT,
    ContentType,
    FindingStatus,
    MarkingMethod,
    check_disclosure,
)
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep
from annexa.entrypoints.http.downloads import disposition, slug
from annexa.shared.domain.exceptions import PayloadTooLargeError
from annexa.shared.domain.ids import SystemId

router = APIRouter(tags=["Transparency (Article 50)"])
MEDIA_UPLOAD_PATHS = (
    "/transparency/inspect-media",
    "/console/transparency/inspect-media",
    "/transparency/mark-media",
    "/console/transparency/mark-media",
)

Text = Annotated[str, Field(max_length=MAX_TEXT)]


class AnswersIn(BaseModel):
    interacts_with_people: bool = False
    interaction_obvious: bool = False
    obvious_rationale: Text = ""
    disclosed_at_first_interaction: bool = False
    disclosure_text: Text = ""
    generates_synthetic_content: bool = False
    content_types: list[ContentType] = []
    assistive_editing_only: bool = False
    marking_method: MarkingMethod = MarkingMethod.NONE
    marking_detail: Text = ""
    emotion_or_biometric: bool = False
    exposed_persons_informed: bool = False
    deepfakes: bool = False
    deepfakes_labelled: bool = False
    artistic_work: bool = False
    public_interest_text: bool = False
    public_interest_labelled: bool = False
    editorial_review: bool = False
    accessible_format: bool = False

    def to_answers(self) -> TransparencyAnswers:
        values = self.model_dump()
        values["content_types"] = frozenset(self.content_types)
        return TransparencyAnswers(**values)


class UpdateIn(BaseModel):
    expected_version: int = Field(ge=0)
    answers: AnswersIn


class FindingOut(BaseModel):
    paragraph: str
    duty: str
    holder: str
    status: FindingStatus
    detail: str
    actions: list[str]


class TransparencyOut(BaseModel):
    system_id: uuid.UUID
    version: int
    updated_at: datetime | None
    answers: AnswersIn
    findings: list[FindingOut]
    gaps: int

    @classmethod
    def of(cls, view: TransparencyView) -> "TransparencyOut":
        p = view.profile
        answers = AnswersIn(
            **{
                name: getattr(p, name)
                for name in AnswersIn.model_fields
                if name not in {"content_types", "marking_method"}
            },
            content_types=sorted(p.content_types),
            marking_method=p.marking_method,
        )
        return cls(
            system_id=view.system.id,
            version=p.version,
            updated_at=p.updated_at,
            answers=answers,
            findings=[
                FindingOut(
                    paragraph=f.paragraph,
                    duty=f.duty,
                    holder=f.holder,
                    status=f.status,
                    detail=f.detail,
                    actions=list(f.actions),
                )
                for f in view.findings
            ],
            gaps=view.gaps,
        )


class NoticeOut(BaseModel):
    key: str
    paragraph: str
    where: str
    text: str


class DisclosureIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class DisclosureOut(BaseModel):
    passes: bool
    matched: list[str]
    problems: list[str]


class MediaOut(BaseModel):
    filename: str | None
    format: str
    size: int
    c2pa_manifest: bool
    ai_source_type: str | None
    ai_source_label: str | None
    machine_readable_marking: bool
    note: str


@router.get(
    "/systems/{system_id}/transparency",
    response_model=TransparencyOut,
    description="Article 50 answers for a system and what they mean, duty by duty.",
)
async def get_transparency(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> TransparencyOut:
    return TransparencyOut.of(await container.transparency.view(principal, SystemId(system_id)))


@router.put(
    "/systems/{system_id}/transparency",
    response_model=TransparencyOut,
    description="Replace the Article 50 answers. Send the version you read as expected_version.",
)
async def put_transparency(
    system_id: uuid.UUID, body: UpdateIn, principal: PrincipalDep, container: ContainerDep
) -> TransparencyOut:
    view = await container.transparency.update(
        principal,
        SystemId(system_id),
        body.answers.to_answers(),
        expected_version=body.expected_version,
    )
    return TransparencyOut.of(view)


@router.get(
    "/systems/{system_id}/transparency/notices",
    response_model=list[NoticeOut],
    description="Ready-to-use disclosure wording for the duties that apply to this system.",
)
async def transparency_notices(
    system_id: uuid.UUID,
    principal: PrincipalDep,
    container: ContainerDep,
    language: Annotated[NoticeLanguage, Query()] = NoticeLanguage.EN,
) -> list[NoticeOut]:
    notices = await container.transparency.notices(principal, SystemId(system_id), language)
    return [
        NoticeOut(key=n.key, paragraph=n.paragraph, where=n.where, text=n.text) for n in notices
    ]


@router.post(
    "/transparency/check-disclosure",
    response_model=DisclosureOut,
    description="Check that a chatbot's opening text tells people they are talking to an AI.",
)
async def check_disclosure_text(body: DisclosureIn, principal: PrincipalDep) -> DisclosureOut:
    result = check_disclosure(body.text)
    return DisclosureOut(
        passes=result.passes, matched=list(result.matched), problems=list(result.problems)
    )


async def read_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_MEDIA_BYTES + 1)
    if len(data) > MAX_MEDIA_BYTES:
        raise PayloadTooLargeError(f"Files must be at most {MAX_MEDIA_BYTES // 1_048_576} MB.")
    return data


@router.post(
    "/transparency/inspect-media",
    response_model=MediaOut,
    description="Look for C2PA content credentials and IPTC AI source type in a generated file.",
)
async def inspect_media_file(
    principal: PrincipalDep, file: Annotated[UploadFile, File()]
) -> MediaOut:
    result = inspect_media(await read_upload(file))
    return MediaOut(
        filename=file.filename,
        format=result.format,
        size=result.size,
        c2pa_manifest=result.c2pa_manifest,
        ai_source_type=result.ai_source_type,
        ai_source_label=result.ai_source_label,
        machine_readable_marking=result.machine_readable_marking,
        note=result.note,
    )


def marked_response(marked: MarkedMedia, filename: str | None) -> Response:
    stem = slug((filename or "generated").rsplit(".", 1)[0]) or "generated"
    return Response(
        marked.data,
        media_type=marked.mime_type,
        headers={
            "Content-Disposition": disposition(f"{stem}-marked.{marked.extension}"),
            "X-Annexa-Marking": ",".join(marked.methods),
        },
    )


@router.post(
    "/transparency/mark-media",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
    description=(
        "Add IPTC AI source metadata, and C2PA content credentials when a signing certificate "
        "is configured, to a generated file. Returns the marked file."
    ),
)
async def mark_media_file(
    principal: PrincipalDep,
    container: ContainerDep,
    file: Annotated[UploadFile, File()],
    source: Annotated[SourceType, Form()] = SourceType.CREATED,
    system_id: Annotated[uuid.UUID | None, Form()] = None,
) -> Response:
    marked = await container.marking.mark(
        principal,
        await read_upload(file),
        source=source,
        system_id=SystemId(system_id) if system_id else None,
        title=file.filename or "",
    )
    return marked_response(marked, file.filename)
