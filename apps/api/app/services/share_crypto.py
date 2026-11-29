"""Cryptographic primitives for cross-account sharing (Tugas 2).

Key hierarchy:

    MASTER_KEY ──AES-256-GCM──► K_share (one random 32-byte key per grant)
    K_share    ──AES-256-GCM──► copy of each approved file's DEK (+ MAC key)
    K_share    ──AES-256-GCM──► patient snapshot JSON
    requester RSA-OAEP public key ──► token carrying K_share

AADs bind every wrapped value to the row it belongs to:

    share key   : grant_id || owner_id || requester_id
    file key    : grant_id || file_id
    snapshot    : grant_id || patient_id
    OAEP label  : str(grant_id)

The private RSA key never reaches the server. The server only needs the public
key to turn K_share into a token that the requester's browser can open.
"""

import base64
import hashlib
import hmac
import secrets
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_master_key
from app.schemas.errors.common_error import (
    IntegrityError,
    InvalidPublicKeyError,
    ShareTokenError,
)

SHARE_KEY_BYTES = 32
NONCE_BYTES = 12
TOKEN_PREFIX = "SIA-SHARE-1"
FINGERPRINT_BYTES = 16
FINGERPRINT_HEX_LENGTH = FINGERPRINT_BYTES * 2
MIN_RSA_BITS = 3072
MAX_SPKI_BYTES = 16 * 1024


# ---------------------------------------------------------------------------
# AAD builders
# ---------------------------------------------------------------------------


def share_key_aad(grant_id: UUID, owner_id: UUID, requester_id: UUID) -> bytes:
    return grant_id.bytes + owner_id.bytes + requester_id.bytes


def file_key_aad(grant_id: UUID, file_id: UUID) -> bytes:
    return grant_id.bytes + file_id.bytes


def patient_snapshot_aad(grant_id: UUID, patient_id: UUID) -> bytes:
    return grant_id.bytes + patient_id.bytes


# ---------------------------------------------------------------------------
# Symmetric wrapping
# ---------------------------------------------------------------------------


def new_share_key() -> bytes:
    """A fresh AES-256 key per grant. ``secrets`` is the CSPRNG the PRD names."""
    return secrets.token_bytes(SHARE_KEY_BYTES)


def _seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _open(key: bytes, sealed: bytes, aad: bytes) -> bytes:
    if len(sealed) < NONCE_BYTES + 16:
        raise IntegrityError("Data terenkripsi terpotong")
    try:
        return AESGCM(key).decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], aad)
    except InvalidTag:
        raise IntegrityError("Gagal membuka data: kunci salah atau data dimanipulasi") from None


def seal_with_master_key(plaintext: bytes, aad: bytes) -> bytes:
    """AES-256-GCM under MASTER_KEY; used for the encrypted request reason."""
    return _seal(get_master_key(), plaintext, aad)


def open_with_master_key(sealed: bytes, aad: bytes) -> bytes:
    return _open(get_master_key(), sealed, aad)


def wrap_share_key(share_key: bytes, grant_id: UUID, owner_id: UUID, requester_id: UUID) -> bytes:
    """Wrap K_share under MASTER_KEY with a grant/owner/requester AAD."""
    return _seal(
        get_master_key(),
        share_key,
        share_key_aad(grant_id, owner_id, requester_id),
    )


def unwrap_share_key(wrapped: bytes, grant_id: UUID, owner_id: UUID, requester_id: UUID) -> bytes:
    return _open(
        get_master_key(),
        wrapped,
        share_key_aad(grant_id, owner_id, requester_id),
    )


def wrap_with_share_key(secret: bytes, share_key: bytes, aad: bytes) -> bytes:
    return _seal(share_key, secret, aad)


def unwrap_with_share_key(sealed: bytes, share_key: bytes, aad: bytes) -> bytes:
    return _open(share_key, sealed, aad)


def encode_key(key: bytes) -> str:
    return base64.b64encode(key).decode("ascii")


def decode_key(value: str) -> bytes:
    """Decode a client-supplied share key. Any shape error is a wrong key."""
    try:
        raw = base64.b64decode(value, validate=True)
    except Exception:
        raise ShareTokenError("Kunci berbagi harus base64 yang valid") from None
    if len(raw) != SHARE_KEY_BYTES:
        raise ShareTokenError(f"Kunci berbagi harus {SHARE_KEY_BYTES} byte")
    return raw


def keys_equal(left: bytes, right: bytes) -> bool:
    """Constant-time comparison (the PRD names ``hmac.compare_digest``)."""
    return hmac.compare_digest(left, right)


# ---------------------------------------------------------------------------
# Requester RSA key and fingerprint
# ---------------------------------------------------------------------------


def fingerprint_spki(spki_der: bytes) -> str:
    return hashlib.sha256(spki_der).digest()[:FINGERPRINT_BYTES].hex()


def format_fingerprint(fingerprint_hex: str) -> str:
    """32 hex chars -> 8 groups of 4, the form shown to both parties."""
    clean = fingerprint_hex.lower()
    return " ".join(clean[i : i + 4] for i in range(0, len(clean), 4))


def load_public_key(spki_der: bytes) -> rsa.RSAPublicKey:
    if not spki_der or len(spki_der) > MAX_SPKI_BYTES:
        raise InvalidPublicKeyError("Ukuran kunci publik tidak wajar")
    try:
        key = serialization.load_der_public_key(spki_der)
    except Exception:
        raise InvalidPublicKeyError("Kunci publik bukan SPKI DER yang valid") from None

    if not isinstance(key, rsa.RSAPublicKey):
        raise InvalidPublicKeyError("Kunci publik harus RSA")
    if key.key_size < MIN_RSA_BITS:
        raise InvalidPublicKeyError(
            f"Kunci RSA minimal {MIN_RSA_BITS} bit (diterima {key.key_size} bit)"
        )
    if key.public_numbers().e != 65537:
        raise InvalidPublicKeyError("Eksponen publik RSA harus 65537")
    return key


def validate_requester_public_key(encoded: str) -> tuple[bytes, str]:
    """Decode the base64 SPKI sent by the browser and return (DER, fingerprint)."""
    try:
        spki_der = base64.b64decode(encoded, validate=True)
    except Exception:
        raise InvalidPublicKeyError("Kunci publik harus base64 yang valid") from None
    load_public_key(spki_der)  # raises on anything unusable
    return spki_der, fingerprint_spki(spki_der)


def encrypt_share_key(share_key: bytes, spki_der: bytes, grant_id: UUID) -> bytes:
    """RSA-OAEP-3072 with label = grant_id, as required by the PRD."""
    public_key = load_public_key(spki_der)
    oaep = padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()),
        algorithm=hashes.SHA256(),
        label=str(grant_id).encode("ascii"),
    )
    return public_key.encrypt(share_key, oaep)


def build_token(grant_id: UUID, encrypted_key: bytes) -> str:
    payload = base64.urlsafe_b64encode(encrypted_key).rstrip(b"=").decode("ascii")
    return f"{TOKEN_PREFIX}.{grant_id}.{payload}"


def parse_token(token: str) -> tuple[UUID, bytes]:
    """Parse and validate a token, returning (canonical grant id, ciphertext)."""
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise ShareTokenError("Format token harus SIA-SHARE-1.<grant_id>.<data>")
    try:
        grant_id = UUID(parts[1])
    except ValueError:
        raise ShareTokenError("Grant id di dalam token tidak valid") from None
    payload = parts[2]
    try:
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    except Exception:
        raise ShareTokenError("Isi token bukan base64url yang valid") from None
    if len(raw) < 256:
        raise ShareTokenError("Isi token terlalu pendek untuk RSA-OAEP")
    return grant_id, raw


def decrypt_token(
    token: str, private_key: rsa.RSAPrivateKey, *, label: UUID | None = None
) -> bytes:
    """Test/CLI helper mirroring what the requester browser does with WebCrypto."""
    grant_id, ciphertext = parse_token(token)
    oaep = padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()),
        algorithm=hashes.SHA256(),
        label=str(label or grant_id).encode("ascii"),
    )
    return private_key.decrypt(ciphertext, oaep)


__all__ = [
    "SHARE_KEY_BYTES",
    "TOKEN_PREFIX",
    "build_token",
    "decode_key",
    "decrypt_token",
    "encode_key",
    "encrypt_share_key",
    "file_key_aad",
    "fingerprint_spki",
    "format_fingerprint",
    "keys_equal",
    "load_public_key",
    "new_share_key",
    "open_with_master_key",
    "parse_token",
    "patient_snapshot_aad",
    "seal_with_master_key",
    "share_key_aad",
    "unwrap_share_key",
    "unwrap_with_share_key",
    "validate_requester_public_key",
    "wrap_share_key",
    "wrap_with_share_key",
]
