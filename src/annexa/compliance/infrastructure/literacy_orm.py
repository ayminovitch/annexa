import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint, select, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.elements import ColumnElement

from annexa.compliance.application.literacy import (
    CompletionRepository,
    LearnerRepository,
    ModuleRepository,
)
from annexa.compliance.domain.literacy import (
    Completion,
    CompletionMethod,
    Learner,
    TrainingModule,
)
from annexa.shared.domain.exceptions import ConflictError
from annexa.shared.domain.ids import TenantId, UserId
from annexa.shared.infrastructure.database import Base, TenantScoped


class TrainingModuleModel(Base):
    __tablename__ = "literacy_modules"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    groups: Mapped[list[str]] = mapped_column(ARRAY(String(60)))
    renewal_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    revision: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean)
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column()
    updated_at: Mapped[datetime] = mapped_column()
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class LearnerModel(Base):
    __tablename__ = "literacy_learners"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254))
    group: Mapped[str] = mapped_column(String(60))
    active: Mapped[bool] = mapped_column(Boolean)
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column()


class CompletionModel(Base):
    __tablename__ = "literacy_completions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("literacy_learners.id", ondelete="CASCADE"), index=True
    )
    module_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("literacy_modules.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    completed_at: Mapped[datetime] = mapped_column()
    method: Mapped[str] = mapped_column(String(20))
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str] = mapped_column(String(500))


def _module(row: TrainingModuleModel) -> TrainingModule:
    return TrainingModule(
        id=str(row.id),
        tenant_id=TenantId(row.tenant_id),
        title=row.title,
        summary=row.summary,
        body=row.body,
        url=row.url,
        groups=tuple(row.groups),
        renewal_months=row.renewal_months,
        revision=row.revision,
        active=row.active,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
        updated_by=UserId(row.updated_by) if row.updated_by else None,
    )


def _learner(row: LearnerModel) -> Learner:
    return Learner(
        id=str(row.id),
        tenant_id=TenantId(row.tenant_id),
        name=row.name,
        email=row.email,
        group=row.group,
        active=row.active,
        token_hash=row.token_hash,
        created_at=row.created_at,
    )


def _completion(row: CompletionModel) -> Completion:
    return Completion(
        id=str(row.id),
        tenant_id=TenantId(row.tenant_id),
        learner_id=str(row.learner_id),
        module_id=str(row.module_id),
        revision=row.revision,
        completed_at=row.completed_at,
        method=CompletionMethod(row.method),
        recorded_by=UserId(row.recorded_by) if row.recorded_by else None,
        note=row.note,
    )


class SqlAlchemyModuleRepository(TenantScoped, ModuleRepository):
    async def list_all(self) -> list[TrainingModule]:
        result = await self._session.execute(
            self._scope(
                select(TrainingModuleModel).order_by(TrainingModuleModel.created_at),
                TrainingModuleModel.tenant_id,
            )
        )
        return [_module(r) for r in result.scalars()]

    async def get(self, module_id: str) -> TrainingModule | None:
        try:
            key = uuid.UUID(module_id)
        except ValueError:
            return None
        result = await self._session.execute(
            self._scope(
                select(TrainingModuleModel).where(TrainingModuleModel.id == key),
                TrainingModuleModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _module(row) if row is not None else None

    async def add(self, module: TrainingModule) -> None:
        self._session.add(
            TrainingModuleModel(
                id=uuid.UUID(module.id),
                tenant_id=module.tenant_id,
                title=module.title,
                summary=module.summary,
                body=module.body,
                url=module.url,
                groups=list(module.groups),
                renewal_months=module.renewal_months,
                revision=module.revision,
                active=module.active,
                version=module.version,
                created_at=module.created_at,
                updated_at=module.updated_at,
                updated_by=module.updated_by,
            )
        )
        await self._session.flush()

    async def save(self, module: TrainingModule) -> None:
        result = await self._session.execute(
            self._scope(
                update(TrainingModuleModel)
                .where(
                    TrainingModuleModel.id == uuid.UUID(module.id),
                    TrainingModuleModel.version == module.version - 1,
                )
                .values(
                    title=module.title,
                    summary=module.summary,
                    body=module.body,
                    url=module.url,
                    groups=list(module.groups),
                    renewal_months=module.renewal_months,
                    revision=module.revision,
                    active=module.active,
                    version=module.version,
                    updated_at=module.updated_at,
                    updated_by=module.updated_by,
                )
                .returning(TrainingModuleModel.id),
                TrainingModuleModel.tenant_id,
            )
        )
        if result.scalar_one_or_none() is None:
            raise ConflictError("Someone else changed this module. Reload and try again.")


class SqlAlchemyLearnerRepository(TenantScoped, LearnerRepository):
    async def list_all(self) -> list[Learner]:
        result = await self._session.execute(
            self._scope(select(LearnerModel), LearnerModel.tenant_id)
        )
        return [_learner(r) for r in result.scalars()]

    async def _one(self, condition: ColumnElement[bool]) -> Learner | None:
        result = await self._session.execute(
            self._scope(select(LearnerModel).where(condition), LearnerModel.tenant_id)
        )
        row = result.scalar_one_or_none()
        return _learner(row) if row is not None else None

    async def get(self, learner_id: str) -> Learner | None:
        try:
            key = uuid.UUID(learner_id)
        except ValueError:
            return None
        return await self._one(LearnerModel.id == key)

    async def get_by_email(self, email: str) -> Learner | None:
        return await self._one(LearnerModel.email == email)

    async def get_by_token_hash(self, token_hash: str) -> Learner | None:
        return await self._one(LearnerModel.token_hash == token_hash)

    async def add(self, learner: Learner) -> None:
        self._session.add(
            LearnerModel(
                id=uuid.UUID(learner.id),
                tenant_id=learner.tenant_id,
                name=learner.name,
                email=learner.email,
                group=learner.group,
                active=learner.active,
                token_hash=learner.token_hash,
                created_at=learner.created_at,
            )
        )
        await self._session.flush()

    async def save(self, learner: Learner) -> None:
        await self._session.execute(
            self._scope(
                update(LearnerModel)
                .where(LearnerModel.id == uuid.UUID(learner.id))
                .values(
                    name=learner.name,
                    group=learner.group,
                    active=learner.active,
                    token_hash=learner.token_hash,
                ),
                LearnerModel.tenant_id,
            )
        )


class SqlAlchemyCompletionRepository(TenantScoped, CompletionRepository):
    async def add(self, completion: Completion) -> None:
        self._session.add(
            CompletionModel(
                id=uuid.UUID(completion.id),
                tenant_id=completion.tenant_id,
                learner_id=uuid.UUID(completion.learner_id),
                module_id=uuid.UUID(completion.module_id),
                revision=completion.revision,
                completed_at=completion.completed_at,
                method=completion.method.value,
                recorded_by=completion.recorded_by,
                note=completion.note,
            )
        )
        await self._session.flush()

    async def list_all(self) -> list[Completion]:
        result = await self._session.execute(
            self._scope(select(CompletionModel), CompletionModel.tenant_id)
        )
        return [_completion(r) for r in result.scalars()]

    async def list_for(self, learner_id: str) -> list[Completion]:
        result = await self._session.execute(
            self._scope(
                select(CompletionModel).where(CompletionModel.learner_id == uuid.UUID(learner_id)),
                CompletionModel.tenant_id,
            )
        )
        return [_completion(r) for r in result.scalars()]
