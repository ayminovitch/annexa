import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from annexa.shared.domain.exceptions import InvalidInputError

MAX_QUESTIONS = 60
MAX_QUESTION = 1000
PLACEHOLDER = "[Add details]"


@dataclass(frozen=True, kw_only=True)
class Deadline:
    applies_from: date
    title: str
    article: str


@dataclass(frozen=True, kw_only=True)
class OrgFacts:
    organisation: str
    systems_total: int
    approved: int
    in_review: int
    built: int
    bought: int
    by_tier: dict[str, int]
    four_eyes: bool
    rulepack_version: str
    transparency_assessed: int
    transparency_with_gaps: int
    suppliers_answered: int
    suppliers_with_missing: int
    systems_with_evidence: int
    deadlines: list[Deadline] = field(default_factory=list)
    literacy_modules: int = 0
    literacy_people: int = 0
    literacy_percent: int | None = None
    systems_with_recent_evidence: int = 0
    incidents_open: int = 0
    incidents_overdue: int = 0
    trust_page_published: bool = False

    def tier_summary(self) -> str:
        parts = [f"{n} {label.lower()}" for label, n in self.by_tier.items() if n]
        return ", ".join(parts) if parts else "none approved yet"


@dataclass(frozen=True, kw_only=True)
class DraftAnswer:
    question: str
    topic: str
    answer: str
    needs_input: bool
    basis: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Topic:
    key: str
    label: str
    pattern: re.Pattern[str]
    draft: Callable[[OrgFacts], tuple[str, bool, tuple[str, ...]]]


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _inventory(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    parts = []
    if f.built:
        parts.append(f"{f.built} built in-house")
    if f.bought:
        parts.append(_plural(f.bought, "bought from a supplier", "bought from suppliers"))
    makeup = f": {' and '.join(parts)}" if parts else ""
    return (
        f"{f.organisation} keeps a register of the AI systems it builds and uses. It currently "
        f"lists {_plural(f.systems_total, 'system', 'systems')}{makeup}. Each one is recorded "
        "with what it does, who uses it and who it affects, and is classified before it is "
        "relied on.",
        False,
        ("register",),
    )


def _classification(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    text = (
        "Each system is classified under the EU AI Act (Regulation (EU) 2024/1689, as amended "
        "by the Digital Omnibus on AI): our role as provider or deployer and its risk tier. "
        f"Approved classifications: {f.tier_summary()}. The obligations and dates that follow "
        f"come from a versioned rule pack (currently {f.rulepack_version}), and systems are "
        "reviewed again when the rules change."
    )
    if f.in_review:
        text += f" {_plural(f.in_review, 'system is', 'systems are')} awaiting review."
    return text, False, ("register", "rule pack")


def _oversight(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    text = (
        "Automated screening only proposes a classification. A named compliance officer "
        "approves or corrects every one and records the reasons, and the decision is kept in "
        "an audit log."
    )
    if f.four_eyes:
        text += " The person who requests a screening cannot approve it."
    text += (
        f" For human oversight inside each system's operation, {PLACEHOLDER}: describe who "
        "reviews outputs and how they can override or stop the system."
    )
    return text, True, ("assessments", "audit log")


def _transparency(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    if not f.transparency_assessed:
        return (
            "We assess each system that interacts with people or generates content against "
            f"Article 50 of the AI Act. {PLACEHOLDER}: this assessment has not been recorded yet.",
            True,
            ("Article 50 answers",),
        )
    covered = f.transparency_assessed - f.transparency_with_gaps
    assessed = _plural(f.transparency_assessed, "system has", "systems have")
    text = (
        "Systems that interact with people or generate content are assessed against Article 50 "
        "of the AI Act: people are told when they are dealing with AI, synthetic content is "
        f"marked, and notices are accessible. {assessed} been assessed and {covered} meet "
        "every duty that applies."
    )
    if f.transparency_with_gaps:
        text += f" Work is under way on the remaining {f.transparency_with_gaps}."
    return text, False, ("Article 50 answers",)


def _data(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    return (
        f"{PLACEHOLDER}: describe whether customer data is used to train or improve models, "
        "where it is processed and how long it is kept. Runtime evidence we record about AI "
        "decisions has e-mail addresses, bank and card numbers and phone numbers removed before "
        "it is stored.",
        True,
        ("evidence ledger",),
    )


def _incidents(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    return (
        "We record serious incidents involving AI systems with the time we became aware of them, "
        "and track the reporting deadlines in Article 73 of the AI Act: 15 days, 10 days after a "
        "death and 2 days for critical infrastructure or widespread infringements. Affected "
        "systems are reviewed before they return to normal use. "
        f"{PLACEHOLDER}: name the team customers should contact about an incident.",
        True,
        ("incident register",),
    )


def _logging(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    text = (
        "Every change to the register, classifications and settings is recorded in an audit log "
        "with who made it and when."
    )
    if f.systems_with_evidence:
        text += (
            f" For {_plural(f.systems_with_evidence, 'system', 'systems')}, runtime decisions are "
            "recorded in a hash-chained evidence ledger that is signed every hour with Ed25519, "
            "so tampering can be detected without trusting our database."
        )
    else:
        text += f" {PLACEHOLDER}: describe how runtime decisions are logged and kept."
    return text, not f.systems_with_evidence, ("audit log", "evidence ledger")


def _suppliers(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    if not f.bought:
        return (
            f"{PLACEHOLDER}: we have not recorded AI systems bought from suppliers yet.",
            True,
            ("supplier records",),
        )
    text = (
        f"We use {_plural(f.bought, 'AI system', 'AI systems')} from suppliers. Each supplier is "
        "asked about the AI in their product, its intended purpose, their classification under "
        "the AI Act, data use and, for high-risk systems, instructions for use, logging, human "
        "oversight, conformity and incident contacts. Answers are due for review every year."
    )
    if f.suppliers_answered:
        text += f" {f.suppliers_answered} of {f.bought} have answered."
    return text, False, ("supplier records",)


def _governance(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    return (
        "AI compliance responsibilities are assigned by role: compliance officers approve "
        "classifications and handle incidents, engineers maintain the systems and their evidence, "
        "and auditors have read-only access to every record. "
        f"{PLACEHOLDER}: name the accountable executive and link your AI policy.",
        True,
        ("roles",),
    )


def _deadlines(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    if not f.deadlines:
        return (
            "The AI Act duties that apply to our approved systems are in force or tracked, and "
            "none has an upcoming start date.",
            False,
            ("obligations",),
        )
    items = "; ".join(
        f"{d.title} ({d.article}) from {d.applies_from.strftime('%-d %B %Y')}" for d in f.deadlines
    )
    return (
        f"We track each obligation and its start date for every approved system. Next: {items}.",
        False,
        ("obligations",),
    )


def _literacy(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    if not f.literacy_modules or f.literacy_percent is None:
        return (
            f"{PLACEHOLDER}: describe how staff who use or oversee AI systems are trained, as "
            "Article 4 of the AI Act requires.",
            True,
            ("AI literacy",),
        )
    return (
        "People who use or oversee AI systems are assigned AI literacy training for their role, "
        f"covering {_plural(f.literacy_modules, 'module', 'modules')} such as how AI can fail, our "
        "rules for AI tools and, where relevant, human oversight of high-risk systems. Training "
        "is renewed periodically and every completion is recorded. "
        f"{f.literacy_percent}% of the {f.literacy_people} people currently assigned training "
        "are up to date.",
        False,
        ("AI literacy",),
    )


def _security(f: OrgFacts) -> tuple[str, bool, tuple[str, ...]]:
    return (
        f"{PLACEHOLDER}: describe security controls, certifications and testing for these systems.",
        True,
        (),
    )


TOPICS: tuple[_Topic, ...] = (
    _Topic(
        "literacy",
        "AI literacy",
        re.compile(r"literacy|train(ing)? (for |of )?(staff|employees|personnel)|awareness", re.I),
        _literacy,
    ),
    _Topic(
        "suppliers",
        "Suppliers",
        re.compile(r"third[- ]part|vendor|supplier|sub-?processor|procure|outsourc", re.I),
        _suppliers,
    ),
    _Topic(
        "transparency",
        "Transparency",
        re.compile(
            r"transparen|disclos|inform (users|people|individuals)|label|watermark|chatbot|"
            r"deep ?fake|synthetic|article 50|generated content",
            re.I,
        ),
        _transparency,
    ),
    _Topic(
        "incidents",
        "Incidents",
        re.compile(r"incident|breach|malfunction|serious|outage|failure", re.I),
        _incidents,
    ),
    _Topic(
        "data",
        "Data use",
        re.compile(
            r"train(ed|ing)? (on|with)|customer data|personal data|"
            r"data (use|usage|retention)|privacy|gdpr",
            re.I,
        ),
        _data,
    ),
    _Topic(
        "oversight",
        "Human oversight",
        re.compile(r"human|oversight|override|in the loop|approv|sign[- ]off", re.I),
        _oversight,
    ),
    _Topic(
        "logging",
        "Logging and evidence",
        re.compile(r"\blog|monitor|audit trail|evidence|traceab|record[- ]keeping", re.I),
        _logging,
    ),
    _Topic(
        "deadlines",
        "Deadlines",
        re.compile(r"deadline|timeline|roadmap|by when|202[5-9]", re.I),
        _deadlines,
    ),
    _Topic(
        "governance",
        "Governance",
        re.compile(r"governance|policy|accountab|responsib|committee|officer|owner", re.I),
        _governance,
    ),
    _Topic(
        "security",
        "Security",
        re.compile(r"secur|encrypt|access control|iso ?27001|soc ?2|penetration|vulnerab", re.I),
        _security,
    ),
    _Topic(
        "classification",
        "Risk classification",
        re.compile(r"risk|classif|high[- ]risk|ai act|regulat|complian|conformity", re.I),
        _classification,
    ),
    _Topic(
        "inventory",
        "AI inventory",
        re.compile(
            r"inventor|register|which ai|what ai|use (of )?ai|ai (systems|tools|features)|list",
            re.I,
        ),
        _inventory,
    ),
)
TOPIC_LABELS = {t.key: t.label for t in TOPICS} | {"other": "Other"}


def parse_questions(text: str) -> list[str]:
    questions = []
    for raw in text.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", raw).strip()
        if line:
            questions.append(line)
    if not questions:
        raise InvalidInputError("Paste at least one question, one per line.")
    if len(questions) > MAX_QUESTIONS:
        raise InvalidInputError(f"Paste at most {MAX_QUESTIONS} questions at a time.")
    if any(len(q) > MAX_QUESTION for q in questions):
        raise InvalidInputError(f"Keep each question under {MAX_QUESTION} characters.")
    return questions


def match_topic(question: str) -> str:
    return next((t.key for t in TOPICS if t.pattern.search(question)), "other")


def draft_answer(question: str, facts: OrgFacts) -> DraftAnswer:
    topic = next((t for t in TOPICS if t.pattern.search(question)), None)
    if topic is None:
        return DraftAnswer(
            question=question,
            topic="other",
            answer=f"{PLACEHOLDER}: nothing in the register answers this yet.",
            needs_input=True,
            basis=(),
        )
    answer, needs_input, basis = topic.draft(facts)
    return DraftAnswer(
        question=question, topic=topic.key, answer=answer, needs_input=needs_input, basis=basis
    )
