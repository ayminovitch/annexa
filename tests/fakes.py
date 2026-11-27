import hashlib
import math
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.current = start or datetime(2026, 11, 27, 9, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current += timedelta(**kwargs)


def hash_embedding(text: str, dimensions: int = 768) -> list[float]:
    vector = [0.0] * dimensions
    for token in text.lower().split():
        digest = hashlib.sha256(token.strip(".,;:()").encode()).digest()
        vector[int.from_bytes(digest[:4], "big") % dimensions] += 1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


class FakeModels:
    name = "fake"
    dimensions = 768

    def __init__(self, json_reply: dict[str, Any] | None = None, fail: bool = False) -> None:
        self.json_reply = json_reply
        self.fail = fail
        self.prompts: list[str] = []

    async def generate_text(self, prompt: str, *, system: str | None = None) -> str:
        self.prompts.append(prompt)
        return "answer"

    async def stream_text(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]:
        self.prompts.append(prompt)
        for token in ("Deployers must ", "inform people [Article 50].\nSecond line"):
            yield token

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]:
        self.prompts.append(prompt)
        if self.fail or self.json_reply is None:
            raise RuntimeError("model down")
        return self.json_reply

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [hash_embedding(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return hash_embedding(text)
