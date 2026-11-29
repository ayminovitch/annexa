import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

import structlog

from annexa.compliance.application.incidents import IncidentRepository
from annexa.compliance.application.literacy import (
    CompletionRepository,
    LearnerRepository,
    ModuleRepository,
    literacy_summary,
)
from annexa.compliance.application.suppliers import QuestionnaireRepository, SupplierRepository
from annexa.compliance.application.transparency import TransparencyRepository
from annexa.compliance.domain.due_diligence import (
    Deadline,
    DraftAnswer,
    OrgFacts,
    draft_answer,
    parse_questions,
)
from annexa.compliance.domain.incidents import IncidentStatus
from annexa.compliance.domain.suppliers import missing_answers
from annexa.compliance.domain.transparency import FindingStatus, assess_article_50
from annexa.compliance.domain.trust import TrustPage
from annexa.evidence.application.service import EvidenceRepository
from annexa.identity.application.ports import TenantRepository
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import ProviderRole, SystemState
from annexa.rules.application.engine import evaluate_obligations
from annexa.rules.domain.models import RulePack
from annexa.shared.application.audit import AuditEvent, AuditLog
from annexa.shared.application.llm import LLMProvider
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import ConflictError
from annexa.shared.domain.ids import TenantId
from annexa.shared.domain.time import Clock

logger = structlog.get_logger()
_DECIDED = {SystemState.APPROVED, SystemState.STALE}
_LIST_LIMIT = 1000
RECENT_EVIDENCE = timedelta(days=30)

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "answer": {"type": "string"},
                    "needs_input": {"type": "boolean"},
                },
                "required": ["index", "answer", "needs_input"],
            },
        }
    },
    "required": ["answers"],
}

ANSWER_SYSTEM = (
    "You draft answers to an enterprise customer's AI due-diligence questionnaire on behalf of "
    "the organisation described in the facts. Use only the facts and the reference drafts. "
    "Never invent certifications, policies, people, numbers or dates. Where the facts do not "
    "answer a question, write what is known and add [Add details] with what the organisation "
    "must fill in, and set needs_input to true. Write in the first person plural, in plain "
    "English, in at most 120 words per answer. Return one answer per question index."
)


class TrustRepository(Protocol):
    async def get(self) -> TrustPage | None: ...

    async def get_by_slug(self, slug: str) -> TrustPage | None: ...

    async def save(self, page: TrustPage) -> None: ...


class TrustUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def trust(self) -> TrustRepository: ...

    @property
    def suppliers(self) -> SupplierRepository: ...

    @property
    def questionnaires(self) -> QuestionnaireRepository: ...

    @property
    def transparency(self) -> TransparencyRepository: ...

    @property
    def evidence(self) -> EvidenceRepository: ...

    @property
    def literacy_modules(self) -> ModuleRepository: ...

    @property
    def learners(self) -> LearnerRepository: ...

    @property
    def completions(self) -> CompletionRepository: ...

    @property
    def tenants(self) -> TenantRepository: ...

    @property
    def audit(self) -> AuditLog: ...

    @property
    def incidents(self) -> IncidentRepository: ...


@dataclass(frozen=True, kw_only=True)
class Candidate:
    system: AISystem
    published: bool
    summary: str
    publishable: bool


@dataclass(frozen=True, kw_only=True)
class TrustSettings:
    page: TrustPage
    organisation: str
    candidates: list[Candidate]


@dataclass(frozen=True, kw_only=True)
class PublicSystem:
    name: str
    summary: str
    tier: str
    tier_key: str
    role: ProviderRole
    supplier: str | None
    transparency_covered: bool


@dataclass(frozen=True, kw_only=True)
class PublicTrustPage:
    organisation: str
    slug: str
    headline: str
    intro: str
    contact_email: str | None
    updated_at: datetime | None
    systems: list[PublicSystem]
    four_eyes: bool
    signed_evidence: bool
    rulepack_version: str
    literacy: bool


@dataclass(frozen=True, kw_only=True)
class TrustPageInput:
    enabled: bool
    slug: str
    headline: str
    intro: str
    contact_email: str | None
    systems: Mapping[str, str]


@dataclass(frozen=True, kw_only=True)
class DraftSet:
    answers: list[DraftAnswer]
    mode: str


class TrustService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], TrustUnitOfWork],
        public_uow: Callable[[TenantId | None], TrustUnitOfWork],
        clock: Clock,
        rulepack: RulePack,
        llm: LLMProvider | None,
        *,
        four_eyes: bool,
        tier_labels: Mapping[str, str],
    ) -> None:
        self._uow_factory = uow_factory
        self._public_uow = public_uow
        self._clock = clock
        self._rulepack = rulepack
        self._llm = llm
        self._four_eyes = four_eyes
        self._tier_labels = tier_labels

    async def settings(self, actor: Principal) -> TrustSettings:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            page = await uow.trust.get() or TrustPage(tenant_id=actor.tenant_id)
            tenant = await uow.tenants.get(actor.tenant_id)
            systems = await self._active(uow)
        candidates = [
            Candidate(
                system=s,
                published=str(s.id) in page.systems,
                summary=page.systems.get(str(s.id), ""),
                publishable=s.state in _DECIDED,
            )
            for s in systems
        ]
        return TrustSettings(
            page=page, organisation=tenant.name if tenant else "", candidates=candidates
        )

    async def update(
        self, actor: Principal, data: TrustPageInput, *, expected_version: int
    ) -> TrustPage:
        require(actor, Permission.SYSTEMS_APPROVE)
        async with self._uow_factory(actor) as uow:
            current = await uow.trust.get() or TrustPage(tenant_id=actor.tenant_id)
            if current.version != expected_version:
                raise ConflictError(
                    "Someone else changed the trust page. Reload the page and try again."
                )
            known = {str(s.id) for s in await self._active(uow) if s.state in _DECIDED}
            updated = current.revise(
                by=actor.user_id,
                at=self._clock.now(),
                enabled=data.enabled,
                slug=data.slug,
                headline=data.headline,
                intro=data.intro,
                contact_email=data.contact_email,
                systems={k: v for k, v in data.systems.items() if k in known},
            )
            await uow.trust.save(updated)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="trust_page.updated",
                    target_type="trust_page",
                    target_id=updated.slug,
                    details={
                        "enabled": updated.enabled,
                        "systems": len(updated.systems),
                        "version": updated.version,
                    },
                )
            )
            await uow.commit()
        return updated

    async def public(self, slug: str) -> PublicTrustPage | None:
        if not slug or len(slug) > 48:
            return None
        async with self._public_uow(None) as lookup:
            found = await lookup.trust.get_by_slug(slug.lower())
        if found is None or not found.enabled:
            return None
        async with self._public_uow(found.tenant_id) as uow:
            page = await uow.trust.get()
            if page is None or not page.enabled:
                return None
            tenant = await uow.tenants.get(page.tenant_id)
            systems = [s for s in await self._active(uow) if s.state in _DECIDED]
            published = [s for s in systems if str(s.id) in page.systems]
            evidence = await uow.evidence.last_recorded([s.id for s in published])
            literacy = await literacy_summary(uow, self._clock.now())
            items = []
            for system in published:
                record = await uow.suppliers.get(system.id)
                profile = await uow.transparency.get(system.id)
                covered = profile is not None and not any(
                    f.status == FindingStatus.GAP for f in assess_article_50(profile)
                )
                items.append(
                    PublicSystem(
                        name=system.name,
                        summary=page.systems.get(str(system.id), ""),
                        tier=self._tier_labels.get(system.risk_tier.value, system.risk_tier.value),
                        tier_key=system.risk_tier.value,
                        role=system.provider_role,
                        supplier=record.supplier_name if record and record.version else None,
                        transparency_covered=covered,
                    )
                )
        return PublicTrustPage(
            organisation=tenant.name if tenant else "",
            slug=page.slug,
            headline=page.headline,
            intro=page.intro,
            contact_email=page.contact_email,
            updated_at=page.updated_at,
            systems=sorted(items, key=lambda i: i.name.lower()),
            four_eyes=self._four_eyes,
            signed_evidence=bool(evidence),
            rulepack_version=self._rulepack.version,
            literacy=bool(literacy.modules and literacy.people),
        )

    async def facts(self, actor: Principal) -> OrgFacts:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            tenant = await uow.tenants.get(actor.tenant_id)
            systems = await self._active(uow)
            decided = [s for s in systems if s.state in _DECIDED]
            records = {r.system_id: r for r in await uow.suppliers.list_all() if r.version}
            latest = await uow.questionnaires.latest_by_system()
            evidence = await uow.evidence.last_recorded([s.id for s in systems])
            now = self._clock.now()
            literacy = await literacy_summary(uow, now)
            open_incidents = await uow.incidents.list_all(status=IncidentStatus.OPEN)
            page = await uow.trust.get()
            assessed = 0
            with_gaps = 0
            for system in systems:
                profile = await uow.transparency.get(system.id)
                if profile is None:
                    continue
                assessed += 1
                if any(f.status == FindingStatus.GAP for f in assess_article_50(profile)):
                    with_gaps += 1
        bought = [s for s in systems if s.id in records]
        answered = [s for s in bought if s.id in latest and latest[s.id].answered_at is not None]
        by_tier: dict[str, int] = {}
        for system in decided:
            label = self._tier_labels.get(system.risk_tier.value, system.risk_tier.value)
            by_tier[label] = by_tier.get(label, 0) + 1
        return OrgFacts(
            organisation=tenant.name if tenant else "Our organisation",
            systems_total=len(systems),
            approved=len(decided),
            in_review=sum(1 for s in systems if s.state == SystemState.IN_REVIEW),
            built=len(systems) - len(bought),
            bought=len(bought),
            by_tier=by_tier,
            four_eyes=self._four_eyes,
            rulepack_version=self._rulepack.version,
            transparency_assessed=assessed,
            transparency_with_gaps=with_gaps,
            suppliers_answered=len(answered),
            suppliers_with_missing=sum(
                1
                for s in answered
                if missing_answers(
                    s.risk_tier.value if s.state in _DECIDED else None, latest[s.id].answers
                )
            ),
            systems_with_evidence=len(evidence),
            deadlines=self._deadlines(decided),
            literacy_modules=literacy.modules,
            literacy_people=literacy.people,
            literacy_percent=literacy.percent,
            systems_with_recent_evidence=sum(
                1
                for s in systems
                if s.id not in records
                and s.id in evidence
                and evidence[s.id] >= now - RECENT_EVIDENCE
            ),
            incidents_open=len(open_incidents),
            incidents_overdue=sum(1 for i in open_incidents if i.is_overdue(now)),
            trust_page_published=bool(page and page.enabled),
        )

    async def draft_answers(self, actor: Principal, text: str) -> DraftSet:
        require(actor, Permission.SYSTEMS_READ)
        questions = parse_questions(text)
        facts = await self.facts(actor)
        drafts = [draft_answer(q, facts) for q in questions]
        mode = "rules"
        if self._llm is not None:
            improved = await self._improve(self._llm, questions, drafts, facts)
            if improved is not None:
                drafts, mode = improved, "llm"
        async with self._uow_factory(actor) as uow:
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="trust.questionnaire_drafted",
                    target_type="trust_page",
                    target_id=str(actor.tenant_id),
                    details={"questions": len(questions), "mode": mode},
                )
            )
            await uow.commit()
        return DraftSet(answers=drafts, mode=mode)

    async def _improve(
        self,
        llm: LLMProvider,
        questions: list[str],
        drafts: list[DraftAnswer],
        facts: OrgFacts,
    ) -> list[DraftAnswer] | None:
        payload = {
            "facts": {
                "organisation": facts.organisation,
                "systems_in_register": facts.systems_total,
                "approved_classifications_by_tier": facts.by_tier,
                "built_in_house": facts.built,
                "bought_from_suppliers": facts.bought,
                "two_person_approval": facts.four_eyes,
                "rule_pack_version": facts.rulepack_version,
                "article_50_assessed": facts.transparency_assessed,
                "article_50_with_gaps": facts.transparency_with_gaps,
                "suppliers_answered_questionnaire": facts.suppliers_answered,
                "systems_with_signed_evidence_ledger": facts.systems_with_evidence,
                "upcoming_deadlines": [
                    {"date": d.applies_from.isoformat(), "duty": d.title, "article": d.article}
                    for d in facts.deadlines
                ],
            },
            "questions": [
                {"index": i, "question": q, "reference_draft": d.answer}
                for i, (q, d) in enumerate(zip(questions, drafts, strict=True))
            ],
        }
        try:
            raw = await llm.generate_json(
                json.dumps(payload), schema=ANSWER_SCHEMA, system=ANSWER_SYSTEM
            )
            by_index = {int(a["index"]): a for a in raw["answers"]}
            return [
                DraftAnswer(
                    question=d.question,
                    topic=d.topic,
                    answer=str(by_index[i]["answer"]).strip() or d.answer,
                    needs_input=bool(by_index[i]["needs_input"]) or d.needs_input,
                    basis=d.basis,
                )
                if i in by_index
                else d
                for i, d in enumerate(drafts)
            ]
        except Exception as exc:
            logger.warning(
                "questionnaire_drafting_failed", provider=llm.name, error=type(exc).__name__
            )
            return None

    def _deadlines(self, decided: list[AISystem]) -> list[Deadline]:
        today = self._clock.now().date()
        seen: dict[str, Deadline] = {}
        for system in decided:
            for o in evaluate_obligations(
                system.provider_role,
                system.risk_tier,
                self._rulepack,
                article_6_3_exempt=system.article_6_3_exempt,
            ):
                if o.applies_from > today and o.id not in seen:
                    seen[o.id] = Deadline(
                        applies_from=o.applies_from, title=o.title, article=o.article
                    )
        return sorted(seen.values(), key=lambda d: d.applies_from)[:3]

    async def _active(self, uow: TrustUnitOfWork) -> list[AISystem]:
        systems = await uow.systems.list_all(limit=_LIST_LIMIT, offset=0)
        return [s for s in systems if s.state != SystemState.RETIRED]
