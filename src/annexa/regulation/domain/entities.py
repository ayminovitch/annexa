from dataclasses import dataclass

from annexa.shared.domain.ids import ChunkId


@dataclass(frozen=True, kw_only=True)
class RegulationChunk:
    id: ChunkId
    regulation_version: str
    reference: str
    heading: str
    ordinal: int
    text: str


@dataclass(frozen=True, kw_only=True)
class RetrievedChunk:
    chunk: RegulationChunk
    distance: float


@dataclass(frozen=True, kw_only=True)
class Section:
    reference: str
    heading: str
    paragraphs: tuple[str, ...]
