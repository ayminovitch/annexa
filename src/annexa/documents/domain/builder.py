from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import SystemState
from annexa.shared.domain.ids import EvidenceId, SystemId


@dataclass(frozen=True, kw_only=True)
class EvidenceLink:
    evidence_id: EvidenceId
    summary: str
    recorded_at: datetime


@dataclass(frozen=True, kw_only=True)
class DocumentSection:
    title: str
    article_ref: str
    body: str
    evidence_links: tuple[EvidenceLink, ...]
    freshness_score: float


@dataclass(frozen=True, kw_only=True)
class DocumentContext:
    system: AISystem
    evidence: tuple[EvidenceLink, ...]
    generated_at: datetime
    version: int = 1
    stale_after_days: int = 30


@dataclass(frozen=True, kw_only=True)
class ComplianceDocument:
    doc_type: str
    system_id: SystemId
    system_name: str
    version: int
    generated_at: datetime
    sections: tuple[DocumentSection, ...]
    overall_freshness: float

    def to_markdown(self) -> str:
        lines = [
            f"# {self.doc_type.replace('_', ' ').title()}",
            f"- **System:** {self.system_name} (`{self.system_id}`)",
            f"- **Version:** v{self.version}",
            f"- **Overall Freshness:** {self.overall_freshness:.2f}",
            f"- **Generated At:** {self.generated_at.isoformat()}",
            "",
            "> **Decision Support Only:** This draft requires human review "
            "and does not constitute legal advice.",
            "",
        ]
        for sec in self.sections:
            lines.append(f"## {sec.title} ({sec.article_ref})")
            lines.append(f"_Freshness: {sec.freshness_score:.2f}_")
            lines.append("")
            lines.append(sec.body)
            if sec.evidence_links:
                refs = ", ".join(str(link.evidence_id) for link in sec.evidence_links)
                lines.append(f"\n**Linked Evidence:** `{refs}`")
            lines.append("")
        return "\n".join(lines)


class ComplianceDocumentBuilder(ABC):
    def build(self, ctx: DocumentContext) -> ComplianceDocument:
        freshness = self._compute_freshness(
            ctx.evidence, ctx.generated_at, ctx.stale_after_days, ctx.system.state
        )
        sections = [
            self._build_overview_section(ctx, freshness),
            *self._build_core_sections(ctx, freshness),
            self._build_evidence_section(ctx, freshness),
        ]
        overall = round(sum(s.freshness_score for s in sections) / len(sections), 2)
        return ComplianceDocument(
            doc_type=self.doc_type(),
            system_id=ctx.system.id,
            system_name=ctx.system.name,
            version=ctx.version,
            generated_at=ctx.generated_at,
            sections=tuple(sections),
            overall_freshness=overall,
        )

    @abstractmethod
    def doc_type(self) -> str: ...

    @abstractmethod
    def _build_core_sections(
        self, ctx: DocumentContext, freshness: float
    ) -> list[DocumentSection]: ...

    def _compute_freshness(
        self,
        links: Sequence[EvidenceLink],
        now: datetime,
        stale_after_days: int,
        state: SystemState,
    ) -> float:
        if not links:
            return 0.0
        newest = max(link.recorded_at for link in links)
        age_days = max(0.0, (now - newest).total_seconds() / 86400.0)
        score = max(0.0, 1.0 - (age_days / stale_after_days))
        if state == SystemState.STALE:
            score = min(score, 0.5)
        return round(score, 2)

    def _build_overview_section(
        self, ctx: DocumentContext, freshness: float
    ) -> DocumentSection:
        body = (
            f"System '{ctx.system.name}' operates under role "
            f"'{ctx.system.provider_role.value}' with risk classification "
            f"'{ctx.system.risk_tier.value}' (state: '{ctx.system.state.value}').\n"
            f"Intended purpose: {ctx.system.description}"
        )
        return DocumentSection(
            title="System Identification & Intended Purpose",
            article_ref="General",
            body=body,
            evidence_links=ctx.evidence,
            freshness_score=freshness,
        )

    def _build_evidence_section(
        self, ctx: DocumentContext, freshness: float
    ) -> DocumentSection:
        if not ctx.evidence:
            body = "No runtime evidence linked yet."
        else:
            items = "\n".join(
                f"- `{e.evidence_id}`: {e.summary} ({e.recorded_at.isoformat()})"
                for e in ctx.evidence
            )
            body = f"Post-market telemetry & audit trail:\n{items}"
        return DocumentSection(
            title="Post-Market Monitoring Evidence",
            article_ref="Article 72",
            body=body,
            evidence_links=ctx.evidence,
            freshness_score=freshness,
        )


class AnnexIVTechnicalDocBuilder(ComplianceDocumentBuilder):
    def doc_type(self) -> str:
        return "annex_iv_technical_documentation"

    def _build_core_sections(
        self, ctx: DocumentContext, freshness: float
    ) -> list[DocumentSection]:
        return [
            DocumentSection(
                title="Architecture, Design & Risk Management",
                article_ref="Annex IV (2) & Article 9",
                body=(
                    f"Technical architecture and risk controls for "
                    f"'{ctx.system.name}' covering data governance and accuracy."
                ),
                evidence_links=ctx.evidence,
                freshness_score=freshness,
            ),
            DocumentSection(
                title="Human Oversight Measures",
                article_ref="Article 14",
                body=(
                    "Human-in-the-loop review and override controls are enforced "
                    "before high-impact decisions take effect."
                ),
                evidence_links=ctx.evidence,
                freshness_score=freshness,
            ),
        ]


class Art27FriaBuilder(ComplianceDocumentBuilder):
    def doc_type(self) -> str:
        return "art_27_fria"

    def _build_core_sections(
        self, ctx: DocumentContext, freshness: float
    ) -> list[DocumentSection]:
        return [
            DocumentSection(
                title="Fundamental Rights Impact Assessment",
                article_ref="Article 27",
                body=(
                    f"Deployer assessment of affected groups, frequency of use, "
                    f"and non-discrimination safeguards for '{ctx.system.name}'."
                ),
                evidence_links=ctx.evidence,
                freshness_score=freshness,
            )
        ]


class Art50TransparencyBuilder(ComplianceDocumentBuilder):
    def doc_type(self) -> str:
        return "art_50_transparency_notice"

    def _build_core_sections(
        self, ctx: DocumentContext, freshness: float
    ) -> list[DocumentSection]:
        return [
            DocumentSection(
                title="AI Interaction & Synthetic Content Notice",
                article_ref="Article 50",
                body=(
                    f"End-users interacting with '{ctx.system.name}' are informed "
                    f"clearly that outputs are generated or assisted by AI."
                ),
                evidence_links=ctx.evidence,
                freshness_score=freshness,
            )
        ]
