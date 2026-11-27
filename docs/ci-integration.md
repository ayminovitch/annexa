# Drift checks from CI

Annexa learns about AI component changes from your CI. The scanner runs in your pipeline, never on the Annexa server, so your code doesn't leave your infrastructure.

1. Rotate or read the tenant's webhook secret: `POST /integrations/ci/secret` (owner or admin). The response includes the URL path.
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
      - uses: astral-sh/setup-uv@v7
      - name: Report AI-BOM to Annexa
        env:
          ANNEXA_WEBHOOK_URL: ${{ vars.ANNEXA_URL }}/webhooks/ci/${{ vars.ANNEXA_TENANT_ID }}
          ANNEXA_WEBHOOK_SECRET: ${{ secrets.ANNEXA_WEBHOOK_SECRET }}
        run: >-
          uvx --from "git+https://github.com/ayminovitch/annexa#subdirectory=packages/annexa-scanner"
          annexa-scan report .
          --event ${{ github.event_name == 'pull_request' && 'pull_request' || 'push' }}
          ${{ github.event_name == 'pull_request' && format('--pr-number {0}', github.event.number) || '' }}
          --head-sha ${{ github.event.pull_request.head.sha || github.sha }}
```

What happens:

- Pull request: Annexa diffs the AI-BOM against the default branch baseline and, if `GITHUB_TOKEN` is set on the server, comments on the pull request with the systems that would need re-review.
- Push to the default branch: the baseline is replaced. If AI components changed, every approved system linked to the repository moves to `stale`, and `system.stale` and `drift.detected` notifications go out.

Requests are signed with HMAC-SHA256 (`X-Annexa-Signature-256`) and carry a unique `X-Annexa-Delivery` id; replays of the same id are ignored.
