import html
import re
from dataclasses import dataclass

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![\w*])_(.+?)_(?![\w*])")
_CODE = re.compile(r"`([^`]+)`")


@dataclass(frozen=True)
class Span:
    text: str
    bold: bool = False
    code: bool = False


@dataclass(frozen=True)
class Paragraph:
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class Quote:
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class Bullets:
    items: tuple[tuple[Span, ...], ...]


@dataclass(frozen=True)
class Table:
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


Block = Paragraph | Quote | Bullets | Table


def plain(text: str) -> str:
    stripped = _CODE.sub(r"\1", _BOLD.sub(r"\1", _ITALIC.sub(r"\1", text)))
    return html.unescape(stripped)


def spans(text: str) -> tuple[Span, ...]:
    pattern = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")
    result: list[Span] = []
    cursor = 0
    for match in pattern.finditer(text):
        if match.start() > cursor:
            result.append(Span(plain(text[cursor : match.start()])))
        if match.group(1) is not None:
            result.append(Span(plain(match.group(1)), bold=True))
        else:
            result.append(Span(html.unescape(match.group(2)), code=True))
        cursor = match.end()
    if cursor < len(text):
        result.append(Span(plain(text[cursor:])))
    return tuple(s for s in result if s.text)


def _cells(line: str) -> tuple[str, ...]:
    return tuple(plain(cell.strip()) for cell in line.strip().strip("|").split("|"))


def _is_divider(line: str) -> bool:
    return bool(re.fullmatch(r"\|?(\s*:?-{3,}:?\s*\|)+\s*:?-*:?\s*\|?", line.strip()))


def parse_blocks(body: str) -> list[Block]:
    blocks: list[Block] = []
    lines = body.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].rstrip()
        if not line.strip():
            index += 1
            continue
        if line.lstrip().startswith("|"):
            table_lines: list[str] = []
            while index < len(lines) and lines[index].lstrip().startswith("|"):
                table_lines.append(lines[index])
                index += 1
            rows = [_cells(t) for t in table_lines if not _is_divider(t)]
            if rows:
                blocks.append(Table(header=rows[0], rows=tuple(rows[1:])))
            continue
        if line.lstrip().startswith("- "):
            items: list[tuple[Span, ...]] = []
            while index < len(lines) and lines[index].lstrip().startswith("- "):
                items.append(spans(lines[index].lstrip()[2:]))
                index += 1
            blocks.append(Bullets(items=tuple(items)))
            continue
        if line.lstrip().startswith(">"):
            quoted: list[str] = []
            while index < len(lines) and lines[index].lstrip().startswith(">"):
                quoted.append(lines[index].lstrip()[1:].strip())
                index += 1
            blocks.append(Quote(spans=spans(" ".join(quoted))))
            continue
        paragraph: list[str] = []
        while (
            index < len(lines)
            and lines[index].strip()
            and not lines[index].lstrip().startswith(("|", "- ", ">"))
        ):
            paragraph.append(lines[index].strip())
            index += 1
        blocks.append(Paragraph(spans=spans(" ".join(paragraph))))
    return blocks
