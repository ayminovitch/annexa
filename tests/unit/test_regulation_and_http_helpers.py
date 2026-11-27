import socket
from collections.abc import Awaitable, Callable

import anyio
import pytest

from annexa.drift.application.service import signature_matches
from annexa.drift.domain.bom import BomSnapshot, diff_boms
from annexa.entrypoints.http.routes.regulation import sse_frame
from annexa.regulation.domain.parsing import chunk_section, parse_eurlex_html, parse_plain_text
from annexa.shared.infrastructure.safe_http import (
    UnsafeDestinationError,
    resolve_public_destination,
)

EURLEX = """
<html><body>
<div class="eli-subdivision" id="rct_1"><p>Recital text</p></div>
<div class="eli-subdivision" id="art_5">
  <p class="oj-ti-art">Article 5</p>
  <div class="eli-title"><p class="oj-sti-art">Prohibited AI practices</p></div>
  <div id="005.001"><p>1. The following AI practices shall be prohibited:</p>
  <table><tr><td>(a)</td>
  <td>subliminal techniques beyond a person's consciousness;</td></tr></table>
  </div>
</div>
<div class="eli-subdivision" id="art_50">
  <p class="oj-ti-art">Article 50</p>
  <div class="eli-title"><p class="oj-sti-art">Transparency obligations</p></div>
  <p>Providers shall ensure that AI systems interacting with people inform them.</p>
</div>
<div id="anx_III"><p class="oj-doc-ti">ANNEX III</p>
<p>High-risk AI systems referred to in Article 6(2)</p><p>1. Biometrics</p></div>
</body></html>
"""


def test_eurlex_parser_extracts_articles_and_annexes() -> None:
    sections = parse_eurlex_html(EURLEX)
    refs = [s.reference for s in sections]
    assert refs == ["Article 5", "Article 50", "Annex III"]
    art5 = sections[0]
    assert art5.heading == "Prohibited AI practices"
    assert any("subliminal" in p for p in art5.paragraphs)


def test_plain_text_parser() -> None:
    text = (
        "Preamble\nArticle 4\nAI literacy\nProviders shall take measures.\n"
        "ANNEX I\nList of laws\nMachinery"
    )
    sections = parse_plain_text(text)
    assert [s.reference for s in sections] == ["Article 4", "Annex I"]
    assert sections[0].heading == "AI literacy"


def test_chunking_keeps_reference_prefix_and_size() -> None:
    section = parse_plain_text("Article 9\nRisk\n" + "\n".join("p" * 600 for _ in range(5)))[0]
    chunks = chunk_section(section, max_chars=1500)
    assert len(chunks) >= 2
    assert all(c.startswith("Article 9. Risk") for c in chunks)


def test_sse_frame_splits_lines_so_model_output_cannot_inject_events() -> None:
    frame = sse_frame("token", "hello\nevent: hijack\ndata: x")
    assert frame == "event: token\ndata: hello\ndata: event: hijack\ndata: data: x\n\n"


def _fake_resolver(
    addresses: list[str],
) -> Callable[..., Awaitable[list[tuple[object, ...]]]]:
    async def resolve(host: str, port: int, **_: object) -> list[tuple[object, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]

    return resolve


@pytest.mark.parametrize(
    "addresses",
    [["127.0.0.1"], ["10.0.0.5"], ["169.254.169.254"], ["100.64.0.1"], ["8.8.8.8", "192.168.1.1"]],
)
async def test_ssrf_guard_blocks_any_non_public_resolution(
    monkeypatch: pytest.MonkeyPatch, addresses: list[str]
) -> None:
    monkeypatch.setattr(anyio, "getaddrinfo", _fake_resolver(addresses))
    with pytest.raises(UnsafeDestinationError):
        await resolve_public_destination("https://hooks.example.com/x")


async def test_ssrf_guard_pins_public_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anyio, "getaddrinfo", _fake_resolver(["93.184.215.14"]))
    resolved = await resolve_public_destination("https://hooks.example.com/a?b=1")
    assert resolved.pinned_url == "https://93.184.215.14:443/a?b=1"
    assert resolved.host == "hooks.example.com"


@pytest.mark.parametrize(
    "url", ["http://example.com", "https://user:pw@example.com", "ftp://example.com"]
)
async def test_ssrf_guard_rejects_bad_urls(url: str) -> None:
    with pytest.raises(UnsafeDestinationError):
        await resolve_public_destination(url)


def test_bom_diff_detects_version_changes_and_dedupes() -> None:
    base = BomSnapshot.from_cyclonedx(
        {"components": [{"name": "openai", "version": "1.0"}, {"name": "torch", "version": "2"}]}
    )
    cand = BomSnapshot.from_cyclonedx(
        {
            "components": [
                {"name": "OpenAI", "version": "1.5"},
                {"name": "openai", "version": "1.5"},
                {"name": "anthropic", "version": "0.40"},
            ]
        }
    )
    diff = diff_boms(base, cand)
    assert [c.name for c in diff.added] == ["anthropic"]
    assert [c.name for c in diff.removed] == ["torch"]
    assert len(diff.changed) == 1
    comment = diff.format_pr_comment(["Screener`"])
    assert "Screener'" in comment


def test_bom_rejects_non_list_components() -> None:
    with pytest.raises(ValueError):
        BomSnapshot.from_cyclonedx({"components": "nope"})


def test_signature_check() -> None:
    import hashlib
    import hmac

    body = b'{"a":1}'
    good = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert signature_matches(body, good, "secret")
    assert not signature_matches(body, good, "other")
    assert not signature_matches(body, None, "secret")
    assert not signature_matches(body, good.replace("sha256=", ""), "secret")
