import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from annexa.compliance.domain.suppliers import (
    QUESTIONNAIRE_LIFETIME,
    Questionnaire,
    QuestionnaireStatus,
    SupplierRecord,
    clean_answers,
    missing_answers,
    questions_for,
)
from annexa.compliance.infrastructure.catalog import load_catalog
from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import SystemId, TenantId

NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


def questionnaire(tier: str | None = "high_risk") -> Questionnaire:
    return Questionnaire(
        id=str(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        system_id=SystemId(uuid.uuid4()),
        token_hash="x" * 64,
        tier=tier,
        recipient_email=None,
        created_by=None,
        created_at=NOW,
        expires_at=NOW + QUESTIONNAIRE_LIFETIME,
    )


def test_questions_follow_the_risk_tier() -> None:
    core = {q.key for q in questions_for(None)}
    assert "instructions_url" not in core and "customer_data" in core
    high = {q.key for q in questions_for("high_risk")}
    assert {"instructions_url", "logging", "incident_contact", "transparency"} <= high
    assert "gpai_documentation" not in high
    assert "transparency" in {q.key for q in questions_for("transparency_risk")}
    assert {q.key for q in questions_for("minimal_risk")} == core


def test_answers_are_cleaned_and_checked() -> None:
    answers = clean_answers(
        "high_risk",
        {"models": "  GPT-4.1  ", "instructions_url": "https://docs.example/ifu", "junk": "x"},
    )
    assert answers == {"models": "GPT-4.1", "instructions_url": "https://docs.example/ifu"}
    with pytest.raises(InvalidInputError):
        clean_answers("high_risk", {"instructions_url": "see the manual"})
    with pytest.raises(InvalidInputError):
        clean_answers(None, {"models": "x" * 4001})
    assert "instructions_url" not in clean_answers(None, {"instructions_url": "https://a.b"})


def test_missing_answers_ignore_optional_notes() -> None:
    missing = {q.key for q in missing_answers("minimal_risk", {"models": "ours"})}
    assert "notes" not in missing and "models" not in missing and "ai_features" in missing


def test_questionnaire_lifecycle() -> None:
    q = questionnaire()
    assert q.status(NOW) == QuestionnaireStatus.SENT
    assert q.status(NOW + timedelta(days=31)) == QuestionnaireStatus.EXPIRED
    with pytest.raises(InvalidInputError):
        q.answer(respondent=" ", answers={}, at=NOW)
    q.answer(respondent="Sam Lee", answers={"models": "Our own"}, at=NOW)
    assert q.status(NOW) == QuestionnaireStatus.ANSWERED
    assert q.review_due() == NOW + timedelta(days=365)
    assert "instructions_url" in {m.key for m in q.missing()}
    with pytest.raises(InvalidInputError):
        q.answer(respondent="Sam", answers={}, at=NOW)


def test_revoked_and_expired_questionnaires_cannot_be_answered() -> None:
    q = questionnaire()
    q.revoke(NOW)
    assert q.status(NOW) == QuestionnaireStatus.REVOKED
    with pytest.raises(InvalidInputError):
        q.answer(respondent="Sam", answers={}, at=NOW)
    late = questionnaire()
    with pytest.raises(InvalidInputError):
        late.answer(respondent="Sam", answers={}, at=NOW + timedelta(days=30))


def test_supplier_record_validates_contact_details() -> None:
    record = SupplierRecord(tenant_id=TenantId(uuid.uuid4()), system_id=SystemId(uuid.uuid4()))
    revised = record.revise(
        by=None,
        at=NOW,
        supplier_name=" Intercom ",
        website="https://www.intercom.com",
        contact_email="Trust@Intercom.example",
    )
    assert revised.version == 1 and revised.supplier_name == "Intercom"
    assert revised.contact_email == "trust@intercom.example"
    with pytest.raises(InvalidInputError):
        record.revise(by=None, at=NOW, supplier_name="X", website="intercom.com")
    with pytest.raises(InvalidInputError):
        record.revise(by=None, at=NOW, supplier_name="X", contact_email="nope")
    with pytest.raises(InvalidInputError):
        record.revise(by=None, at=NOW, supplier_name="  ")


def test_catalog_loads_and_groups() -> None:
    catalog = load_catalog(ROOT / "catalog" / "ai_tools.yaml")
    assert len(catalog.entries) >= 10
    hirevue = catalog.get("hirevue")
    assert hirevue is not None and hirevue.vendor == "HireVue"
    assert "\n" not in hirevue.description
    categories = dict(catalog.categories())
    assert "Recruitment" in categories
    assert all(e.website.startswith("https://") for e in catalog.entries)
    assert catalog.get("missing") is None
