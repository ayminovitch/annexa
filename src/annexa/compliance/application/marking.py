from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import structlog

from annexa.compliance.domain.marking import (
    SourceType,
    UnsupportedMediaError,
    build_xmp,
    embed_xmp,
)
from annexa.compliance.domain.media import MAX_MEDIA_BYTES, detect_format
from annexa.identity.application.ports import TenantRepository
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import require
from annexa.inventory.domain.repository import SystemRepository
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import InvalidInputError, NotFoundError
from annexa.shared.domain.ids import SystemId

logger = structlog.get_logger()

MIME_TYPES = {
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "iso-media": "video/mp4",
}
EXTENSIONS = {
    "jpeg": "jpg",
    "png": "png",
    "webp": "webp",
    "wav": "wav",
    "mp3": "mp3",
    "iso-media": "mp4",
}


class ContentCredentialSigner(Protocol):
    @property
    def issuer(self) -> str: ...

    def supports(self, mime_type: str) -> bool: ...

    def sign(
        self, data: bytes, mime_type: str, *, source: SourceType, title: str, generator: str
    ) -> bytes: ...


class MarkingUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def tenants(self) -> TenantRepository: ...


@dataclass(frozen=True, kw_only=True)
class MarkedMedia:
    data: bytes
    format: str
    mime_type: str
    extension: str
    methods: tuple[str, ...]


class MarkingService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], MarkingUnitOfWork],
        signer: ContentCredentialSigner | None,
    ) -> None:
        self._uow_factory = uow_factory
        self._signer = signer

    @property
    def c2pa_enabled(self) -> bool:
        return self._signer is not None

    async def mark(
        self,
        actor: Principal,
        data: bytes,
        *,
        source: SourceType = SourceType.CREATED,
        system_id: SystemId | None = None,
        title: str = "",
    ) -> MarkedMedia:
        require(actor, Permission.EVIDENCE_WRITE)
        if not data:
            raise InvalidInputError("The file is empty.")
        if len(data) > MAX_MEDIA_BYTES:
            raise InvalidInputError("Files can be at most 25 MB.")
        async with self._uow_factory(actor) as uow:
            tenant = await uow.tenants.get(actor.tenant_id)
            system_name = ""
            if system_id is not None:
                system = await uow.systems.get(system_id)
                if system is None:
                    raise NotFoundError("AI system not found.")
                system_name = system.name
        organisation = tenant.name if tenant else ""
        generator = (
            f"{system_name} ({organisation})"
            if system_name and organisation
            else (system_name or organisation or "AI system")
        )
        fmt = detect_format(data)
        mime = MIME_TYPES.get(fmt)
        methods: list[str] = []
        out = data
        if fmt in ("jpeg", "png"):
            out = embed_xmp(
                out, fmt, build_xmp(source=source, generator=generator, credit=organisation)
            )
            methods.append("iptc")
        if self._signer is not None and mime is not None and self._signer.supports(mime):
            out = self._signer.sign(
                out,
                mime,
                source=source,
                title=title or f"generated.{EXTENSIONS[fmt]}",
                generator=generator,
            )
            methods.append("c2pa")
        if not methods:
            raise UnsupportedMediaError(
                "Annexa can add IPTC metadata to JPEG and PNG images"
                + (
                    ", and C2PA content credentials to JPEG, PNG, WebP, MP4, WAV and MP3 files."
                    if self._signer is not None
                    else ". Configure a C2PA signing certificate to mark WebP, video and audio."
                )
            )
        logger.info("media_marked", format=fmt, methods=methods, bytes=len(out))
        return MarkedMedia(
            data=out,
            format=fmt,
            mime_type=mime or "application/octet-stream",
            extension=EXTENSIONS.get(fmt, "bin"),
            methods=tuple(methods),
        )
