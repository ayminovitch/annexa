import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Any

from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import SystemId, TenantId, UserId


class MarkingMethod(StrEnum):
    NONE = "none"
    C2PA = "c2pa"
    WATERMARK = "watermark"
    METADATA = "metadata"
    OTHER = "other"


class ContentType(StrEnum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"


class FindingStatus(StrEnum):
    MET = "met"
    GAP = "gap"
    EXEMPT = "exempt"
    NOT_APPLICABLE = "not_applicable"


MACHINE_READABLE = frozenset({MarkingMethod.C2PA, MarkingMethod.WATERMARK, MarkingMethod.METADATA})
MAX_TEXT = 2000


@dataclass(frozen=True, kw_only=True)
class TransparencyProfile:
    tenant_id: TenantId
    system_id: SystemId
    interacts_with_people: bool = False
    interaction_obvious: bool = False
    obvious_rationale: str = ""
    disclosed_at_first_interaction: bool = False
    disclosure_text: str = ""
    generates_synthetic_content: bool = False
    content_types: frozenset[ContentType] = field(default_factory=frozenset)
    assistive_editing_only: bool = False
    marking_method: MarkingMethod = MarkingMethod.NONE
    marking_detail: str = ""
    emotion_or_biometric: bool = False
    exposed_persons_informed: bool = False
    deepfakes: bool = False
    deepfakes_labelled: bool = False
    artistic_work: bool = False
    public_interest_text: bool = False
    public_interest_labelled: bool = False
    editorial_review: bool = False
    accessible_format: bool = False
    updated_by: UserId | None = None
    updated_at: datetime | None = None
    version: int = 0

    def __post_init__(self) -> None:
        for name in ("obvious_rationale", "disclosure_text", "marking_detail"):
            if len(getattr(self, name)) > MAX_TEXT:
                raise InvalidInputError(f"{name} must be at most {MAX_TEXT} characters.")
        if self.interaction_obvious and len(self.obvious_rationale.strip()) < 20:
            raise InvalidInputError(
                "Explain in at least 20 characters why the AI interaction is obvious to users."
            )
        if self.generates_synthetic_content and not self.content_types:
            raise InvalidInputError("Pick the kinds of synthetic content the system generates.")

    def revise(self, *, by: UserId | None, at: datetime, **changes: Any) -> "TransparencyProfile":
        return replace(self, updated_by=by, updated_at=at, version=self.version + 1, **changes)


@dataclass(frozen=True, kw_only=True)
class Article50Finding:
    paragraph: str
    duty: str
    holder: str
    status: FindingStatus
    detail: str
    actions: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Duty:
    paragraph: str
    duty: str
    holder: str

    def finding(
        self, *, status: FindingStatus, detail: str, actions: tuple[str, ...] = ()
    ) -> Article50Finding:
        return Article50Finding(
            paragraph=self.paragraph,
            duty=self.duty,
            holder=self.holder,
            status=status,
            detail=detail,
            actions=actions,
        )


def assess_article_50(profile: TransparencyProfile) -> list[Article50Finding]:
    findings = [
        _interaction(profile),
        _marking(profile),
        _emotion(profile),
        _deepfakes(profile),
        _public_text(profile),
    ]
    applicable = [f for f in findings if f.status != FindingStatus.NOT_APPLICABLE]
    findings.append(_accessibility(profile, bool(applicable)))
    return findings


def _interaction(p: TransparencyProfile) -> Article50Finding:
    base = _Duty("Article 50(1)", "Tell people they are interacting with an AI system", "provider")
    if not p.interacts_with_people:
        return base.finding(
            status=FindingStatus.NOT_APPLICABLE,
            detail="The system does not interact directly with people.",
        )
    if p.interaction_obvious:
        return base.finding(
            status=FindingStatus.EXEMPT,
            detail=f"Relying on the obvious-interaction exception: {p.obvious_rationale.strip()}",
            actions=("Have counsel confirm the exception; it is read narrowly.",),
        )
    actions: list[str] = []
    if not p.disclosed_at_first_interaction:
        actions.append("Show the AI disclosure no later than the first interaction.")
    if not p.disclosure_text.strip():
        actions.append("Record the disclosure wording people actually see or hear.")
    elif not check_disclosure(p.disclosure_text).passes:
        actions.append("Rewrite the disclosure so it clearly says the user is talking to an AI.")
    if actions:
        return base.finding(
            status=FindingStatus.GAP,
            detail="People are not yet clearly told they are interacting with AI.",
            actions=tuple(actions),
        )
    return base.finding(
        status=FindingStatus.MET,
        detail="A disclosure is shown at the first interaction.",
    )


def _marking(p: TransparencyProfile) -> Article50Finding:
    base = _Duty(
        "Article 50(2)",
        "Mark synthetic audio, image, video and text in a machine-readable way",
        "provider",
    )
    if not p.generates_synthetic_content:
        return base.finding(
            status=FindingStatus.NOT_APPLICABLE,
            detail="The system does not generate synthetic content.",
        )
    if p.assistive_editing_only:
        return base.finding(
            status=FindingStatus.EXEMPT,
            detail="Assistive editing that does not substantially alter the input.",
            actions=("Keep evidence that outputs stay close to the user's input.",),
        )
    kinds = ", ".join(sorted(c.value for c in p.content_types))
    if p.marking_method in MACHINE_READABLE:
        return base.finding(
            status=FindingStatus.MET,
            detail=f"{kinds.capitalize()} outputs are marked with {p.marking_method.value}.",
            actions=("Test detection on real outputs after every model change.",),
        )
    return base.finding(
        status=FindingStatus.GAP,
        detail=f"{kinds.capitalize()} outputs carry no machine-readable marking.",
        actions=(
            "Add a machine-readable marking: C2PA content credentials, a watermark, "
            "or IPTC digital source type metadata.",
        ),
    )


def _emotion(p: TransparencyProfile) -> Article50Finding:
    base = _Duty(
        "Article 50(3)",
        "Inform people exposed to emotion recognition or biometric categorisation",
        "deployer",
    )
    if not p.emotion_or_biometric:
        return base.finding(
            status=FindingStatus.NOT_APPLICABLE,
            detail="No emotion recognition or biometric categorisation.",
        )
    if p.exposed_persons_informed:
        return base.finding(status=FindingStatus.MET, detail="Exposed people are informed.")
    return base.finding(
        status=FindingStatus.GAP,
        detail="People exposed to the system are not informed of how it operates.",
        actions=(
            "Inform exposed people before or at the first exposure.",
            "Check the use is not prohibited at work or in education under Article 5.",
        ),
    )


def _deepfakes(p: TransparencyProfile) -> Article50Finding:
    base = _Duty(
        "Article 50(4), deepfakes",
        "Disclose artificially generated or manipulated image, audio or video",
        "deployer",
    )
    if not p.deepfakes:
        return base.finding(status=FindingStatus.NOT_APPLICABLE, detail="No deepfake content.")
    if p.deepfakes_labelled:
        detail = (
            "Disclosed in a way that does not hamper the creative work."
            if p.artistic_work
            else "Deepfake content is disclosed."
        )
        return base.finding(status=FindingStatus.MET, detail=detail)
    return base.finding(
        status=FindingStatus.GAP,
        detail="Deepfake content is published without a disclosure.",
        actions=(
            "Label the content as artificially generated or manipulated."
            + (
                " A light-touch label is enough for evidently creative work."
                if p.artistic_work
                else ""
            ),
        ),
    )


def _public_text(p: TransparencyProfile) -> Article50Finding:
    base = _Duty(
        "Article 50(4), public-interest text",
        "Disclose AI-generated text published to inform the public",
        "deployer",
    )
    if not p.public_interest_text:
        return base.finding(
            status=FindingStatus.NOT_APPLICABLE,
            detail="No AI-generated text published on matters of public interest.",
        )
    if p.editorial_review:
        return base.finding(
            status=FindingStatus.EXEMPT,
            detail="Human review with someone holding editorial responsibility.",
            actions=("Keep a record of who reviewed and approved each publication.",),
        )
    if p.public_interest_labelled:
        return base.finding(
            status=FindingStatus.MET, detail="Published text is labelled as AI-generated."
        )
    return base.finding(
        status=FindingStatus.GAP,
        detail="AI-generated public-interest text is published unlabelled and unreviewed.",
        actions=("Label the text, or put it through human editorial review before publication.",),
    )


def _accessibility(p: TransparencyProfile, needed: bool) -> Article50Finding:
    base = _Duty(
        "Article 50(5)",
        "Give the information clearly, at first exposure, in an accessible format",
        "provider and deployer",
    )
    if not needed:
        return base.finding(
            status=FindingStatus.NOT_APPLICABLE, detail="No Article 50 duty applies."
        )
    if p.accessible_format:
        return base.finding(
            status=FindingStatus.MET, detail="Notices meet accessibility requirements."
        )
    return base.finding(
        status=FindingStatus.GAP,
        detail="Accessibility of the notices is not confirmed.",
        actions=("Make notices readable by screen readers, and spoken in voice interfaces.",),
    )


_AI_TERMS = re.compile(
    r"(?:(?<![\w'’])(?:ai[- ]powered|ai assistant|ai|a\.i\.)|(?<!\w)(?:"
    r"artificial intelligence|virtual assistant|chatbot|"
    r"bot|automated assistant|language model|not a human|not a person|"
    r"ia|intelligence artificielle|assistant virtuel|agent conversationnel|"
    r"ki|künstliche intelligenz|virtueller assistent|"
    r"inteligencia artificial|asistente virtual|"
    r"intelligenza artificiale|assistente virtuale|"
    r"kunstmatige intelligentie|virtuele assistent"
    r"))\b",
    re.IGNORECASE,
)
_HUMAN_CLAIMS = re.compile(
    r"\b("
    r"i am (a )?(real )?(human|person)|i'm (a )?(real )?(human|person)|real person here|"
    r"je suis (un|une) (vrai |vraie )?(humain|humaine|personne)|"
    r"ich bin ein (echter )?mensch|soy (una )?persona real|sono una persona"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, kw_only=True)
class DisclosureCheck:
    passes: bool
    matched: tuple[str, ...]
    problems: tuple[str, ...]


def check_disclosure(text: str) -> DisclosureCheck:
    cleaned = " ".join(text.split())
    if not cleaned:
        return DisclosureCheck(passes=False, matched=(), problems=("The text is empty.",))
    if len(cleaned) > MAX_TEXT:
        raise InvalidInputError(f"Check at most {MAX_TEXT} characters at a time.")
    matched = tuple(dict.fromkeys(m.group(0) for m in _AI_TERMS.finditer(cleaned)))
    problems: list[str] = []
    if _HUMAN_CLAIMS.search(cleaned):
        problems.append("The text claims the speaker is human.")
    if not matched:
        problems.append("Nothing in the text tells the user they are talking to an AI.")
    elif _first_mention(cleaned) > 280:
        problems.append("The AI disclosure comes late; put it in the first sentence.")
    return DisclosureCheck(passes=not problems, matched=matched, problems=tuple(problems))


def _first_mention(text: str) -> int:
    match = _AI_TERMS.search(text)
    return match.start() if match else len(text)
