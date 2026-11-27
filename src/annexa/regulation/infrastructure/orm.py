import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import Index, Integer, String, Text, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.regulation.application.ports import ChunkRepository
from annexa.regulation.domain.entities import RegulationChunk, RetrievedChunk
from annexa.shared.domain.ids import ChunkId
from annexa.shared.infrastructure.database import Base

EMBEDDING_DIMENSIONS = 768


class RegulationChunkModel(Base):
    __tablename__ = "regulation_chunks"
    __table_args__ = (
        Index(
            "ix_regulation_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_regulation_chunks_version_reference", "regulation_version", "reference"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    regulation_version: Mapped[str] = mapped_column(String(50))
    reference: Mapped[str] = mapped_column(String(100))
    heading: Mapped[str] = mapped_column(String(300))
    ordinal: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


def _chunk(row: RegulationChunkModel) -> RegulationChunk:
    return RegulationChunk(
        id=ChunkId(row.id),
        regulation_version=row.regulation_version,
        reference=row.reference,
        heading=row.heading,
        ordinal=row.ordinal,
        text=row.text,
    )


class SqlAlchemyChunkRepository(ChunkRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def replace_version(
        self, version: str, chunks: list[tuple[RegulationChunk, list[float]]]
    ) -> None:
        await self._session.execute(
            delete(RegulationChunkModel).where(RegulationChunkModel.regulation_version == version)
        )
        for chunk, vector in chunks:
            if len(vector) != EMBEDDING_DIMENSIONS:
                raise ValueError(
                    f"Expected {EMBEDDING_DIMENSIONS}-dimension embeddings, got {len(vector)}"
                )
            self._session.add(
                RegulationChunkModel(
                    id=chunk.id,
                    regulation_version=chunk.regulation_version,
                    reference=chunk.reference,
                    heading=chunk.heading,
                    ordinal=chunk.ordinal,
                    text=chunk.text,
                    embedding=vector,
                )
            )
        await self._session.flush()

    async def search(
        self, embedding: list[float], *, version: str, limit: int
    ) -> list[RetrievedChunk]:
        distance = RegulationChunkModel.embedding.cosine_distance(embedding)
        result = await self._session.execute(
            select(RegulationChunkModel, distance.label("distance"))
            .where(RegulationChunkModel.regulation_version == version)
            .order_by(distance)
            .limit(limit)
        )
        return [
            RetrievedChunk(chunk=_chunk(row), distance=float(dist)) for row, dist in result.all()
        ]

    async def find_by_reference(self, reference: str, *, version: str) -> list[RegulationChunk]:
        result = await self._session.execute(
            select(RegulationChunkModel)
            .where(
                RegulationChunkModel.regulation_version == version,
                func.lower(RegulationChunkModel.reference) == reference.lower(),
            )
            .order_by(RegulationChunkModel.ordinal)
        )
        return [_chunk(r) for r in result.scalars()]

    async def count(self, version: str) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(RegulationChunkModel)
            .where(RegulationChunkModel.regulation_version == version)
        )
        return int(result.scalar_one())
