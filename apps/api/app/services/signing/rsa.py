"""RSASSA-PKCS1-v1_5 with SHA-256, written from the primitives.

The only things borrowed from ``cryptography`` here are key generation and key
parsing. Padding, blinding, modular exponentiation, and the full-block
comparison are ours: ``private_key.sign()`` / ``public_key.verify()`` are never
called.

The same function signs documents, signs user certificates (Root CA), and
verifies both. Verification rebuilds EMSA-PKCS1-v1_5 from the digest and
compares every byte; the encoded block is never parsed (Bleichenbacher 2006).
"""

from __future__ import annotations

import hashlib
import hmac
import math
import secrets

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEY_BITS = 3072
PUBLIC_EXPONENT = 65537
SHA256_DIGEST_LENGTH = 32

# DER DigestInfo prefix for SHA-256: SEQUENCE { AlgorithmIdentifier, OCTET STRING }
SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")

__all__ = [
    "KEY_BITS",
    "PUBLIC_EXPONENT",
    "SHA256_DIGEST_LENGTH",
    "generate_private_key",
    "public_key_from_spki",
    "spki_der",
    "emsa_pkcs1_v15",
    "sign_digest",
    "verify_digest",
]


class SignatureVerificationError(Exception):
    """Raised internally when a self-check fails; callers fail closed."""


def generate_private_key() -> rsa.RSAPrivateKey:
    """RSA-3072 with e = 65537 (TT-01)."""
    return rsa.generate_private_key(public_exponent=PUBLIC_EXPONENT, key_size=KEY_BITS)


def public_key_from_spki(spki: bytes) -> rsa.RSAPublicKey:
    key = serialization.load_der_public_key(spki)
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError("SPKI does not contain an RSA public key")
    return key


def spki_der(public_key: rsa.RSAPublicKey) -> bytes:
    return public_key.public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _modulus_bytes(key: rsa.RSAPublicKey | rsa.RSAPrivateKey) -> int:
    if isinstance(key, rsa.RSAPrivateKey):
        key = key.public_key()
    return (key.key_size + 7) // 8


def emsa_pkcs1_v15(digest: bytes, modulus_bytes: int) -> bytes:
    """EM = 00 || 01 || FF..FF || 00 || DigestInfo(SHA-256)."""
    if len(digest) != SHA256_DIGEST_LENGTH:
        raise ValueError("SHA-256 digest must be exactly 32 bytes")
    encoded = SHA256_DIGEST_INFO + digest
    if modulus_bytes < len(encoded) + 11:
        raise ValueError("RSA modulus is too short for PKCS#1 v1.5")
    padding = b"\xff" * (modulus_bytes - len(encoded) - 3)
    return b"\x00\x01" + padding + b"\x00" + encoded


def sign_digest(private_key: rsa.RSAPrivateKey, digest: bytes) -> bytes:
    """Sign a SHA-256 digest with blinding, then self-verify the result."""
    numbers = private_key.private_numbers()
    public_numbers = numbers.public_numbers
    n = public_numbers.n
    e = public_numbers.e
    d = numbers.d
    k = (n.bit_length() + 7) // 8

    message = int.from_bytes(emsa_pkcs1_v15(digest, k), "big")
    if message >= n:
        raise ValueError("EMSA encoding is not smaller than the modulus")

    # Blinding: s = (m * r^e)^d * r^-1 mod n. pow() is not constant time, but
    # the exponent is now uncorrelated with d (Kocher 1996).
    while True:
        r = secrets.randbelow(n - 2) + 2
        if math.gcd(r, n) == 1:
            break
    blinded = (message * pow(r, e, n)) % n
    signed_blinded = pow(blinded, d, n)
    signature = (signed_blinded * pow(r, -1, n)) % n
    raw = signature.to_bytes(k, "big")

    if not verify_digest(public_numbers, digest, raw):
        raise SignatureVerificationError("RSA self-check failed")
    return raw


def _public_numbers(key: rsa.RSAPublicKey) -> rsa.RSAPublicNumbers:
    if isinstance(key, rsa.RSAPublicKey):
        return key.public_numbers()
    raise TypeError("verify_digest needs an RSAPublicKey")


def verify_digest(
    public_key: rsa.RSAPublicKey | rsa.RSAPublicNumbers,
    digest: bytes,
    signature: bytes,
) -> bool:
    """Full-block verification. Any malformed input simply returns False."""
    if len(digest) != SHA256_DIGEST_LENGTH:
        return False
    if isinstance(public_key, rsa.RSAPublicKey):
        numbers = public_key.public_numbers()
    else:
        numbers = public_key
    n = numbers.n
    e = numbers.e
    k = (n.bit_length() + 7) // 8

    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False

    recovered = pow(s, e, n).to_bytes(k, "big")
    expected = emsa_pkcs1_v15(digest, k)
    return hmac.compare_digest(recovered, expected)


def sha256_digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()
