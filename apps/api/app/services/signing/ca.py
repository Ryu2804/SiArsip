"""SiArsip Root CA: one RSA-3072 key pair, stored outside the database.

The certificate is public and downloadable. The private key is serialized as
PKCS#8 DER and encrypted with MASTER_KEY (AES-256-GCM), so a database leak
cannot issue certificates.

Two storage modes:

* **Local development** — files under ``SIGNING_CA_DIR`` (default
  ``apps/api/instance/signing-ca``), created lazily on first use.
* **Serverless (Vercel)** — the same material is supplied through the
  environment variables ``SIGNING_CA_CERT_PEM`` (PEM text) and
  ``SIGNING_CA_KEY_ENC`` (base64 of the encrypted PKCS#8 blob). Vercel's
  filesystem is read-only and ephemeral, so writing files there is impossible
  and would create a different CA per instance.

Use ``scripts/setup_signing_ca.py`` locally to print the values for the
environment variables.
"""

from __future__ import annotations

import base64
import os
import tempfile
import threading
from pathlib import Path

from asn1crypto import pem
from asn1crypto import x509 as asn1_x509
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_der_private_key,
)

from app.core.config import SIGNING_CA_DIR, get_master_key
from app.services.signing import rsa as signing_rsa
from app.services.signing import x509 as signing_x509

CERTIFICATE_FILE = "ca.pem"
KEY_FILE = "ca.key.enc"
CA_AAD = b"siarsip-root-ca-v1"
ENV_CERTIFICATE = "SIGNING_CA_CERT_PEM"
ENV_KEY = "SIGNING_CA_KEY_ENC"

_lock = threading.Lock()

__all__ = [
    "CERTIFICATE_FILE",
    "KEY_FILE",
    "ENV_CERTIFICATE",
    "ENV_KEY",
    "ca_directory",
    "ensure_ca",
    "export_environment",
    "certificate_der",
    "certificate_pem",
    "certificate_fingerprint",
]


def ca_directory() -> Path:
    path = Path(SIGNING_CA_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _atomic_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _seal_private_key(private_key: rsa.RSAPrivateKey) -> bytes:
    raw = private_key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())
    nonce = os.urandom(12)
    sealed = AESGCM(get_master_key()).encrypt(nonce, raw, CA_AAD)
    return nonce + sealed


def _open_private_key(sealed: bytes) -> rsa.RSAPrivateKey:
    if len(sealed) < 12 + 16:
        raise ValueError("Kunci privat Root CA terpotong")
    raw = AESGCM(get_master_key()).decrypt(sealed[:12], sealed[12:], CA_AAD)
    key = load_der_private_key(raw, password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("Kunci privat Root CA bukan RSA")
    return key


def _read_pem(data: bytes) -> bytes:
    if pem.detect(data):
        _, _, der_bytes = pem.unarmor(data)
        return der_bytes
    return data


def _validate(der: bytes, private_key: rsa.RSAPrivateKey) -> None:
    certificate = asn1_x509.Certificate.load(der)
    if not signing_x509.verify_ca_certificate(certificate):
        raise RuntimeError("Sertifikat Root CA tidak valid")
    expected = signing_rsa.spki_der(private_key.public_key())
    actual = certificate["tbs_certificate"]["subject_public_key_info"].dump()
    if expected != actual:
        raise RuntimeError("Kunci privat Root CA tidak cocok dengan sertifikatnya")


def _from_environment() -> tuple[bytes, rsa.RSAPrivateKey] | None:
    """Load the CA from env vars; return None when they are not configured."""
    cert_value = os.getenv(ENV_CERTIFICATE)
    key_value = os.getenv(ENV_KEY)
    if not cert_value and not key_value:
        return None
    if not cert_value or not key_value:
        raise RuntimeError(
            f"Atur kedua variabel {ENV_CERTIFICATE} dan {ENV_KEY} bersamaan"
        )
    der = _read_pem(cert_value.strip().encode("utf-8"))
    sealed = base64.b64decode("".join(key_value.split()))
    private_key = _open_private_key(sealed)
    _validate(der, private_key)
    return der, private_key


def ensure_ca() -> tuple[bytes, rsa.RSAPrivateKey]:
    """Return ``(certificate_der, private_key)``, creating the CA if necessary."""
    from_env = _from_environment()
    if from_env is not None:
        return from_env

    directory = ca_directory()
    cert_path = directory / CERTIFICATE_FILE
    key_path = directory / KEY_FILE

    with _lock:
        if cert_path.exists() and key_path.exists():
            der = _read_pem(cert_path.read_bytes())
            private_key = _open_private_key(key_path.read_bytes())
            _validate(der, private_key)
            return der, private_key

        private_key = signing_rsa.generate_private_key()
        issued = signing_x509.build_root_certificate(private_key)
        pem_bytes = signing_x509.certificate_pem(issued.der).encode("ascii")
        _atomic_write(cert_path, pem_bytes, mode=0o644)
        _atomic_write(key_path, _seal_private_key(private_key))
        return issued.der, private_key


def export_environment() -> tuple[str, str]:
    """Return ``(certificate_pem, base64_encrypted_key)`` for Vercel env vars."""
    der, private_key = ensure_ca()
    return (
        signing_x509.certificate_pem(der),
        base64.b64encode(_seal_private_key(private_key)).decode("ascii"),
    )


def certificate_der() -> bytes:
    return ensure_ca()[0]


def certificate_pem() -> str:
    return signing_x509.certificate_pem(certificate_der())


def certificate_fingerprint() -> bytes:
    return signing_x509.certificate_fingerprint(certificate_der())
