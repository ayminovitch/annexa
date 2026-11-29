import re
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from annexa.documents.domain.builder import ComplianceDocument
from annexa.documents.infrastructure.exporters import (
    DOCX_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    document_to_docx,
    document_to_pdf,
    registration_to_docx,
)


class DocumentFormat(StrEnum):
    MARKDOWN = "markdown"
    DOCX = "docx"
    PDF = "pdf"


class RegistrationFormat(StrEnum):
    JSON = "json"
    DOCX = "docx"


EXTENSIONS = {DocumentFormat.MARKDOWN: "md", DocumentFormat.DOCX: "docx", DocumentFormat.PDF: "pdf"}


def slug(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()
    return cleaned[:60] or "ai-system"


def disposition(filename: str, *, inline: bool = False) -> str:
    ascii_name = filename.encode("ascii", "ignore").decode() or "document"
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


async def document_response(document: ComplianceDocument, fmt: DocumentFormat) -> Response:
    filename = f"{slug(document.system_name)}-{document.doc_type}.{EXTENSIONS[fmt]}"
    headers = {"X-Annexa-Gaps": str(len(document.gaps))}
    if fmt == DocumentFormat.DOCX:
        body = await run_in_threadpool(document_to_docx, document)
        headers["Content-Disposition"] = disposition(filename)
        return Response(body, media_type=DOCX_MEDIA_TYPE, headers=headers)
    if fmt == DocumentFormat.PDF:
        body = await run_in_threadpool(document_to_pdf, document)
        headers["Content-Disposition"] = disposition(filename)
        return Response(body, media_type=PDF_MEDIA_TYPE, headers=headers)
    headers["Content-Disposition"] = disposition(filename, inline=True)
    return Response(
        document.to_markdown(), media_type="text/markdown; charset=utf-8", headers=headers
    )


async def registration_docx_response(export: dict[str, Any], system_name: str) -> Response:
    body = await run_in_threadpool(registration_to_docx, export, system_name)
    return Response(
        body,
        media_type=DOCX_MEDIA_TYPE,
        headers={"Content-Disposition": disposition(f"{slug(system_name)}-annex-viii.docx")},
    )


def csv_safe(value: str) -> str:
    return f"'{value}" if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def learn_url(base: str, token: str) -> str:
    return f"{base.rstrip('/')}/learn/{token}"
