# annexa-sdk

Trace LLM calls with OpenTelemetry and record decisions in Annexa's evidence ledger, with personal data redacted before it leaves your process.

```python
from annexa_sdk import AnnexaClient, trace_llm_call

async with AnnexaClient("https://annexa.example.com", api_key) as annexa:
    with trace_llm_call(system_id, "gpt-4.1-mini", prompt, provider="openai") as call:
        reply = await llm(prompt)
        call.record_response(
            reply.text, input_tokens=reply.in_tokens, output_tokens=reply.out_tokens
        )
    await annexa.record_decision(
        system_id=system_id,
        model="gpt-4.1-mini",
        model_version="2026-05",
        decision_outcome="shortlisted",
        latency_ms=call.latency_ms,
        tokens_used=call.input_tokens + call.output_tokens,
        payload={"candidate_ref": candidate.id, "summary": reply.text},
    )
```

Redaction covers e-mail addresses, IBANs (mod-97 checked), card numbers (Luhn checked) and international phone numbers. Spans use the OpenTelemetry `gen_ai.*` attributes. `record_decision` retries transient failures with the same idempotency key, so a retry never creates a second ledger entry.

Mark a generated file before you serve it. Annexa adds an IPTC AI source type to JPEG and PNG files, and signed C2PA content credentials when the server has a signing certificate:

```python
marked = await annexa.mark_media(image_bytes, filename="output.png", system_id=system_id)
print(marked.methods)
```
