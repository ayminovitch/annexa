# Drift checks from CI

Annexa learns about AI component changes from your CI. The scanner runs in your pipeline, never on the Annexa server, so your code doesn't leave your infrastructure.

1. Rotate the organisation's webhook secret: `POST /integrations/ci/secret` (owner or admin). The response includes the URL path. The organisation ID is also shown in the console under Settings.
2. Link each AI system to its repository: `PATCH /systems/{id}` with `"repository": "owner/name"`.
3. Add this workflow to the repository.

```yaml
name: AI Act drift
on:
  pull_request:
  push:
    branches: [main]

jobs:
  annexa:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: ayminovitch/annexa@v0.3.1
        with:
          webhook-url: ${{ vars.ANNEXA_URL }}/webhooks/ci/${{ vars.ANNEXA_ORGANISATION_ID }}
          webhook-secret: ${{ secrets.ANNEXA_WEBHOOK_SECRET }}
```

The action scans Python, JavaScript, TypeScript and Jupyter notebooks. It records AI SDKs with their locked versions (`requirements*.txt`, `uv.lock`, `poetry.lock`, `package.json`, `package-lock.json`) and the model identifiers your code passes to them, such as `gpt-4.1-mini` or `meta-llama/Llama-3.1-8B-Instruct`. Switching models counts as drift, just like adding an SDK.

Outside GitHub Actions, install the scanner and call it directly:

```bash
pipx install annexa-scanner
annexa-scan scan . --format cyclonedx --output ai-bom.cdx.json
ANNEXA_WEBHOOK_URL=... ANNEXA_WEBHOOK_SECRET=... annexa-scan report . --event push \
  --repository owner/name --head-sha "$(git rev-parse HEAD)"
```

What happens:

- Pull request: Annexa diffs the AI-BOM against the default branch baseline and, if `GITHUB_TOKEN` is set on the server, comments on the pull request with the systems that would need re-review.
- Push to the default branch: the baseline is replaced. If AI components changed, every approved system linked to the repository moves to `stale`, and `system.stale` and `drift.detected` notifications go out.

Requests are signed with HMAC-SHA256 (`X-Annexa-Signature-256`) and carry a unique `X-Annexa-Delivery` id; replays of the same id are ignored.
