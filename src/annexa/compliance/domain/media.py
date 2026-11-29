import re
from dataclasses import dataclass

MAX_MEDIA_BYTES = 25 * 1024 * 1024

AI_SOURCE_TYPES = {
    "trainedAlgorithmicMedia": "Created by a trained AI model",
    "compositeWithTrainedAlgorithmicMedia": "Composite that includes AI-generated elements",
    "algorithmicMedia": "Created by an algorithm",
    "compositeSynthetic": "Composite of synthetic elements",
}
_SOURCE_TYPE = re.compile(
    rb"digitalsourcetype/(trainedAlgorithmicMedia|compositeWithTrainedAlgorithmicMedia|"
    rb"algorithmicMedia|compositeSynthetic)"
)
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
    (b"RIFF", "riff"),
    (b"%PDF-", "pdf"),
    (b"ID3", "mp3"),
    (b"fLaC", "flac"),
    (b"OggS", "ogg"),
)


@dataclass(frozen=True, kw_only=True)
class MediaInspection:
    format: str
    size: int
    c2pa_manifest: bool
    ai_source_type: str | None
    ai_source_label: str | None
    machine_readable_marking: bool
    note: str


def detect_format(data: bytes) -> str:
    if len(data) > 12 and data[4:8] == b"ftyp":
        return "iso-media"
    for signature, name in _SIGNATURES:
        if data.startswith(signature):
            if name == "riff":
                return {b"WEBP": "webp", b"WAVE": "wav", b"AVI ": "avi"}.get(data[8:12], "riff")
            return name
    return "unknown"


def inspect_media(data: bytes) -> MediaInspection:
    c2pa = b"jumb" in data and (b"c2pa" in data or b"C2PA" in data)
    source = _SOURCE_TYPE.search(data)
    source_type = source.group(1).decode() if source else None
    marked = c2pa or source_type is not None
    if marked:
        note = "Found a machine-readable AI marking. Confirm it survives your export pipeline."
    else:
        note = (
            "No C2PA manifest or IPTC AI source type found. Invisible watermarks can't be "
            "detected here; check them with your watermark vendor's detector."
        )
    return MediaInspection(
        format=detect_format(data),
        size=len(data),
        c2pa_manifest=c2pa,
        ai_source_type=source_type,
        ai_source_label=AI_SOURCE_TYPES.get(source_type or ""),
        machine_readable_marking=marked,
        note=note,
    )
