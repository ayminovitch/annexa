from dataclasses import dataclass
from enum import StrEnum

from annexa.compliance.domain.due_diligence import OrgFacts


class Status(StrEnum):
    EVIDENCED = "evidenced"
    PARTIAL = "partial"
    GAP = "gap"
    NOT_APPLICABLE = "not_applicable"
    OUTSIDE = "outside"


STATUS_LABELS = {
    Status.EVIDENCED: "Evidenced",
    Status.PARTIAL: "Partly evidenced",
    Status.GAP: "Gap",
    Status.NOT_APPLICABLE: "Not applicable",
    Status.OUTSIDE: "Outside Annexa",
}
_RANK = {Status.GAP: 0, Status.PARTIAL: 1, Status.EVIDENCED: 2}


class Signal(StrEnum):
    INVENTORY = "inventory"
    CLASSIFICATION = "classification"
    ACCOUNTABILITY = "accountability"
    DOCUMENTATION = "documentation"
    TRANSPARENCY = "transparency"
    SUPPLIERS = "suppliers"
    LITERACY = "literacy"
    RUNTIME_EVIDENCE = "runtime_evidence"
    INCIDENTS = "incidents"
    AUDIT_TRAIL = "audit_trail"
    TRUST_PAGE = "trust_page"


SIGNAL_LABELS = {
    Signal.INVENTORY: "AI register",
    Signal.CLASSIFICATION: "Approved classifications",
    Signal.ACCOUNTABILITY: "Named approvals",
    Signal.DOCUMENTATION: "Document drafts",
    Signal.TRANSPARENCY: "Article 50 answers",
    Signal.SUPPLIERS: "Supplier questionnaires",
    Signal.LITERACY: "AI literacy training",
    Signal.RUNTIME_EVIDENCE: "Runtime evidence",
    Signal.INCIDENTS: "Incident handling",
    Signal.AUDIT_TRAIL: "Audit log",
    Signal.TRUST_PAGE: "Trust page",
}

SIGNAL_LINKS = {
    Signal.INVENTORY: "/console",
    Signal.CLASSIFICATION: "/console/reviews",
    Signal.ACCOUNTABILITY: "/console/settings",
    Signal.DOCUMENTATION: "/console",
    Signal.TRANSPARENCY: "/console",
    Signal.SUPPLIERS: "/console/suppliers",
    Signal.LITERACY: "/console/literacy",
    Signal.RUNTIME_EVIDENCE: "/console",
    Signal.INCIDENTS: "/console/incidents",
    Signal.AUDIT_TRAIL: "/console/audit",
    Signal.TRUST_PAGE: "/console/trust",
}


@dataclass(frozen=True, kw_only=True)
class Control:
    id: str
    title: str
    group: str
    signals: tuple[Signal, ...]
    annexa: str
    ai_act: tuple[str, ...]
    partial_only: bool = False


@dataclass(frozen=True, kw_only=True)
class Framework:
    key: str
    name: str
    version: str
    source: str
    summary: str
    controls: tuple[Control, ...]


@dataclass(frozen=True, kw_only=True)
class SignalResult:
    signal: Signal
    status: Status
    detail: str


@dataclass(frozen=True, kw_only=True)
class ControlResult:
    control: Control
    status: Status
    signals: tuple[SignalResult, ...]


@dataclass(frozen=True, kw_only=True)
class FrameworkReport:
    framework: Framework
    controls: tuple[ControlResult, ...]

    def count(self, status: Status) -> int:
        return sum(1 for c in self.controls if c.status == status)

    @property
    def groups(self) -> list[tuple[str, list[ControlResult]]]:
        grouped: dict[str, list[ControlResult]] = {}
        for result in self.controls:
            grouped.setdefault(result.control.group, []).append(result)
        return list(grouped.items())


def _ratio(signal: Signal, done: int, total: int, noun: str, verb: str) -> SignalResult:
    if total == 0:
        return SignalResult(signal=signal, status=Status.GAP, detail=f"No {noun} yet.")
    if done >= total:
        status = Status.EVIDENCED
    elif done > 0:
        status = Status.PARTIAL
    else:
        status = Status.GAP
    return SignalResult(signal=signal, status=status, detail=f"{done} of {total} {noun} {verb}.")


def evaluate_signals(facts: OrgFacts) -> dict[Signal, SignalResult]:
    total = facts.systems_total
    results: list[SignalResult] = []
    if total:
        results.append(
            SignalResult(
                signal=Signal.INVENTORY,
                status=Status.EVIDENCED,
                detail=f"{total} AI {'system' if total == 1 else 'systems'} in the register.",
            )
        )
    else:
        results.append(
            SignalResult(
                signal=Signal.INVENTORY, status=Status.GAP, detail="No systems registered yet."
            )
        )
    results.append(_ratio(Signal.CLASSIFICATION, facts.approved, total, "systems", "classified"))
    if facts.approved == 0:
        results.append(
            SignalResult(
                signal=Signal.DOCUMENTATION,
                status=Status.GAP,
                detail="Drafts become available once a system is classified.",
            )
        )
    else:
        results.append(
            SignalResult(
                signal=Signal.DOCUMENTATION,
                status=Status.PARTIAL,
                detail=(
                    f"Drafts available for {facts.approved} classified "
                    f"{'system' if facts.approved == 1 else 'systems'}; "
                    "complete their gaps and keep the final versions."
                ),
            )
        )
    results.append(
        SignalResult(
            signal=Signal.ACCOUNTABILITY,
            status=Status.EVIDENCED if facts.four_eyes else Status.PARTIAL,
            detail=(
                "Every decision names who made it, and a second person must approve."
                if facts.four_eyes
                else "Every decision names who made it. Four-eyes approval is off."
            ),
        )
    )
    transparency = _ratio(
        Signal.TRANSPARENCY, facts.transparency_assessed, total, "systems", "assessed"
    )
    if transparency.status == Status.EVIDENCED and facts.transparency_with_gaps:
        transparency = SignalResult(
            signal=Signal.TRANSPARENCY,
            status=Status.PARTIAL,
            detail=(
                f"All systems assessed; {facts.transparency_with_gaps} still "
                f"{'has' if facts.transparency_with_gaps == 1 else 'have'} gaps."
            ),
        )
    results.append(transparency)
    if facts.bought == 0:
        results.append(
            SignalResult(
                signal=Signal.SUPPLIERS,
                status=Status.NOT_APPLICABLE,
                detail="No bought AI systems in the register.",
            )
        )
    else:
        suppliers = _ratio(
            Signal.SUPPLIERS, facts.suppliers_answered, facts.bought, "suppliers", "answered"
        )
        if suppliers.status == Status.EVIDENCED and facts.suppliers_with_missing:
            suppliers = SignalResult(
                signal=Signal.SUPPLIERS,
                status=Status.PARTIAL,
                detail=(
                    f"All suppliers answered; {facts.suppliers_with_missing} left questions open."
                ),
            )
        results.append(suppliers)
    if not facts.literacy_modules or not facts.literacy_people:
        results.append(
            SignalResult(
                signal=Signal.LITERACY,
                status=Status.GAP,
                detail="No training modules assigned to people yet.",
            )
        )
    else:
        percent = facts.literacy_percent or 0
        results.append(
            SignalResult(
                signal=Signal.LITERACY,
                status=Status.EVIDENCED if percent >= 100 else Status.PARTIAL,
                detail=f"{percent}% of {facts.literacy_people} people are up to date.",
            )
        )
    results.append(
        _ratio(
            Signal.RUNTIME_EVIDENCE,
            facts.systems_with_recent_evidence,
            facts.built,
            "systems you build",
            "sent evidence in the last 30 days",
        )
        if facts.built
        else SignalResult(
            signal=Signal.RUNTIME_EVIDENCE,
            status=Status.NOT_APPLICABLE if total else Status.GAP,
            detail="Only bought systems in the register." if total else "No systems yet.",
        )
    )
    if facts.incidents_overdue:
        results.append(
            SignalResult(
                signal=Signal.INCIDENTS,
                status=Status.GAP,
                detail=f"{facts.incidents_overdue} serious incident "
                f"{'report is' if facts.incidents_overdue == 1 else 'reports are'} overdue.",
            )
        )
    else:
        results.append(
            SignalResult(
                signal=Signal.INCIDENTS,
                status=Status.EVIDENCED,
                detail=(
                    f"Incidents are tracked with reporting deadlines; {facts.incidents_open} open."
                ),
            )
        )
    results.append(
        SignalResult(
            signal=Signal.AUDIT_TRAIL,
            status=Status.EVIDENCED,
            detail="Every change is recorded in an append-only audit log.",
        )
    )
    results.append(
        SignalResult(
            signal=Signal.TRUST_PAGE,
            status=Status.EVIDENCED if facts.trust_page_published else Status.PARTIAL,
            detail="The trust page is published."
            if facts.trust_page_published
            else "The trust page isn't published.",
        )
    )
    return {r.signal: r for r in results}


def evaluate(framework: Framework, signals: dict[Signal, SignalResult]) -> FrameworkReport:
    controls: list[ControlResult] = []
    for control in framework.controls:
        found = tuple(signals[s] for s in control.signals if s in signals)
        relevant = [r for r in found if r.status != Status.NOT_APPLICABLE]
        if not control.signals:
            status = Status.OUTSIDE
        elif not relevant:
            status = Status.NOT_APPLICABLE
        else:
            status = min((r.status for r in relevant), key=lambda s: _RANK[s])
            if control.partial_only and status == Status.EVIDENCED:
                status = Status.PARTIAL
        controls.append(ControlResult(control=control, status=status, signals=found))
    return FrameworkReport(framework=framework, controls=tuple(controls))
