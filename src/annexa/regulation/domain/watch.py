import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser

SKIPPED_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer", "header", "form"})
BLOCK_TAGS = frozenset(
    {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "th", "div", "section", "article"}
)
VOID_TAGS = frozenset({"br", "hr", "img", "input", "meta", "link", "source", "wbr"})
MAX_LINE = 400
MAX_LINES = 4000


@dataclass(frozen=True, kw_only=True)
class WatchSource:
    key: str
    name: str
    url: str
    description: str
    include: str | None = None


@dataclass(frozen=True, kw_only=True)
class Snapshot:
    source_key: str
    url: str
    content_hash: str
    text: str
    checked_at: datetime
    changed_at: datetime
    last_error: str | None = None


@dataclass(frozen=True, kw_only=True)
class RegulationChange:
    id: str
    source_key: str
    source_name: str
    url: str
    detected_at: datetime
    added: tuple[str, ...]
    removed: tuple[str, ...]


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._current: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in VOID_TAGS:
            if tag == "br":
                self._flush()
            return
        if tag in SKIPPED_TAGS:
            self._skip += 1
        elif tag in BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if tag in SKIPPED_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._current.append(data)

    def _flush(self) -> None:
        line = " ".join(" ".join(self._current).split())
        self._current = []
        if line:
            self.lines.append(line[:MAX_LINE])

    def close(self) -> None:
        super().close()
        self._flush()


def page_text(html: str, include: str | None = None) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    lines: list[str] = []
    seen: set[str] = set()
    pattern = re.compile(include, re.IGNORECASE) if include else None
    for line in parser.lines:
        if line in seen or (pattern is not None and not pattern.search(line)):
            continue
        seen.add(line)
        lines.append(line)
        if len(lines) >= MAX_LINES:
            break
    return "\n".join(lines)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compare(
    previous: str, current: str, limit: int = 20
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    old = previous.splitlines()
    new = current.splitlines()
    old_set, new_set = set(old), set(new)
    added = tuple(line for line in new if line not in old_set)[:limit]
    removed = tuple(line for line in old if line not in new_set)[:limit]
    return added, removed
