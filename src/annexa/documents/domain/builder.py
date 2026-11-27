from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime

from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import SystemState

NOT_EVIDENCED = "Not evidenced in Annexa yet. Add this before relying on the document."


@dataclass(frozen=True, kw_only=True)
class ObligationFact:
    id: str
    title: str
    article: str
    applies_from: date
    source_url: str | None = None


@dataclass(frozen=True, kw_only=True)
class AssessmentFact:
    decided_at: datetime
    risk_tier: str
    provider_role: str
    justification: str
    decision_note: str
    method: str
    overridden: bool
    rulepack_version: str


@dataclass(frozen=True, kw_only=True)
class EvidenceFact:
    entries: int
    human_overrides: int
    first_recorded_at: datetime | None
    last_recorded_at: datetime | None
    ledger_valid: bool
    merkle_root: str


@dataclass(frozen=True, kw_only=True)
class DocumentFacts:
    system: AISystem
    generated_at: datetime
    rulepack_version: str
    obligations: tuple[ObligationFact, ...]
    approval: AssessmentFact | None
    evidence: EvidenceFact
    stale_after_days: int = 30


@dataclass(frozen=True, kw_only=True)
class DocumentSection:
    title: str
    reference: str
    body: str
    freshness: float | None
    gaps: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, kw_only=True)
class ComplianceDocument:
    doc_type: str
    title: str
    system_name: str
    system_id: str
    generated_at: datetime
    rulepack_version: str
    sections: tuple[DocumentSection, ...]

    @property
    def gaps(self) -> tuple[str, ...]:
        return tuple(g for s in self.sections for g in s.gaps)

    @property
    def overall_freshness(self) -> float:
        scores = [s.freshness for s in self.sections if s.freshness is not None]
        return round(min(scores), 2) if scores else 0.0

    def to_markdown(self) -> str:
        lines = [
            f"# {self.title}",
            "",
            f"System: {_md(self.system_name)} (`{self.system_id}`)  ",
            f"Generated: {self.generated_at.isoformat(timespec='seconds')}  ",
            f"Rule pack: {self.rulepack_version}  ",
            f"Evidence freshness: {self.overall_freshness:.2f}",
            "",
            "> Draft generated from records in Annexa. It is decision support, "
            "not legal advice, and must be reviewed before use.",
            "",
        ]
        if self.gaps:
            lines.append(f"**{len(self.gaps)} gap(s) to close before submission:**")
            lines.extend(f"- {g}" for g in self.gaps)
            lines.append("")
        for section in self.sections:
            lines.append(f"## {section.title}")
            lines.append(f"_{section.reference}_")
            lines.append("")
            lines.append(section.body)
            lines.append("")
        return "\n".join(lines)


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else "n/a"


def _md(value: str) -> str:
    return value.replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;")


def evidence_freshness(
    evidence: EvidenceFact, now: datetime, stale_after_days: int, state: SystemState
) -> float:
    if evidence.last_recorded_at is None:
        return 0.0
    age_days = max(0.0, (now - evidence.last_recorded_at).total_seconds() / 86400)
    score = max(0.0, 1.0 - age_days / stale_after_days)
    if state == SystemState.STALE or not evidence.ledger_valid:
        score = min(score, 0.5)
    return round(score, 2)


class ComplianceDocumentBuilder(ABC):
    doc_type: str
    title: str

    def build(self, facts: DocumentFacts) -> ComplianceDocument:
        sections = [
            self._identification(facts),
            self._classification(facts),
            *self._core_sections(facts),
            self._obligations(facts),
            self._monitoring(facts),
        ]
        return ComplianceDocument(
            doc_type=self.doc_type,
            title=self.title,
            system_name=facts.system.name,
            system_id=str(facts.system.id),
            generated_at=facts.generated_at,
            rulepack_version=facts.rulepack_version,
            sections=tuple(sections),
        )

    @abstractmethod
    def _core_sections(self, facts: DocumentFacts) -> list[DocumentSection]: ...

    def _identification(self, facts: DocumentFacts) -> DocumentSection:
        s = facts.system
        gaps = () if s.description.strip() else ("Intended purpose is empty.",)
        body = "\n".join(
            [
                f"- Name: {_md(s.name)}",
                f"- Lifecycle state: {s.state.value}",
                f"- Organisation's role: {s.provider_role.value}",
                f"- Source repository: {s.repository or 'not linked'}",
                "",
                "Intended purpose as recorded:",
                "",
                f"> {_md(s.description) or NOT_EVIDENCED}",
            ]
        )
        return DocumentSection(
            title="System identification and intended purpose",
            reference="Annex IV(1)",
            body=body,
            freshness=None,
            gaps=gaps,
        )

    def _classification(self, facts: DocumentFacts) -> DocumentSection:
        a = facts.approval
        if a is None:
            return DocumentSection(
                title="Risk classification",
                reference="Article 6",
                body=NOT_EVIDENCED,
                freshness=None,
                gaps=("No approved risk classification is recorded.",),
            )
        body = "\n".join(
            [
                f"- Risk tier: {a.risk_tier}",
                f"- Role: {a.provider_role}",
                f"- Decided: {a.decided_at.date().isoformat()} "
                f"under rule pack {a.rulepack_version}",
                f"- Screening method: {a.method}"
                + (" (reviewer overrode the proposal)" if a.overridden else ""),
                "",
                f"Screening rationale: {_md(a.justification)}",
                "",
                f"Reviewer's note: {_md(a.decision_note)}",
            ]
        )
        gaps = (
            ("Classification predates the current rule pack.",)
            if a.rulepack_version != facts.rulepack_version
            else ()
        )
        return DocumentSection(
            title="Risk classification",
            reference="Article 6",
            body=body,
            freshness=None,
            gaps=gaps,
        )

    def _obligations(self, facts: DocumentFacts) -> DocumentSection:
        if not facts.obligations:
            body = (
                f"No obligations in rule pack {facts.rulepack_version} match this classification."
            )
        else:
            rows = ["| Obligation | Article | Applies from |", "| --- | --- | --- |"]
            rows.extend(
                f"| {_md(o.title)} | {o.article} | {o.applies_from.isoformat()} |"
                for o in facts.obligations
            )
            body = "\n".join(rows)
        return DocumentSection(
            title="Applicable obligations",
            reference=f"Rule pack {facts.rulepack_version}",
            body=body,
            freshness=None,
        )

    def _monitoring(self, facts: DocumentFacts) -> DocumentSection:
        e = facts.evidence
        freshness = evidence_freshness(
            e, facts.generated_at, facts.stale_after_days, facts.system.state
        )
        if e.entries == 0:
            return DocumentSection(
                title="Post-market monitoring evidence",
                reference="Article 72",
                body=NOT_EVIDENCED,
                freshness=0.0,
                gaps=("No runtime evidence has been recorded.",),
            )
        override_rate = e.human_overrides / e.entries
        gaps: list[str] = []
        if not e.ledger_valid:
            gaps.append("The evidence ledger failed verification.")
        if freshness < 0.5:
            gaps.append("Runtime evidence is out of date.")
        body = "\n".join(
            [
                f"- Recorded decisions: {e.entries}",
                f"- Human overrides: {e.human_overrides} ({override_rate:.1%})",
                f"- First record: {_iso(e.first_recorded_at)}",
                f"- Latest record: {_iso(e.last_recorded_at)}",
                f"- Ledger verification: {'passed' if e.ledger_valid else 'FAILED'}",
                f"- Merkle root: `{e.merkle_root}`",
            ]
        )
        return DocumentSection(
            title="Post-market monitoring evidence",
            reference="Article 72",
            body=body,
            freshness=freshness,
            gaps=tuple(gaps),
        )


def _prompt_section(title: str, reference: str, questions: list[str]) -> DocumentSection:
    body = "\n".join(f"- {q}" for q in questions)
    return DocumentSection(
        title=title,
        reference=reference,
        body=f"Complete from your own records:\n\n{body}",
        freshness=None,
        gaps=(f"{title} is not filled in.",),
    )


class AnnexIVTechnicalDocBuilder(ComplianceDocumentBuilder):
    doc_type = "annex_iv"
    title = "Technical documentation (Annex IV) draft"

    def _core_sections(self, facts: DocumentFacts) -> list[DocumentSection]:
        return [
            _prompt_section(
                "Design and development",
                "Annex IV(2)",
                [
                    "Methods and steps used to develop the system, including third-party models.",
                    "Architecture, computational resources and key design choices.",
                    "Data requirements, training data provenance and labelling.",
                ],
            ),
            _prompt_section(
                "Risk management",
                "Article 9",
                [
                    "Known and foreseeable risks to health, safety and fundamental rights.",
                    "Measures adopted and residual risks.",
                ],
            ),
            _prompt_section(
                "Human oversight",
                "Article 14",
                [
                    "Who can intervene, override or stop the system, and how.",
                    "Training given to the people doing oversight.",
                ],
            ),
        ]


class Art27FriaBuilder(ComplianceDocumentBuilder):
    doc_type = "fria"
    title = "Fundamental rights impact assessment (Article 27) draft"

    def _core_sections(self, facts: DocumentFacts) -> list[DocumentSection]:
        return [
            _prompt_section(
                "Deployment context",
                "Article 27(1)(a)-(c)",
                [
                    "The deployer's processes in which the system is used.",
                    "How often and for how long it is used.",
                    "Categories of people and groups likely to be affected.",
                ],
            ),
            _prompt_section(
                "Risks and mitigations",
                "Article 27(1)(d)-(f)",
                [
                    "Specific risks of harm to the affected groups.",
                    "Human oversight measures and what happens if risks materialise.",
                    "Complaint and redress mechanisms.",
                ],
            ),
        ]


class Art50TransparencyBuilder(ComplianceDocumentBuilder):
    doc_type = "transparency_notice"
    title = "Transparency notice (Article 50) draft"

    def _core_sections(self, facts: DocumentFacts) -> list[DocumentSection]:
        return [
            _prompt_section(
                "Notice to people",
                "Article 50(1)-(4)",
                [
                    "Where and when people are told they are interacting with AI.",
                    "How synthetic or manipulated content is marked or disclosed.",
                    "Accessibility of the notice.",
                ],
            )
        ]


BUILDERS: dict[str, ComplianceDocumentBuilder] = {
    b.doc_type: b
    for b in (
        AnnexIVTechnicalDocBuilder(),
        Art27FriaBuilder(),
        Art50TransparencyBuilder(),
    )
}
