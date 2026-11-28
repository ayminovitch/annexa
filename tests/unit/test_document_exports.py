import io
from datetime import UTC, datetime

import docx

from annexa.documents.domain.blocks import Bullets, Paragraph, Quote, Span, Table, parse_blocks
from annexa.documents.domain.builder import ComplianceDocument, DocumentSection
from annexa.documents.infrastructure.exporters import (
    document_to_docx,
    document_to_pdf,
    registration_to_docx,
)

BODY = (
    "- Name: Résumé ranker\n"
    "- Merkle root: `abc123`\n"
    "\n"
    "Intended purpose as recorded:\n"
    "\n"
    "> Ranks &lt;applicants&gt; by **skills**.\n"
    "\n"
    "| Obligation | Article | Applies from |\n"
    "| --- | --- | --- |\n"
    "| Report incidents | Article 73 | 2027-12-02 |\n"
)


def sample() -> ComplianceDocument:
    return ComplianceDocument(
        doc_type="annex_iv",
        title="Technical documentation (Annex IV) draft",
        system_name="Résumé ranker",
        system_id="00000000-0000-0000-0000-000000000001",
        generated_at=datetime(2026, 11, 28, 9, 0, tzinfo=UTC),
        rulepack_version="2026.3.0",
        sections=(
            DocumentSection(
                title="System identification",
                reference="Annex IV(1)",
                body=BODY,
                freshness=0.9,
            ),
            DocumentSection(
                title="Human oversight",
                reference="Article 14",
                body="Complete from your own records.",
                freshness=None,
                gaps=("Human oversight is not filled in.",),
            ),
        ),
    )


def test_parse_blocks_reads_the_markdown_subset() -> None:
    blocks = parse_blocks(BODY)
    assert [type(b) for b in blocks] == [Bullets, Paragraph, Quote, Table]
    bullets = blocks[0]
    assert isinstance(bullets, Bullets)
    assert bullets.items[1] == (Span("Merkle root: "), Span("abc123", code=True))
    quote = blocks[2]
    assert isinstance(quote, Quote)
    assert quote.spans == (Span("Ranks <applicants> by "), Span("skills", bold=True), Span("."))
    table = blocks[3]
    assert isinstance(table, Table)
    assert table.header == ("Obligation", "Article", "Applies from")
    assert table.rows == (("Report incidents", "Article 73", "2027-12-02"),)


def test_docx_contains_sections_gaps_and_tables() -> None:
    document = docx.Document(io.BytesIO(document_to_docx(sample())))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "Technical documentation (Annex IV) draft" in text
    assert "1 gaps to close before submission" in text
    assert "Human oversight is not filled in." in text
    assert "Ranks <applicants> by skills." in text
    cells = [c.text for t in document.tables for row in t.rows for c in row.cells]
    assert "Résumé ranker" in cells and "Article 73" in cells
    assert document.core_properties.title == "Technical documentation (Annex IV) draft"


def test_pdf_is_a_valid_document() -> None:
    pdf = document_to_pdf(sample())
    assert pdf.startswith(b"%PDF-")
    assert pdf.rstrip().endswith(b"%%EOF")
    assert b"/Title" in pdf


def test_registration_docx_marks_missing_fields() -> None:
    export = {
        "applicable": True,
        "record": {"annex_viii_section": "A", "trade_name": "Ranker", "provider_address": None},
        "missing": ["provider_address"],
    }
    document = docx.Document(io.BytesIO(registration_to_docx(export, "Ranker")))
    cells = [c.text for t in document.tables for row in t.rows for c in row.cells]
    assert "Provider address" in cells and "Missing" in cells
    assert any(p.text == "Provider address" for p in document.paragraphs)
