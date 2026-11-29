# For auditors

The `auditor` role can read the register, assessments, documents, evidence and the audit log, and change nothing. Ask the organisation's owner to add you under **Settings → Members**.

## What to look at

The register
:   Every AI system with its risk tier, role and state. Systems in *stale* were changed after approval and are waiting for another review.

Assessments
:   On each system page: the screening proposal, the person who approved or corrected it, their note, and the rule pack version it was decided under.

Obligations and documents
:   The duties that follow from the approved classification, and the document drafts built from recorded facts. Each draft lists its own gaps.

The audit log
:   Every change in the organisation, with who made it, when, from which IP address and under which request id. Filter it by action in the console.

## Get an audit pack

An audit pack is one signed zip that holds everything Annexa knows about a system. On the system page, click **Download audit pack**. Through the API:

```bash
curl -H "Authorization: Bearer $TOKEN" -o pack.zip \
  https://annexa.example.com/systems/$SYSTEM_ID/audit-pack
```

Anyone with `documents:read` and `evidence:read` can download one, including auditors and API keys. Each download is recorded in the audit log as `audit_pack.generated`, with the manifest's SHA-256 digest.

| File | Contents |
| --- | --- |
| `system.json` | The register entry |
| `assessments.json` | Every screening and decision, with who decided and the rule pack version |
| `obligations.json` | The duties that apply, with dates and sources |
| `registration.json` | Annex VIII registration data and missing fields |
| `transparency.json` | Article 50 answers and findings |
| `supplier.json` | Supplier details and questionnaire answers, for AI you buy |
| `monitoring.json` | The post-market monitoring report |
| `incidents.json` | Serious incidents |
| `audit-log.json` | The latest 500 audit events about the system, if your role can read the audit log |
| `documents/` | Annex IV, FRIA and Article 50 drafts as PDF and Markdown |
| `evidence/entries.jsonl` | Every retained evidence entry, with its payload and hashes |
| `evidence/checkpoints.json` | The ledger's signed checkpoints |
| `evidence/verification.json` | The server's own verification result |
| `README.md` | What's inside and how to check it |
| `manifest.json` | Every file's SHA-256 digest, and facts about the system and the export |
| `manifest.sig`, `public-key.pem` | The manifest's Ed25519 signature and the key that made it |
| `SHA256SUMS` | The digests in the format `sha256sum` reads |

### Check a pack

With standard tools, inside the unzipped folder:

```bash
sha256sum -c SHA256SUMS
openssl pkeyutl -verify -pubin -inkey public-key.pem -rawin \
  -in manifest.json -sigfile manifest.sig
```

On macOS, use `shasum -a 256 -c SHA256SUMS`, and OpenSSL 3 from Homebrew: the LibreSSL that ships with macOS can't verify Ed25519 signatures.

Then compare the manifest's `key_id` with the one at `https://annexa.example.com/.well-known/annexa-ledger-key`. A valid signature only shows the pack wasn't changed. The matching key shows the organisation's Annexa server produced it.

`annexa-admin verify-pack` does all of that, and also rebuilds every evidence hash from `entries.jsonl` and checks each signed checkpoint, so you don't need to trust the server's own `verification.json`:

```bash
annexa-admin verify-pack pack.zip --server https://annexa.example.com
```

It exits with `1` if anything fails. Members of the organisation can also upload a pack under **Check a pack** in the console, or post it to `POST /audit-packs/verify`.

## Verify the evidence ledger

Each system's runtime decisions form a hash chain: every entry includes the hash of the one before, so changing or deleting an entry breaks every hash after it. The database refuses updates and deletes on the ledger table.

Every hour, Annexa signs each chain's latest hash and Merkle root with an Ed25519 key. You can check those signatures with the public key alone, without trusting Annexa's database or code.

### In the console or API

The system page shows the ledger's state. Through the API:

```bash
curl -H "Authorization: Bearer $TOKEN" https://annexa.example.com/systems/$SYSTEM_ID/ledger/verify
```

The response says whether the chain is valid, where it breaks if it doesn't, and how many signed checkpoints matched.

### Independently

Fetch the public key and the checkpoints, then check each signature yourself:

```bash
curl https://annexa.example.com/.well-known/annexa-ledger-key > key.json
curl -H "Authorization: Bearer $TOKEN" \
  https://annexa.example.com/systems/$SYSTEM_ID/ledger/checkpoints > checkpoints.json
```

```python
import base64
import json
from datetime import UTC, datetime

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

TENANT_ID = "..."
SYSTEM_ID = "..."


def unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


key = json.load(open("key.json"))
public_key = Ed25519PublicKey.from_public_bytes(unb64(key["public_key"]))

for checkpoint in json.load(open("checkpoints.json")):
    created_at = datetime.fromisoformat(checkpoint["created_at"]).astimezone(UTC)
    message = json.dumps(
        {
            "scheme": "annexa-checkpoint-v1",
            "tenant_id": TENANT_ID,
            "system_id": SYSTEM_ID,
            "sequence_no": checkpoint["sequence_no"],
            "head_hash": checkpoint["head_hash"],
            "merkle_root": checkpoint["merkle_root"],
            "created_at": created_at.isoformat(timespec="microseconds"),
            "key_id": checkpoint["key_id"],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    public_key.verify(unb64(checkpoint["signature"]), message)
    print("checkpoint", checkpoint["sequence_no"], "verified")
```

`verify` raises an exception on a bad signature. Keep a copy of the public key from the start of your engagement and compare it later; if the organisation rotates its key, each checkpoint names its `key_id`, and Annexa keeps the earlier public keys so old checkpoints still verify. Ask for them alongside the current one.

!!! note "Limits"
    Someone with database owner rights could rewrite a whole chain and recompute its hashes. They could not produce valid signatures for it without the signing key. Ask how the organisation stores that key, and keep your own copies of checkpoints. See [ADR 0003](../adr/0003-evidence-ledger.md).

## Export

An owner can export the whole organisation as NDJSON from the API (`GET /tenant/export`): members, systems, transparency answers, assessments, evidence, incidents and the audit log, one record per line. The export itself is recorded in the audit log.
