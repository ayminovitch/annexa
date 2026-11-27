from typing import Protocol

from annexa.regulation.domain.entities import RegulationChunk, RetrievedChunk
from annexa.shared.application.uow import UnitOfWork


class ChunkRepository(Protocol):
    async def replace_version(
        self, version: str, chunks: list[tuple[RegulationChunk, list[float]]]
    ) -> None: ...

    async def search(
        self, embedding: list[float], *, version: str, limit: int
    ) -> list[RetrievedChunk]: ...

    async def find_by_reference(self, reference: str, *, version: str) -> list[RegulationChunk]: ...

    async def count(self, version: str) -> int: ...


class RegulationUnitOfWork(UnitOfWork, Protocol):
    @property
    def chunks(self) -> ChunkRepository: ...
