import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from annexa.compliance.application.suppliers import SupplierDetails
from annexa.compliance.application.transparency import TransparencyAnswers
from annexa.compliance.application.trust import TrustPageInput
from annexa.compliance.domain.incidents import IncidentSeverity
from annexa.drift.application.service import CiEvent, CiEventKind
from annexa.drift.domain.bom import BomComponent, BomSnapshot
from annexa.entrypoints.di import Container
from annexa.evidence.application.service import IngestEvidenceCommand
from annexa.identity.domain.entities import Principal, Role, User
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.shared.domain.ids import SystemId

DEMO_TENANT = "NordHR GmbH"
OWNER_EMAIL = "owner@nordhr.example"
OFFICER_EMAIL = "compliance@nordhr.example"
ENGINEER_EMAIL = "engineer@nordhr.example"
AUDITOR_EMAIL = "auditor@nordhr.example"


@dataclass(frozen=True, kw_only=True)
class DemoSystemSpec:
    name: str
    description: str
    repository: str | None
    tier: RiskTier
    role: ProviderRole
    decide: bool
    evidence: int


SPECS: tuple[DemoSystemSpec, ...] = (
    DemoSystemSpec(
        name="Candidate Screener",
        description=(
            "Ranks and shortlists job applicants for open roles by scoring CVs against the "
            "job description. Recruiters see the top candidates first."
        ),
        repository="nordhr/candidate-screener",
        tier=RiskTier.HIGH_RISK,
        role=ProviderRole.PROVIDER,
        decide=True,
        evidence=24,
    ),
    DemoSystemSpec(
        name="HR Policy Chatbot",
        description=(
            "A chatbot on the intranet that answers employee questions about leave, "
            "benefits and HR policies using a hosted language model."
        ),
        repository=None,
        tier=RiskTier.TRANSPARENCY_RISK,
        role=ProviderRole.DEPLOYER,
        decide=True,
        evidence=12,
    ),
    DemoSystemSpec(
        name="Salary Fairness Analyzer",
        description=(
            "Analyses pay data to flag unexplained gaps and recommends salary adjustments "
            "and promotion decisions for individual employees."
        ),
        repository="nordhr/salary-fairness",
        tier=RiskTier.HIGH_RISK,
        role=ProviderRole.PROVIDER,
        decide=True,
        evidence=8,
    ),
    DemoSystemSpec(
        name="Internal Email Summarizer",
        description="Summarises long internal e-mail threads for staff. No decisions about people.",
        repository=None,
        tier=RiskTier.MINIMAL_RISK,
        role=ProviderRole.DEPLOYER,
        decide=False,
        evidence=0,
    ),
)


@dataclass(frozen=True, kw_only=True)
class DemoSeedResult:
    tenant_id: str
    password: str
    systems: int


async def _principal(container: Container, user: User) -> Principal:
    tokens = await container.auth.issue_for_user(user)
    return await container.auth.authenticate_access_token(tokens.access_token)


def _bom(*components: tuple[str, str, str]) -> BomSnapshot:
    return BomSnapshot(
        components=tuple(
            BomComponent(name=n, version=v, component_type=t) for n, v, t in components
        )
    )


async def seed_demo(container: Container, password: str | None = None) -> DemoSeedResult:
    chosen = password or secrets.token_urlsafe(12)
    boot = await container.identity.bootstrap(
        tenant_name=DEMO_TENANT, owner_email=OWNER_EMAIL, owner_password=chosen
    )
    owner = await _principal(container, boot.owner)
    officer_user = await container.identity.create_user(
        owner, email=OFFICER_EMAIL, role=Role.COMPLIANCE_OFFICER, password=chosen
    )
    await container.identity.create_user(
        owner, email=ENGINEER_EMAIL, role=Role.ENGINEER, password=chosen
    )
    await container.identity.create_user(
        owner, email=AUDITOR_EMAIL, role=Role.AUDITOR, password=chosen
    )
    officer = await _principal(container, officer_user)
    tenant_id = boot.tenant.id
    now = container.clock.now()

    systems: dict[str, SystemId] = {}
    for spec in SPECS:
        system = await container.register.create_system(
            owner, name=spec.name, description=spec.description, repository=spec.repository
        )
        systems[spec.name] = system.id
        if spec.repository:
            await container.drift.handle(
                tenant_id,
                f"seed-baseline-{system.id}",
                CiEvent(
                    kind=CiEventKind.PUSH,
                    repository=spec.repository,
                    head_sha="a1" * 20,
                    bom=_bom(("scikit-learn", "1.5.2", "library"), ("openai", "1.54.0", "library")),
                ),
            )
        assessment = await container.register.request_assessment(owner, system.id)
        if spec.decide:
            await container.register.decide_assessment(
                officer,
                system.id,
                assessment.id,
                approve=True,
                note="Reviewed against the intended purpose and the deployment context.",
                tier=spec.tier,
                role=spec.role,
            )
        for n in range(spec.evidence):
            await container.evidence.ingest(
                owner,
                IngestEvidenceCommand(
                    system_id=system.id,
                    idempotency_key=f"seed-{system.id}-{n}",
                    model="gpt-4.1-mini",
                    model_version="2026-05",
                    latency_ms=180 + n * 7,
                    tokens_used=420 + n * 11,
                    decision_outcome="shortlisted" if n % 3 else "rejected",
                    human_override=n % 7 == 0,
                    payload={"case": f"c-{n:04d}", "score": round(0.55 + (n % 9) / 20, 2)},
                ),
            )
        if spec.name == "HR Policy Chatbot":
            await container.transparency.update(
                owner,
                system.id,
                TransparencyAnswers(
                    interacts_with_people=True,
                    disclosed_at_first_interaction=True,
                    disclosure_text=(
                        "Hi, I'm the NordHR policy assistant, an AI. I can answer questions "
                        "about leave, expenses and benefits."
                    ),
                ),
                expected_version=0,
            )
        if spec.name == "Candidate Screener":
            await container.drift.handle(
                tenant_id,
                f"seed-drift-{system.id}",
                CiEvent(
                    kind=CiEventKind.PUSH,
                    repository=spec.repository or "",
                    head_sha="b2" * 20,
                    bom=_bom(
                        ("scikit-learn", "1.5.2", "library"),
                        ("openai", "1.54.0", "library"),
                        (
                            "sentence-transformers/all-MiniLM-L6-v2",
                            "main",
                            "machine-learning-model",
                        ),
                    ),
                ),
            )
            await container.compliance.open_incident(
                officer,
                system.id,
                title="Qualified applicants filtered out after a scoring change",
                description="Recruiters reported strong candidates missing from shortlists.",
                severity=IncidentSeverity.SERIOUS,
                occurred_at=now - timedelta(days=4),
                aware_at=now - timedelta(days=3),
            )
    await _seed_literacy(container, officer, now)
    await _seed_suppliers(container, officer, systems)
    await _seed_trust_page(container, officer, systems)
    await container.evidence.create_checkpoints()
    return DemoSeedResult(tenant_id=str(tenant_id), password=chosen, systems=len(SPECS))


PEOPLE: tuple[tuple[str, str, str], ...] = (
    ("Lena Vogt", "lena.vogt@nordhr.example", "HR"),
    ("Jonas Weber", "jonas.weber@nordhr.example", "HR"),
    ("Amira Haddad", "amira.haddad@nordhr.example", "Engineering"),
    ("Tomasz Nowak", "tomasz.nowak@nordhr.example", "Engineering"),
    ("Sofia Rossi", "sofia.rossi@nordhr.example", "Compliance"),
    ("Malik Brandt", "malik.brandt@nordhr.example", "Sales"),
    ("Clara Meyer", "clara.meyer@nordhr.example", "Sales"),
    ("Ines Laurent", "ines.laurent@nordhr.example", "Engineering"),
)

COMPLETED_DAYS_AGO: dict[str, tuple[int | None, ...]] = {
    "lena.vogt@nordhr.example": (40, 38, 35),
    "jonas.weber@nordhr.example": (120, None, None),
    "amira.haddad@nordhr.example": (60, 58, 20),
    "tomasz.nowak@nordhr.example": (400, 30, None),
    "sofia.rossi@nordhr.example": (15, 14, 12),
    "malik.brandt@nordhr.example": (90, 88),
    "clara.meyer@nordhr.example": (None, None),
    "ines.laurent@nordhr.example": (10, None, None),
}


async def _seed_literacy(container: Container, officer: Principal, now: datetime) -> None:
    await container.literacy.add_starter_modules(officer)
    await container.literacy.import_learners(
        officer, "\n".join(f"{name}, {email}, {group}" for name, email, group in PEOPLE)
    )
    overview = await container.literacy.overview(officer)
    modules = sorted(overview.modules, key=lambda m: m.created_at)
    for person in overview.people:
        learner = person.learner
        days = COMPLETED_DAYS_AGO.get(learner.email, ())
        applicable = [m for m in modules if m.applies_to(learner.group)]
        for module, ago in zip(applicable, days, strict=False):
            if ago is None:
                continue
            await container.literacy.record_completion(
                officer,
                learner_id=learner.id,
                module_id=module.id,
                completed_at=now - timedelta(days=ago),
                note="Completed in the onboarding session.",
            )


async def _seed_suppliers(
    container: Container, officer: Principal, systems: dict[str, SystemId]
) -> None:
    chatbot = systems["HR Policy Chatbot"]
    summarizer = systems["Internal Email Summarizer"]
    await container.suppliers.update(
        officer,
        chatbot,
        SupplierDetails(
            supplier_name="Helpwise AI GmbH",
            product="Helpwise Assistant",
            website="https://helpwise.example",
            contact_email="compliance@helpwise.example",
            contract_owner="Sofia Rossi",
        ),
        expected_version=0,
    )
    sent = await container.suppliers.send_questionnaire(
        officer, chatbot, recipient_email="compliance@helpwise.example"
    )
    await container.suppliers.answer_public(
        sent.token,
        respondent="Marta Klein, Head of Trust, Helpwise AI",
        answers={
            "ai_features": "Answers employee questions from the customer's own HR documents, "
            "and suggests the page in the handbook where the answer comes from.",
            "models": "A hosted general-purpose language model from a major provider, used "
            "through its EU data-residency API. No model is trained on customer data.",
            "classification": "We consider it limited risk: a chatbot that people talk to, "
            "with the transparency duties of Article 50.",
            "intended_purpose": "Internal HR self-service. Not for decisions about individual "
            "employees, such as pay, promotion or dismissal.",
            "customer_data": "Prompts and documents stay in the EU, are kept for 30 days for "
            "abuse monitoring, and are never used for training.",
            "transparency": "The assistant introduces itself as an AI in its first message, "
            "and every answer is labelled as AI-generated.",
            "notes": "Our trust centre has the full data processing agreement.",
        },
    )
    await container.suppliers.update(
        officer,
        summarizer,
        SupplierDetails(
            supplier_name="Brieflet Ltd",
            product="Brieflet for Teams",
            website="https://brieflet.example",
            contact_email="support@brieflet.example",
            contract_owner="Jonas Weber",
        ),
        expected_version=0,
    )
    await container.suppliers.send_questionnaire(
        officer, summarizer, recipient_email="support@brieflet.example"
    )


async def _seed_trust_page(
    container: Container, officer: Principal, systems: dict[str, SystemId]
) -> None:
    await container.trust.update(
        officer,
        TrustPageInput(
            enabled=True,
            slug="nordhr",
            headline="How NordHR uses AI",
            intro=(
                "We use AI to help our HR team and employees work faster. People make the "
                "decisions that matter, and every AI system is reviewed before we use it."
            ),
            contact_email="ai@nordhr.example",
            systems={
                str(systems["HR Policy Chatbot"]): (
                    "Answers employee questions about leave and benefits. It tells you it is an "
                    "AI and links to the policy it used."
                ),
                str(systems["Salary Fairness Analyzer"]): (
                    "Flags unexplained pay gaps for our compensation team to review. It never "
                    "changes anyone's pay on its own."
                ),
            },
        ),
        expected_version=0,
    )


async def reset_demo(container: Container, password: str | None = None) -> DemoSeedResult:
    async with container.uow(bypass=True) as uow:
        owner_user = await uow.users.get_by_email(OWNER_EMAIL)
    if owner_user is not None:
        owner = await _principal(container, owner_user)
        await container.compliance.delete_tenant(owner, DEMO_TENANT)
    return await seed_demo(container, password)
