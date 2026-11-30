"""X.509 v3 certificates for the internal SiArsip Root CA.

TBSCertificate is assembled with asn1crypto (DER encoding only); the signature
over it is produced by :mod:`app.services.signing.rsa`, the same hand-written
RSASSA-PKCS1-v1_5 function used for PDFs. Chain verification also goes through
that function, so the Root CA and the document signature cannot drift apart.
"""

from __future__ import annotations

import hashlib
import secrets
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from asn1crypto import core, x509
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.signing import rsa as signing_rsa

ROOT_COMMON_NAME = "SiArsip Root CA"
ORGANIZATION = "SiArsip"
COUNTRY = "ID"
ROOT_VALIDITY_DAYS = 3650
USER_VALIDITY_DAYS = 730
CLOCK_SKEW = timedelta(minutes=5)
SHA256_RSA_OID = "1.2.840.113549.1.1.11"

__all__ = [
    "ROOT_COMMON_NAME",
    "ROOT_VALIDITY_DAYS",
    "USER_VALIDITY_DAYS",
    "CertificateError",
    "IssuedCertificate",
    "build_root_certificate",
    "build_user_certificate",
    "verify_certificate_signature",
    "verify_certificate_validity",
    "verify_ca_certificate",
    "verify_leaf_certificate",
    "certificate_fingerprint",
    "certificate_pem",
    "certificate_subject",
    "certificate_email",
]


class CertificateError(Exception):
    """A certificate failed a structural, chain, usage, or validity check."""


@dataclass(frozen=True)
class IssuedCertificate:
    der: bytes
    not_before: datetime
    not_after: datetime
    serial_number: int

    @property
    def certificate(self) -> x509.Certificate:
        return x509.Certificate.load(self.der)


def _serial() -> int:
    # Positive, at most 20 octets, never zero.
    return secrets.randbits(126) | (1 << 125)


def _name(common_name: str, email: str | None = None) -> x509.Name:
    values: dict[str, str] = {
        "common_name": common_name[:64],
        "organization_name": ORGANIZATION,
        "country_name": COUNTRY,
    }
    if email:
        values["email_address"] = email
    return x509.Name.build(values)
def _extensions(exts: list[x509.Extension]) -> list[x509.Extension]:
    return exts


def _key_identifier(spki_info: x509.PublicKeyInfo) -> bytes:
    """RFC 5280 method 1: SHA-1 over the subjectPublicKey BIT STRING bits.

    ``contents[0]`` is the unused-bits octet, which the RFC excludes.
    """
    bits = spki_info["public_key"].contents[1:]
    return hashlib.sha1(bits).digest()


def _build_certificate(
    *,
    subject: x509.Name,
    subject_spki: bytes,
    issuer: x509.Name,
    issuer_private_key: rsa.RSAPrivateKey,
    serial: int,
    not_before: datetime,
    not_after: datetime,
    extensions: list[x509.Extension],
) -> x509.Certificate:
    tbs = x509.TbsCertificate(
        {
            "version": "v3",
            "serial_number": serial,
            "signature": {"algorithm": "sha256_rsa"},
            "issuer": issuer,
            "validity": {
                "not_before": x509.Time({"utc_time": not_before.astimezone(UTC)}),
                "not_after": x509.Time({"utc_time": not_after.astimezone(UTC)}),
            },
            "subject": subject,
            "subject_public_key_info": x509.PublicKeyInfo.load(subject_spki),
            "extensions": _extensions(extensions),
        }
    )
    signature = signing_rsa.sign_digest(
        issuer_private_key, hashlib.sha256(tbs.dump()).digest()
    )
    return x509.Certificate(
        {
            "tbs_certificate": tbs,
            "signature_algorithm": {"algorithm": "sha256_rsa"},
            "signature_value": signature,
        }
    )


def build_root_certificate(
    private_key: rsa.RSAPrivateKey, *, now: datetime | None = None
) -> IssuedCertificate:
    """Self-signed CA certificate, valid for 10 years (Tugas 3 design)."""
    now = now or datetime.now(UTC)
    not_before = now - CLOCK_SKEW
    not_after = now + timedelta(days=ROOT_VALIDITY_DAYS)
    name = _name(ROOT_COMMON_NAME)
    spki = signing_rsa.spki_der(private_key.public_key())

    extensions = [
        x509.Extension(
            {
                "extn_id": "basic_constraints",
                "critical": True,
                "extn_value": x509.BasicConstraints({"ca": True, "path_len_constraint": 0}),
            }
        ),
        x509.Extension(
            {
                "extn_id": "key_usage",
                "critical": True,
                "extn_value": x509.KeyUsage({"key_cert_sign", "crl_sign"}),
            }
        ),
        x509.Extension(
            {
                "extn_id": "key_identifier",
                "critical": False,
                "extn_value": core.OctetString(
                    _key_identifier(x509.PublicKeyInfo.load(spki))
                ),
            }
        ),
    ]

    serial = _serial()
    cert = _build_certificate(
        subject=name,
        subject_spki=spki,
        issuer=name,
        issuer_private_key=private_key,
        serial=serial,
        not_before=not_before,
        not_after=not_after,
        extensions=extensions,
    )
    der = cert.dump()
    if not verify_certificate_signature(cert, cert):
        raise CertificateError("Root CA self-signature failed")
    return IssuedCertificate(
        der=der, not_before=not_before, not_after=not_after, serial_number=serial
    )


def build_user_certificate(
    *,
    user_name: str,
    user_email: str,
    public_key_spki: bytes,
    root_certificate_der: bytes,
    root_private_key: rsa.RSAPrivateKey,
    now: datetime | None = None,
) -> IssuedCertificate:
    """End-entity certificate bound to the account name and email (TT-02)."""
    now = now or datetime.now(UTC)
    root = x509.Certificate.load(root_certificate_der)
    not_before = now - CLOCK_SKEW
    not_after = now + timedelta(days=USER_VALIDITY_DAYS)
    subject = _name(user_name, user_email)
    spki_info = x509.PublicKeyInfo.load(public_key_spki)

    extensions = [
        x509.Extension(
            {
                "extn_id": "basic_constraints",
                "critical": True,
                "extn_value": x509.BasicConstraints({"ca": False}),
            }
        ),
        x509.Extension(
            {
                "extn_id": "key_usage",
                "critical": True,
                "extn_value": x509.KeyUsage({"digital_signature", "non_repudiation"}),
            }
        ),
        x509.Extension(
            {
                "extn_id": "subject_alt_name",
                "critical": False,
                "extn_value": x509.GeneralNames(
                    [x509.GeneralName({"rfc822_name": user_email})]
                ),
            }
        ),
        x509.Extension(
            {
                "extn_id": "key_identifier",
                "critical": False,
                "extn_value": core.OctetString(_key_identifier(spki_info)),
            }
        ),
        x509.Extension(
            {
                "extn_id": "authority_key_identifier",
                "critical": False,
                "extn_value": x509.AuthorityKeyIdentifier(
                    {
                        "key_identifier": _key_identifier(
                            root["tbs_certificate"]["subject_public_key_info"]
                        )
                    }
                ),
            }
        ),
    ]

    serial = _serial()
    cert = _build_certificate(
        subject=subject,
        subject_spki=public_key_spki,
        issuer=root.subject,
        issuer_private_key=root_private_key,
        serial=serial,
        not_before=not_before,
        not_after=not_after,
        extensions=extensions,
    )
    der = cert.dump()
    if not verify_certificate_signature(cert, root):
        raise CertificateError("User certificate signature failed")
    return IssuedCertificate(
        der=der, not_before=not_before, not_after=not_after, serial_number=serial
    )


def _extension(cert: x509.Certificate, name: str):
    for extension in cert["tbs_certificate"]["extensions"]:
        if extension["extn_id"].native == name:
            return extension["extn_value"].parsed
    return None


def verify_certificate_signature(
    certificate: x509.Certificate, issuer: x509.Certificate
) -> bool:
    """Verify one certificate with the issuer's public key, ours only."""
    try:
        if certificate.issuer.dump() != issuer.subject.dump():
            return False
        algorithm = certificate["signature_algorithm"]["algorithm"].native
        if algorithm != "sha256_rsa":
            return False
        issuer_key = signing_rsa.public_key_from_spki(
            issuer["tbs_certificate"]["subject_public_key_info"].dump()
        )
        digest = hashlib.sha256(certificate["tbs_certificate"].dump()).digest()
        return signing_rsa.verify_digest(
            issuer_key, digest, certificate["signature_value"].native
        )
    except Exception:
        return False


def verify_certificate_validity(
    certificate: x509.Certificate, at_time: datetime
) -> bool:
    try:
        if at_time.tzinfo is None:
            at_time = at_time.replace(tzinfo=UTC)
        validity = certificate["tbs_certificate"]["validity"]
        not_before = validity["not_before"].native
        not_after = validity["not_after"].native
        return not_before <= at_time <= not_after
    except Exception:
        return False


def verify_ca_certificate(certificate: x509.Certificate) -> bool:
    """CA:TRUE, keyCertSign, and a valid self-signature."""
    try:
        constraints = _extension(certificate, "basic_constraints")
        if constraints is None or not constraints["ca"].native:
            return False
        usage = _extension(certificate, "key_usage")
        if usage is not None and "key_cert_sign" not in usage.native:
            return False
        return verify_certificate_signature(certificate, certificate)
    except Exception:
        return False


def verify_leaf_certificate(certificate: x509.Certificate) -> bool:
    """End entity: not a CA and allowed to sign documents."""
    try:
        constraints = _extension(certificate, "basic_constraints")
        if constraints is not None and constraints["ca"].native:
            return False
        usage = _extension(certificate, "key_usage")
        if usage is not None:
            native = usage.native
            if "digital_signature" not in native and "non_repudiation" not in native:
                return False
        return True
    except Exception:
        return False


def certificate_fingerprint(certificate_der: bytes) -> bytes:
    return hashlib.sha256(certificate_der).digest()


def certificate_pem(certificate_der: bytes) -> str:
    return ssl.DER_cert_to_PEM_cert(certificate_der)


def certificate_subject(certificate_der: bytes) -> str:
    cert = x509.Certificate.load(certificate_der)
    return cert.subject.human_friendly


def certificate_common_name(certificate_der: bytes) -> str:
    """Short subject label used in UI badges and the visible PDF box."""
    certificate = x509.Certificate.load(certificate_der)
    for rdn in certificate.subject.chosen:
        for attribute in rdn:
            if attribute["type"].native == "common_name":
                return str(attribute["value"].native)
    return certificate.subject.human_friendly


def certificate_email(certificate_der: bytes) -> str | None:
    cert = x509.Certificate.load(certificate_der)
    for rdn in cert.subject.chosen:
        for attribute in rdn:
            if attribute["type"].native == "email_address":
                return str(attribute["value"].native)
    subject_alt_name = _extension(cert, "subject_alt_name")
    if subject_alt_name is not None:
        for general_name in subject_alt_name:
            if general_name.name == "rfc822_name":
                return str(general_name.chosen.native)
    return None


def certificate_serial(certificate_der: bytes) -> int:
    return int(x509.Certificate.load(certificate_der).serial_number)


def public_key_fingerprint(public_key_spki: bytes) -> bytes:
    return hashlib.sha256(public_key_spki).digest()


def raw_public_key(certificate: x509.Certificate) -> core.OctetBitString:
    return certificate["tbs_certificate"]["subject_public_key_info"]["public_key"]
