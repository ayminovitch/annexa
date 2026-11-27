import base64
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from annexa.shared.application.signing import Signer


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Ed25519Signer(Signer):
    def __init__(self, seed_b64: str, previous_public_keys: list[str] | None = None) -> None:
        seed = _unb64(seed_b64)
        if len(seed) != 32:
            raise ValueError("LEDGER_SIGNING_KEY must be 32 random bytes, base64 encoded")
        self._private = Ed25519PrivateKey.from_private_bytes(seed)
        raw = self._private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self._public = _b64(raw)
        self._key_id = hashlib.sha256(raw).hexdigest()[:16]
        self._known: dict[str, Ed25519PublicKey] = {self._key_id: self._private.public_key()}
        for public in previous_public_keys or []:
            raw_prev = _unb64(public)
            self._known[hashlib.sha256(raw_prev).hexdigest()[:16]] = (
                Ed25519PublicKey.from_public_bytes(raw_prev)
            )

    @property
    def key_id(self) -> str:
        return self._key_id

    @property
    def public_key(self) -> str:
        return self._public

    def sign(self, message: bytes) -> str:
        return _b64(self._private.sign(message))

    def verify(self, message: bytes, signature: str, key_id: str) -> bool:
        key = self._known.get(key_id)
        if key is None:
            return False
        try:
            key.verify(_unb64(signature), message)
        except (InvalidSignature, ValueError):
            return False
        return True
