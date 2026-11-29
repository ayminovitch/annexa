import struct
import zlib
from enum import StrEnum
from xml.sax.saxutils import escape, quoteattr

from annexa.shared.domain.exceptions import UnsupportedMediaTypeError

IPTC_BASE = "http://cv.iptc.org/newscodes/digitalsourcetype/"
XMP_NAMESPACE = b"http://ns.adobe.com/xap/1.0/\x00"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_XMP_KEYWORD = b"XML:com.adobe.xmp"
MAX_JPEG_SEGMENT = 65533


class SourceType(StrEnum):
    CREATED = "trainedAlgorithmicMedia"
    EDITED = "compositeWithTrainedAlgorithmicMedia"

    @property
    def uri(self) -> str:
        return IPTC_BASE + self.value


class UnsupportedMediaError(UnsupportedMediaTypeError):
    pass


def build_xmp(*, source: SourceType, generator: str, credit: str) -> bytes:
    description = ("Generated with AI" if source == SourceType.CREATED else "Edited with AI") + (
        f" by {credit}" if credit else ""
    )
    packet = (
        '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about=""'
        ' xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"'
        ' xmlns:xmp="http://ns.adobe.com/xap/1.0/"'
        ' xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
        f" Iptc4xmpExt:DigitalSourceType={quoteattr(source.uri)}"
        f" xmp:CreatorTool={quoteattr(generator)}"
        f" photoshop:Credit={quoteattr(credit or generator)}>"
        "<dc:description><rdf:Alt>"
        f'<rdf:li xml:lang="x-default">{escape(description)}</rdf:li>'
        "</rdf:Alt></dc:description>"
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
        '<?xpacket end="w"?>'
    )
    return packet.encode("utf-8")


def _jpeg_with_xmp(data: bytes, xmp: bytes) -> bytes:
    if not data.startswith(b"\xff\xd8"):
        raise UnsupportedMediaError("This is not a valid JPEG file.")
    payload = XMP_NAMESPACE + xmp
    if len(payload) + 2 > MAX_JPEG_SEGMENT:
        raise UnsupportedMediaError("The metadata is too large for a JPEG segment.")
    segment = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    out = bytearray(b"\xff\xd8")
    pos = 2
    inserted = False
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker == 0xDA or not (0xE0 <= marker <= 0xEF or marker == 0xFE):
            break
        length = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        chunk = data[pos : pos + 2 + length]
        if len(chunk) < 2 + length:
            raise UnsupportedMediaError("This JPEG file is truncated.")
        is_xmp = marker == 0xE1 and chunk[4 : 4 + len(XMP_NAMESPACE)] == XMP_NAMESPACE
        if marker != 0xE0 and not inserted:
            out += segment
            inserted = True
        if not is_xmp:
            out += chunk
        pos += 2 + length
    if not inserted:
        out += segment
    out += data[pos:]
    return bytes(out)


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _png_with_xmp(data: bytes, xmp: bytes) -> bytes:
    if not data.startswith(PNG_SIGNATURE):
        raise UnsupportedMediaError("This is not a valid PNG file.")
    chunk = _png_chunk(b"iTXt", PNG_XMP_KEYWORD + b"\x00\x00\x00\x00\x00" + xmp)
    out = bytearray(PNG_SIGNATURE)
    pos = len(PNG_SIGNATURE)
    inserted = False
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(data):
            raise UnsupportedMediaError("This PNG file is truncated.")
        body = data[pos + 8 : pos + 8 + length]
        if kind in (b"IDAT", b"IEND") and not inserted:
            out += chunk
            inserted = True
        if not (kind == b"iTXt" and body.startswith(PNG_XMP_KEYWORD + b"\x00")):
            out += data[pos:end]
        pos = end
        if kind == b"IEND":
            break
    if not inserted:
        raise UnsupportedMediaError("This PNG file has no image data.")
    return bytes(out)


def embed_xmp(data: bytes, fmt: str, xmp: bytes) -> bytes:
    if fmt == "jpeg":
        return _jpeg_with_xmp(data, xmp)
    if fmt == "png":
        return _png_with_xmp(data, xmp)
    raise UnsupportedMediaError(f"IPTC metadata can't be added to {fmt} files.")
