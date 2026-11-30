"""Two-layer sealing of a user's RSA signing key.

Inner layer: AES-256-GCM with KEK = Argon2id(PIN, 16-byte salt, t=3, m=64 MiB,
p=4) over the PKCS#8 DER. Outer layer: AES-256-GCM with MASTER_KEY. Both use
AAD = user_id.bytes + key_id.bytes, so a row moved to another user or key id
fails authentication instead of decrypting.
"""

from __future__ import annotations

import os
from uuid import UUID

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_der_private_key,
)

from app.core.config import get_master_key
from app.schemas.errors.common_error import InvalidPinError

KDF_ALGORITHM = "argon2id"
KDF_TIME_COST = 3
KDF_MEMORY_COST = 65536  # KiB = 64 MiB
KDF_PARALLELISM = 4
KDF_HASH_LENGTH = 32
KDF_SALT_BYTES = 16
NONCE_BYTES = 12

KDF_PARAMS = {
    "algorithm": KDF_ALGORITHM,
    "time_cost": KDF_TIME_COST,
    "memory_cost": KDF_MEMORY_COST,
    "parallelism": KDF_PARALLELISM,
    "hash_length": KDF_HASH_LENGTH,
}

__all__ = [
    "KDF_PARAMS",
    "KDF_SALT_BYTES",
    "seal_private_key",
    "open_private_key",
]


def _aad(user_id: UUID, key_id: UUID) -> bytes:
    return user_id.bytes + key_id.bytes


def derive_pin_key(pin: str, salt: bytes, params: dict | None = None) -> bytes:
    settings = params or KDF_PARAMS
    if settings.get("algorithm") != KDF_ALGORITHM:
        raise ValueError("KDF yang didukung hanya Argon2id")
    return hash_secret_raw(
        pin.encode("utf-8"),
        salt,
        time_cost=int(settings["time_cost"]),
        memory_cost=int(settings["memory_cost"]),
        parallelism=int(settings["parallelism"]),
        hash_len=int(settings["hash_length"]),
        type=Type.ID,
    )


def seal_private_key(
    private_key: rsa.RSAPrivateKey, *, pin: str, user_id: UUID, key_id: UUID
) -> tuple[bytes, bytes, dict]:
    """Return ``(sealed, salt, params)``; store params verbatim in JSON."""
    aad = _aad(user_id, key_id)
    salt = os.urandom(KDF_SALT_BYTES)
    kek = derive_pin_key(pin, salt)
    raw = private_key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())

    inner_nonce = os.urandom(NONCE_BYTES)
    inner = AESGCM(kek).encrypt(inner_nonce, raw, aad)
    outer_nonce = os.urandom(NONCE_BYTES)
    outer = AESGCM(get_master_key()).encrypt(
        outer_nonce, inner_nonce + inner, aad
    )
    return outer_nonce + outer, salt, dict(KDF_PARAMS)


def open_private_key(
    sealed: bytes,
    *,
    pin: str,
    user_id: UUID,
    key_id: UUID,
    params: dict,
    salt: bytes,
) -> rsa.RSAPrivateKey:
    """Unseal one key. A wrong PIN becomes InvalidPinError; nothing is logged."""
    minimum = NONCE_BYTES + 16 + NONCE_BYTES  # outer tag + inner nonce + inner tag
    if len(sealed) < minimum:
        raise InvalidPinError("Kunci tanda tangan rusak atau terpotong")
    aad = _aad(user_id, key_id)
    try:
        inner_blob = AESGCM(get_master_key()).decrypt(
            sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], aad
        )
        inner_nonce, inner = inner_blob[:NONCE_BYTES], inner_blob[NONCE_BYTES:]
        raw = AESGCM(derive_pin_key(pin, salt, params)).decrypt(inner_nonce, inner, aad)
    except (InvalidTag, ValueError, KeyError, TypeError):
        raise InvalidPinError("PIN tanda tangan salah") from None

    key = load_der_private_key(raw, password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise InvalidPinError("Kunci tanda tangan bukan RSA")
    return key
