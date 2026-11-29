from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from annexa.assessment.application.services import RegisterService
from annexa.assessment.domain.entities import AssessmentStatus
from annexa.compliance.application.literacy import LiteracyService
from annexa.compliance.application.monitoring import MonitoringService
from annexa.compliance.application.services import ComplianceService
from annexa.compliance.application.suppliers import SupplierService, SupplierView
from annexa.compliance.application.transparency import TransparencyService
from annexa.compliance.domain.home import (
    Activity,
    Check,
    Momentum,
    RankedTask,
    Readiness,
    Stage,
    Task,
    momentum,
    rank,
    readiness,
    stages,
)
from annexa.compliance.domain.incidents import IncidentStatus
from annexa.compliance.domain.suppliers import QuestionnaireStatus
from annexa.evidence.application.service import EvidenceLedgerService
from annexa.identity.application.ports import UserRepository
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import SystemState
from annexa.regulation.application.watch import RegulationWatchService
from annexa.rules.application.engine import evaluate_obligations
from annexa.rules.domain.models import RulePack
from annexa.shared.application.audit import AuditEvent, AuditLog
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import InvalidInputError, NotFoundError, PermissionDeniedError
from annexa.shared.domain.ids import UserId
from annexa.shared.domain.time import Clock

ARTICLE_50_APPLIES = date(2026, 8, 2)
RECENT_EVIDENCE = timedelta(days=30)
REGULATION_WINDOW = timedelta(days=14)
MILESTONE_WINDOW = timedelta(days=21)
ACTIVITY_WEEKS = 8
APPROVE = (Permission.SYSTEMS_APPROVE.value,)
WRITE = (Permission.SYSTEMS_WRITE.value,)
LITERACY = (Permission.USERS_MANAGE.value, Permission.SYSTEMS_APPROVE.value)
EVIDENCE = (Permission.EVIDENCE_WRITE.value,)
ANYONE = (Permission.SYSTEMS_READ.value,)


@dataclass(frozen=True, kw_only=True)
class TaskState:
    key: str
    assignee_id: UserId | None
    assigned_by: UserId | None
    done_at: datetime | None


class TaskRepository(Protocol):
    async def snoozed(self, user_id: UserId, now: datetime) -> set[str]: ...

    async def snooze(self, user_id: UserId, key: str, until: datetime) -> None: ...

    async def states(self) -> dict[str, TaskState]: ...

    async def assign(
        self, key: str, assignee_id: UserId, assigned_by: UserId, at: datetime
    ) -> None: ...

    async def mark_done(self, key: str, by: UserId, at: datetime) -> None: ...


class HomeUnitOfWork(UnitOfWork, Protocol):
    @property
    def tasks(self) -> TaskRepository: ...

    @property
    def users(self) -> UserRepository: ...

    @property
    def audit(self) -> AuditLog: ...


@dataclass(frozen=True, kw_only=True)
class Person:
    id: str
    name: str
    initials: str


@dataclass(frozen=True, kw_only=True)
class Card:
    ranked: RankedTask
    needs: tuple[str, ...]
    assignee: Person | None = None


@dataclass(frozen=True, kw_only=True)
class Deadline:
    title: str
    day: date
    days_left: int


@dataclass(frozen=True, kw_only=True)
class HomeView:
    cards: list[Card]
    with_others: list[Card]
    ready: Readiness
    stages: list[Stage]
    deadline: Deadline | None
    momentum: Momentum
    me: Person
    team: list[tuple[Person, int]]
    colleagues: list[Person]
    goal: int
    done_today: int


def person_for(user_id: str, email: str) -> Person:
    local = email.split("@", 1)[0]
    words = [w for w in local.replace("_", ".").replace("-", ".").split(".") if w]
    name = " ".join(w.capitalize() for w in words) or email
    initials = "".join(w[0].upper() for w in words[:2]) or email[:2].upper()
    return Person(id=user_id, name=name, initials=initials)


def next_monday(now: datetime) -> datetime:
    days = 7 - now.weekday()
    return datetime.combine(now.date() + timedelta(days=days), time(7, 0), tzinfo=UTC)


class HomeService:
    def __init__(
        self,
        *,
        uow_factory: Callable[[Principal], HomeUnitOfWork],
        clock: Clock,
        rulepack: RulePack,
        register: RegisterService,
        compliance: ComplianceService,
        transparency: TransparencyService,
        suppliers: SupplierService,
        literacy: LiteracyService,
        monitoring: MonitoringService,
        evidence: EvidenceLedgerService,
        regulation: RegulationWatchService,
        goal: int = 3,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._rulepack = rulepack
        self._register = register
        self._compliance = compliance
        self._transparency = transparency
        self._suppliers = suppliers
        self._literacy = literacy
        self._monitoring = monitoring
        self._evidence = evidence
        self._regulation = regulation
        self._goal = goal

    async def view(self, actor: Principal) -> HomeView:
        require(actor, Permission.SYSTEMS_READ)
        now = self._clock.now()
        today = now.date()
        tasks, checks, systems, classified = await self._collect(actor, now)
        ready = readiness(checks)
        open_checks = {c.key for c in checks if not c.met}
        ranked = rank((t for t, _ in tasks), today, ready, open_checks)
        needs = {t.key: n for t, n in tasks}
        async with self._uow_factory(actor) as uow:
            states = await uow.tasks.states()
            snoozed = await uow.tasks.snoozed(actor.user_id, now) if actor.user_id else set()
            users = [u for u in await uow.users.list_all(500, 0) if u.is_active]
            activity = await self._activity(uow, now)
        people = {str(u.id): person_for(str(u.id), u.email) for u in users}
        me = people.get(actor.subject_id, Person(id=actor.subject_id, name="You", initials="Me"))
        cards: list[Card] = []
        with_others: list[Card] = []
        for item in ranked:
            state = states.get(item.task.key)
            if state is not None and state.done_at is not None:
                continue
            need = needs[item.task.key]
            assignee = people.get(str(state.assignee_id)) if state and state.assignee_id else None
            if assignee is not None and assignee.id != me.id:
                with_others.append(Card(ranked=item, needs=need, assignee=assignee))
                continue
            if item.task.key in snoozed or not any(actor.can(Permission(p)) for p in need):
                continue
            cards.append(Card(ranked=item, needs=need, assignee=assignee))
        cards.sort(key=lambda card: card.assignee is None)
        moved = momentum(activity, now, ACTIVITY_WEEKS)
        team = sorted(
            ((people[a], n) for a, n in moved.week_by_actor.items() if a in people),
            key=lambda pair: -pair[1],
        )
        return HomeView(
            cards=cards,
            with_others=with_others,
            ready=ready,
            stages=stages(systems=len(systems), classified=classified, ready=ready),
            deadline=self._deadline(systems, today),
            momentum=moved,
            me=me,
            team=team[:5],
            colleagues=[p for p in people.values() if p.id != me.id],
            goal=self._goal,
            done_today=moved.today_by_actor.get(me.id, 0),
        )

    async def snooze(self, actor: Principal, key: str) -> datetime:
        require(actor, Permission.SYSTEMS_READ)
        if actor.user_id is None:
            raise PermissionDeniedError("Only people can snooze tasks.")
        until = next_monday(self._clock.now())
        async with self._uow_factory(actor) as uow:
            await uow.tasks.snooze(actor.user_id, _clean(key), until)
            await uow.commit()
        return until

    async def dismiss(self, actor: Principal, key: str) -> None:
        require(actor, Permission.SYSTEMS_READ)
        if actor.user_id is None:
            raise PermissionDeniedError("Only people can dismiss tasks.")
        key = _clean(key)
        now = self._clock.now()
        async with self._uow_factory(actor) as uow:
            if key.startswith("milestone:"):
                await uow.tasks.mark_done(key, actor.user_id, now)
                await uow.audit.record(
                    AuditEvent(
                        tenant_id=actor.tenant_id,
                        actor=actor_of(actor),
                        action="task.checked",
                        target_type="task",
                        target_id=key,
                    )
                )
            else:
                await uow.tasks.snooze(actor.user_id, key, now + timedelta(days=3650))
            await uow.commit()

    async def hand_over(self, actor: Principal, key: str, assignee: UserId) -> Person:
        require(actor, Permission.SYSTEMS_READ)
        if actor.user_id is None:
            raise PermissionDeniedError("Only people can hand tasks over.")
        key = _clean(key)
        async with self._uow_factory(actor) as uow:
            user = await uow.users.get(assignee)
            if user is None or not user.is_active or user.tenant_id != actor.tenant_id:
                raise NotFoundError("That person isn't an active member of your organisation.")
            await uow.tasks.assign(key, assignee, actor.user_id, self._clock.now())
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="task.assigned",
                    target_type="task",
                    target_id=key,
                    details={"assignee": str(assignee)},
                )
            )
            await uow.commit()
        return person_for(str(user.id), user.email)

    async def _activity(self, uow: HomeUnitOfWork, now: datetime) -> list[Activity]:
        cutoff = now - timedelta(weeks=ACTIVITY_WEEKS)
        found: list[Activity] = []
        before: datetime | None = None
        for _ in range(20):
            page = await uow.audit.list_page(before=before, limit=500)
            for record in page:
                if record.occurred_at < cutoff:
                    return found
                if record.actor.kind == "user":
                    found.append(
                        Activity(actor=record.actor.id, at=record.occurred_at, action=record.action)
                    )
            if len(page) < 500:
                break
            before = page[-1].occurred_at
        return found

    def _deadline(self, systems: list[AISystem], today: date) -> Deadline | None:
        upcoming = [
            o
            for s in systems
            if s.state in (SystemState.APPROVED, SystemState.STALE)
            for o in evaluate_obligations(
                s.provider_role,
                s.risk_tier,
                self._rulepack,
                article_6_3_exempt=s.article_6_3_exempt,
            )
            if o.applies_from > today
        ] or [o for o in self._rulepack.obligations if o.applies_from > today]
        if not upcoming:
            return None
        first = min(upcoming, key=lambda o: o.applies_from)
        return Deadline(
            title=first.title,
            day=first.applies_from,
            days_left=(first.applies_from - today).days,
        )

    async def _collect(
        self, actor: Principal, now: datetime
    ) -> tuple[list[tuple[Task, tuple[str, ...]]], list[Check], list[AISystem], int]:
        today = now.date()
        tasks: list[tuple[Task, tuple[str, ...]]] = []
        checks: list[Check] = []
        page = await self._register.list_systems(actor, limit=500, offset=0)
        systems = [s for s in page.items if s.state != SystemState.RETIRED]
        decided = {SystemState.APPROVED, SystemState.STALE}
        classified = sum(1 for s in systems if s.state == SystemState.APPROVED)

        def add(task: Task, needs: tuple[str, ...]) -> None:
            tasks.append((task, needs))

        if not systems:
            add(
                Task(
                    key="start:first-system",
                    title="Add your first AI system",
                    why="Describe what it does, who uses it and who it affects. Annexa screens it "
                    "against the AI Act and lists what applies.",
                    action="Add a system",
                    href="/console/systems#add-title",
                    payoff="Starts your register, the first thing an auditor asks for.",
                    assignable=False,
                ),
                WRITE,
            )

        bought: dict[str, SupplierView] = {}
        try:
            for view in await self._suppliers.overview(actor):
                if view.is_bought:
                    bought[str(view.system.id)] = view
        except PermissionDeniedError:
            pass
        last = (
            await self._evidence.last_recorded(actor, [s.id for s in systems])
            if actor.can(Permission.EVIDENCE_READ)
            else {}
        )

        for system in systems:
            sid = str(system.id)
            href = f"/console/systems/{sid}"
            tier = system.risk_tier.value
            checks.append(
                Check(key=f"classification:{sid}", met=system.state == SystemState.APPROVED)
            )
            if system.state == SystemState.IN_REVIEW:
                assessments = await self._register.list_assessments(actor, system.id)
                pending = next(
                    (a for a in assessments if a.status == AssessmentStatus.PENDING_REVIEW), None
                )
                if pending is not None:
                    proposed = pending.screening.risk_tier.value.replace("_", " ")
                    add(
                        Task(
                            key=f"review:{pending.id}",
                            title=f"Decide how {system.name} is classified",
                            why=f"Screened as {proposed}. {pending.screening.justification}"[:280],
                            action="Review now",
                            href="/console/reviews",
                            due=pending.created_at.date() + timedelta(days=7),
                            system=system.name,
                            tier=tier,
                            check=f"classification:{sid}",
                            payoff="Unlocks its obligations and documents.",
                        ),
                        APPROVE,
                    )
            elif system.state == SystemState.STALE:
                add(
                    Task(
                        key=f"stale:{sid}",
                        title=f"Screen {system.name} again",
                        why="Its AI components changed after it was approved, so the "
                        "classification may no longer hold.",
                        action="Open the system",
                        href=href,
                        due=today,
                        system=system.name,
                        tier=tier,
                        check=f"classification:{sid}",
                        payoff="Brings its classification back up to date.",
                    ),
                    WRITE,
                )
            elif system.state == SystemState.DRAFT:
                add(
                    Task(
                        key=f"screen:{sid}",
                        title=f"Screen {system.name} against the AI Act",
                        why="It's in the register but hasn't been screened yet, so no "
                        "obligations or deadlines are known for it.",
                        action="Screen it",
                        href=href,
                        system=system.name,
                        tier=tier,
                        check=f"classification:{sid}",
                        payoff="Shows its risk tier, your role and the articles that apply.",
                    ),
                    WRITE,
                )

            tview = await self._transparency.view(actor, system.id)
            answered = tview.profile.version > 0
            checks.append(Check(key=f"transparency:{sid}", met=answered and tview.gaps == 0))
            if not answered or tview.gaps:
                late = today >= ARTICLE_50_APPLIES
                add(
                    Task(
                        key=f"article50:{sid}",
                        title=(
                            f"Close {tview.gaps} Article 50 {'gap' if tview.gaps == 1 else 'gaps'} "
                            f"for {system.name}"
                            if answered
                            else f"Answer the Article 50 questions for {system.name}"
                        ),
                        why=(
                            "Article 50 has applied since 2 August 2026. Annexa has disclosure "
                            "wording ready in four languages."
                            if answered
                            else "A few yes-or-no questions show whether people must be told "
                            "they're dealing with AI, and how."
                        ),
                        action="Fix it" if answered else "Answer them",
                        href=f"{href}/transparency",
                        due=ARTICLE_50_APPLIES if late else None,
                        since=ARTICLE_50_APPLIES if late else None,
                        system=system.name,
                        tier=tier,
                        check=f"transparency:{sid}",
                        payoff=f"Completes Article 50 for {system.name}.",
                    ),
                    WRITE,
                )

            supplier = bought.get(sid)
            if supplier is not None:
                await self._supplier_task(supplier, system, href, today, add, checks)
            elif system.state in decided and actor.can(Permission.EVIDENCE_READ):
                seen = last.get(system.id)
                fresh = seen is not None and seen >= now - RECENT_EVIDENCE
                checks.append(Check(key=f"evidence:{sid}", met=fresh))
                if not fresh:
                    add(
                        Task(
                            key=f"evidence:{sid}",
                            title=f"Send {system.name}'s decisions to the evidence ledger",
                            why=(
                                "No evidence in the last 30 days. Logs of how the system "
                                "behaves are what an auditor checks first."
                                if seen
                                else "Nothing recorded yet. One API call per decision, or "
                                "OpenTelemetry traces, keeps a signed record."
                            ),
                            action="See how",
                            href=f"{href}#ledger-title",
                            system=system.name,
                            tier=tier,
                            check=f"evidence:{sid}",
                            payoff="Adds signed runtime evidence for record-keeping.",
                        ),
                        EVIDENCE,
                    )
                elif actor.can(Permission.EVIDENCE_READ):
                    report = (await self._monitoring.view(actor, system.id)).report
                    for alert in report.alerts[:2]:
                        add(
                            Task(
                                key=f"monitoring:{sid}:{alert.kind.value}",
                                title=alert.message,
                                why=f"{system.name}, {alert.article}. Worth a look before it "
                                "becomes a pattern.",
                                action="Open the report",
                                href=f"{href}#mon-title",
                                due=today + timedelta(days=3),
                                system=system.name,
                                tier=tier,
                                payoff="Keeps post-market monitoring current.",
                            ),
                            ANYONE,
                        )

        incidents = await self._compliance.list_incidents(actor, status=IncidentStatus.OPEN)
        names = {s.id: s.name for s in systems}
        overdue = [i for i in incidents if i.is_overdue(now)]
        checks.append(Check(key="incidents", met=not overdue))
        for incident in incidents:
            add(
                Task(
                    key=f"incident:{incident.id}",
                    title="Report the serious incident to the authority",
                    why=f"{incident.title}. The Article 73 report is due "
                    f"{incident.report_due_at:%-d %B}.",
                    action="Mark reported",
                    href="/console/incidents",
                    due=incident.report_due_at.date(),
                    system=names.get(incident.system_id),
                    check="incidents" if incident in overdue else None,
                    payoff="Clears a legal deadline and records the authority's reference.",
                ),
                APPROVE,
            )

        overview = await self._literacy.overview(actor)
        assigned = [p for p in overview.active_people if p.items]
        behind = [p for p in assigned if not p.complete]
        checks.append(Check(key="literacy", met=bool(assigned) and not behind))
        if not overview.modules:
            add(
                Task(
                    key="literacy:start",
                    title="Set up AI literacy training",
                    why="Article 4 has applied since February 2025. Starter modules are ready "
                    "to assign.",
                    action="Set it up",
                    href="/console/literacy",
                    check="literacy",
                    payoff="Covers Article 4 for everyone who works with AI.",
                ),
                LITERACY,
            )
        elif behind:
            add(
                Task(
                    key="literacy:behind",
                    title=f"{len(behind)} {'person is' if len(behind) == 1 else 'people are'} "
                    "behind on AI literacy",
                    why="A fresh personal link lets each of them finish without an account.",
                    action="Send links",
                    href="/console/literacy",
                    check="literacy",
                    payoff="Brings Article 4 training up to date.",
                ),
                LITERACY,
            )

        _, changes = await self._regulation.overview(actor, limit=10)
        for change in changes:
            if change.detected_at < now - REGULATION_WINDOW:
                continue
            add(
                Task(
                    key=f"regulation:{change.id}",
                    title=f"{change.source_name} changed",
                    why=(change.added[0] if change.added else "Lines were removed.")[:240],
                    action="See what changed",
                    href="/console/regulation-watch",
                    payoff="Keeps you current with the rules.",
                    dismiss="Got it",
                    assignable=False,
                ),
                ANYONE,
            )

        for obligation in self._rulepack.obligations:
            if today < obligation.applies_from <= today + MILESTONE_WINDOW:
                add(
                    Task(
                        key=f"milestone:{obligation.id}",
                        title=f"Check your systems before {obligation.applies_from:%-d %B}",
                        why=f"{obligation.article}: {obligation.title}.",
                        action="Read the article",
                        href=str(obligation.source),
                        due=obligation.applies_from,
                        payoff="Records that every system was checked before the date.",
                        dismiss="Checked",
                    ),
                    WRITE,
                )
        return tasks, checks, systems, classified

    async def _supplier_task(
        self,
        view: SupplierView,
        system: AISystem,
        href: str,
        today: date,
        add: Callable[[Task, tuple[str, ...]], None],
        checks: list[Check],
    ) -> None:
        sid = str(system.id)
        name = view.record.supplier_name or "the supplier"
        q = view.questionnaire
        answered = q is not None and q.answered_at is not None
        met = answered and not view.missing and not view.review_overdue
        checks.append(Check(key=f"supplier:{sid}", met=met))
        if met:
            return

        def make(key: str, title: str, why: str, action: str, due: date | None = None) -> Task:
            return Task(
                key=f"supplier:{sid}:{key}",
                title=title,
                why=why,
                action=action,
                href=f"{href}#supplier-title",
                due=due,
                system=system.name,
                tier=system.risk_tier.value,
                check=f"supplier:{sid}",
                payoff=f"Gives you what you need from {name} as deployer.",
            )

        if view.review_overdue and view.review_due:
            task = make(
                "review",
                f"Review what {name} told you about {system.name}",
                "It's been a year since their answers. Send the questionnaire again.",
                "Send it again",
                view.review_due.date(),
            )
        elif q is None or view.status in (QuestionnaireStatus.EXPIRED, QuestionnaireStatus.REVOKED):
            task = make(
                "ask",
                f"Ask {name} about {system.name}",
                "A short questionnaire by link: their instructions for use, logs and who to "
                "call when something goes wrong.",
                "Send the questionnaire",
            )
        elif not answered:
            waited = (today - q.created_at.date()).days
            task = make(
                "remind",
                f"{name} hasn't answered yet",
                f"Sent {waited} {'day' if waited == 1 else 'days'} ago to "
                f"{q.recipient_email or 'the supplier'}.",
                "Open the questionnaire",
                q.created_at.date() + timedelta(days=14),
            )
        else:
            task = make(
                "missing",
                f"{name} left {len(view.missing)} questions open",
                "Ask them to complete the answers your risk tier needs.",
                "See the answers",
            )
        add(task, WRITE)


def _clean(key: str) -> str:
    cleaned = key.strip()
    if not cleaned or len(cleaned) > 200:
        raise InvalidInputError("Unknown task.")
    return cleaned
