import re
from dataclasses import dataclass

from annexa.assessment.domain.entities import Screening, ScreeningMethod
from annexa.assessment.domain.ports import UseCaseClassifier
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier


@dataclass(frozen=True)
class _Rule:
    tier: RiskTier
    role: ProviderRole
    reference: str
    reason: str
    patterns: tuple[str, ...]


_RULES: tuple[_Rule, ...] = (
    _Rule(
        RiskTier.PROHIBITED_PRACTICE,
        ProviderRole.PROVIDER,
        "Article 5(1)(c)",
        "social scoring of people",
        (
            r"social scor\w*",
            r"social credit",
            r"(?:rat|scor|rank)\w* (?:\w+\W+){0,3}trustworth\w*",
        ),
    ),
    _Rule(
        RiskTier.PROHIBITED_PRACTICE,
        ProviderRole.PROVIDER,
        "Article 5(1)(a)",
        "subliminal or manipulative techniques",
        (
            r"subliminal",
            r"manipulat\w+ (?:\w+ ){0,2}(?:users|people|children|customers|behaviou?r)",
            r"exploit\w* (?:\w+ ){0,3}vulnerab\w+",
        ),
    ),
    _Rule(
        RiskTier.PROHIBITED_PRACTICE,
        ProviderRole.PROVIDER,
        "Article 5(1)(f)",
        "emotion recognition at work or in education",
        (
            r"emotion\w* recogni\w+.{0,40}(?:employee|worker|workplace|student|school|classroom)",
            r"(?:employee|worker|workplace|student|school|classroom).{0,40}emotion\w* recogni\w+",
        ),
    ),
    _Rule(
        RiskTier.PROHIBITED_PRACTICE,
        ProviderRole.PROVIDER,
        "Article 5(1)(e)",
        "untargeted scraping of facial images",
        (r"scrap\w+.{0,40}fac(?:e|ial) (?:images|photos)",),
    ),
    _Rule(
        RiskTier.PROHIBITED_PRACTICE,
        ProviderRole.PROVIDER,
        "Article 5(1)(d)",
        "predicting criminal offences from profiling",
        (r"predict\w*.{0,60}(?:crime|criminal|offen[cs]e|reoffend)",),
    ),
    _Rule(
        RiskTier.HIGH_RISK_PRODUCT,
        ProviderRole.PROVIDER,
        "Article 6(1) and Annex I",
        "safety component of a regulated product",
        (
            r"safety component",
            r"medical device",
            r"(?:machinery|elevator|lift|toy|vehicle|aircraft) safety",
            r"autonomous (?:driving|vehicle)",
            r"(?:children's )?toys?",
            r"(?:emergency )?braking",
        ),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(1)",
        "remote biometric identification or categorisation",
        (r"biometric", r"facial recogni\w+", r"face recogni\w+", r"fingerprint"),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(2)",
        "safety component of critical infrastructure",
        (
            r"critical infrastructure",
            r"power grid",
            r"water supply",
            r"gas supply",
            r"road traffic",
        ),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(3)",
        "education access, assessment or proctoring",
        (
            r"admissions?",
            r"admit\w* (?:\w+ ){0,4}(?:school|university|college|course|programme|program)",
            r"grad(?:e|es|ing) (?:\w+ ){0,3}(?:students|exams?|essays|tests|assignments)",
            r"exam (?:grading|scoring|marking)",
            r"proctor\w*",
            r"evaluat\w+ learning outcomes",
        ),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(4)",
        "recruitment or management of workers",
        (
            r"recruit\w*",
            r"hiring",
            r"job (?:applicants?|candidates?|applications?)",
            r"(?:rank|screen|shortlist|assess|interview)\w* (?:job )?candidates?",
            r"\bcvs?\b(?! (?:model|pipeline|team))",
            r"r[ée]sum[ée]s? (?:screen|rank|filter|pars)\w*",
            r"(?:screen|rank|filter)\w* r[ée]sum[ée]s?",
            r"promotion decisions?",
            r"terminat\w+ (?:of )?(?:employees|workers|contracts)",
            r"(?:let go|lay(?:ing)? off|layoffs?|dismiss\w*)",
            r"(?:employee|worker) (?:performance|monitoring)",
            r"monitor\w* (?:\w+ ){0,2}(?:employees|workers|staff|couriers|drivers)",
            r"(?:task|shift|work) (?:allocation|assignment)",
            r"allocat\w+ (?:\w+ )?(?:shifts|tasks|work)",
        ),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(5)",
        "access to essential private or public services",
        (
            r"credit ?(?:scor\w+|worthiness)",
            r"creditworth\w*",
            r"loan (?:eligibility|approval|applicants?|decisions?)",
            r"(?:life|health) insurance (?:pricing|premiums?|risk)",
            r"(?:get|gets|grant\w*|approv\w*|refus\w*|den(?:y|ies)) (?:\w+ )?credit\b",
            r"(?:public|social|welfare|housing|unemployment|disability) "
            r"(?:\w+ )?(?:benefits?|assistance)",
            r"social security",
            r"emergency (?:calls?|dispatch)",
            r"triage",
        ),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(6)",
        "law enforcement use",
        (r"law enforcement", r"police", r"polygraph", r"evidence reliability"),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(7)",
        "migration, asylum or border control",
        (r"asylum", r"visa applications?", r"border control", r"migration"),
    ),
    _Rule(
        RiskTier.HIGH_RISK,
        ProviderRole.PROVIDER,
        "Annex III(8)",
        "administration of justice or democratic processes",
        (
            r"judicial",
            r"court (?:rulings?|decisions?)",
            r"sentenc\w+",
            r"elections?",
            r"voting behaviou?r",
        ),
    ),
    _Rule(
        RiskTier.GPAI_MODEL,
        ProviderRole.PROVIDER,
        "Articles 51 and 53",
        "general-purpose AI model provided to others",
        (
            r"general[- ]purpose (?:ai )?model",
            r"\bgpai\b",
            r"foundation model",
            r"pre-?train\w* (?:a |our own )?(?:large )?language model",
        ),
    ),
    _Rule(
        RiskTier.TRANSPARENCY_RISK,
        ProviderRole.DEPLOYER,
        "Article 50",
        "people interact with AI or see AI-generated content",
        (
            r"chat ?bots?",
            r"virtual assistants?",
            r"conversational",
            r"conversations?",
            r"chat (?:\w+ )?(?:widgets?|windows?|assistants?|agents?)",
            r"(?:voice|phone|helpdesk|shopping|in-app|ai) (?:bots?|agents?|assistants?)",
            r"support (?:bots?|assistants?)",
            r"\bbots?\b",
            r"receptionists?",
            r"concierge",
            r"(?:automated|ai) callers?",
            r"answers? (?:\w+ ){0,3}(?:calls|phone)",
            r"deep ?fakes?",
            r"synthetic (?:video|audio|images?|voices?|media)",
            r"(?:generat\w+|creat\w+) (?:\w+ ){0,2}(?:images|videos|audio|voices|music)",
            r"(?:writ|generat|draft)\w* (?:\w+ ){0,2}(?:articles|descriptions|posts|copy|text)",
            r"emotions?\b",
            r"voice clon\w*",
            r"emotion recogni\w+",
        ),
    ),
)

_COMPILED = tuple(
    (rule, tuple(re.compile(rf"\b{p}", re.IGNORECASE) for p in rule.patterns)) for rule in _RULES
)


class KeywordClassifier(UseCaseClassifier):
    async def classify(self, description: str) -> Screening:
        return classify_by_keywords(description)


def classify_by_keywords(description: str) -> Screening:
    text = " ".join(description.split())
    for rule, patterns in _COMPILED:
        for pattern in patterns:
            match = pattern.search(text)
            if match:
                return Screening(
                    risk_tier=rule.tier,
                    provider_role=rule.role,
                    justification=(
                        f"Mentions '{match.group(0)}', which points to "
                        f"{rule.reason} ({rule.reference})."
                    ),
                    references=(rule.reference,),
                    method=ScreeningMethod.KEYWORD,
                )
    return Screening(
        risk_tier=RiskTier.MINIMAL_RISK,
        provider_role=ProviderRole.DEPLOYER,
        justification=(
            "No prohibited, high-risk or transparency keywords found. Keyword "
            "screening misses many real cases, so review this carefully."
        ),
        confidence=0.3,
        method=ScreeningMethod.KEYWORD,
    )
