from dataclasses import dataclass, field
from typing import Any

from annexa.evidence.domain.redaction import redact

MAX_SPANS = 1000
_CUSTOM_PREFIX = "annexa.attr."


@dataclass(frozen=True, kw_only=True)
class SpanEvidence:
    system_id: str | None
    service_name: str | None
    idempotency_key: str
    model: str
    model_version: str
    latency_ms: int
    tokens_used: int
    decision_outcome: str
    human_override: bool
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class ParsedTraces:
    spans: list[SpanEvidence]
    skipped: int


class OtlpFormatError(ValueError):
    pass


def _value(raw: Any) -> Any:
    if not isinstance(raw, dict):
        return None
    if "stringValue" in raw:
        return str(raw["stringValue"])
    if "boolValue" in raw:
        return bool(raw["boolValue"])
    if "intValue" in raw:
        try:
            return int(raw["intValue"])
        except (TypeError, ValueError):
            return None
    if "doubleValue" in raw:
        try:
            return float(raw["doubleValue"])
        except (TypeError, ValueError):
            return None
    if "arrayValue" in raw:
        values = raw["arrayValue"].get("values", []) if isinstance(raw["arrayValue"], dict) else []
        return [_value(v) for v in values][:50]
    return None


def attributes(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, list):
        return {}
    out: dict[str, Any] = {}
    for item in raw[:200]:
        if isinstance(item, dict) and isinstance(item.get("key"), str):
            out[item["key"]] = _value(item.get("value"))
    return out


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _text(value: Any, limit: int) -> str:
    return str(value)[:limit] if value is not None else ""


def _span(span: dict[str, Any], resource: dict[str, Any]) -> SpanEvidence | None:
    attrs = attributes(span.get("attributes"))
    if not any(k.startswith(("gen_ai.", "annexa.")) for k in attrs):
        return None
    trace_id = _text(span.get("traceId"), 64)
    span_id = _text(span.get("spanId"), 32)
    if not trace_id or not span_id:
        return None
    start, end = _int(span.get("startTimeUnixNano")), _int(span.get("endTimeUnixNano"))
    finish = attrs.get("gen_ai.response.finish_reasons")
    finish_reasons = [str(f) for f in finish] if isinstance(finish, list) else []
    failed = isinstance(span.get("status"), dict) and span["status"].get("code") in (
        2,
        "STATUS_CODE_ERROR",
    )
    outcome = (
        attrs.get("annexa.decision_outcome")
        or (finish_reasons[0] if finish_reasons else None)
        or ("error" if failed else "completed")
    )
    model = attrs.get("gen_ai.response.model") or attrs.get("gen_ai.request.model") or "unknown"
    input_tokens = attrs.get("gen_ai.usage.input_tokens", attrs.get("gen_ai.usage.prompt_tokens"))
    output_tokens = attrs.get(
        "gen_ai.usage.output_tokens", attrs.get("gen_ai.usage.completion_tokens")
    )
    custom = {k[len(_CUSTOM_PREFIX) :]: v for k, v in attrs.items() if k.startswith(_CUSTOM_PREFIX)}
    payload: dict[str, Any] = {
        "source": "otlp",
        "trace_id": trace_id,
        "span_id": span_id,
        "span_name": _text(span.get("name"), 200),
        "operation": attrs.get("gen_ai.operation.name"),
        "provider": attrs.get("gen_ai.provider.name") or attrs.get("gen_ai.system"),
        "finish_reasons": finish_reasons or None,
        "error": failed or None,
        "group": attrs.get("annexa.group"),
        "attributes": redact(custom) if custom else None,
    }
    return SpanEvidence(
        system_id=_text(attrs.get("annexa.system_id") or resource.get("annexa.system_id"), 64)
        or None,
        service_name=_text(resource.get("service.name"), 200) or None,
        idempotency_key=f"otlp:{trace_id}:{span_id}",
        model=_text(model, 100),
        model_version=_text(attrs.get("annexa.model_version") or model, 100),
        latency_ms=max(0, (end - start) // 1_000_000) if end >= start else 0,
        tokens_used=_int(input_tokens) + _int(output_tokens),
        decision_outcome=_text(outcome, 100),
        human_override=attrs.get("annexa.human_override") is True,
        payload={k: redact(v) for k, v in payload.items() if v is not None},
    )


def parse_traces(body: Any) -> ParsedTraces:
    if not isinstance(body, dict) or not isinstance(body.get("resourceSpans", []), list):
        raise OtlpFormatError("Expected an OTLP ExportTraceServiceRequest in JSON.")
    spans: list[SpanEvidence] = []
    skipped = 0
    for resource_spans in body.get("resourceSpans", []):
        if not isinstance(resource_spans, dict):
            continue
        resource_raw = resource_spans.get("resource")
        resource = (
            attributes(resource_raw.get("attributes")) if isinstance(resource_raw, dict) else {}
        )
        for scope in resource_spans.get("scopeSpans", []) or []:
            if not isinstance(scope, dict):
                continue
            for span in scope.get("spans", []) or []:
                if not isinstance(span, dict):
                    continue
                parsed = _span(span, resource)
                if parsed is None:
                    skipped += 1
                else:
                    spans.append(parsed)
                if len(spans) + skipped > MAX_SPANS:
                    raise OtlpFormatError(f"Send at most {MAX_SPANS} spans per request.")
    return ParsedTraces(spans=spans, skipped=skipped)
