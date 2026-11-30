import secrets
from dataclasses import dataclass
from datetime import timedelta

from annexa.compliance.application.transparency import TransparencyAnswers
from annexa.compliance.domain.incidents import IncidentSeverity
from annexa.drift.application.service import CiEvent, CiEventKind
from annexa.drift.domain.bom import BomComponent, BomSnapshot
from annexa.entrypoints.di import Container
from annexa.evidence.application.service import IngestEvidenceCommand
from annexa.identity.domain.entities import Principal, Role, User
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier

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

    for spec in SPECS:
        system = await container.register.create_system(
            owner, name=spec.name, description=spec.description, repository=spec.repository
        )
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
    await container.evidence.create_checkpoints()
    return DemoSeedResult(tenant_id=str(tenant_id), password=chosen, systems=len(SPECS))


async def reset_demo(container: Container, password: str | None = None) -> DemoSeedResult:
    async with container.uow(bypass=True) as uow:
        owner_user = await uow.users.get_by_email(OWNER_EMAIL)
    if owner_user is not None:
        owner = await _principal(container, owner_user)
        await container.compliance.delete_tenant(owner, DEMO_TENANT)
    return await seed_demo(container, password)
