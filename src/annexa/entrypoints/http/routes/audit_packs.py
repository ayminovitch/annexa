import uuid
from typing import Annotated

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from annexa.documents.domain.audit_pack import PackReport
from annexa.documents.infrastructure.audit_pack import verify_pack
from annexa.entrypoints.audit_pack import AuditPack, build_audit_pack
from annexa.entrypoints.di import Container
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep, enforce_rate_limit
from annexa.entrypoints.http.downloads import disposition
from annexa.identity.domain.entities import Principal
from annexa.shared.domain.exceptions import PayloadTooLargeError
from annexa.shared.domain.ids import SystemId

router = APIRouter(tags=["Audit packs"])
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
PACK_UPLOAD_PATHS = ("/audit-packs/verify", "/console/audit-packs/verify")
ZIP_MEDIA_TYPE = "application/zip"


class PackReportOut(BaseModel):
    valid: bool
    system_name: str | None
    organisation: str | None
    generated_at: str | None
    key_id: str | None
    signed_by_this_server: bool | None
    signature_valid: bool
    files_checked: int
    files_intact: bool
    evidence_entries: int
    evidence_chain_valid: bool | None
    checkpoints_verified: int
    problems: list[str]

    @classmethod
    def of(cls, r: PackReport) -> "PackReportOut":
        return cls(
            valid=r.valid,
            system_name=r.system_name,
            organisation=r.organisation,
            generated_at=r.generated_at,
            key_id=r.key_id,
            signed_by_this_server=r.trusted_key,
            signature_valid=r.signature_ok,
            files_checked=r.files_checked,
            files_intact=r.files_ok,
            evidence_entries=r.evidence_entries,
            evidence_chain_valid=r.evidence_ok,
            checkpoints_verified=r.checkpoints_verified,
            problems=r.problems,
        )


async def generate_pack(
    container: Container, principal: Principal, system_id: SystemId
) -> AuditPack:
    await enforce_rate_limit(container, f"audit-pack:{principal.tenant_id}", 20, 3600)
    return await build_audit_pack(container, principal, system_id)


def pack_response(pack: AuditPack) -> Response:
    return Response(
        pack.data,
        media_type=ZIP_MEDIA_TYPE,
        headers={
            "Content-Disposition": disposition(pack.filename),
            "X-Annexa-Manifest-SHA256": pack.manifest_sha256,
        },
    )


async def read_pack_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise PayloadTooLargeError(
            f"Audit packs must be at most {MAX_UPLOAD_BYTES // 1_048_576} MB to check here."
        )
    return data


async def check_pack(container: Container, data: bytes) -> PackReport:
    return await run_in_threadpool(verify_pack, data, container.signer.public_keys)


@router.get(
    "/systems/{system_id}/audit-pack",
    response_class=Response,
    responses={200: {"content": {ZIP_MEDIA_TYPE: {}}}},
    description=(
        "Download a signed zip with the system's register entry, decisions, obligations, "
        "documents, Article 50 answers, monitoring report, incidents, audit events and evidence."
    ),
)
async def download_audit_pack(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> Response:
    return pack_response(await generate_pack(container, principal, SystemId(system_id)))


@router.post(
    "/audit-packs/verify",
    response_model=PackReportOut,
    description="Check an audit pack's files, signature, signing key and evidence chain.",
)
async def verify_audit_pack(
    principal: PrincipalDep, container: ContainerDep, file: Annotated[UploadFile, File()]
) -> PackReportOut:
    return PackReportOut.of(await check_pack(container, await read_pack_upload(file)))
