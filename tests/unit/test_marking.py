import io
from pathlib import Path

import c2pa
import pytest
from PIL import Image

from annexa.compliance.domain.marking import SourceType, UnsupportedMediaError, build_xmp, embed_xmp
from annexa.compliance.domain.media import inspect_media
from annexa.compliance.domain.notices import TEMPLATES, NoticeLanguage
from annexa.compliance.infrastructure.c2pa_signer import (
    C2paSigner,
    make_test_certificate,
    read_pem,
)

ROOT = Path(__file__).resolve().parents[2]


def image(fmt: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (40, 90, 200)).save(buffer, format=fmt)
    return buffer.getvalue()


@pytest.mark.parametrize(("fmt", "name"), [("JPEG", "jpeg"), ("PNG", "png")])
def test_iptc_metadata_is_embedded_and_detected(fmt: str, name: str) -> None:
    xmp = build_xmp(source=SourceType.EDITED, generator="Ava (Acme)", credit="Acme")
    marked = embed_xmp(image(fmt), name, xmp)
    found = inspect_media(marked)
    assert found.format == name
    assert found.ai_source_type == "compositeWithTrainedAlgorithmicMedia"
    assert found.machine_readable_marking
    assert Image.open(io.BytesIO(marked)).size == (16, 16)


@pytest.mark.parametrize(("fmt", "name"), [("JPEG", "jpeg"), ("PNG", "png")])
def test_marking_twice_replaces_the_previous_packet(fmt: str, name: str) -> None:
    first = embed_xmp(
        image(fmt), name, build_xmp(source=SourceType.CREATED, generator="a", credit="")
    )
    second = embed_xmp(first, name, build_xmp(source=SourceType.EDITED, generator="b", credit=""))
    assert second.count(b"x:xmpmeta xmlns") == 1
    assert inspect_media(second).ai_source_type == "compositeWithTrainedAlgorithmicMedia"


def test_xmp_escapes_names() -> None:
    xmp = build_xmp(source=SourceType.CREATED, generator='A "quoted" <name>', credit="R&D")
    assert b"&lt;name&gt;" in xmp and b"R&amp;D" in xmp


def test_other_formats_are_rejected() -> None:
    with pytest.raises(UnsupportedMediaError):
        embed_xmp(b"RIFF\x00\x00\x00\x00WAVE", "wav", b"<x/>")
    with pytest.raises(UnsupportedMediaError):
        embed_xmp(b"not a jpeg", "jpeg", b"<x/>")


def test_c2pa_manifest_is_signed_and_readable(tmp_path: Path) -> None:
    chain, key = make_test_certificate("Acme Test")
    (tmp_path / "chain.pem").write_bytes(chain)
    assert read_pem(str(tmp_path / "chain.pem")) == chain
    assert read_pem(chain.decode()).strip() == chain.strip()
    signer = C2paSigner(certificate_chain=chain, private_key=key)
    assert "Acme Test" in signer.issuer
    assert signer.supports("image/jpeg") and not signer.supports("text/plain")

    signed = signer.sign(
        image("JPEG"),
        "image/jpeg",
        source=SourceType.CREATED,
        title="cat.jpg",
        generator="Ava (Acme)",
    )
    found = inspect_media(signed)
    assert found.c2pa_manifest and found.machine_readable_marking
    with c2pa.Reader("image/jpeg", io.BytesIO(signed)) as reader:
        manifest = reader.json()
    assert "trainedAlgorithmicMedia" in manifest
    assert "cat.jpg" in manifest


def test_served_disclosure_component_matches_the_package() -> None:
    package = ROOT / "packages" / "annexa-disclosure" / "ai-disclosure.js"
    served = ROOT / "src" / "annexa" / "entrypoints" / "static" / "ai-disclosure.js"
    assert package.read_bytes() == served.read_bytes()


def test_disclosure_component_uses_the_notice_wording() -> None:
    script = (ROOT / "packages" / "annexa-disclosure" / "ai-disclosure.js").read_text("utf-8")
    keys = ("chat_first_message", "chat_label", "synthetic_label", "public_text_note")
    for language in NoticeLanguage:
        for key in keys:
            wording = TEMPLATES[language][key]
            assert f'"{wording}"' in script, (language, key)
