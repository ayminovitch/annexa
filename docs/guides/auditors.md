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
