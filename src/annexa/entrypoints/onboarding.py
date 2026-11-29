from collections.abc import Iterable
from dataclasses import dataclass

from annexa.identity.domain.entities import Permission, Principal
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import SystemState
from annexa.shared.domain.ids import SystemId

DOCS_URL = "https://ayminovitch.github.io/annexa"
HIDE_COOKIE = "annexa_onboarding"


@dataclass(frozen=True, slots=True)
class Step:
    title: str
    detail: str
    done: bool
    href: str | None = None
    action: str | None = None
    blocked: str | None = None
    external: bool = False


@dataclass(frozen=True, slots=True)
class Onboarding:
    steps: tuple[Step, ...]

    @property
    def completed(self) -> int:
        return sum(1 for s in self.steps if s.done)

    @property
    def finished(self) -> bool:
        return self.completed == len(self.steps)

    @property
    def current(self) -> Step | None:
        return next((s for s in self.steps if not s.done), None)


_DECIDED = {SystemState.APPROVED, SystemState.STALE}


def _first(systems: Iterable[AISystem], states: set[SystemState]) -> AISystem | None:
    return next((s for s in systems if s.state in states), None)


def build_onboarding(
    principal: Principal,
    systems: list[AISystem],
    *,
    answered: set[SystemId],
    has_evidence: bool,
    member_count: int | None,
) -> Onboarding:
    active = [s for s in systems if s.state != SystemState.RETIRED]
    can_write = principal.can(Permission.SYSTEMS_WRITE)
    can_approve = principal.can(Permission.SYSTEMS_APPROVE)

    draft = _first(active, {SystemState.DRAFT})
    reviewable = _first(active, {SystemState.IN_REVIEW})
    decided = [s for s in active if s.state in _DECIDED]
    unanswered = next(
        (s for s in decided + active if s.id not in answered),
        decided[0] if decided else (active[0] if active else None),
    )

    steps = [
        Step(
            title="Add your first AI system",
            detail="Describe what it does, who uses it and who it affects.",
            done=bool(active),
            href="#add-title",
            action="Add a system",
            blocked=None if can_write else "An engineer or compliance officer can add systems.",
        ),
        Step(
            title="Screen it against the AI Act",
            detail="Annexa proposes a risk tier and your role, with the articles behind them.",
            done=any(s.state != SystemState.DRAFT for s in active),
            href=f"/console/systems/{draft.id}" if draft else None,
            action="Open the system",
            blocked=None if can_write else "An engineer or compliance officer can screen systems.",
        ),
        Step(
            title="Approve the classification",
            detail="A person confirms or corrects the proposal. The obligations follow from it.",
            done=bool(decided),
            href=f"/console/systems/{reviewable.id}" if reviewable else "/console/reviews",
            action="Review it",
            blocked=None
            if can_approve
            else "A compliance officer or owner approves classifications.",
        ),
        Step(
            title="Answer the Article 50 questions",
            detail="Check that people are told when they deal with AI. These duties apply now.",
            done=bool(answered),
            href=f"/console/systems/{unanswered.id}/transparency" if unanswered else None,
            action="Answer the questions",
            blocked=None if can_write else "An engineer or compliance officer can answer them.",
        ),
        Step(
            title="Record evidence from production",
            detail="Send the system's runtime decisions to the signed evidence ledger.",
            done=has_evidence,
            href=f"{DOCS_URL}/guides/engineers/#record-runtime-decisions",
            action="Read the engineers' guide",
            external=True,
        ),
    ]
    if member_count is not None:
        steps.append(
            Step(
                title="Invite your team",
                detail="Add people to approve, integrate and audit.",
                done=member_count > 1,
                href="/console/settings#mem-title",
                action="Add members",
            )
        )
    return Onboarding(steps=tuple(steps))
