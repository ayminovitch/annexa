import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

WEEKS = 12
RECENT = timedelta(days=7)
BASELINE = timedelta(days=28)
FAIRNESS_WINDOW = timedelta(days=28)
MIN_RECENT = 20
MIN_GROUP = 20
OVERRIDE_RISE = 0.10
OUTCOME_SHIFT = 0.15
LATENCY_RISE = 0.5
LATENCY_FLOOR_MS = 200
FOUR_FIFTHS = 0.8


@dataclass(frozen=True, slots=True)
class Observation:
    at: datetime
    outcome: str
    override: bool
    latency_ms: int
    group: str | None = None


class AlertKind(StrEnum):
    SILENT = "silent"
    OVERRIDES = "overrides"
    OUTCOMES = "outcomes"
    LATENCY = "latency"
    DISPARITY = "disparity"


@dataclass(frozen=True, kw_only=True)
class Alert:
    kind: AlertKind
    message: str
    article: str

    @property
    def signature(self) -> str:
        return f"{self.kind.value}:{self.message}"


@dataclass(frozen=True, kw_only=True)
class Week:
    start: datetime
    count: int
    override_rate: float | None
    p95_latency_ms: int | None
    outcomes: dict[str, int]


@dataclass(frozen=True, kw_only=True)
class GroupRate:
    group: str
    count: int
    favourable_rate: float


@dataclass(frozen=True, kw_only=True)
class MonitoringReport:
    total: int
    recent: int
    baseline: int
    override_rate_recent: float | None
    override_rate_baseline: float | None
    weeks: list[Week]
    top_outcomes: list[str]
    groups: list[GroupRate] = field(default_factory=list)
    disparity_ratio: float | None = None
    alerts: list[Alert] = field(default_factory=list)


def _rate(items: list[Observation]) -> float | None:
    return sum(1 for o in items if o.override) / len(items) if items else None


def _p95(items: list[Observation]) -> int | None:
    if not items:
        return None
    values = sorted(o.latency_ms for o in items)
    return values[min(len(values) - 1, math.ceil(0.95 * len(values)) - 1)]


def _shares(items: list[Observation]) -> dict[str, float]:
    counts = Counter(o.outcome for o in items)
    return {k: v / len(items) for k, v in counts.items()} if items else {}


def _pct(value: float) -> str:
    return f"{round(100 * value)}%"


def build_report(
    observations: list[Observation],
    now: datetime,
    *,
    favourable: frozenset[str] = frozenset(),
) -> MonitoringReport:
    recent = [o for o in observations if now - RECENT < o.at <= now]
    baseline = [o for o in observations if now - RECENT - BASELINE < o.at <= now - RECENT]
    week_zero = now - timedelta(weeks=WEEKS)
    weeks: list[Week] = []
    for index in range(WEEKS):
        start = week_zero + timedelta(weeks=index)
        items = [o for o in observations if start < o.at <= start + timedelta(weeks=1)]
        weeks.append(
            Week(
                start=start,
                count=len(items),
                override_rate=_rate(items),
                p95_latency_ms=_p95(items),
                outcomes=dict(Counter(o.outcome for o in items)),
            )
        )
    windowed = [o for o in observations if o.at > week_zero]
    top = [k for k, _ in Counter(o.outcome for o in windowed).most_common(5)]

    alerts: list[Alert] = []
    if not recent and len(baseline) >= MIN_RECENT:
        alerts.append(
            Alert(
                kind=AlertKind.SILENT,
                message=f"No evidence in the last 7 days, after {len(baseline)} records in the "
                "four weeks before. Check that logging still works.",
                article="Articles 12, 19 and 26(6)",
            )
        )
    if len(recent) >= MIN_RECENT and len(baseline) >= MIN_RECENT:
        before, after = _rate(baseline) or 0.0, _rate(recent) or 0.0
        if after - before >= OVERRIDE_RISE:
            alerts.append(
                Alert(
                    kind=AlertKind.OVERRIDES,
                    message=f"People overruled the system in {_pct(after)} of decisions this week, "
                    f"up from {_pct(before)}. The system may be getting worse, or its use may "
                    "have changed.",
                    article="Articles 14 and 72",
                )
            )
        old, new = _shares(baseline), _shares(recent)
        for outcome in sorted(set(old) | set(new)):
            change = new.get(outcome, 0.0) - old.get(outcome, 0.0)
            if abs(change) >= OUTCOME_SHIFT:
                direction = "rose" if change > 0 else "fell"
                alerts.append(
                    Alert(
                        kind=AlertKind.OUTCOMES,
                        message=f"'{outcome}' {direction} from {_pct(old.get(outcome, 0.0))} to "
                        f"{_pct(new.get(outcome, 0.0))} of decisions this week.",
                        article="Article 72",
                    )
                )
        p_old, p_new = _p95(baseline), _p95(recent)
        if (
            p_old is not None
            and p_new is not None
            and p_new - p_old >= LATENCY_FLOOR_MS
            and p_new >= p_old * (1 + LATENCY_RISE)
        ):
            alerts.append(
                Alert(
                    kind=AlertKind.LATENCY,
                    message=f"The slowest 5% of responses took {p_new} ms this week, "
                    f"up from {p_old} ms.",
                    article="Article 15",
                )
            )

    groups: list[GroupRate] = []
    ratio: float | None = None
    if favourable:
        fair = [o for o in observations if now - FAIRNESS_WINDOW < o.at <= now and o.group]
        by_group: dict[str, list[Observation]] = {}
        for o in fair:
            by_group.setdefault(str(o.group), []).append(o)
        groups = [
            GroupRate(
                group=g,
                count=len(items),
                favourable_rate=sum(1 for o in items if o.outcome in favourable) / len(items),
            )
            for g, items in sorted(by_group.items())
            if len(items) >= MIN_GROUP
        ]
        if len(groups) >= 2:
            best = max(g.favourable_rate for g in groups)
            worst = min(groups, key=lambda g: g.favourable_rate)
            ratio = worst.favourable_rate / best if best > 0 else None
            if ratio is not None and ratio < FOUR_FIFTHS:
                alerts.append(
                    Alert(
                        kind=AlertKind.DISPARITY,
                        message=f"'{worst.group}' received a favourable outcome "
                        f"{_pct(worst.favourable_rate)} of the time, {_pct(ratio)} of the best "
                        "group's rate. Investigate whether the system treats groups unfairly.",
                        article="Articles 10 and 72",
                    )
                )
    return MonitoringReport(
        total=len(windowed),
        recent=len(recent),
        baseline=len(baseline),
        override_rate_recent=_rate(recent),
        override_rate_baseline=_rate(baseline),
        weeks=weeks,
        top_outcomes=top,
        groups=groups,
        disparity_ratio=ratio,
        alerts=alerts,
    )
