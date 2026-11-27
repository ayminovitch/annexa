from datetime import date
from pathlib import Path

from annexa.entrypoints import dashboard_view as view
from annexa.rules.application.engine import load_rulepack

RULEPACK = load_rulepack(Path("rulepacks/ai_act_omnibus_2026.yaml"))


def test_ruler_position_is_clamped_to_the_ruler() -> None:
    assert view.ruler_position(date(2020, 1, 1)) == 0.0
    assert view.ruler_position(date(2030, 1, 1)) == 100.0
    assert 0 < view.ruler_position(date(2026, 11, 27)) < 100


def test_distance_reads_naturally_on_both_sides_of_today() -> None:
    today = date(2026, 11, 27)
    assert view.describe_distance(date(2026, 11, 28), today) == "tomorrow"
    assert view.describe_distance(date(2027, 12, 2), today) == "in 370 days"
    assert view.describe_distance(date(2025, 2, 2), today).startswith("in force since")


def test_rows_pick_the_next_upcoming_obligation_per_system() -> None:
    rows = view.build_system_rows(view.DEMO_SYSTEMS, RULEPACK, date(2026, 11, 27))

    screener = rows[0]
    assert screener.name == "Candidate Screener"
    assert screener.next_obligation is not None
    assert screener.next_obligation.id == "OBL-003"
    assert screener.ruler_pos is not None

    minimal = rows[3]
    assert minimal.next_obligation is None
    assert minimal.ruler_pos is None

    soonest = view.soonest_upcoming(rows)
    assert soonest is not None
    assert soonest.deadline_iso == "2027-12-02"
