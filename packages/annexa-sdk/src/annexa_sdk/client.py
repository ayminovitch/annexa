import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from annexa_sdk.redaction import PIIPipeline, default_pipeline


@dataclass(frozen=True)
class RecordedEvidence:
    id: str
    sequence_no: int
    entry_hash: str
    deduplicated: bool


def _redact_payload(value: Any, pipeline: PIIPipeline) -> Any:
    if isinstance(value, str):
        return pipeline.process(value)
    if isinstance(value, dict):
        return {k: _redact_payload(v, pipeline) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_payload(v, pipeline) for v in value]
    return value


@dataclass(frozen=True)
class MarkedFile:
    content: bytes
    content_type: str
    methods: tuple[str, ...]


class AnnexaClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout_seconds: float = 10.0,
        pipeline: PIIPipeline | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._pipeline = pipeline or default_pipeline()
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "annexa-sdk"},
            timeout=timeout_seconds,
            transport=transport,
        )

    async def __aenter__(self) -> "AnnexaClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def record_decision(
        self,
        *,
        system_id: str,
        model: str,
        model_version: str,
        decision_outcome: str,
        latency_ms: int,
        tokens_used: int = 0,
        human_override: bool = False,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        retries: int = 3,
    ) -> RecordedEvidence:
        key = idempotency_key or str(uuid.uuid4())
        body = {
            "system_id": system_id,
            "model": model,
            "model_version": model_version,
            "decision_outcome": decision_outcome,
            "latency_ms": latency_ms,
            "tokens_used": tokens_used,
            "human_override": human_override,
            "payload": _redact_payload(payload or {}, self._pipeline),
        }
        last_error: Exception | None = None
        for _ in range(max(1, retries)):
            try:
                response = await self._client.post(
                    "/evidence", json=body, headers={"Idempotency-Key": key}
                )
            except httpx.TransportError as exc:
                last_error = exc
                continue
            if response.status_code >= 500:
                last_error = httpx.HTTPStatusError(
                    "server error", request=response.request, response=response
                )
                continue
            response.raise_for_status()
            data = response.json()
            return RecordedEvidence(
                id=data["id"],
                sequence_no=data["sequence_no"],
                entry_hash=data["entry_hash"],
                deduplicated=data["deduplicated"],
            )
        assert last_error is not None
        raise last_error

    async def mark_media(
        self,
        content: bytes,
        *,
        filename: str = "generated",
        edited: bool = False,
        system_id: str | None = None,
    ) -> MarkedFile:
        data = {
            "source": "compositeWithTrainedAlgorithmicMedia"
            if edited
            else "trainedAlgorithmicMedia"
        }
        if system_id is not None:
            data["system_id"] = system_id
        response = await self._client.post(
            "/transparency/mark-media",
            data=data,
            files={"file": (filename, content, "application/octet-stream")},
            timeout=60.0,
        )
        response.raise_for_status()
        methods = response.headers.get("x-annexa-marking", "")
        return MarkedFile(
            content=response.content,
            content_type=response.headers.get("content-type", "application/octet-stream"),
            methods=tuple(m for m in methods.split(",") if m),
        )
