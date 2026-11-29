import io
import os
from collections.abc import Iterable, Sequence
from typing import Any
from xml.sax.saxutils import escape

import docx
import reportlab
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph as DocxParagraph
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    KeepTogether,
    ListFlowable,
    SimpleDocTemplate,
    Spacer,
)
from reportlab.platypus import Paragraph as PdfParagraph
from reportlab.platypus import Table as PdfTable
from reportlab.platypus import TableStyle as PdfTableStyle
from reportlab.platypus.flowables import Flowable

from annexa.documents.domain.blocks import (
    Block,
    Bullets,
    Paragraph,
    Quote,
    Span,
    Table,
    parse_blocks,
    plain,
)
from annexa.documents.domain.builder import ComplianceDocument

DISCLAIMER = (
    "Draft generated from records in Annexa. It is decision support, not legal advice, "
    "and must be reviewed by qualified counsel before use."
)
INK = RGBColor(0x14, 0x21, 0x3D)
QUIET = RGBColor(0x4A, 0x56, 0x72)
WARN = RGBColor(0xB4, 0x3C, 0x0C)

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA_TYPE = "application/pdf"

REGISTRATION_LABELS: dict[str, str] = {
    "annex_viii_section": "Annex VIII section",
    "provider_name": "Provider name",
    "provider_address": "Provider address",
    "contact_email": "Contact e-mail",
    "authorised_representative": "Authorised representative",
    "trade_name": "Trade name of the AI system",
    "unambiguous_reference": "Unambiguous reference",
    "intended_purpose": "Intended purpose",
    "annex_iii_area": "Annex III area",
    "status": "Status",
    "member_states": "Member States where placed on the market",
    "certificate": "Notified body certificate",
    "eu_declaration_of_conformity": "EU declaration of conformity",
    "electronic_instructions_url": "Electronic instructions for use",
    "article_6_3_rationale": "Article 6(3) rationale",
}


def _metadata(document: ComplianceDocument) -> list[tuple[str, str]]:
    return [
        ("System", document.system_name),
        ("System ID", document.system_id),
        ("Generated", document.generated_at.strftime("%d %B %Y %H:%M UTC")),
        ("Rule pack", document.rulepack_version),
        ("Evidence freshness", f"{document.overall_freshness:.0%}"),
    ]


def _add_runs(paragraph: DocxParagraph, spans: Iterable[Span]) -> None:
    for span in spans:
        run = paragraph.add_run(span.text)
        run.bold = span.bold or None
        if span.code:
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)


def _shade(cell: Any, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), fill)
    properties.append(shading)


def _page_number(paragraph: DocxParagraph) -> None:
    run = paragraph.add_run()
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind is not None:
            element = OxmlElement("w:fldChar")
            element.set(qn("w:fldCharType"), kind)
        else:
            element = OxmlElement("w:instrText")
            element.set(qn("xml:space"), "preserve")
            element.text = text
        run._r.append(element)


def _docx_blocks(document: Any, blocks: Sequence[Block]) -> None:
    for block in blocks:
        if isinstance(block, Paragraph):
            _add_runs(document.add_paragraph(), block.spans)
        elif isinstance(block, Quote):
            paragraph = document.add_paragraph(style="Intense Quote")
            _add_runs(paragraph, block.spans)
        elif isinstance(block, Bullets):
            for item in block.items:
                _add_runs(document.add_paragraph(style="List Bullet"), item)
        elif isinstance(block, Table):
            table = document.add_table(rows=1, cols=len(block.header))
            table.style = "Table Grid"
            for cell, text in zip(table.rows[0].cells, block.header, strict=False):
                cell.text = text
                cell.paragraphs[0].runs[0].bold = True
                _shade(cell, "E8ECF3")
            for row in block.rows:
                cells = table.add_row().cells
                for cell, text in zip(cells, row, strict=False):
                    cell.text = text
            document.add_paragraph()


def _docx_base(title: str, footer: str) -> Any:
    document = docx.Document()
    styles = document.styles
    styles["Normal"].font.name = "Calibri"
    styles["Normal"].font.size = Pt(10.5)
    styles["Normal"].font.color.rgb = INK
    for name in ("Title", "Heading 1", "Heading 2"):
        styles[name].font.color.rgb = INK
    document.core_properties.title = title
    document.core_properties.author = "Annexa"
    section = document.sections[0]
    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(f"{footer} · page ")
    run.font.size = Pt(8.5)
    run.font.color.rgb = QUIET
    _page_number(paragraph)
    return document


def _docx_bytes(document: Any) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _key_value_table(document: Any, rows: Sequence[tuple[str, str]]) -> None:
    table = document.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for key, value in rows:
        cells = table.add_row().cells
        cells[0].text = key
        cells[0].paragraphs[0].runs[0].bold = True
        _shade(cells[0], "F3F5F9")
        cells[1].text = value


def document_to_docx(document: ComplianceDocument) -> bytes:
    out = _docx_base(document.title, f"{document.system_name} · draft, not legal advice")
    out.add_heading(document.title, level=0)
    _key_value_table(out, _metadata(document))
    note = out.add_paragraph()
    note.paragraph_format.space_before = Pt(8)
    note_run = note.add_run(DISCLAIMER)
    note_run.italic = True
    note_run.font.color.rgb = QUIET
    if document.gaps:
        out.add_heading(f"{len(document.gaps)} gaps to close before submission", level=2)
        for gap in document.gaps:
            item = out.add_paragraph(style="List Bullet").add_run(gap)
            item.font.color.rgb = WARN
    for section in document.sections:
        out.add_heading(section.title, level=1)
        reference = out.add_paragraph().add_run(section.reference)
        reference.italic = True
        reference.font.color.rgb = QUIET
        _docx_blocks(out, parse_blocks(section.body))
    return _docx_bytes(out)


def _display(value: Any) -> str:
    if value is None or value == [] or value == "":
        return "Missing"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def registration_to_docx(export: dict[str, Any], system_name: str) -> bytes:
    title = f"EU database registration data: {system_name}"
    out = _docx_base(title, f"{system_name} · Annex VIII · draft, not legal advice")
    out.add_heading(title, level=0)
    record: dict[str, Any] = export.get("record", {})
    intro = out.add_paragraph()
    if export.get("applicable"):
        intro.add_run(
            f"Prepared for Annex VIII section {record.get('annex_viii_section', 'A')}. "
            "Fields marked Missing must be completed before registration."
        )
    else:
        intro.add_run(
            "This system's current classification doesn't require EU database registration. "
            "The record is kept for reference."
        )
    _key_value_table(out, [(REGISTRATION_LABELS.get(k, k), _display(v)) for k, v in record.items()])
    missing = export.get("missing", [])
    if missing:
        out.add_heading("Missing before registration", level=2)
        for key in missing:
            run = out.add_paragraph(style="List Bullet").add_run(REGISTRATION_LABELS.get(key, key))
            run.font.color.rgb = WARN
    note = out.add_paragraph().add_run(DISCLAIMER)
    note.italic = True
    note.font.color.rgb = QUIET
    return _docx_bytes(out)


def answers_to_docx(organisation: str, items: Sequence[tuple[str, str, bool]]) -> bytes:
    title = f"AI due-diligence answers: {organisation}"
    out = _docx_base(title, f"{organisation} · AI due diligence · draft")
    out.add_heading(title, level=0)
    pending = sum(1 for _, _, needs in items if needs)
    intro = out.add_paragraph()
    intro.add_run(
        "Drafted from the organisation's AI register. "
        + (
            f"{pending} {'answer needs' if pending == 1 else 'answers need'} details marked "
            "[Add details] before sending."
            if pending
            else "Review every answer before sending."
        )
    )
    for number, (question, answer, needs) in enumerate(items, start=1):
        out.add_heading(f"{number}. {question}", level=2)
        run = out.add_paragraph().add_run(answer)
        if needs:
            run.font.color.rgb = WARN
    note = out.add_paragraph().add_run(DISCLAIMER)
    note.italic = True
    note.font.color.rgb = QUIET
    return _docx_bytes(out)


_FONTS_READY = False


def _fonts() -> None:
    global _FONTS_READY
    if _FONTS_READY:
        return
    folder = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    for name, file in (
        ("Annexa", "Vera.ttf"),
        ("Annexa-Bold", "VeraBd.ttf"),
        ("Annexa-Italic", "VeraIt.ttf"),
        ("Annexa-BoldItalic", "VeraBI.ttf"),
    ):
        pdfmetrics.registerFont(TTFont(name, os.path.join(folder, file)))
    pdfmetrics.registerFontFamily(
        "Annexa",
        normal="Annexa",
        bold="Annexa-Bold",
        italic="Annexa-Italic",
        boldItalic="Annexa-BoldItalic",
    )
    _FONTS_READY = True


def _styles() -> dict[str, ParagraphStyle]:
    ink = colors.HexColor("#14213D")
    quiet = colors.HexColor("#4A5672")
    base = ParagraphStyle(
        "body", fontName="Annexa", fontSize=9.5, leading=13.5, textColor=ink, alignment=TA_LEFT
    )
    return {
        "body": base,
        "title": ParagraphStyle(
            "title", parent=base, fontName="Annexa-Bold", fontSize=18, leading=23, spaceAfter=10
        ),
        "h1": ParagraphStyle(
            "h1", parent=base, fontName="Annexa-Bold", fontSize=12.5, leading=16, spaceBefore=14
        ),
        "h2": ParagraphStyle(
            "h2", parent=base, fontName="Annexa-Bold", fontSize=10.5, leading=14, spaceBefore=8
        ),
        "ref": ParagraphStyle(
            "ref", parent=base, fontName="Annexa-Italic", textColor=quiet, spaceAfter=6
        ),
        "note": ParagraphStyle(
            "note", parent=base, fontName="Annexa-Italic", textColor=quiet, spaceBefore=6
        ),
        "quote": ParagraphStyle(
            "quote", parent=base, leftIndent=10, borderPadding=4, textColor=quiet
        ),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11),
        "cellhead": ParagraphStyle(
            "cellhead", parent=base, fontName="Annexa-Bold", fontSize=8.5, leading=11
        ),
        "warn": ParagraphStyle("warn", parent=base, textColor=colors.HexColor("#B43C0C")),
    }


def _markup(spans: Iterable[Span]) -> str:
    parts: list[str] = []
    for span in spans:
        text = escape(span.text)
        if span.code:
            text = f'<font face="Courier" size="8.5">{text}</font>'
        if span.bold:
            text = f"<b>{text}</b>"
        parts.append(text)
    return "".join(parts)


def _pdf_table(
    header: Sequence[str] | None, rows: Sequence[Sequence[str]], styles: dict[str, ParagraphStyle]
) -> PdfTable:
    data: list[list[Flowable]] = []
    if header:
        data.append([PdfParagraph(escape(h), styles["cellhead"]) for h in header])
    data.extend([PdfParagraph(escape(c), styles["cell"]) for c in row] for row in rows)
    width = A4[0] - 40 * mm
    columns = len(data[0]) if data else 1
    table = PdfTable(data, colWidths=[width / columns] * columns, repeatRows=1 if header else 0)
    commands: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#C9D1E0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        commands.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8ECF3")))
    table.setStyle(PdfTableStyle(commands))
    return table


def _pdf_blocks(blocks: Sequence[Block], styles: dict[str, ParagraphStyle]) -> list[Flowable]:
    story: list[Flowable] = []
    for block in blocks:
        if isinstance(block, Paragraph):
            story.append(PdfParagraph(_markup(block.spans), styles["body"]))
            story.append(Spacer(1, 4))
        elif isinstance(block, Quote):
            story.append(PdfParagraph(_markup(block.spans), styles["quote"]))
            story.append(Spacer(1, 4))
        elif isinstance(block, Bullets):
            items: list[Flowable] = [PdfParagraph(_markup(i), styles["body"]) for i in block.items]
            story.append(
                ListFlowable(
                    items,
                    bulletType="bullet",
                    start="•",
                    leftIndent=12,
                    bulletFontName="Annexa",
                )
            )
            story.append(Spacer(1, 4))
        elif isinstance(block, Table):
            story.append(_pdf_table(block.header, block.rows, styles))
            story.append(Spacer(1, 6))
    return story


def document_to_pdf(document: ComplianceDocument) -> bytes:
    _fonts()
    styles = _styles()
    buffer = io.BytesIO()
    footer = f"{document.system_name} · {document.title} · draft, not legal advice"

    def decorate(canvas: Canvas, template: SimpleDocTemplate) -> None:
        canvas.saveState()
        canvas.setFont("Annexa", 7.5)
        canvas.setFillColor(colors.HexColor("#4A5672"))
        canvas.drawString(20 * mm, 12 * mm, footer[:120])
        canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, f"Page {template.page}")
        canvas.restoreState()

    template = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=20 * mm,
        title=document.title,
        author="Annexa",
        subject=document.system_name,
    )
    story: list[Flowable] = [PdfParagraph(escape(document.title), styles["title"])]
    story.append(_pdf_table(None, _metadata(document), styles))
    story.append(PdfParagraph(escape(DISCLAIMER), styles["note"]))
    if document.gaps:
        story.append(
            PdfParagraph(f"{len(document.gaps)} gaps to close before submission", styles["h2"])
        )
        story.extend(PdfParagraph(f"• {escape(plain(g))}", styles["warn"]) for g in document.gaps)
    for section in document.sections:
        heading = [
            PdfParagraph(escape(section.title), styles["h1"]),
            PdfParagraph(escape(section.reference), styles["ref"]),
        ]
        body = _pdf_blocks(parse_blocks(section.body), styles)
        story.append(KeepTogether(heading + body[:4]))
        story.extend(body[4:])
    template.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
