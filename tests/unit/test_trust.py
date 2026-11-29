import uuid
from datetime import UTC, date, datetime

import pytest

from annexa.compliance.domain.due_diligence import (
    PLACEHOLDER,
    Deadline,
    OrgFacts,
    draft_answer,
    match_topic,
    parse_questions,
)
from annexa.compliance.domain.trust import TrustPage, suggest_slug
from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import TenantId

NOW = datetime(2026, 11, 29, tzinfo=UTC)


def facts(**changes: object) -> OrgFacts:
    values: dict[str, object] = {
        "organisation": "Acme",
        "systems_total": 5,
        "approved": 4,
        "in_review": 1,
        "built": 3,
        "bought": 2,
        "by_tier": {"High-risk": 1, "Transparency": 2, "Minimal": 1},
        "four_eyes": True,
        "rulepack_version": "2026.3.0",
        "transparency_assessed": 2,
        "transparency_with_gaps": 1,
        "suppliers_answered": 1,
        "suppliers_with_missing": 0,
        "systems_with_evidence": 2,
        "deadlines": [
            Deadline(applies_from=date(2027, 12, 2), title="Risk management", article="Article 9")
        ],
    }
    values.update(changes)
    return OrgFacts(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("question", "topic"),
    [
        ("Do you maintain an inventory of AI systems?", "inventory"),
        ("How do you classify AI under the EU AI Act?", "classification"),
        ("Is customer data used to train your models?", "data"),
        ("Do users know they are talking to a chatbot?", "transparency"),
        ("Is there human oversight of automated decisions?", "oversight"),
        ("How do you report serious incidents?", "incidents"),
        ("Do you keep logs of AI decisions?", "logging"),
        ("How do you assess third-party AI vendors?", "suppliers"),
        ("Do you train employees on AI risks?", "literacy"),
        ("What is your favourite colour?", "other"),
    ],
)
def test_questions_map_to_topics(question: str, topic: str) -> None:
    assert match_topic(question) == topic


def test_drafts_use_the_facts() -> None:
    inventory = draft_answer("Do you keep an AI inventory?", facts())
    assert "5 systems" in inventory.answer and "2 bought from suppliers" in inventory.answer
    assert not inventory.needs_input
    classification = draft_answer("How do you classify AI risk?", facts())
    assert "1 high-risk" in classification.answer and "2026.3.0" in classification.answer
    assert "1 system is awaiting review" in classification.answer
    oversight = draft_answer("Who approves AI decisions?", facts())
    assert "cannot approve it" in oversight.answer and oversight.needs_input
    deadlines = draft_answer("What is your AI Act timeline?", facts())
    assert "2 December 2027" in deadlines.answer


def test_unknown_facts_ask_for_input() -> None:
    empty = facts(transparency_assessed=0, bought=0, systems_with_evidence=0)
    for question in (
        "Do you label AI-generated content?",
        "How do you manage AI vendors?",
        "Do you keep logs?",
        "What is your favourite colour?",
    ):
        draft = draft_answer(question, empty)
        assert draft.needs_input and PLACEHOLDER in draft.answer


def test_parse_questions() -> None:
    assert parse_questions("1. First?\n\n- Second?\n  3) Third?\n") == [
        "First?",
        "Second?",
        "Third?",
    ]
    with pytest.raises(InvalidInputError):
        parse_questions("   \n ")
    with pytest.raises(InvalidInputError):
        parse_questions("\n".join(f"Q{i}?" for i in range(61)))


def test_trust_page_validation() -> None:
    page = TrustPage(tenant_id=TenantId(uuid.uuid4()))
    saved = page.revise(
        by=None, at=NOW, slug=" Acme-GmbH ", enabled=True, contact_email=" AI@Acme.example "
    )
    assert saved.slug == "acme-gmbh" and saved.contact_email == "ai@acme.example"
    for slug in ("a", "admin", "trust", "has space", "-start", "x" * 49):
        with pytest.raises(InvalidInputError):
            page.revise(by=None, at=NOW, slug=slug)
    with pytest.raises(InvalidInputError):
        page.revise(by=None, at=NOW, slug="acme", systems={"x": "y" * 601})
    assert suggest_slug("Acme GmbH & Co.") == "acme-gmbh-co"
    assert suggest_slug("X") == "x-ai"
