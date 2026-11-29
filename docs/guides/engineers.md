# For engineers

Annexa gives you four ways in: the HTTP API, the Python SDK for runtime evidence, the code scanner for CI, and an MCP server for AI assistants.

## Authenticate

Create an API key in the console under **Settings → API keys**. Pick only the scopes the integration needs:

| Scope | Allows |
| --- | --- |
| `systems:read` | Reading the register, assessments and obligations. |
| `evidence:read` | Reading evidence and verifying ledgers. |
| `evidence:write` | Recording runtime decisions. |
| `documents:read` | Downloading document drafts. |

The key is shown once. Send it as a bearer token:

```bash
curl -H "Authorization: Bearer $ANNEXA_API_KEY" https://annexa.example.com/systems
```

People can also sign in with `POST /auth/token` and use the short-lived access token the same way. Errors follow RFC 9457 (`application/problem+json`).

The interactive API reference is at `/docs` on any non-production instance, and [online](../reference/api.md).

## Record runtime decisions

When a system makes a decision that matters, such as shortlisting a candidate or refusing a loan, record it in the evidence ledger. Each entry is hashed into the system's chain and covered by an hourly signed checkpoint.

### With the SDK

```bash
pip install annexa-sdk
```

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

The SDK redacts e-mail addresses, IBANs, card numbers and phone numbers before anything leaves your process, emits OpenTelemetry `gen_ai.*` spans, and retries with the same idempotency key so a retry never creates a second entry.

### With plain HTTP

```bash
curl -X POST https://annexa.example.com/evidence \
  -H "Authorization: Bearer $ANNEXA_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: decision-2026-11-28-0001" \
  -d '{
        "system_id": "8b6f...",
        "model": "gpt-4.1-mini",
        "model_version": "2026-05",
        "latency_ms": 120,
        "tokens_used": 300,
        "decision_outcome": "shortlisted",
        "payload": {"candidate_ref": "c-1", "score": 0.82}
      }'
```

`Idempotency-Key` is required. Sending the same key and body again returns the original entry with `200`; the same key with a different body returns `409`. Don't put personal data in `payload` unless you need it; redact it first if you do.

### With OpenTelemetry

If your services already send OpenTelemetry traces, point a Collector exporter at `/otlp/v1/traces` and spans with `gen_ai.*` attributes become evidence, with no code changes. Set `annexa.decision_outcome`, `annexa.human_override` and `annexa.group` on the span to make the monitoring report more useful. See [Post-market monitoring](monitoring.md).

## Find AI in your code

The scanner reads Python, JavaScript, TypeScript and notebooks without running them, and lists AI libraries and model identifiers with their versions and locations.

```bash
pipx install annexa-scanner
annexa-scan scan .
annexa-scan scan . -f cyclonedx -o ai-bom.cdx.json
```

In GitHub Actions, the Annexa action posts a signed AI-BOM on every pull request and merge. Pull requests get a comment on what changed, and merges send approved systems linked to the repository back to review. Set-up: [Drift checks in CI](../ci-integration.md).

## Get notified

Owners and admins can add notification targets for Slack, Microsoft Teams, e-mail, a webhook, GitHub Issues, Jira or Linear through `/integrations/notification-targets`. Annexa sends `assessment.requested`, `system.approved`, `assessment.rejected`, `system.stale`, `system.retired`, `drift.detected`, `incident.opened`, `supplier.responded`, `monitoring.alert` and `regulation.changed` through a transactional outbox, with retries and dead-lettering. Each webhook request carries the event name in `X-Annexa-Event` and the message id in `Idempotency-Key`, so you can drop duplicates. Targets can also open issues in GitHub, Jira or Linear. See [Notifications and tickets](notifications.md).

## Article 50 checks in your pipeline

Two endpoints are useful in tests:

```bash
curl -X POST https://annexa.example.com/transparency/check-disclosure \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"text": "Hi, I am Ava, an AI assistant for Acme."}'

curl -X POST https://annexa.example.com/transparency/inspect-media \
  -H "Authorization: Bearer $TOKEN" -F "file=@output.png"
```

The first fails when your chatbot's opening message doesn't clearly say it's an AI. The second reports whether a generated file carries C2PA content credentials or an IPTC AI source type.

To mark files as your system produces them, post each one to `/transparency/mark-media` and serve the copy it returns. For chat widgets, load `/static/ai-disclosure.js` and drop in `<ai-disclosure variant="first-message" system="Ava" org="Acme">`. Both are covered in the [Article 50 guide](article-50.md#mark-a-generated-file).

## Use Annexa from an AI assistant

`annexa.entrypoints.mcp_server` is a Model Context Protocol server over stdio. It lets assistants such as Claude Desktop or an IDE agent search the Act, read an article, screen a use case, list obligations and scan a directory under `MCP_SCAN_ROOT`.

```json
{
  "mcpServers": {
    "annexa": {
      "command": "python",
      "args": ["-m", "annexa.entrypoints.mcp_server"],
      "env": {"DATABASE_URL": "...", "MCP_SCAN_ROOT": "/path/to/code"}
    }
  }
}
```
