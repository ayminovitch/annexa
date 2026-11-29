import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import c2pa
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from annexa.compliance.application.marking import ContentCredentialSigner
from annexa.compliance.domain.marking import SourceType

ALGORITHMS = {"es256", "es384", "es512", "ps256", "ps384", "ps512", "ed25519"}


def read_pem(value: str) -> bytes:
    text = value.strip()
    if text.startswith("-----BEGIN"):
        return text.encode("utf-8")
    return Path(text).read_bytes()


class C2paSigner(ContentCredentialSigner):
    def __init__(
        self,
        *,
        certificate_chain: bytes,
        private_key: bytes,
        algorithm: str = "es256",
        tsa_url: str | None = None,
        version: str = "",
    ) -> None:
        alg = algorithm.lower()
        if alg not in ALGORITHMS:
            raise ValueError(
                f"C2PA signing algorithm must be one of {', '.join(sorted(ALGORITHMS))}."
            )
        self._info = c2pa.C2paSignerInfo(
            alg=alg.encode(),
            sign_cert=certificate_chain,
            private_key=private_key,
            ta_url=tsa_url.encode() if tsa_url else None,
        )
        self._version = version
        self._mime_types = set(c2pa.Builder.get_supported_mime_types())
        self._issuer = _subject(certificate_chain)

    @property
    def issuer(self) -> str:
        return self._issuer

    def supports(self, mime_type: str) -> bool:
        return mime_type in self._mime_types

    def sign(
        self, data: bytes, mime_type: str, *, source: SourceType, title: str, generator: str
    ) -> bytes:
        manifest = {
            "claim_generator_info": [{"name": "Annexa", "version": self._version or "1"}],
            "title": title,
            "assertions": [
                {
                    "label": "c2pa.actions",
                    "data": {
                        "actions": [
                            {
                                "action": "c2pa.created"
                                if source == SourceType.CREATED
                                else "c2pa.edited",
                                "digitalSourceType": source.uri,
                                "softwareAgent": {"name": generator},
                            }
                        ]
                    },
                }
            ],
        }
        signer = c2pa.Signer.from_info(self._info)
        builder = c2pa.Builder(manifest)
        try:
            out = io.BytesIO()
            builder.sign(signer, mime_type, io.BytesIO(data), out)
            return out.getvalue()
        finally:
            builder.close()
            signer.close()


def _subject(chain: bytes) -> str:
    try:
        cert = x509.load_pem_x509_certificates(chain)[0]
    except ValueError:
        return ""
    return cert.subject.rfc4514_string()


def make_test_certificate(organisation: str, days: int = 365) -> tuple[bytes, bytes]:
    now = datetime.now(UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, f"{organisation} test root"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, organisation),
        ]
    )
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, f"{organisation} content credentials"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, organisation),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, False, False, False, False),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    chain = cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(
        serialization.Encoding.PEM
    )
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return chain, private
