from collections.abc import Callable
from typing import Protocol

from annexa.assessment.domain.entities import AssessmentStatus
from annexa.assessment.domain.ports import AssessmentRepository
from annexa.documents.domain.builder import (
    BUILDERS,
    AssessmentFact,
    ComplianceDocument,
    DocumentFacts,
    EvidenceFact,
    ObligationFact,
)
from annexa.evidence.application.service import EvidenceRepository
from annexa.evidence.domain.ledger import ChainVerifier
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import require
from annexa.inventory.domain.repository import SystemRepository
from annexa.rules.application.engine import evaluate_obligations
from annexa.rules.domain.models import RulePack
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import InvalidInputError, NotFoundError
from annexa.shared.domain.ids import SystemId
from annexa.shared.domain.time import Clock


class DocumentsUnitOfWork(UnitOfWork, Protocol):
    @property
    def systems(self) -> SystemRepository: ...

    @property
    def assessments(self) -> AssessmentRepository: ...

    @property
    def evidence(self) -> EvidenceRepository: ...


class DocumentService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], DocumentsUnitOfWork],
        rulepack: RulePack,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._rulepack = rulepack
        self._clock = clock

    async def generate(
        self, actor: Principal, system_id: SystemId, doc_type: str
    ) -> ComplianceDocument:
        require(actor, Permission.DOCUMENTS_READ)
        builder = BUILDERS.get(doc_type)
        if builder is None:
            raise InvalidInputError(
                f"Unknown document type. Use one of: {', '.join(sorted(BUILDERS))}."
            )
        async with self._uow_factory(actor) as uow:
            system = await uow.systems.get(system_id)
            if system is None:
                raise NotFoundError("AI system not found.")
            approved = next(
                (
                    a
                    for a in await uow.assessments.list_for_system(system_id)
                    if a.status == AssessmentStatus.APPROVED
                ),
                None,
            )
            stats = await uow.evidence.stats(system_id)
            first = await uow.evidence.first_retained(system_id)
            verifier = (
                ChainVerifier(start_sequence=first.sequence_no, start_prev_hash=first.prev_hash)
                if first is not None
                else ChainVerifier()
            )
            async for entry in uow.evidence.iterate(system_id):
                if not verifier.feed(entry):
                    break
            verification = verifier.result()

        approval = None
        if (
            approved is not None
            and approved.decided_at
            and approved.final_tier
            and approved.final_role
        ):
            approval = AssessmentFact(
                decided_at=approved.decided_at,
                risk_tier=approved.final_tier.value,
                provider_role=approved.final_role.value,
                justification=approved.screening.justification,
                decision_note=approved.decision_note or "",
                method=approved.screening.method.value,
                overridden=approved.overridden,
                rulepack_version=approved.rulepack_version,
            )
        obligations = evaluate_obligations(
            system.provider_role,
            system.risk_tier,
            self._rulepack,
            article_6_3_exempt=system.article_6_3_exempt,
        )
        facts = DocumentFacts(
            system=system,
            generated_at=self._clock.now(),
            rulepack_version=self._rulepack.version,
            obligations=tuple(
                ObligationFact(
                    id=o.id,
                    title=o.title,
                    article=o.article,
                    applies_from=o.applies_from,
                    source_url=str(o.source),
                )
                for o in obligations
            ),
            approval=approval,
            evidence=EvidenceFact(
                entries=stats.count,
                human_overrides=stats.human_overrides,
                first_recorded_at=stats.first_recorded_at,
                last_recorded_at=stats.last_recorded_at,
                ledger_valid=verification.valid,
                merkle_root=verification.merkle_root,
            ),
        )
        return builder.build(facts)
