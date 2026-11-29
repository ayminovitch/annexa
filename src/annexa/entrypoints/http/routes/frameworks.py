import csv
import io
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel

from annexa.compliance.domain.frameworks import (
    SIGNAL_LABELS,
    STATUS_LABELS,
    FrameworkReport,
    Status,
)
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep
from annexa.entrypoints.http.downloads import csv_safe, disposition

router = APIRouter(tags=["Frameworks"])


class ReportFormat(StrEnum):
    JSON = "json"
    CSV = "csv"


class CountsOut(BaseModel):
    evidenced: int
    partial: int
    gap: int
    not_applicable: int
    outside: int


class SignalOut(BaseModel):
    signal: str
    label: str
    status: Status
    detail: str


class ControlOut(BaseModel):
    id: str
    title: str
    group: str
    status: Status
    annexa: str
    partial_only: bool
    ai_act: list[str]
    signals: list[SignalOut]


class FrameworkOut(BaseModel):
    key: str
    name: str
    version: str
    source: str
    summary: str
    counts: CountsOut


class FrameworkReportOut(FrameworkOut):
    controls: list[ControlOut]


def counts(report: FrameworkReport) -> CountsOut:
    return CountsOut(**{status.value: report.count(status) for status in Status})


def framework_out(report: FrameworkReport) -> FrameworkOut:
    f = report.framework
    return FrameworkOut(
        key=f.key,
        name=f.name,
        version=f.version,
        source=f.source,
        summary=f.summary,
        counts=counts(report),
    )


def report_out(report: FrameworkReport) -> FrameworkReportOut:
    return FrameworkReportOut(
        **framework_out(report).model_dump(),
        controls=[
            ControlOut(
                id=r.control.id,
                title=r.control.title,
                group=r.control.group,
                status=r.status,
                annexa=r.control.annexa,
                partial_only=r.control.partial_only,
                ai_act=list(r.control.ai_act),
                signals=[
                    SignalOut(
                        signal=s.signal.value,
                        label=SIGNAL_LABELS[s.signal],
                        status=s.status,
                        detail=s.detail,
                    )
                    for s in r.signals
                ],
            )
            for r in report.controls
        ],
    )


def report_csv(report: FrameworkReport, generated: str) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Control",
            "Title",
            "Group",
            "Status",
            "How Annexa helps",
            "Evidence in Annexa",
            "AI Act",
            "Applicable",
            "Justification",
            "Owner",
        ]
    )
    for r in report.controls:
        writer.writerow(
            [
                csv_safe(value)
                for value in (
                    r.control.id,
                    r.control.title,
                    r.control.group,
                    STATUS_LABELS[r.status],
                    r.control.annexa or "Outside Annexa.",
                    "; ".join(f"{SIGNAL_LABELS[s.signal]}: {s.detail}" for s in r.signals),
                    ", ".join(r.control.ai_act),
                    "",
                    "",
                    "",
                )
            ]
        )
    return Response(
        buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": disposition(f"annexa-{report.framework.key}-{generated}.csv")
        },
    )


@router.get("/frameworks", response_model=list[FrameworkOut])
async def list_frameworks(principal: PrincipalDep, container: ContainerDep) -> list[FrameworkOut]:
    return [framework_out(r) for r in await container.frameworks.overview(principal)]


@router.get(
    "/frameworks/{key}",
    response_model=FrameworkReportOut,
    responses={200: {"content": {"text/csv": {}}}},
    description=(
        "Map the organisation's Annexa records to a framework's controls. "
        "With format=csv, a spreadsheet to start a Statement of Applicability."
    ),
)
async def framework_report(
    key: str,
    principal: PrincipalDep,
    container: ContainerDep,
    fmt: Annotated[ReportFormat, Query(alias="format")] = ReportFormat.JSON,
) -> FrameworkReportOut | Response:
    report = await container.frameworks.report(principal, key)
    if fmt == ReportFormat.CSV:
        return report_csv(report, f"{container.clock.now():%Y%m%d}")
    return report_out(report)
