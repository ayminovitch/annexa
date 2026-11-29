from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import structlog

from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import require
from annexa.regulation.domain.watch import (
    RegulationChange,
    Snapshot,
    WatchSource,
    compare,
    content_hash,
    page_text,
)
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.ids import generate_uuid
from annexa.shared.domain.time import Clock

logger = structlog.get_logger()

EVENT = "regulation.changed"


class WatchFetchError(Exception):
    pass


class PageFetcher(Protocol):
    async def fetch(self, url: str) -> str: ...


class WatchRepository(Protocol):
    async def get(self, source_key: str) -> Snapshot | None: ...

    async def save(self, snapshot: Snapshot) -> None: ...

    async def add_change(self, change: RegulationChange) -> None: ...

    async def recent_changes(self, limit: int) -> list[RegulationChange]: ...

    async def snapshots(self) -> list[Snapshot]: ...


class WatchUnitOfWork(UnitOfWork, Protocol):
    @property
    def regulation_watch(self) -> WatchRepository: ...


@dataclass(frozen=True, kw_only=True)
class WatchSummary:
    checked: int
    changed: int
    failed: int
    notified: int


@dataclass(frozen=True, kw_only=True)
class SourceStatus:
    source: WatchSource
    snapshot: Snapshot | None


class RegulationWatchService:
    def __init__(
        self,
        uow_factory: Callable[[], WatchUnitOfWork],
        fetcher: PageFetcher,
        sources: tuple[WatchSource, ...],
        clock: Clock,
        notify: Callable[[str, dict[str, Any]], Awaitable[int]],
    ) -> None:
        self._uow_factory = uow_factory
        self._fetcher = fetcher
        self._sources = sources
        self._clock = clock
        self._notify = notify

    @property
    def sources(self) -> tuple[WatchSource, ...]:
        return self._sources

    async def check_all(self) -> WatchSummary:
        changed = failed = notified = 0
        for source in self._sources:
            ok, change = await self._check(source)
            if not ok:
                failed += 1
            elif change is not None:
                changed += 1
                notified += await self._notify(
                    EVENT,
                    {
                        "source": source.name,
                        "url": source.url,
                        "added": list(change.added[:5]),
                        "removed": list(change.removed[:5]),
                    },
                )
        logger.info(
            "regulation_watch_checked",
            checked=len(self._sources),
            changed=changed,
            failed=failed,
        )
        return WatchSummary(
            checked=len(self._sources), changed=changed, failed=failed, notified=notified
        )

    async def _check(self, source: WatchSource) -> tuple[bool, RegulationChange | None]:
        now = self._clock.now()
        async with self._uow_factory() as uow:
            previous = await uow.regulation_watch.get(source.key)
        try:
            html = await self._fetcher.fetch(source.url)
            text = page_text(html, source.include)
            if not text:
                raise WatchFetchError("The page had no readable text.")
        except WatchFetchError as exc:
            logger.warning("regulation_watch_failed", source=source.key, error=str(exc))
            if previous is not None:
                async with self._uow_factory() as uow:
                    await uow.regulation_watch.save(
                        Snapshot(
                            source_key=previous.source_key,
                            url=previous.url,
                            content_hash=previous.content_hash,
                            text=previous.text,
                            checked_at=now,
                            changed_at=previous.changed_at,
                            last_error=str(exc)[:500],
                        )
                    )
                    await uow.commit()
            return False, None
        digest = content_hash(text)
        change: RegulationChange | None = None
        if previous is not None and previous.content_hash != digest:
            added, removed = compare(previous.text, text)
            if added or removed:
                change = RegulationChange(
                    id=generate_uuid().hex,
                    source_key=source.key,
                    source_name=source.name,
                    url=source.url,
                    detected_at=now,
                    added=added,
                    removed=removed,
                )
        async with self._uow_factory() as uow:
            await uow.regulation_watch.save(
                Snapshot(
                    source_key=source.key,
                    url=source.url,
                    content_hash=digest,
                    text=text,
                    checked_at=now,
                    changed_at=now
                    if previous is None or change is not None
                    else previous.changed_at,
                )
            )
            if change is not None:
                await uow.regulation_watch.add_change(change)
            await uow.commit()
        return True, change

    async def overview(
        self, actor: Principal, limit: int = 50
    ) -> tuple[list[SourceStatus], list[RegulationChange]]:
        require(actor, Permission.SYSTEMS_READ)
        async with self._uow_factory() as uow:
            snapshots = {s.source_key: s for s in await uow.regulation_watch.snapshots()}
            changes = await uow.regulation_watch.recent_changes(limit)
        return [SourceStatus(source=s, snapshot=snapshots.get(s.key)) for s in self._sources], [
            c for c in changes if any(s.key == c.source_key for s in self._sources)
        ]
