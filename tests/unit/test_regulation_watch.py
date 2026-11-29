from pathlib import Path

import httpx
import pytest

from annexa.regulation.application.watch import WatchFetchError
from annexa.regulation.domain.watch import compare, content_hash, page_text
from annexa.regulation.infrastructure.watch import HttpPageFetcher, load_watch_sources


def test_page_text_keeps_content_and_drops_chrome() -> None:
    html = """
    <html><head><title>T</title><style>.a{}</style><script>track()</script></head>
    <body><header>Site name</header><nav><a>Home</a></nav>
    <main><h1>Guidelines</h1><p>First   paragraph<br>second line</p>
    <ul><li>Item &amp; more</li><li>Item &amp; more</li></ul></main>
    <footer>Cookies</footer></body></html>
    """
    assert page_text(html) == "T\nGuidelines\nFirst paragraph\nsecond line\nItem & more"
    assert page_text(html, include="item|guide") == "Guidelines\nItem & more"


def test_compare_reports_added_and_removed_lines() -> None:
    added, removed = compare("a\nb\nc", "a\nc\nd")
    assert added == ("d",) and removed == ("b",)
    assert content_hash("x") != content_hash("y")


def test_bundled_sources_use_https() -> None:
    path = Path(__file__).resolve().parents[2] / "catalog" / "regulation_sources.yaml"
    sources = load_watch_sources(path)
    assert len(sources) >= 4 and all(s.url.startswith("https://") for s in sources)


def test_loader_rejects_plain_http(tmp_path: Path) -> None:
    path = tmp_path / "s.yaml"
    path.write_text("sources:\n- {key: a, name: A, url: 'http://example.com'}\n")
    with pytest.raises(ValueError, match="https"):
        load_watch_sources(path)


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (503, "down", "HTTP 503"),
        (200, "<script src='challenge.js'></script>", "bot check"),
    ],
)
async def test_fetcher_reports_unreadable_pages(status: int, body: str, message: str) -> None:
    fetcher = HttpPageFetcher(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, text=body))
    )
    with pytest.raises(WatchFetchError, match=message):
        await fetcher.fetch("https://example.eu/page")


async def test_fetcher_returns_the_page() -> None:
    fetcher = HttpPageFetcher(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text="<p>ok</p>"))
    )
    assert await fetcher.fetch("https://example.eu/page") == "<p>ok</p>"
    with pytest.raises(WatchFetchError, match="https"):
        await fetcher.fetch("http://example.eu/page")
