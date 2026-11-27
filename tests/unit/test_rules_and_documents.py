import uuid
from datetime import UTC, date, datetime

from annexa.config.settings import Settings
from annexa.documents.domain.builder import (
    BUILDERS,
    AssessmentFact,
    DocumentFacts,
    EvidenceFact,
)
from annexa.entrypoints import dashboard_view
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.rules.application.engine import evaluate_obligations, load_rulepack
from annexa.shared.domain.ids import SystemId, TenantId, UserId

RULEPACK = load_rulepack(Settings().rulepack_path)
NOW = datetime(2026, 11, 27, tzinfo=UTC)


def test_rulepack_loads_and_every_obligation_cites_eur_lex() -> None:
    assert RULEPACK.version.startswith("2026.")
    assert all(str(o.source).startswith("https://eur-lex.europa.eu/") for o in RULEPACK.obligations)


def test_annex_iii_and_annex_i_dates_follow_the_omnibus() -> None:
    hr = evaluate_obligations(ProviderRole.PROVIDER, RiskTier.HIGH_RISK, RULEPACK)
    product = evaluate_obligations(ProviderRole.PROVIDER, RiskTier.HIGH_RISK_PRODUCT, RULEPACK)
    assert {o.applies_from for o in hr if o.id.startswith("OBL-HR-")} == {date(2027, 12, 2)}
    assert {o.applies_from for o in product if o.id.startswith("OBL-HRP-")} == {date(2028, 8, 2)}


def test_transparency_deployer_gets_article_50_duties() -> None:
    ids = {
        o.id
        for o in evaluate_obligations(ProviderRole.DEPLOYER, RiskTier.TRANSPARENCY_RISK, RULEPACK)
    }
    assert "OBL-ART50-3-DEPLOYER" in ids
    assert "OBL-ART4-LITERACY" in ids


def test_obligations_are_sorted_by_date() -> None:
    items = evaluate_obligations(ProviderRole.PROVIDER, RiskTier.HIGH_RISK, RULEPACK)
    assert [o.applies_from for o in items] == sorted(o.applies_from for o in items)


def _system() -> AISystem:
    system = AISystem(
        id=SystemId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        name="Screener <b>",
        description="Ranks applicants",
        owner_id=UserId(uuid.uuid4()),
        created_at=NOW,
    )
    system.submit_for_review(NOW)
    system.approve(RiskTier.HIGH_RISK, ProviderRole.PROVIDER, NOW)
    return system


def test_document_states_gaps_instead_of_claiming_compliance() -> None:
    facts = DocumentFacts(
        system=_system(),
        generated_at=NOW,
        rulepack_version=RULEPACK.version,
        obligations=(),
        approval=None,
        evidence=EvidenceFact(
            entries=0,
            human_overrides=0,
            first_recorded_at=None,
            last_recorded_at=None,
            ledger_valid=True,
            merkle_root="0" * 64,
        ),
    )
    document = BUILDERS["annex_iv"].build(facts)
    markdown = document.to_markdown()
    assert "No approved risk classification is recorded." in document.gaps
    assert "No runtime evidence has been recorded." in document.gaps
    assert "enforced" not in markdown
    assert "&lt;b&gt;" in markdown
    assert document.overall_freshness == 0.0


def test_document_freshness_and_override_rate() -> None:
    facts = DocumentFacts(
        system=_system(),
        generated_at=NOW,
        rulepack_version="old",
        obligations=(),
        approval=AssessmentFact(
            decided_at=NOW,
            risk_tier="high_risk",
            provider_role="provider",
            justification="j",
            decision_note="n",
            method="llm",
            overridden=True,
            rulepack_version="older",
        ),
        evidence=EvidenceFact(
            entries=4,
            human_overrides=1,
            first_recorded_at=NOW,
            last_recorded_at=NOW,
            ledger_valid=True,
            merkle_root="ab" * 32,
        ),
    )
    document = BUILDERS["fria"].build(facts)
    assert document.overall_freshness == 1.0
    assert "25.0%" in document.to_markdown()
    assert "Classification predates the current rule pack." in document.gaps


def test_dashboard_rows_pick_next_upcoming_obligation() -> None:
    today = date(2026, 11, 27)
    rows = dashboard_view.build_system_rows(dashboard_view.DEMO_SYSTEMS, RULEPACK, today)
    screener = rows[0]
    assert screener.next_obligation is not None
    assert screener.next_obligation.deadline_iso == "2027-12-02"
    soonest = dashboard_view.soonest_upcoming(rows)
    assert soonest is not None and soonest.deadline_iso == "2026-12-02"
    assert dashboard_view.ruler_position(date(2020, 1, 1)) == 0.0
    assert dashboard_view.describe_distance(date(2026, 11, 28), today) == "tomorrow"
