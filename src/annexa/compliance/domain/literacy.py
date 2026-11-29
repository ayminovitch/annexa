import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import TenantId, UserId

MAX_BODY = 20_000
MAX_LEARNERS_IMPORT = 2000
_EMAIL = re.compile(r"^[^@\s,;]{1,64}@[^@\s,;]+\.[^@\s,;]{2,}$")
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)
_GROUP = re.compile(r"^[\w .&/-]{1,60}$")


def clean_group(value: str | None) -> str:
    group = " ".join((value or "").split())
    if group and not _GROUP.match(group):
        raise InvalidInputError("Group names can use letters, numbers, spaces and . & / -")
    return group


def clean_email(value: str) -> str:
    email = (value or "").strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        raise InvalidInputError(f"'{value}' is not a valid e-mail address.")
    return email


class CompletionMethod(StrEnum):
    SELF_ATTESTED = "self_attested"
    RECORDED = "recorded"


class LearnerStatus(StrEnum):
    DONE = "done"
    DUE = "due"
    EXPIRED = "expired"


@dataclass(frozen=True, kw_only=True)
class TrainingModule:
    id: str
    tenant_id: TenantId
    title: str
    summary: str = ""
    body: str = ""
    url: str | None = None
    groups: tuple[str, ...] = ()
    renewal_months: int | None = 12
    revision: int = 1
    active: bool = True
    version: int = 1
    created_at: datetime
    updated_at: datetime
    updated_by: UserId | None = None

    def __post_init__(self) -> None:
        if not self.title.strip() or len(self.title) > 200:
            raise InvalidInputError("Give the module a title under 200 characters.")
        if len(self.summary) > 500:
            raise InvalidInputError("Keep the summary under 500 characters.")
        if len(self.body) > MAX_BODY:
            raise InvalidInputError(f"Keep the content under {MAX_BODY} characters.")
        if not self.body.strip() and not self.url:
            raise InvalidInputError("Add the content, a link to it, or both.")
        if self.url is not None and (len(self.url) > 500 or not _URL.match(self.url)):
            raise InvalidInputError("Enter the link as a full address starting with https://.")
        if self.renewal_months is not None and not 1 <= self.renewal_months <= 60:
            raise InvalidInputError("Renewal must be between 1 and 60 months, or never.")

    def applies_to(self, group: str) -> bool:
        return self.active and (
            not self.groups or group.lower() in {g.lower() for g in self.groups}
        )

    def revise(
        self, *, by: UserId | None, at: datetime, retrain: bool = False, **changes: Any
    ) -> "TrainingModule":
        if "groups" in changes:
            changes["groups"] = tuple(
                sorted({g for g in (clean_group(x) for x in changes["groups"]) if g})
            )
        if "url" in changes:
            changes["url"] = (changes["url"] or "").strip() or None
        for name in ("title", "summary", "body"):
            if name in changes:
                changes[name] = (changes[name] or "").strip()
        return replace(
            self,
            **changes,
            revision=self.revision + 1 if retrain else self.revision,
            version=self.version + 1,
            updated_by=by,
            updated_at=at,
        )


@dataclass(kw_only=True)
class Learner:
    id: str
    tenant_id: TenantId
    name: str
    email: str
    group: str = ""
    active: bool = True
    token_hash: str | None = None
    created_at: datetime

    def __post_init__(self) -> None:
        self.name = " ".join(self.name.split())
        if not self.name or len(self.name) > 200:
            raise InvalidInputError("Give each person a name under 200 characters.")
        self.email = clean_email(self.email)
        self.group = clean_group(self.group)


@dataclass(frozen=True, kw_only=True)
class Completion:
    id: str
    tenant_id: TenantId
    learner_id: str
    module_id: str
    revision: int
    completed_at: datetime
    method: CompletionMethod
    recorded_by: UserId | None = None
    note: str = ""


def _add_months(moment: datetime, months: int) -> datetime:
    return moment + timedelta(days=round(months * 30.44))


@dataclass(frozen=True, kw_only=True)
class ModuleStatus:
    module: TrainingModule
    status: LearnerStatus
    completed_at: datetime | None
    expires_at: datetime | None


def status_for(
    module: TrainingModule, completions: list[Completion], now: datetime
) -> ModuleStatus:
    valid = [c for c in completions if c.module_id == module.id and c.revision == module.revision]
    latest = max(valid, key=lambda c: c.completed_at, default=None)
    if latest is None:
        return ModuleStatus(
            module=module, status=LearnerStatus.DUE, completed_at=None, expires_at=None
        )
    expires = (
        _add_months(latest.completed_at, module.renewal_months) if module.renewal_months else None
    )
    state = LearnerStatus.EXPIRED if expires is not None and expires <= now else LearnerStatus.DONE
    return ModuleStatus(
        module=module, status=state, completed_at=latest.completed_at, expires_at=expires
    )


@dataclass(frozen=True, kw_only=True)
class LearnerProgress:
    learner: Learner
    items: list[ModuleStatus] = field(default_factory=list)

    @property
    def outstanding(self) -> list[ModuleStatus]:
        return [i for i in self.items if i.status != LearnerStatus.DONE]

    @property
    def complete(self) -> bool:
        return not self.outstanding


def progress(
    learner: Learner,
    modules: list[TrainingModule],
    completions: list[Completion],
    now: datetime,
) -> LearnerProgress:
    mine = [c for c in completions if c.learner_id == learner.id]
    return LearnerProgress(
        learner=learner,
        items=[status_for(m, mine, now) for m in modules if m.applies_to(learner.group)],
    )


def parse_learners(text: str) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        parts = [p.strip() for p in re.split(r"[,;\t]", line)]
        if number == 1 and any(p.lower() in ("email", "e-mail") for p in parts):
            continue
        if len(parts) < 2:
            raise InvalidInputError(f"Line {number}: use 'name, e-mail, group'.")
        name, email, group = parts[0], parts[1], parts[2] if len(parts) > 2 else ""
        try:
            rows.append((name, clean_email(email), clean_group(group)))
        except InvalidInputError as exc:
            raise InvalidInputError(f"Line {number}: {exc.detail}") from exc
    if not rows:
        raise InvalidInputError("Paste at least one person: name, e-mail, group.")
    if len(rows) > MAX_LEARNERS_IMPORT:
        raise InvalidInputError(f"Import at most {MAX_LEARNERS_IMPORT} people at a time.")
    return rows


STARTER_MODULES: tuple[dict[str, Any], ...] = (
    {
        "title": "AI and the EU AI Act: the basics",
        "summary": "What AI systems are, how they fail, and what the AI Act asks of us.",
        "groups": (),
        "body": (
            "What counts as AI\n"
            "An AI system works out from the data it receives how to produce outputs such as "
            "predictions, content, recommendations or decisions. Chat assistants, translation "
            "tools, CV screeners, fraud models and image generators all count, whether we build "
            "them or buy them.\n\n"
            "How AI goes wrong\n"
            "AI output can be fluent and wrong. Models repeat patterns in their training data, "
            "including unfair ones, can invent facts and sources, and can behave differently on "
            "people or situations they saw little of. They don't know when they are out of their "
            "depth, so a person has to.\n\n"
            "What the EU AI Act asks\n"
            "The Act sorts AI by risk. A few practices are banned, such as social scoring or "
            "recognising emotions at work. High-risk uses, such as recruitment, credit decisions "
            "or access to education, need risk management, documentation, logs and human "
            "oversight. Systems that talk to people or generate content must make that clear. "
            "Everything else has no specific duties beyond this one: everyone who works with AI "
            "should understand it well enough to use it responsibly.\n\n"
            "What we do\n"
            "Every AI system we build or use is recorded in our register and classified. Before "
            "you start using a new AI tool for work, ask for it to be added. If an AI system "
            "harms someone, or nearly does, report it straight away so we can meet our "
            "reporting deadlines."
        ),
    },
    {
        "title": "Using AI tools at work",
        "summary": "Practical rules for assistants, translators and other everyday AI tools.",
        "groups": (),
        "body": (
            "Use approved tools\n"
            "Use the AI tools in our register with your work account. Personal accounts may keep "
            "and train on what you type.\n\n"
            "Protect information\n"
            "Don't paste personal data about customers or colleagues, passwords, or confidential "
            "documents into a tool unless it has been approved for that kind of information.\n\n"
            "Check the output\n"
            "Read everything before you use or send it. Check facts, figures, names, quotes and "
            "links against a reliable source. You are responsible for what you send, not the "
            "tool.\n\n"
            "Be open about it\n"
            "Tell people when they are talking to an AI, and label images, audio or video made "
            "or changed with AI when you publish them. Never use AI to imitate a real person "
            "without their permission.\n\n"
            "Keep people in charge\n"
            "Don't let an AI tool make decisions about people, such as hiring, promotion, pay, "
            "credit or access to services, unless that use has been assessed and approved. "
            "When in doubt, ask the compliance team."
        ),
    },
    {
        "title": "Overseeing high-risk AI",
        "summary": "For people who review, operate or maintain high-risk AI systems.",
        "groups": ("Compliance", "Engineering", "HR"),
        "body": (
            "Your role\n"
            "If you operate or review a high-risk AI system, you are part of its human "
            "oversight. The AI Act expects you to understand what the system can and cannot do, "
            "to notice when it is wrong, and to be able to overrule or stop it.\n\n"
            "Know the system\n"
            "Read the provider's instructions for use, including its intended purpose, known "
            "limitations and the accuracy it was tested to. Only use it for that purpose and on "
            "the kind of people and data it was designed for.\n\n"
            "Watch for automation bias\n"
            "People tend to agree with a confident system. Look at the evidence yourself, "
            "especially for borderline cases, people the system may have seen little of, and "
            "results that would surprise a colleague.\n\n"
            "Overrule and record\n"
            "When you disagree with the system, decide yourself and record why. Overrides are "
            "useful evidence that oversight works and help find problems early.\n\n"
            "Keep the logs and report\n"
            "Don't switch off or delete the system's logs; we must keep them for at least six "
            "months. Report malfunctions and anything that may have harmed someone's health, "
            "safety or rights straight away: serious incidents have deadlines of days."
        ),
    },
)
