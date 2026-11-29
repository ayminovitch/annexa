import base64
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_public_key,
)

from annexa.shared.application.signing import Signer


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def key_id_for(public_key: str) -> str:
    return hashlib.sha256(_unb64(public_key)).hexdigest()[:16]


def public_key_pem(public_key: str) -> bytes:
    key = Ed25519PublicKey.from_public_bytes(_unb64(public_key))
    return key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)


def public_key_from_pem(pem: bytes) -> str:
    key = load_pem_public_key(pem)
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("The public key is not an Ed25519 key.")
    return _b64(key.public_bytes(Encoding.Raw, PublicFormat.Raw))


def signature_bytes(signature: str) -> bytes:
    return _unb64(signature)


def verify_with(public_keys: dict[str, str], message: bytes, signature: str, key_id: str) -> bool:
    public = public_keys.get(key_id)
    if public is None:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(_unb64(public)).verify(_unb64(signature), message)
    except (InvalidSignature, ValueError):
        return False
    return True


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
        self._published: dict[str, str] = {self._key_id: self._public}
        for public in previous_public_keys or []:
            raw_prev = _unb64(public)
            previous_id = hashlib.sha256(raw_prev).hexdigest()[:16]
            self._known[previous_id] = Ed25519PublicKey.from_public_bytes(raw_prev)
            self._published[previous_id] = _b64(raw_prev)

    @property
    def key_id(self) -> str:
        return self._key_id

    @property
    def public_key(self) -> str:
        return self._public

    @property
    def public_keys(self) -> dict[str, str]:
        return dict(self._published)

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
