import uuid
from datetime import datetime
from pathlib import Path

import httpx
import yaml
from sqlalchemy import DateTime, String, Text, select
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.regulation.application.watch import PageFetcher, WatchFetchError, WatchRepository
from annexa.regulation.domain.watch import RegulationChange, Snapshot, WatchSource
from annexa.regulation.infrastructure.eurlex import CHALLENGE_MARKERS, HEADERS
from annexa.shared.infrastructure.database import Base

MAX_PAGE_BYTES = 5 * 1024 * 1024


class WatchSnapshotModel(Base):
    __tablename__ = "regulation_watch_snapshots"

    source_key: Mapped[str] = mapped_column(String(60), primary_key=True)
    url: Mapped[str] = mapped_column(String(500))
    content_hash: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class WatchChangeModel(Base):
    __tablename__ = "regulation_watch_changes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    source_key: Mapped[str] = mapped_column(String(60))
    source_name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(500))
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    added: Mapped[list[str]] = mapped_column(ARRAY(Text))
    removed: Mapped[list[str]] = mapped_column(ARRAY(Text))


class SqlAlchemyWatchRepository(WatchRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, source_key: str) -> Snapshot | None:
        row = await self._session.get(WatchSnapshotModel, source_key)
        return _snapshot(row) if row is not None else None

    async def save(self, snapshot: Snapshot) -> None:
        values = {
            "source_key": snapshot.source_key,
            "url": snapshot.url,
            "content_hash": snapshot.content_hash,
            "text": snapshot.text,
            "checked_at": snapshot.checked_at,
            "changed_at": snapshot.changed_at,
            "last_error": snapshot.last_error,
        }
        stmt = insert(WatchSnapshotModel).values(**values)
        await self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=[WatchSnapshotModel.source_key],
                set_={k: v for k, v in values.items() if k != "source_key"},
            )
        )

    async def add_change(self, change: RegulationChange) -> None:
        self._session.add(
            WatchChangeModel(
                id=uuid.UUID(change.id),
                source_key=change.source_key,
                source_name=change.source_name,
                url=change.url,
                detected_at=change.detected_at,
                added=list(change.added),
                removed=list(change.removed),
            )
        )

    async def recent_changes(self, limit: int) -> list[RegulationChange]:
        rows = await self._session.scalars(
            select(WatchChangeModel).order_by(WatchChangeModel.detected_at.desc()).limit(limit)
        )
        return [
            RegulationChange(
                id=row.id.hex,
                source_key=row.source_key,
                source_name=row.source_name,
                url=row.url,
                detected_at=row.detected_at,
                added=tuple(row.added),
                removed=tuple(row.removed),
            )
            for row in rows
        ]

    async def snapshots(self) -> list[Snapshot]:
        rows = await self._session.scalars(select(WatchSnapshotModel))
        return [_snapshot(row) for row in rows]


def _snapshot(row: WatchSnapshotModel) -> Snapshot:
    return Snapshot(
        source_key=row.source_key,
        url=row.url,
        content_hash=row.content_hash,
        text=row.text,
        checked_at=row.checked_at,
        changed_at=row.changed_at,
        last_error=row.last_error,
    )


class HttpPageFetcher(PageFetcher):
    def __init__(
        self, *, timeout: float = 30.0, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._timeout = timeout
        self._transport = transport

    async def fetch(self, url: str) -> str:
        if not url.startswith("https://"):
            raise WatchFetchError("Only https:// sources are watched.")
        try:
            async with httpx.AsyncClient(
                headers=HEADERS,
                timeout=self._timeout,
                follow_redirects=True,
                transport=self._transport,
            ) as client:
                response = await client.get(url)
        except httpx.HTTPError as exc:
            raise WatchFetchError(f"{type(exc).__name__}: {exc}") from exc
        body = response.content[:MAX_PAGE_BYTES].decode(response.encoding or "utf-8", "replace")
        lowered = body[:20000].lower()
        if response.status_code == 202 or any(m in lowered for m in CHALLENGE_MARKERS):
            raise WatchFetchError("The site returned a bot check page.")
        if response.status_code >= 400:
            raise WatchFetchError(f"The site returned HTTP {response.status_code}.")
        return body


def load_watch_sources(path: Path) -> tuple[WatchSource, ...]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    sources = tuple(
        WatchSource(
            key=str(item["key"]),
            name=str(item["name"]),
            url=str(item["url"]),
            description=" ".join(str(item.get("description", "")).split()),
            include=str(item["include"]) if item.get("include") else None,
        )
        for item in data["sources"]
    )
    keys = [s.key for s in sources]
    if len(keys) != len(set(keys)):
        raise ValueError("Watch source keys must be unique.")
    if any(not s.url.startswith("https://") for s in sources):
        raise ValueError("Watch sources must use https:// URLs.")
    return sources
