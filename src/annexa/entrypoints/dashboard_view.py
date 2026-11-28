import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.rules.application.engine import evaluate_obligations
from annexa.rules.domain.models import Obligation, RulePack

RULER_START = date(2024, 8, 1)
RULER_END = date(2028, 12, 31)

TIER_LABELS: dict[RiskTier, str] = {
    RiskTier.PROHIBITED_PRACTICE: "Prohibited practice",
    RiskTier.HIGH_RISK: "High risk",
    RiskTier.HIGH_RISK_PRODUCT: "High risk (regulated product)",
    RiskTier.TRANSPARENCY_RISK: "Transparency risk",
    RiskTier.GPAI_MODEL: "General-purpose AI model",
    RiskTier.MINIMAL_RISK: "Minimal risk",
    RiskTier.UNCLASSIFIED: "Not classified yet",
}

STATE_LABELS: dict[SystemState, str] = {
    SystemState.DRAFT: "Draft",
    SystemState.IN_REVIEW: "In review",
    SystemState.APPROVED: "Approved",
    SystemState.STALE: "Needs re-review",
    SystemState.RETIRED: "Retired",
}

ROLE_LABELS: dict[ProviderRole, str] = {
    ProviderRole.PROVIDER: "Provider",
    ProviderRole.DEPLOYER: "Deployer",
    ProviderRole.IMPORTER: "Importer",
    ProviderRole.DISTRIBUTOR: "Distributor",
    ProviderRole.NOT_APPLICABLE: "Not applicable",
}


@dataclass(frozen=True, kw_only=True)
class RegisterEntry:
    name: str
    role: ProviderRole
    tier: RiskTier
    state: SystemState
    freshness: float | None
    href: str | None = None
    article_6_3_exempt: bool = False


DEMO_SYSTEMS: tuple[RegisterEntry, ...] = (
    RegisterEntry(
        name="Candidate Screener",
        role=ProviderRole.PROVIDER,
        tier=RiskTier.HIGH_RISK,
        state=SystemState.STALE,
        freshness=0.50,
    ),
    RegisterEntry(
        name="HR Policy Chatbot",
        role=ProviderRole.DEPLOYER,
        tier=RiskTier.TRANSPARENCY_RISK,
        state=SystemState.APPROVED,
        freshness=0.93,
    ),
    RegisterEntry(
        name="Salary Fairness Analyzer",
        role=ProviderRole.PROVIDER,
        tier=RiskTier.HIGH_RISK,
        state=SystemState.APPROVED,
        freshness=0.90,
    ),
    RegisterEntry(
        name="Internal Email Summarizer",
        role=ProviderRole.DEPLOYER,
        tier=RiskTier.MINIMAL_RISK,
        state=SystemState.APPROVED,
        freshness=1.00,
    ),
)


def ruler_position(day: date) -> float:
    span = (RULER_END - RULER_START).days
    offset = (day - RULER_START).days
    return round(min(100.0, max(0.0, offset / span * 100)), 2)


def format_day(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def describe_distance(deadline: date, today: date) -> str:
    days = (deadline - today).days
    if days > 1:
        return f"in {days} days"
    if days == 1:
        return "tomorrow"
    if days == 0:
        return "today"
    return f"in force since {format_day(deadline)}"


@dataclass(frozen=True, kw_only=True)
class ObligationRow:
    id: str
    title: str
    article: str
    deadline: str
    deadline_iso: str
    distance: str
    overdue: bool


@dataclass(frozen=True, kw_only=True)
class SystemRow:
    entry_no: str
    name: str
    role_label: str
    tier: str
    tier_label: str
    state: str
    state_label: str
    freshness_pct: int | None
    href: str | None
    next_obligation: ObligationRow | None
    ruler_pos: float | None


@dataclass(frozen=True, kw_only=True)
class Milestone:
    label: str
    article: str
    day: str
    pos: float
    past: bool
    level: int


def obligation_rows(obligations: Sequence[Obligation], today: date) -> list[ObligationRow]:
    ordered = sorted(obligations, key=lambda o: o.applies_from)
    return [
        ObligationRow(
            id=o.id,
            title=o.title,
            article=o.article,
            deadline=format_day(o.applies_from),
            deadline_iso=o.applies_from.isoformat(),
            distance=describe_distance(o.applies_from, today),
            overdue=o.applies_from <= today,
        )
        for o in ordered
    ]


def _next_obligation(obligations: Sequence[Obligation], today: date) -> Obligation | None:
    upcoming = [o for o in obligations if o.applies_from > today]
    if upcoming:
        return min(upcoming, key=lambda o: o.applies_from)
    if obligations:
        return max(obligations, key=lambda o: o.applies_from)
    return None


def build_system_rows(
    systems: Sequence[RegisterEntry], rulepack: RulePack, today: date
) -> list[SystemRow]:
    rows: list[SystemRow] = []
    for idx, sys in enumerate(systems, start=1):
        obligations = evaluate_obligations(
            sys.role, sys.tier, rulepack, article_6_3_exempt=sys.article_6_3_exempt
        )
        nxt = _next_obligation(obligations, today)
        upcoming = nxt is not None and nxt.applies_from > today
        rows.append(
            SystemRow(
                entry_no=f"{idx:03d}",
                name=sys.name,
                role_label=ROLE_LABELS[sys.role],
                tier=sys.tier.value,
                tier_label=TIER_LABELS[sys.tier],
                state=sys.state.value,
                state_label=STATE_LABELS[sys.state],
                freshness_pct=None if sys.freshness is None else round(sys.freshness * 100),
                href=sys.href,
                next_obligation=obligation_rows([nxt], today)[0] if nxt else None,
                ruler_pos=ruler_position(nxt.applies_from) if nxt and upcoming else None,
            )
        )
    return rows


_ARTICLE = re.compile(r"(Articles?|Annex)\s+([0-9IVX]+)")


def short_articles(articles: Sequence[str], limit: int = 1) -> str:
    seen: list[str] = []
    for article in articles:
        match = _ARTICLE.search(article)
        if match is None:
            continue
        label = f"Annex {match.group(2)}" if match.group(1) == "Annex" else f"Art. {match.group(2)}"
        if label not in seen:
            seen.append(label)
    shown = ", ".join(seen[:limit])
    return shown + (f" +{len(seen) - limit}" if len(seen) > limit else "")


def build_milestones(rulepack: RulePack, today: date) -> list[Milestone]:
    by_day: dict[date, list[Obligation]] = {}
    for o in rulepack.obligations:
        by_day.setdefault(o.applies_from, []).append(o)
    return [
        Milestone(
            label="1 duty" if len(obs) == 1 else f"{len(obs)} duties",
            article=short_articles([o.article for o in obs]),
            day=f"{day.day} {day:%b %Y}",
            pos=ruler_position(day),
            past=day <= today,
            level=index % 3,
        )
        for index, (day, obs) in enumerate(sorted(by_day.items()))
    ]


def ruler_years() -> list[tuple[int, float]]:
    return [
        (year, ruler_position(date(year, 1, 1)))
        for year in range(RULER_START.year + 1, RULER_END.year + 1)
    ]


def soonest_upcoming(rows: Sequence[SystemRow]) -> ObligationRow | None:
    upcoming = [
        r.next_obligation
        for r in rows
        if r.next_obligation is not None and not r.next_obligation.overdue
    ]
    return min(upcoming, key=lambda o: o.deadline_iso) if upcoming else None
