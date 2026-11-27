import re
from html.parser import HTMLParser

from annexa.regulation.domain.entities import Section

_ID_PATTERN = re.compile(r"^(art_\d+[a-z]?|anx_[IVXLC]+)$")
_BLOCK_TAGS = {"p", "div", "li", "tr", "td", "h1", "h2", "h3", "h4", "table"}
_ARTICLE_LINE = re.compile(r"^(Article\s+\d+[a-z]?)\s*$", re.IGNORECASE)
_ANNEX_LINE = re.compile(r"^(ANNEX\s+[IVXLC]+)\s*$")


def _reference_for(element_id: str) -> str:
    kind, _, number = element_id.partition("_")
    return f"Article {number}" if kind == "art" else f"Annex {number}"


class _EurLexParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[tuple[str, list[str]]] = []
        self._stack: list[tuple[str, bool]] = []
        self._capture_depth = 0
        self._current: list[str] | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element_id = dict(attrs).get("id") or ""
        starts = self._current is None and bool(_ID_PATTERN.match(element_id))
        if starts:
            self._current = []
            self.sections.append((_reference_for(element_id), self._current))
            self._capture_depth = len(self._stack) + 1
        if tag in _BLOCK_TAGS:
            self._flush()
        if tag not in {"br", "img", "hr", "meta", "link", "input"}:
            self._stack.append((tag, starts))

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK_TAGS:
            self._flush()
        while self._stack:
            open_tag, started = self._stack.pop()
            if started:
                self._flush()
                self._current = None
            if open_tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._buffer.append(data)

    def _flush(self) -> None:
        if self._current is None:
            self._buffer.clear()
            return
        text = " ".join("".join(self._buffer).split())
        self._buffer.clear()
        if text:
            self._current.append(text)


def parse_eurlex_html(html: str) -> list[Section]:
    parser = _EurLexParser()
    parser.feed(html)
    parser.close()
    sections: list[Section] = []
    for reference, paragraphs in parser.sections:
        cleaned = [p for p in paragraphs if p]
        if not cleaned:
            continue
        heading_parts = [p for p in cleaned[:2] if p.lower() != reference.lower()]
        heading = heading_parts[0] if heading_parts else reference
        body = [p for p in cleaned if p.lower() != reference.lower() and p != heading]
        sections.append(
            Section(
                reference=reference,
                heading=heading[:300],
                paragraphs=tuple(body or [heading]),
            )
        )
    return sections


def parse_plain_text(text: str) -> list[Section]:
    sections: list[Section] = []
    reference: str | None = None
    lines: list[str] = []

    def close() -> None:
        if reference is None:
            return
        body = [ln for ln in lines if ln]
        if not body:
            return
        heading = body[0]
        sections.append(
            Section(
                reference=reference,
                heading=heading[:300],
                paragraphs=tuple(body[1:] or body),
            )
        )

    for raw in text.splitlines():
        line = raw.strip()
        match = _ARTICLE_LINE.match(line) or _ANNEX_LINE.match(line)
        if match:
            close()
            words = line.split()
            kind = "Article" if words[0].lower() == "article" else "Annex"
            reference = f"{kind} {words[1]}"
            lines = []
        elif reference is not None:
            lines.append(line)
    close()
    return sections


def chunk_section(section: Section, max_chars: int = 1500) -> list[str]:
    prefix = f"{section.reference}. {section.heading}\n"
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in section.paragraphs:
        pieces = [paragraph[i : i + max_chars] for i in range(0, len(paragraph), max_chars)]
        for piece in pieces:
            if current and size + len(piece) > max_chars:
                chunks.append(prefix + "\n".join(current))
                current, size = [], 0
            current.append(piece)
            size += len(piece) + 1
    if current:
        chunks.append(prefix + "\n".join(current))
    return chunks
