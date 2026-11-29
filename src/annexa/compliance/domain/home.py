from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

WORK_PREFIXES = (
    "assessment.",
    "incident.",
    "system.created",
    "system.updated",
    "system.retired",
    "system.transparency_updated",
    "system.supplier_",
    "system.monitoring_updated",
    "literacy.",
    "trust",
    "audit_pack.",
    "task.checked",
)
AUDIT_READY = 90
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Tone(StrEnum):
    LATE = "late"
    DUE = "due"
    LATER = "later"


_ORDER = {Tone.LATE: 0, Tone.DUE: 1, Tone.LATER: 2}


@dataclass(frozen=True, kw_only=True)
class Task:
    key: str
    title: str
    why: str
    action: str
    href: str
    due: date | None = None
    since: date | None = None
    system: str | None = None
    tier: str | None = None
    check: str | None = None
    payoff: str = ""
    dismiss: str | None = None
    assignable: bool = True


@dataclass(frozen=True, kw_only=True)
class RankedTask:
    task: Task
    tone: Tone
    tag: str
    gain: int


def describe_due(due: date | None, today: date, since: date | None = None) -> tuple[Tone, str]:
    if due is None:
        return Tone.LATER, "When you can"
    days = (due - today).days
    if days < 0:
        if since is not None and (today - since).days > 14:
            return Tone.LATE, f"Late since {since:%B}" if since.year == today.year else (
                f"Late since {since:%b %Y}"
            )
        late = -days
        return Tone.LATE, "Late, 1 day" if late == 1 else f"Late, {late} days"
    if days == 0:
        return Tone.DUE, "Due today"
    if days == 1:
        return Tone.DUE, "Due tomorrow"
    if days < 7:
        return Tone.DUE, f"Due {WEEKDAYS[due.weekday()]}"
    return Tone.LATER, f"Due {due.day} {due:%b}"


@dataclass(frozen=True, kw_only=True)
class Check:
    key: str
    met: bool


@dataclass(frozen=True, kw_only=True)
class Readiness:
    met: int
    total: int

    @property
    def percent(self) -> int:
        return round(100 * self.met / self.total) if self.total else 0

    @property
    def per_check(self) -> int:
        return max(1, round(100 / self.total)) if self.total else 0


def readiness(checks: Iterable[Check]) -> Readiness:
    items = list(checks)
    return Readiness(met=sum(1 for c in items if c.met), total=len(items))


def rank(
    tasks: Iterable[Task], today: date, ready: Readiness, open_checks: set[str]
) -> list[RankedTask]:
    ranked = []
    for task in tasks:
        tone, tag = describe_due(task.due, today, task.since)
        gain = ready.per_check if task.check and task.check in open_checks else 0
        ranked.append(RankedTask(task=task, tone=tone, tag=tag, gain=gain))
    return sorted(
        ranked,
        key=lambda r: (_ORDER[r.tone], r.task.due or date.max, -r.gain, r.task.key),
    )


@dataclass(frozen=True, kw_only=True)
class Stage:
    name: str
    value: str
    percent: int
    done: bool


def stages(*, systems: int, classified: int, ready: Readiness) -> list[Stage]:
    evidenced = ready.percent
    audit_ready = evidenced >= AUDIT_READY and systems > 0 and classified == systems
    return [
        Stage(
            name="Registered",
            value=f"{systems} {'system' if systems == 1 else 'systems'}" if systems else "None yet",
            percent=100 if systems else 0,
            done=systems > 0,
        ),
        Stage(
            name="Classified",
            value=f"{classified} of {systems}",
            percent=round(100 * classified / systems) if systems else 0,
            done=bool(systems) and classified == systems,
        ),
        Stage(
            name="Evidenced",
            value=f"{evidenced}%",
            percent=evidenced,
            done=evidenced >= AUDIT_READY,
        ),
        Stage(
            name="Audit-ready",
            value="Ready" if audit_ready else f"Unlocks at {AUDIT_READY}%",
            percent=100 if audit_ready else 0,
            done=audit_ready,
        ),
    ]


@dataclass(frozen=True, kw_only=True)
class Activity:
    actor: str
    at: datetime
    action: str


def is_work(action: str) -> bool:
    return action.startswith(WORK_PREFIXES)


@dataclass(frozen=True, kw_only=True)
class WeekBar:
    label: str
    count: int
    current: bool


@dataclass(frozen=True, kw_only=True)
class Momentum:
    weeks: list[WeekBar]
    today_by_actor: dict[str, int]
    week_by_actor: dict[str, int]

    @property
    def this_week(self) -> int:
        return self.weeks[-1].count if self.weeks else 0

    @property
    def best_previous(self) -> int:
        return max((w.count for w in self.weeks[:-1]), default=0)


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def momentum(activity: Sequence[Activity], now: datetime, weeks: int = 8) -> Momentum:
    current = week_start(now.date())
    starts = [current - timedelta(weeks=n) for n in range(weeks - 1, -1, -1)]
    counts = {start: 0 for start in starts}
    today: dict[str, int] = {}
    week: dict[str, int] = {}
    for item in activity:
        if not is_work(item.action):
            continue
        start = week_start(item.at.date())
        if start in counts:
            counts[start] += 1
        if start == current:
            week[item.actor] = week.get(item.actor, 0) + 1
        if item.at.date() == now.date():
            today[item.actor] = today.get(item.actor, 0) + 1
    return Momentum(
        weeks=[
            WeekBar(
                label="Now" if start == current else f"W{start.isocalendar().week}",
                count=counts[start],
                current=start == current,
            )
            for start in starts
        ],
        today_by_actor=today,
        week_by_actor=week,
    )
