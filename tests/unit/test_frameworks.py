from pathlib import Path
from typing import Any

import pytest

from annexa.compliance.domain.due_diligence import OrgFacts
from annexa.compliance.domain.frameworks import (
    Control,
    Framework,
    Signal,
    Status,
    evaluate,
    evaluate_signals,
)
from annexa.compliance.infrastructure.frameworks import load_frameworks

CATALOG = Path(__file__).resolve().parents[2] / "catalog" / "frameworks.yaml"


def facts(**overrides: object) -> OrgFacts:
    values: dict[str, Any] = {
        "organisation": "Acme",
        "systems_total": 4,
        "approved": 4,
        "in_review": 0,
        "built": 3,
        "bought": 1,
        "by_tier": {},
        "four_eyes": True,
        "rulepack_version": "1",
        "transparency_assessed": 4,
        "transparency_with_gaps": 0,
        "suppliers_answered": 1,
        "suppliers_with_missing": 0,
        "systems_with_evidence": 3,
        "systems_with_recent_evidence": 3,
        "literacy_modules": 2,
        "literacy_people": 10,
        "literacy_percent": 100,
        "incidents_open": 0,
        "incidents_overdue": 0,
        "trust_page_published": True,
    }
    values.update(overrides)
    return OrgFacts(**values)


def test_bundled_frameworks_are_complete() -> None:
    frameworks = {f.key: f for f in load_frameworks(CATALOG)}
    assert set(frameworks) == {"iso-42001", "nist-ai-rmf", "gdpr"}
    assert len(frameworks["iso-42001"].controls) == 38
    assert len(frameworks["nist-ai-rmf"].controls) == 19
    for framework in frameworks.values():
        for control in framework.controls:
            assert control.title and control.group
            if control.signals:
                assert control.annexa.endswith("."), control.id
    nist = frameworks["nist-ai-rmf"].controls
    assert nist[0].title.startswith("Policies, processes and practices")


def test_a_complete_organisation_is_evidenced_where_annexa_can_be() -> None:
    signals = evaluate_signals(facts())
    assert {s.status for s in signals.values()} <= {Status.EVIDENCED, Status.PARTIAL}
    assert signals[Signal.DOCUMENTATION].status == Status.PARTIAL
    framework = {f.key: f for f in load_frameworks(CATALOG)}["gdpr"]
    report = evaluate(framework, signals)
    by_id = {r.control.id: r.status for r in report.controls}
    assert by_id["Art. 33 and 34"] == Status.PARTIAL
    assert by_id["Art. 25"] == Status.OUTSIDE
    assert report.count(Status.GAP) == 0


@pytest.mark.parametrize(
    ("overrides", "signal", "status"),
    [
        ({"systems_total": 0, "approved": 0}, Signal.INVENTORY, Status.GAP),
        ({"approved": 2}, Signal.CLASSIFICATION, Status.PARTIAL),
        ({"approved": 0}, Signal.DOCUMENTATION, Status.GAP),
        ({"four_eyes": False}, Signal.ACCOUNTABILITY, Status.PARTIAL),
        ({"transparency_with_gaps": 1}, Signal.TRANSPARENCY, Status.PARTIAL),
        ({"transparency_assessed": 0}, Signal.TRANSPARENCY, Status.GAP),
        ({"bought": 0}, Signal.SUPPLIERS, Status.NOT_APPLICABLE),
        ({"suppliers_with_missing": 1}, Signal.SUPPLIERS, Status.PARTIAL),
        ({"suppliers_answered": 0}, Signal.SUPPLIERS, Status.GAP),
        ({"literacy_people": 0}, Signal.LITERACY, Status.GAP),
        ({"literacy_percent": 60}, Signal.LITERACY, Status.PARTIAL),
        ({"systems_with_recent_evidence": 1}, Signal.RUNTIME_EVIDENCE, Status.PARTIAL),
        ({"built": 0}, Signal.RUNTIME_EVIDENCE, Status.NOT_APPLICABLE),
        ({"incidents_overdue": 2}, Signal.INCIDENTS, Status.GAP),
        ({"trust_page_published": False}, Signal.TRUST_PAGE, Status.PARTIAL),
    ],
)
def test_signals_follow_the_records(
    overrides: dict[str, object], signal: Signal, status: Status
) -> None:
    assert evaluate_signals(facts(**overrides))[signal].status == status


def test_control_takes_the_weakest_signal_and_skips_not_applicable() -> None:
    framework = Framework(
        key="x",
        name="X",
        version="1",
        source="https://example.com",
        summary="",
        controls=(
            Control(
                id="1",
                title="t",
                group="g",
                signals=(Signal.INVENTORY, Signal.LITERACY),
                annexa="a.",
                ai_act=(),
            ),
            Control(
                id="2", title="t", group="g", signals=(Signal.SUPPLIERS,), annexa="a.", ai_act=()
            ),
            Control(id="3", title="t", group="h", signals=(), annexa="", ai_act=()),
        ),
    )
    report = evaluate(framework, evaluate_signals(facts(literacy_people=0, bought=0)))
    assert [r.status for r in report.controls] == [
        Status.GAP,
        Status.NOT_APPLICABLE,
        Status.OUTSIDE,
    ]
    assert [g for g, _ in report.groups] == ["g", "h"]


def test_loader_rejects_duplicates_and_unknown_signals(tmp_path: Path) -> None:
    path = tmp_path / "f.yaml"
    path.write_text(
        "frameworks:\n- key: a\n  name: A\n  version: '1'\n  source: s\n  summary: s\n"
        "  controls:\n  - {id: '1', title: t, group: g, annexa: a, signals: [nope]}\n"
    )
    with pytest.raises(ValueError):
        load_frameworks(path)
    path.write_text(
        "frameworks:\n- key: a\n  name: A\n  version: '1'\n  source: s\n  summary: s\n"
        "  controls:\n  - {id: '1', title: t, group: g, annexa: a}\n"
        "  - {id: '1', title: t, group: g, annexa: a}\n"
    )
    with pytest.raises(ValueError, match="unique"):
        load_frameworks(path)
