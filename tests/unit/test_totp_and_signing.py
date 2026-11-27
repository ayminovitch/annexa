import base64
from datetime import UTC, datetime

from annexa.evidence.domain.ledger import ChainVerifier
from annexa.identity.application.security import totp_code, verify_totp
from annexa.shared.infrastructure.signing import Ed25519Signer

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


def test_totp_matches_rfc_6238_vectors() -> None:
    assert totp_code(RFC_SECRET, datetime.fromtimestamp(59, UTC)) == "287082"
    assert totp_code(RFC_SECRET, datetime.fromtimestamp(1111111109, UTC)) == "081804"


def test_totp_rejects_replay_of_the_same_step() -> None:
    at = datetime.fromtimestamp(1111111109, UTC)
    step = verify_totp(RFC_SECRET, "081804", at, last_step=None)
    assert step is not None
    assert verify_totp(RFC_SECRET, "081804", at, last_step=step) is None
    assert verify_totp(RFC_SECRET, "000000", at, last_step=None) is None


def test_signer_rotation_keeps_old_signatures_valid() -> None:
    old = Ed25519Signer(base64.urlsafe_b64encode(b"o" * 32).decode())
    signature = old.sign(b"checkpoint")
    new = Ed25519Signer(base64.urlsafe_b64encode(b"n" * 32).decode(), [old.public_key])
    assert new.key_id != old.key_id
    assert new.verify(b"checkpoint", signature, old.key_id)
    assert not new.verify(b"tampered", signature, old.key_id)


def test_verifier_can_start_mid_chain() -> None:
    verifier = ChainVerifier(start_sequence=5, start_prev_hash="a" * 64)
    assert verifier.result().valid
