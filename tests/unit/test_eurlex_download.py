import httpx
import pytest

from annexa.regulation.infrastructure.eurlex import (
    CELLAR_URL,
    EURLEX_HTML_URL,
    ActDownloadError,
    download_act,
)

ACT = (
    "<html><body>"
    '<div id="art_1"><p class="oj-ti-art">Article 1</p><p>Subject matter</p>'
    "<p>The purpose of this Regulation is to improve the internal market.</p></div>"
    '<div id="art_2"><p class="oj-ti-art">Article 2</p><p>Scope</p>'
    "<p>This Regulation applies to providers placing AI systems on the market.</p></div>"
    "</body></html>"
)
CHALLENGE = '<html><head><script src="https://x.awswaf.com/challenge.js"></script></head></html>'


def test_falls_back_to_cellar_when_eurlex_serves_a_bot_check() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "eur-lex.europa.eu":
            return httpx.Response(202, text=CHALLENGE)
        return httpx.Response(200, text=ACT)

    fetched = download_act(transport=httpx.MockTransport(handler))
    assert fetched.source == CELLAR_URL
    assert [s.reference for s in fetched.sections] == ["Article 1", "Article 2"]
    assert "bot check" in fetched.attempts[0]
    assert seen[0] == EURLEX_HTML_URL


def test_reports_every_failed_source() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "eur-lex.europa.eu":
            return httpx.Response(200, text="<html><body>Maintenance</body></html>")
        return httpx.Response(503, text="busy")

    with pytest.raises(ActDownloadError) as caught:
        download_act(transport=httpx.MockTransport(handler))
    assert len(caught.value.attempts) == 2
    assert "no articles found" in caught.value.attempts[0]
    assert "HTTP 503" in caught.value.attempts[1]
