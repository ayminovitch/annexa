import os
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

from annexa.shared.application.llm import EmbeddingProvider, LLMProvider

HTTP_REQUESTS = Counter(
    "annexa_http_requests_total",
    "HTTP requests by route template and status code.",
    ["method", "route", "status"],
)
HTTP_DURATION = Histogram(
    "annexa_http_request_duration_seconds",
    "HTTP request latency by route template.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
LLM_REQUESTS = Counter(
    "annexa_llm_requests_total",
    "Language model and embedding calls by outcome.",
    ["provider", "operation", "outcome"],
)
LLM_DURATION = Histogram(
    "annexa_llm_request_duration_seconds",
    "Language model and embedding latency.",
    ["provider", "operation"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 40, 80),
)
OUTBOX_PENDING = Gauge(
    "annexa_outbox_pending_messages",
    "Outbox messages waiting to be delivered.",
    multiprocess_mode="mostrecent",
)
OUTBOX_FAILED = Gauge(
    "annexa_outbox_dead_letters",
    "Outbox messages that exhausted their retries.",
    multiprocess_mode="mostrecent",
)
OUTBOX_OLDEST = Gauge(
    "annexa_outbox_oldest_pending_seconds",
    "Age of the oldest undelivered outbox message.",
    multiprocess_mode="mostrecent",
)
INCIDENTS_OVERDUE = Gauge(
    "annexa_incidents_overdue",
    "Open serious incidents past their Article 73 reporting deadline.",
    multiprocess_mode="mostrecent",
)
SYSTEMS_STALE = Gauge(
    "annexa_systems_stale",
    "Approved systems whose AI components changed and need re-review.",
    multiprocess_mode="mostrecent",
)


def render_metrics() -> tuple[bytes, str]:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        collect: Callable[[CollectorRegistry], object] = multiprocess.MultiProcessCollector
        collect(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(), CONTENT_TYPE_LATEST


def observe_http(method: str, route: str, status: int, seconds: float) -> None:
    HTTP_REQUESTS.labels(method, route, str(status)).inc()
    HTTP_DURATION.labels(method, route).observe(seconds)


class _Timer:
    def __init__(self, provider: str, operation: str) -> None:
        self._provider = provider
        self._operation = operation
        self._started = time.perf_counter()

    def done(self, outcome: str) -> None:
        LLM_DURATION.labels(self._provider, self._operation).observe(
            time.perf_counter() - self._started
        )
        LLM_REQUESTS.labels(self._provider, self._operation, outcome).inc()


class InstrumentedLLM:
    def __init__(self, inner: LLMProvider) -> None:
        self._inner = inner

    @property
    def name(self) -> str:
        return self._inner.name

    async def generate_text(self, prompt: str, *, system: str | None = None) -> str:
        timer = _Timer(self.name, "generate_text")
        try:
            result = await self._inner.generate_text(prompt, system=system)
        except Exception:
            timer.done("error")
            raise
        timer.done("ok")
        return result

    async def stream_text(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]:
        timer = _Timer(self.name, "stream_text")
        try:
            async for token in self._inner.stream_text(prompt, system=system):
                yield token
        except Exception:
            timer.done("error")
            raise
        timer.done("ok")

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]:
        timer = _Timer(self.name, "generate_json")
        try:
            result = await self._inner.generate_json(prompt, schema=schema, system=system)
        except Exception:
            timer.done("error")
            raise
        timer.done("ok")
        return result


class InstrumentedEmbeddings:
    def __init__(self, inner: EmbeddingProvider, provider: str) -> None:
        self._inner = inner
        self._provider = provider

    @property
    def inner(self) -> EmbeddingProvider:
        return self._inner

    @property
    def dimensions(self) -> int:
        return self._inner.dimensions

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        timer = _Timer(self._provider, "embed_documents")
        try:
            result = await self._inner.embed_documents(texts)
        except Exception:
            timer.done("error")
            raise
        timer.done("ok")
        return result

    async def embed_query(self, text: str) -> list[float]:
        timer = _Timer(self._provider, "embed_query")
        try:
            result = await self._inner.embed_query(text)
        except Exception:
            timer.done("error")
            raise
        timer.done("ok")
        return result
