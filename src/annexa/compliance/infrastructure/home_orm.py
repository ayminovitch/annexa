import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column

from annexa.compliance.application.home import TaskRepository, TaskState
from annexa.shared.domain.ids import UserId
from annexa.shared.infrastructure.database import Base, TenantScoped


class TaskSnoozeModel(Base):
    __tablename__ = "task_snoozes"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    task_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TaskStateModel(Base):
    __tablename__ = "task_states"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    task_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SqlAlchemyTaskRepository(TenantScoped, TaskRepository):
    async def snoozed(self, user_id: UserId, now: datetime) -> set[str]:
        rows = await self._session.scalars(
            self._scope(
                select(TaskSnoozeModel.task_key).where(
                    TaskSnoozeModel.user_id == user_id, TaskSnoozeModel.until > now
                ),
                TaskSnoozeModel.tenant_id,
            )
        )
        return set(rows)

    async def snooze(self, user_id: UserId, key: str, until: datetime) -> None:
        stmt = insert(TaskSnoozeModel).values(
            tenant_id=self._tenant, user_id=user_id, task_key=key, until=until
        )
        await self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=[
                    TaskSnoozeModel.tenant_id,
                    TaskSnoozeModel.user_id,
                    TaskSnoozeModel.task_key,
                ],
                set_={"until": until},
            )
        )

    async def states(self) -> dict[str, TaskState]:
        rows = await self._session.scalars(
            self._scope(select(TaskStateModel), TaskStateModel.tenant_id)
        )
        return {
            r.task_key: TaskState(
                key=r.task_key,
                assignee_id=UserId(r.assignee_id) if r.assignee_id else None,
                assigned_by=UserId(r.assigned_by) if r.assigned_by else None,
                done_at=r.done_at,
            )
            for r in rows
        }

    async def assign(
        self, key: str, assignee_id: UserId, assigned_by: UserId, at: datetime
    ) -> None:
        stmt = insert(TaskStateModel).values(
            tenant_id=self._tenant,
            task_key=key,
            assignee_id=assignee_id,
            assigned_by=assigned_by,
            assigned_at=at,
        )
        await self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=[TaskStateModel.tenant_id, TaskStateModel.task_key],
                set_={"assignee_id": assignee_id, "assigned_by": assigned_by, "assigned_at": at},
            )
        )
        await self._session.execute(
            self._scope(
                delete(TaskSnoozeModel).where(TaskSnoozeModel.task_key == key),
                TaskSnoozeModel.tenant_id,
            )
        )

    async def mark_done(self, key: str, by: UserId, at: datetime) -> None:
        stmt = insert(TaskStateModel).values(
            tenant_id=self._tenant, task_key=key, done_by=by, done_at=at
        )
        await self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=[TaskStateModel.tenant_id, TaskStateModel.task_key],
                set_={"done_by": by, "done_at": at},
            )
        )
