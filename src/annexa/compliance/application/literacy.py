from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from annexa.compliance.domain.literacy import (
    STARTER_MODULES,
    Completion,
    CompletionMethod,
    Learner,
    LearnerProgress,
    LearnerStatus,
    TrainingModule,
    clean_group,
    parse_learners,
    progress,
)
from annexa.identity.application.ports import TenantRepository
from annexa.identity.application.security import hash_token, new_opaque_token
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import actor_of, require
from annexa.shared.application.audit import AuditEvent, AuditLog
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.actor import Actor
from annexa.shared.domain.exceptions import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from annexa.shared.domain.ids import TenantId, generate_uuid
from annexa.shared.domain.time import Clock


class ModuleRepository(Protocol):
    async def list_all(self) -> list[TrainingModule]: ...

    async def get(self, module_id: str) -> TrainingModule | None: ...

    async def add(self, module: TrainingModule) -> None: ...

    async def save(self, module: TrainingModule) -> None: ...


class LearnerRepository(Protocol):
    async def list_all(self) -> list[Learner]: ...

    async def get(self, learner_id: str) -> Learner | None: ...

    async def get_by_email(self, email: str) -> Learner | None: ...

    async def get_by_token_hash(self, token_hash: str) -> Learner | None: ...

    async def add(self, learner: Learner) -> None: ...

    async def save(self, learner: Learner) -> None: ...


class CompletionRepository(Protocol):
    async def add(self, completion: Completion) -> None: ...

    async def list_all(self) -> list[Completion]: ...

    async def list_for(self, learner_id: str) -> list[Completion]: ...


class LiteracyUnitOfWork(UnitOfWork, Protocol):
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


@dataclass(frozen=True, kw_only=True)
class ModuleInput:
    title: str
    summary: str = ""
    body: str = ""
    url: str | None = None
    groups: tuple[str, ...] = ()
    renewal_months: int | None = 12
    active: bool = True


@dataclass(frozen=True, kw_only=True)
class ModuleCoverage:
    module: TrainingModule
    required: int
    done: int


@dataclass(frozen=True, kw_only=True)
class LiteracyOverview:
    modules: list[TrainingModule]
    people: list[LearnerProgress]
    coverage: list[ModuleCoverage]
    groups: list[str]

    @property
    def active_people(self) -> list[LearnerProgress]:
        return [p for p in self.people if p.learner.active]

    @property
    def complete(self) -> int:
        return sum(1 for p in self.active_people if p.items and p.complete)

    @property
    def percent(self) -> int | None:
        counted = [p for p in self.active_people if p.items]
        if not counted:
            return None
        return round(100 * sum(1 for p in counted if p.complete) / len(counted))


@dataclass(frozen=True, kw_only=True)
class IssuedLink:
    learner: Learner
    token: str


@dataclass(frozen=True, kw_only=True)
class LearnerPage:
    organisation: str
    progress: LearnerProgress


@dataclass(frozen=True, kw_only=True)
class ImportResult:
    added: int
    updated: int


class LiteracyService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], LiteracyUnitOfWork],
        public_uow: Callable[[TenantId | None], LiteracyUnitOfWork],
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._public_uow = public_uow
        self._clock = clock

    async def overview(self, actor: Principal) -> LiteracyOverview:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            modules = await uow.literacy_modules.list_all()
            learners = await uow.learners.list_all()
            completions = await uow.completions.list_all()
        return self._overview(modules, learners, completions)

    async def add_starter_modules(self, actor: Principal) -> int:
        self._require_manager(actor)
        now = self._clock.now()
        added = 0
        async with self._uow_factory(actor) as uow:
            existing = {m.title.lower() for m in await uow.literacy_modules.list_all()}
            for spec in STARTER_MODULES:
                if spec["title"].lower() in existing:
                    continue
                await uow.literacy_modules.add(
                    TrainingModule(
                        id=str(generate_uuid()),
                        tenant_id=actor.tenant_id,
                        title=spec["title"],
                        summary=spec["summary"],
                        body=spec["body"],
                        groups=tuple(spec["groups"]),
                        created_at=now,
                        updated_at=now,
                        updated_by=actor.user_id,
                    )
                )
                added += 1
            await self._audit(uow, actor, "literacy.starter_modules_added", "", {"added": added})
            await uow.commit()
        return added

    async def create_module(self, actor: Principal, data: ModuleInput) -> TrainingModule:
        self._require_manager(actor)
        now = self._clock.now()
        module = TrainingModule(
            id=str(generate_uuid()),
            tenant_id=actor.tenant_id,
            title=data.title.strip(),
            summary=data.summary.strip(),
            body=data.body.strip(),
            url=(data.url or "").strip() or None,
            groups=tuple(sorted({g for g in (clean_group(x) for x in data.groups) if g})),
            renewal_months=data.renewal_months,
            active=data.active,
            created_at=now,
            updated_at=now,
            updated_by=actor.user_id,
        )
        async with self._uow_factory(actor) as uow:
            await uow.literacy_modules.add(module)
            await self._audit(
                uow, actor, "literacy.module_created", module.id, {"title": module.title}
            )
            await uow.commit()
        return module

    async def update_module(
        self,
        actor: Principal,
        module_id: str,
        data: ModuleInput,
        *,
        expected_version: int,
        retrain: bool = False,
    ) -> TrainingModule:
        self._require_manager(actor)
        async with self._uow_factory(actor) as uow:
            current = await uow.literacy_modules.get(module_id)
            if current is None:
                raise NotFoundError("Training module not found.")
            if current.version != expected_version:
                raise ConflictError("Someone else changed this module. Reload and try again.")
            updated = current.revise(
                by=actor.user_id,
                at=self._clock.now(),
                retrain=retrain,
                title=data.title,
                summary=data.summary,
                body=data.body,
                url=data.url,
                groups=data.groups,
                renewal_months=data.renewal_months,
                active=data.active,
            )
            await uow.literacy_modules.save(updated)
            await self._audit(
                uow,
                actor,
                "literacy.module_updated",
                module_id,
                {"revision": updated.revision, "active": updated.active, "retrain": retrain},
            )
            await uow.commit()
        return updated

    async def add_learner(
        self, actor: Principal, *, name: str, email: str, group: str = ""
    ) -> Learner:
        result = await self.import_learners(actor, f"{name}, {email}, {group}")
        if not result.added and not result.updated:
            raise InvalidInputError("Nothing to add.")
        async with self._uow_factory(actor) as uow:
            learner = await uow.learners.get_by_email(email.strip().lower())
        if learner is None:
            raise NotFoundError("Person not found.")
        return learner

    async def import_learners(self, actor: Principal, text: str) -> ImportResult:
        self._require_manager(actor)
        rows = parse_learners(text)
        now = self._clock.now()
        added = updated = 0
        async with self._uow_factory(actor) as uow:
            for name, email, group in rows:
                existing = await uow.learners.get_by_email(email)
                if existing is None:
                    await uow.learners.add(
                        Learner(
                            id=str(generate_uuid()),
                            tenant_id=actor.tenant_id,
                            name=name,
                            email=email,
                            group=group,
                            created_at=now,
                        )
                    )
                    added += 1
                else:
                    existing.name = " ".join(name.split()) or existing.name
                    existing.group = group or existing.group
                    existing.active = True
                    await uow.learners.save(existing)
                    updated += 1
            await self._audit(
                uow, actor, "literacy.people_imported", "", {"added": added, "updated": updated}
            )
            await uow.commit()
        return ImportResult(added=added, updated=updated)

    async def set_learner_active(self, actor: Principal, learner_id: str, active: bool) -> None:
        self._require_manager(actor)
        async with self._uow_factory(actor) as uow:
            learner = await uow.learners.get(learner_id)
            if learner is None:
                raise NotFoundError("Person not found.")
            learner.active = active
            if not active:
                learner.token_hash = None
            await uow.learners.save(learner)
            await self._audit(uow, actor, "literacy.person_updated", learner_id, {"active": active})
            await uow.commit()

    async def issue_links(
        self, actor: Principal, learner_ids: list[str] | None = None
    ) -> list[IssuedLink]:
        self._require_manager(actor)
        issued: list[IssuedLink] = []
        async with self._uow_factory(actor) as uow:
            learners = await uow.learners.list_all()
            chosen = [
                person
                for person in learners
                if person.active and (learner_ids is None or person.id in set(learner_ids))
            ]
            if learner_ids is not None and len(chosen) != len(set(learner_ids)):
                raise NotFoundError("Person not found.")
            for learner in chosen:
                token = new_opaque_token()
                learner.token_hash = hash_token(token)
                await uow.learners.save(learner)
                issued.append(IssuedLink(learner=learner, token=token))
            await self._audit(uow, actor, "literacy.links_issued", "", {"people": len(issued)})
            await uow.commit()
        return issued

    async def record_completion(
        self,
        actor: Principal,
        *,
        learner_id: str,
        module_id: str,
        completed_at: datetime,
        note: str = "",
    ) -> Completion:
        self._require_manager(actor)
        if completed_at > self._clock.now():
            raise InvalidInputError("The completion date can't be in the future.")
        if len(note) > 500:
            raise InvalidInputError("Keep the note under 500 characters.")
        async with self._uow_factory(actor) as uow:
            learner = await uow.learners.get(learner_id)
            module = await uow.literacy_modules.get(module_id)
            if learner is None or module is None:
                raise NotFoundError("Person or module not found.")
            completion = Completion(
                id=str(generate_uuid()),
                tenant_id=actor.tenant_id,
                learner_id=learner.id,
                module_id=module.id,
                revision=module.revision,
                completed_at=completed_at,
                method=CompletionMethod.RECORDED,
                recorded_by=actor.user_id,
                note=note.strip(),
            )
            await uow.completions.add(completion)
            await self._audit(
                uow,
                actor,
                "literacy.completion_recorded",
                learner.id,
                {"module": module.title, "completed_at": completed_at.isoformat()},
            )
            await uow.commit()
        return completion

    async def learner_page(self, token: str) -> LearnerPage:
        learner = await self._find(token)
        async with self._public_uow(learner.tenant_id) as uow:
            return await self._learner_page(uow, learner)

    async def attest(self, token: str, module_id: str) -> LearnerPage:
        found = await self._find(token)
        now = self._clock.now()
        async with self._public_uow(found.tenant_id) as uow:
            learner = await uow.learners.get(found.id)
            module = await uow.literacy_modules.get(module_id)
            if learner is None or module is None or not module.applies_to(learner.group):
                raise NotFoundError("This training isn't assigned to you.")
            await uow.completions.add(
                Completion(
                    id=str(generate_uuid()),
                    tenant_id=learner.tenant_id,
                    learner_id=learner.id,
                    module_id=module.id,
                    revision=module.revision,
                    completed_at=now,
                    method=CompletionMethod.SELF_ATTESTED,
                )
            )
            await uow.audit.record(
                AuditEvent(
                    tenant_id=learner.tenant_id,
                    actor=Actor(kind="learner", id=learner.id),
                    action="literacy.module_completed",
                    target_type="training_module",
                    target_id=module.id,
                    details={"revision": module.revision},
                )
            )
            page = await self._learner_page(uow, learner)
            await uow.commit()
        return page

    async def completion_rows(self, actor: Principal) -> list[dict[str, Any]]:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory(actor) as uow:
            modules = {m.id: m for m in await uow.literacy_modules.list_all()}
            learners = {person.id: person for person in await uow.learners.list_all()}
            completions = await uow.completions.list_all()
        rows = []
        for c in sorted(completions, key=lambda c: c.completed_at):
            learner, module = learners.get(c.learner_id), modules.get(c.module_id)
            if learner is None or module is None:
                continue
            rows.append(
                {
                    "name": learner.name,
                    "email": learner.email,
                    "group": learner.group,
                    "module": module.title,
                    "revision": c.revision,
                    "completed_at": c.completed_at.isoformat(),
                    "method": c.method.value,
                    "note": c.note,
                }
            )
        return rows

    async def _learner_page(self, uow: LiteracyUnitOfWork, learner: Learner) -> LearnerPage:
        modules = await uow.literacy_modules.list_all()
        completions = await uow.completions.list_for(learner.id)
        tenant = await uow.tenants.get(learner.tenant_id)
        return LearnerPage(
            organisation=tenant.name if tenant else "",
            progress=progress(learner, modules, completions, self._clock.now()),
        )

    async def _find(self, token: str) -> Learner:
        if not token or len(token) > 200:
            raise NotFoundError("This training link is not valid.")
        async with self._public_uow(None) as uow:
            learner = await uow.learners.get_by_token_hash(hash_token(token))
        if learner is None or not learner.active:
            raise NotFoundError("This training link is not valid.")
        return learner

    def _overview(
        self,
        modules: list[TrainingModule],
        learners: list[Learner],
        completions: list[Completion],
    ) -> LiteracyOverview:
        now = self._clock.now()
        people = [progress(person, modules, completions, now) for person in learners]
        active = [p for p in people if p.learner.active]
        coverage = []
        for module in modules:
            required = [i for p in active for i in p.items if i.module.id == module.id]
            coverage.append(
                ModuleCoverage(
                    module=module,
                    required=len(required),
                    done=sum(1 for i in required if i.status == LearnerStatus.DONE),
                )
            )
        groups = sorted(
            {person.group for person in learners if person.group}
            | {g for m in modules for g in m.groups}
        )
        return LiteracyOverview(
            modules=modules,
            people=sorted(people, key=lambda p: (not p.learner.active, p.learner.name.lower())),
            coverage=coverage,
            groups=groups,
        )

    def _require_manager(self, actor: Principal) -> None:
        if not (actor.can(Permission.USERS_MANAGE) or actor.can(Permission.SYSTEMS_APPROVE)):
            raise PermissionDeniedError(
                "Only owners, admins and compliance officers can manage AI literacy training."
            )

    async def _audit(
        self,
        uow: LiteracyUnitOfWork,
        actor: Principal,
        action: str,
        target: str,
        details: dict[str, Any],
    ) -> None:
        await uow.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor_of(actor),
                action=action,
                target_type="literacy",
                target_id=target or str(actor.tenant_id),
                details=details,
            )
        )


@dataclass(frozen=True, kw_only=True)
class LiteracySummary:
    modules: int
    people: int
    percent: int | None


class _LiteracyReader(Protocol):
    @property
    def literacy_modules(self) -> ModuleRepository: ...

    @property
    def learners(self) -> LearnerRepository: ...

    @property
    def completions(self) -> CompletionRepository: ...


async def literacy_summary(uow: _LiteracyReader, now: datetime) -> LiteracySummary:
    modules = [m for m in await uow.literacy_modules.list_all() if m.active]
    learners = [person for person in await uow.learners.list_all() if person.active]
    completions = await uow.completions.list_all()
    assigned = [progress(person, modules, completions, now) for person in learners]
    assigned = [p for p in assigned if p.items]
    percent = (
        round(100 * sum(1 for p in assigned if p.complete) / len(assigned)) if assigned else None
    )
    return LiteracySummary(modules=len(modules), people=len(assigned), percent=percent)
