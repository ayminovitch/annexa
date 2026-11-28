from dataclasses import dataclass, field

import httpx

from annexa.regulation.domain.entities import Section
from annexa.regulation.domain.parsing import parse_eurlex_html, parse_plain_text

EURLEX_HTML_URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R1689"
CELLAR_URL = "https://publications.europa.eu/resource/celex/32024R1689"
DEFAULT_SOURCES: tuple[str, ...] = (EURLEX_HTML_URL, CELLAR_URL)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; annexa-ingest/0.3; +https://github.com/ayminovitch/annexa)",
    "Accept": "application/xhtml+xml,text/html;q=0.9,*/*;q=0.5",
    "Accept-Language": "en,eng;q=0.9",
}
CHALLENGE_MARKERS = ("awswaf", "challenge.js", "captcha", "verify you are human")


class ActDownloadError(Exception):
    def __init__(self, attempts: list[str]) -> None:
        super().__init__("; ".join(attempts))
        self.attempts = attempts


@dataclass
class FetchedAct:
    source: str
    sections: list[Section]
    attempts: list[str] = field(default_factory=list)


def parse_act(text: str) -> list[Section]:
    head = text[:4000].lower()
    if "<html" in head or "<?xml" in head:
        return parse_eurlex_html(text)
    return parse_plain_text(text)


def _describe(response: httpx.Response) -> str | None:
    body = response.text[:20000].lower()
    if response.status_code == 202 or any(marker in body for marker in CHALLENGE_MARKERS):
        return "returned a bot check page instead of the Act"
    if response.status_code >= 400:
        return f"returned HTTP {response.status_code}"
    return None


def download_act(
    sources: tuple[str, ...] = DEFAULT_SOURCES,
    *,
    timeout: float = 60,
    transport: httpx.BaseTransport | None = None,
) -> FetchedAct:
    attempts: list[str] = []
    with httpx.Client(
        headers=HEADERS, timeout=timeout, follow_redirects=True, transport=transport
    ) as client:
        for url in sources:
            try:
                response = client.get(url)
            except httpx.HTTPError as exc:
                attempts.append(f"{url}: {type(exc).__name__}")
                continue
            problem = _describe(response)
            if problem is not None:
                attempts.append(f"{url}: {problem}")
                continue
            sections = parse_act(response.text)
            if not sections:
                attempts.append(f"{url}: no articles found in {len(response.text)} characters")
                continue
            return FetchedAct(source=url, sections=sections, attempts=attempts)
    raise ActDownloadError(attempts)
