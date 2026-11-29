import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import SystemId, TenantId, UserId

REVIEW_INTERVAL = timedelta(days=365)
QUESTIONNAIRE_LIFETIME = timedelta(days=30)
MAX_ANSWER = 4000
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)


class Need(StrEnum):
    CORE = "core"
    HIGH_RISK = "high_risk"
    TRANSPARENCY = "transparency"
    GPAI = "gpai"


class AnswerKind(StrEnum):
    TEXT = "text"
    URL = "url"


@dataclass(frozen=True, slots=True)
class Question:
    key: str
    text: str
    help: str
    article: str | None
    need: Need
    kind: AnswerKind = AnswerKind.TEXT


QUESTIONS: tuple[Question, ...] = (
    Question(
        "ai_features",
        "Which features of the product use AI?",
        "List the features and what each one does for the user.",
        None,
        Need.CORE,
    ),
    Question(
        "models",
        "Which AI models power those features, and who provides them?",
        "Name your own models and any third-party or general-purpose models.",
        "Article 53",
        Need.CORE,
    ),
    Question(
        "classification",
        "How do you classify the product under the EU AI Act?",
        "Your role (provider, importer or distributor) and the risk tier, with reasons.",
        "Article 6",
        Need.CORE,
    ),
    Question(
        "intended_purpose",
        "What is the intended purpose, and what uses do you not support?",
        "Include limits, conditions and misuse you have warned customers about.",
        "Article 13(3)(b)",
        Need.CORE,
    ),
    Question(
        "customer_data",
        "Is customer data used to train or improve your models?",
        "Say whether it is by default, how customers opt out, and where data is processed.",
        None,
        Need.CORE,
    ),
    Question(
        "instructions_url",
        "Where are the instructions for use?",
        "A link to the documentation deployers must follow.",
        "Article 13",
        Need.HIGH_RISK,
        AnswerKind.URL,
    ),
    Question(
        "accuracy",
        "What accuracy, robustness and known limitations do you declare?",
        "Metrics, the groups or conditions they were measured on, and known failure modes.",
        "Article 13(3)(b)",
        Need.HIGH_RISK,
    ),
    Question(
        "conformity",
        "Has the product passed a conformity assessment?",
        "The procedure, any notified body, and the date of the EU declaration of conformity.",
        "Article 43",
        Need.HIGH_RISK,
    ),
    Question(
        "registration",
        "What is the product's registration number in the EU database?",
        "Leave a note if registration is not yet required or still pending.",
        "Article 49",
        Need.HIGH_RISK,
    ),
    Question(
        "human_oversight",
        "Which features let people oversee, override or stop the system?",
        "Describe the controls and what training the people using them need.",
        "Article 14",
        Need.HIGH_RISK,
    ),
    Question(
        "logging",
        "Which events does the product log, and how can we access and keep those logs?",
        "Deployers must keep logs for at least six months.",
        "Articles 19 and 26(6)",
        Need.HIGH_RISK,
    ),
    Question(
        "incident_contact",
        "Who should we contact about a malfunction or serious incident?",
        "A monitored address or phone number, and your expected response time.",
        "Articles 26(5) and 73",
        Need.HIGH_RISK,
    ),
    Question(
        "transparency",
        "How does the product tell people they are dealing with AI, and how are outputs marked?",
        "Chatbot disclosures, labels, C2PA or watermarking, and anything deployers must switch on.",
        "Article 50",
        Need.TRANSPARENCY,
    ),
    Question(
        "gpai_documentation",
        "Where is the technical documentation for downstream providers?",
        "The information you make available under Article 53(1)(b).",
        "Article 53",
        Need.GPAI,
        AnswerKind.URL,
    ),
    Question(
        "notes",
        "Anything else we should know?",
        "Certifications, planned changes or links to your trust centre.",
        None,
        Need.CORE,
    ),
)
QUESTION_KEYS = frozenset(q.key for q in QUESTIONS)
OPTIONAL_KEYS = frozenset({"notes"})

_TIER_NEEDS: dict[str, frozenset[Need]] = {
    "prohibited_practice": frozenset({Need.CORE, Need.HIGH_RISK, Need.TRANSPARENCY}),
    "high_risk": frozenset({Need.CORE, Need.HIGH_RISK, Need.TRANSPARENCY}),
    "high_risk_product": frozenset({Need.CORE, Need.HIGH_RISK, Need.TRANSPARENCY}),
    "gpai_model": frozenset({Need.CORE, Need.GPAI, Need.TRANSPARENCY}),
    "transparency_risk": frozenset({Need.CORE, Need.TRANSPARENCY}),
    "minimal_risk": frozenset({Need.CORE}),
}


def questions_for(tier: str | None) -> list[Question]:
    needs = _TIER_NEEDS.get(str(tier), frozenset({Need.CORE})) if tier else frozenset({Need.CORE})
    return [q for q in QUESTIONS if q.need in needs]


def missing_answers(tier: str | None, answers: dict[str, str]) -> list[Question]:
    return [
        q
        for q in questions_for(tier)
        if q.key not in OPTIONAL_KEYS and not answers.get(q.key, "").strip()
    ]


def clean_answers(tier: str | None, raw: dict[str, Any]) -> dict[str, str]:
    allowed = {q.key: q for q in questions_for(tier)}
    cleaned: dict[str, str] = {}
    for key, value in raw.items():
        if key not in allowed or value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if len(text) > MAX_ANSWER:
            raise InvalidInputError(f"Keep each answer under {MAX_ANSWER} characters.")
        if allowed[key].kind == AnswerKind.URL and not _URL.match(text):
            raise InvalidInputError(
                f"Enter a full web address starting with https:// for '{allowed[key].text}'"
            )
        cleaned[key] = text
    return cleaned


def validate_email(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    email = value.strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        raise InvalidInputError("Enter a valid e-mail address.")
    return email


def validate_website(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    url = value.strip()
    if len(url) > 500 or not _URL.match(url):
        raise InvalidInputError("Enter the website as a full address starting with https://.")
    return url


@dataclass(frozen=True, kw_only=True)
class SupplierRecord:
    tenant_id: TenantId
    system_id: SystemId
    supplier_name: str = ""
    product: str = ""
    website: str | None = None
    contact_email: str | None = None
    contract_owner: str = ""
    catalog_key: str | None = None
    version: int = 0
    updated_by: UserId | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.version > 0 and not self.supplier_name.strip():
            raise InvalidInputError("Name the supplier.")
        if (
            len(self.supplier_name) > 200
            or len(self.product) > 200
            or len(self.contract_owner) > 200
        ):
            raise InvalidInputError("Keep names under 200 characters.")

    def revise(self, *, by: UserId | None, at: datetime, **changes: Any) -> "SupplierRecord":
        if "website" in changes:
            changes["website"] = validate_website(changes["website"])
        if "contact_email" in changes:
            changes["contact_email"] = validate_email(changes["contact_email"])
        for name in ("supplier_name", "product", "contract_owner"):
            if name in changes:
                changes[name] = (changes[name] or "").strip()
        return replace(self, **changes, version=self.version + 1, updated_by=by, updated_at=at)


class QuestionnaireStatus(StrEnum):
    SENT = "sent"
    ANSWERED = "answered"
    EXPIRED = "expired"
    REVOKED = "revoked"


@dataclass(kw_only=True)
class Questionnaire:
    id: str
    tenant_id: TenantId
    system_id: SystemId
    token_hash: str
    tier: str | None
    recipient_email: str | None
    created_by: UserId | None
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    answered_at: datetime | None = None
    respondent: str = ""
    answers: dict[str, str] = field(default_factory=dict)

    def status(self, now: datetime) -> QuestionnaireStatus:
        if self.answered_at is not None:
            return QuestionnaireStatus.ANSWERED
        if self.revoked_at is not None:
            return QuestionnaireStatus.REVOKED
        if now >= self.expires_at:
            return QuestionnaireStatus.EXPIRED
        return QuestionnaireStatus.SENT

    def is_open(self, now: datetime) -> bool:
        return self.status(now) == QuestionnaireStatus.SENT

    def review_due(self) -> datetime | None:
        return self.answered_at + REVIEW_INTERVAL if self.answered_at else None

    def missing(self) -> list[Question]:
        return missing_answers(self.tier, self.answers)

    def answer(self, *, respondent: str, answers: dict[str, Any], at: datetime) -> None:
        if not self.is_open(at):
            raise InvalidInputError(
                "This questionnaire is closed. Ask your customer for a new link."
            )
        name = respondent.strip()
        if not name or len(name) > 200:
            raise InvalidInputError("Tell us who is answering, in under 200 characters.")
        self.answers = clean_answers(self.tier, answers)
        self.respondent = name
        self.answered_at = at

    def revoke(self, at: datetime) -> None:
        if self.is_open(at):
            self.revoked_at = at
