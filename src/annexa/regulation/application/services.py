import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path

from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import require
from annexa.regulation.application.ports import RegulationUnitOfWork
from annexa.regulation.domain.entities import RegulationChunk, RetrievedChunk, Section
from annexa.regulation.domain.parsing import chunk_section
from annexa.shared.application.llm import EmbeddingProvider, LLMProvider
from annexa.shared.domain.exceptions import ConflictError, InvalidInputError
from annexa.shared.domain.ids import ChunkId, generate_uuid

MAX_QUESTION_CHARS = 2000
EMBED_BATCH = 50

ANSWER_SYSTEM_PROMPT = (Path(__file__).with_name("prompts") / "answer_system.txt").read_text(
    encoding="utf-8"
)


class RegulationNotIngestedError(ConflictError):
    code = "REGULATION_NOT_INGESTED"
    title = "Regulation text not ingested"

    def __init__(self, version: str) -> None:
        super().__init__(
            f"No text is ingested for regulation {version}. Run 'annexa-admin ingest-act'."
        )


@dataclass(frozen=True, kw_only=True)
class IngestionReport:
    version: str
    sections: int
    chunks: int


@dataclass(frozen=True, kw_only=True)
class AnswerSource:
    reference: str
    heading: str
    excerpt: str


@dataclass(frozen=True, kw_only=True)
class AnswerEvent:
    kind: str
    data: str


class RegulationService:
    def __init__(
        self,
        uow_factory: Callable[[], RegulationUnitOfWork],
        embeddings: EmbeddingProvider,
        llm: LLMProvider,
        *,
        version: str,
        top_k: int,
    ) -> None:
        self._uow_factory = uow_factory
        self._embeddings = embeddings
        self._llm = llm
        self._version = version
        self._top_k = top_k

    async def ingest(self, sections: list[Section]) -> IngestionReport:
        if not sections:
            raise InvalidInputError("No articles or annexes were found in the source.")
        chunks: list[RegulationChunk] = []
        for section in sections:
            for ordinal, text in enumerate(chunk_section(section)):
                chunks.append(
                    RegulationChunk(
                        id=ChunkId(generate_uuid()),
                        regulation_version=self._version,
                        reference=section.reference,
                        heading=section.heading,
                        ordinal=ordinal,
                        text=text,
                    )
                )
        vectors: list[list[float]] = []
        for start in range(0, len(chunks), EMBED_BATCH):
            batch = chunks[start : start + EMBED_BATCH]
            vectors.extend(await self._embeddings.embed_documents([c.text for c in batch]))
        async with self._uow_factory() as uow:
            await uow.chunks.replace_version(self._version, list(zip(chunks, vectors, strict=True)))
            await uow.commit()
        return IngestionReport(version=self._version, sections=len(sections), chunks=len(chunks))

    async def search(self, query: str, limit: int | None = None) -> list[RetrievedChunk]:
        cleaned = query.strip()
        if not cleaned:
            raise InvalidInputError("Search text is empty.")
        vector = await self._embeddings.embed_query(cleaned[:MAX_QUESTION_CHARS])
        async with self._uow_factory() as uow:
            if await uow.chunks.count(self._version) == 0:
                raise RegulationNotIngestedError(self._version)
            return await uow.chunks.search(
                vector, version=self._version, limit=limit or self._top_k
            )

    async def article(self, reference: str) -> list[RegulationChunk]:
        async with self._uow_factory() as uow:
            return await uow.chunks.find_by_reference(reference.strip(), version=self._version)

    async def ask(self, actor: Principal, question: str) -> AsyncIterator[AnswerEvent]:
        require(actor, Permission.REGULATION_ASK)
        cleaned = question.strip()
        if not cleaned or len(cleaned) > MAX_QUESTION_CHARS:
            raise InvalidInputError(
                f"Questions must be between 1 and {MAX_QUESTION_CHARS} characters."
            )
        retrieved = await self.search(cleaned)
        sources = [
            AnswerSource(
                reference=r.chunk.reference,
                heading=r.chunk.heading,
                excerpt=r.chunk.text[:300],
            )
            for r in retrieved
        ]
        prompt = build_grounded_prompt(cleaned, retrieved)
        return self._stream(sources, prompt)

    async def _stream(self, sources: list[AnswerSource], prompt: str) -> AsyncIterator[AnswerEvent]:
        yield AnswerEvent(
            kind="sources",
            data=json.dumps([s.__dict__ for s in sources], ensure_ascii=False),
        )
        async for token in self._llm.stream_text(prompt, system=ANSWER_SYSTEM_PROMPT):
            yield AnswerEvent(kind="token", data=json.dumps(token, ensure_ascii=False))
        yield AnswerEvent(kind="done", data="{}")


def build_grounded_prompt(question: str, retrieved: list[RetrievedChunk]) -> str:
    blocks = [
        f"[{i}] {r.chunk.reference} ({r.chunk.heading})\n{r.chunk.text}"
        for i, r in enumerate(retrieved, start=1)
    ]
    sources = "\n\n".join(blocks)
    return f"Sources:\n{sources}\n\nQuestion:\n<question>\n{question}\n</question>"
