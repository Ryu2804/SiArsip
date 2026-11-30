"""CMS/PKCS#7 SignedData for detached PDF signatures.

Only the DER structure is delegated to asn1crypto; the signed attributes,
SignerInfo, SigningCertificateV2 binding, and every verification step are ours.
The CMS is detached: ``encap_content_info`` is empty, and the document digest
lives in the signed ``messageDigest`` attribute.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime

from asn1crypto import algos, cms, core, x509
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.signing import rsa as signing_rsa
from app.services.signing import x509 as signing_x509

SIGNING_CERTIFICATE_V2_OID = "1.2.840.113549.1.9.16.2.47"

__all__ = [
    "CmsVerificationError",
    "CmsVerification",
    "build_signed_data",
    "verify_signed_data",
    "extract_der",
    "signer_certificate_fingerprint",
    "signing_time_of",
]


class ESSCertIDv2(core.Sequence):
    _fields = [
        ("hash_algorithm", algos.DigestAlgorithm, {"default": {"algorithm": "sha256"}}),
        ("cert_hash", core.OctetString),
    ]


class ESSCertIDv2s(core.SequenceOf):
    _child_spec = ESSCertIDv2


class SigningCertificateV2(core.Sequence):
    _fields = [("certs", ESSCertIDv2s)]


class SigningCertificateV2s(core.SetOf):
    _child_spec = SigningCertificateV2


# asn1crypto 1.5.1 does not ship the RFC 5035 attribute; register it once.
cms.CMSAttributeType._map[SIGNING_CERTIFICATE_V2_OID] = "signing_certificate_v2"
cms.CMSAttribute._oid_specs["signing_certificate_v2"] = SigningCertificateV2s


class CmsVerificationError(Exception):
    """kind is ``invalid`` for bad CMS and ``unknown_signer`` for a foreign CA."""

    def __init__(self, message: str, *, kind: str = "invalid") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class CmsVerification:
    signer_certificate_der: bytes
    signer_name: str
    signer_email: str | None
    signing_time: datetime
    public_key_fingerprint: bytes
    certificate_pem: str


def _cms_time(value: datetime) -> cms.Time:
    value = value.astimezone(UTC)
    if 1950 <= value.year <= 2049:
        return cms.Time({"utc_time": value})
    return cms.Time({"generalized_time": value})


def build_signed_data(
    *,
    document_digest: bytes,
    signing_time: datetime,
    signer_certificate_der: bytes,
    root_certificate_der: bytes,
    private_key: rsa.RSAPrivateKey,
) -> bytes:
    """Assemble a detached SignedData with a SHA-256 RSASSA-PKCS1-v1_5 signature."""
    signer_cert = x509.Certificate.load(signer_certificate_der)
    root_cert = x509.Certificate.load(root_certificate_der)

    signed_attrs = cms.CMSAttributes(
        [
            cms.CMSAttribute({"type": "content_type", "values": ["data"]}),
            cms.CMSAttribute(
                {"type": "signing_time", "values": [_cms_time(signing_time)]}
            ),
            cms.CMSAttribute(
                {"type": "message_digest", "values": [core.OctetString(document_digest)]}
            ),
            cms.CMSAttribute(
                {
                    "type": "signing_certificate_v2",
                    "values": [
                        SigningCertificateV2(
                            {
                                "certs": [
                                    ESSCertIDv2(
                                        {
                                            "cert_hash": hashlib.sha256(
                                                signer_certificate_der
                                            ).digest()
                                        }
                                    )
                                ]
                            }
                        )
                    ],
                }
            ),
        ]
    )

    attributes_der = signed_attrs.dump()  # DER SET OF, tag 0x31
    signature = signing_rsa.sign_digest(
        private_key, hashlib.sha256(attributes_der).digest()
    )

    signer_info = cms.SignerInfo(
        {
            "version": "v1",
            "sid": cms.SignerIdentifier(
                {
                    "issuer_and_serial_number": cms.IssuerAndSerialNumber(
                        {
                            "issuer": signer_cert.issuer,
                            "serial_number": signer_cert.serial_number,
                        }
                    )
                }
            ),
            "digest_algorithm": {"algorithm": "sha256"},
            "signed_attrs": signed_attrs,
            "signature_algorithm": {"algorithm": "rsassa_pkcs1v15"},
            "signature": signature,
        }
    )

    signed_data = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [{"algorithm": "sha256"}],
            "encap_content_info": {"content_type": "data"},
            "certificates": cms.CertificateSet([signer_cert, root_cert]),
            "signer_infos": [signer_info],
        }
    )
    return cms.ContentInfo(
        {"content_type": "signed_data", "content": signed_data}
    ).dump()


def extract_der(data: bytes) -> bytes:
    """Return the first DER object, ignoring the zero padding of /Contents."""
    if len(data) < 2 or data[0] != 0x30:
        raise CmsVerificationError("Isi tanda tangan bukan struktur DER")
    first = data[1]
    if first < 0x80:
        length = first
        header = 2
    elif first == 0x80:
        raise CmsVerificationError("DER tidak boleh memakai panjang tak terbatas")
    else:
        count = first & 0x7F
        if count > 4 or len(data) < 2 + count:
            raise CmsVerificationError("Header DER rusak")
        length = int.from_bytes(data[2 : 2 + count], "big")
        header = 2 + count
    total = header + length
    if total > len(data):
        raise CmsVerificationError("Struktur DER terpotong")
    if any(data[total:]):
        raise CmsVerificationError("Ada data bukan nol setelah CMS")
    return data[:total]


def _attribute(signed_attrs: cms.CMSAttributes, name: str):
    for attribute in signed_attrs:
        if attribute["type"].native == name:
            return attribute
    return None


def _certificate_from_choice(choice) -> x509.Certificate | None:
    try:
        if choice.name == "certificate":
            return choice.chosen
    except Exception:
        return None
    return None


def _find_signer(
    certificates: list[x509.Certificate], signer_info: cms.SignerInfo
) -> x509.Certificate | None:
    sid = signer_info["sid"]
    if sid.name != "issuer_and_serial_number":
        return None
    issuer = sid.chosen["issuer"]
    serial = sid.chosen["serial_number"].native
    for certificate in certificates:
        if certificate.serial_number == serial and certificate.issuer.dump() == issuer.dump():
            return certificate
    return None


def _signing_time(signed_attrs: cms.CMSAttributes) -> datetime:
    attribute = _attribute(signed_attrs, "signing_time")
    if attribute is None or len(attribute["values"]) != 1:
        raise CmsVerificationError("Atribut signingTime tidak ada")
    value = attribute["values"][0].native
    if not isinstance(value, datetime):
        raise CmsVerificationError("signingTime bukan waktu yang valid")
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def signing_time_of(der: bytes) -> datetime:
    return _signing_time(_parse(der)[0]["signed_attrs"])


def signer_certificate_fingerprint(der: bytes) -> bytes:
    signer = _parse(der)[1]
    return hashlib.sha256(
        signer["tbs_certificate"]["subject_public_key_info"].dump()
    ).digest()


def _parse(der: bytes) -> tuple[cms.SignerInfo, x509.Certificate]:
    try:
        content_info = cms.ContentInfo.load(der)
    except Exception as exc:
        raise CmsVerificationError("CMS tidak dapat dibaca") from exc
    if content_info["content_type"].native != "signed_data":
        raise CmsVerificationError("Bukan CMS SignedData")
    signed_data = content_info["content"]
    signer_infos = signed_data["signer_infos"]
    if len(signer_infos) != 1:
        raise CmsVerificationError("Harus ada tepat satu penanda tangan")
    signer_info = signer_infos[0]
    certificates = [
        certificate
        for choice in signed_data["certificates"]
        if (certificate := _certificate_from_choice(choice)) is not None
    ]
    signer = _find_signer(certificates, signer_info)
    if signer is None:
        raise CmsVerificationError(
            "Sertifikat penanda tangan tidak ditemukan", kind="unknown_signer"
        )
    return signer_info, signer


def verify_signed_data(
    der: bytes,
    *,
    document_digest: bytes,
    root_certificate_der: bytes,
) -> CmsVerification:
    """Verify messageDigest, signed attributes, chain, and key usage."""
    signer_info, signer_cert = _parse(der)

    if signer_info["digest_algorithm"]["algorithm"].native != "sha256":
        raise CmsVerificationError("Algoritma digest bukan SHA-256")
    signature_algorithm = signer_info["signature_algorithm"]["algorithm"].native
    if signature_algorithm not in ("rsassa_pkcs1v15", "sha256_rsa"):
        raise CmsVerificationError("Algoritma tanda tangan tidak didukung")

    signed_attrs = signer_info["signed_attrs"]
    if signed_attrs is None or not len(signed_attrs):
        raise CmsVerificationError("Atribut bertanda tangan tidak ada")

    content_type = _attribute(signed_attrs, "content_type")
    if content_type is None or content_type["values"][0].native != "data":
        raise CmsVerificationError("contentType bukan data")

    digest_attr = _attribute(signed_attrs, "message_digest")
    if digest_attr is None or len(digest_attr["values"]) != 1:
        raise CmsVerificationError("messageDigest tidak ada")
    if not hmac.compare_digest(digest_attr["values"][0].native, document_digest):
        raise CmsVerificationError("Isi PDF berubah: messageDigest tidak cocok")

    signing_certificate = _attribute(signed_attrs, "signing_certificate_v2")
    if signing_certificate is None or len(signing_certificate["values"]) != 1:
        raise CmsVerificationError("signingCertificateV2 tidak ada")
    certs = signing_certificate["values"][0]["certs"]
    if len(certs) != 1:
        raise CmsVerificationError("signingCertificateV2 harus memuat satu sertifikat")
    expected_hash = certs[0]["cert_hash"].native
    actual_hash = hashlib.sha256(signer_cert.dump()).digest()
    if not hmac.compare_digest(expected_hash, actual_hash):
        raise CmsVerificationError("Sertifikat tidak cocok dengan signingCertificateV2")

    signing_time = _signing_time(signed_attrs)

    root_cert = x509.Certificate.load(root_certificate_der)
    if not signing_x509.verify_ca_certificate(root_cert):
        raise CmsVerificationError("Sertifikat Root CA tidak valid")
    if signer_cert.issuer.dump() != root_cert.subject.dump():
        raise CmsVerificationError(
            "Penanda tangan bukan dari SiArsip Root CA", kind="unknown_signer"
        )
    if not signing_x509.verify_certificate_signature(signer_cert, root_cert):
        raise CmsVerificationError(
            "Rantai sertifikat tidak valid", kind="unknown_signer"
        )
    if not signing_x509.verify_certificate_validity(root_cert, signing_time):
        raise CmsVerificationError("Root CA tidak berlaku pada waktu tanda tangan")
    if not signing_x509.verify_certificate_validity(signer_cert, signing_time):
        raise CmsVerificationError("Sertifikat penanda tangan tidak berlaku")
    if not signing_x509.verify_leaf_certificate(signer_cert):
        raise CmsVerificationError("Sertifikat tidak boleh dipakai menandatangani")

    signer_key = signing_rsa.public_key_from_spki(
        signer_cert["tbs_certificate"]["subject_public_key_info"].dump()
    )
    # The parsed attribute is [0] IMPLICIT; re-encode as the DER SET that was signed.
    attributes_der = signed_attrs.untag().dump()
    digest = hashlib.sha256(attributes_der).digest()
    if not signing_rsa.verify_digest(
        signer_key, digest, signer_info["signature"].native
    ):
        raise CmsVerificationError("Tanda tangan RSA tidak sah")

    spki = signer_cert["tbs_certificate"]["subject_public_key_info"].dump()
    return CmsVerification(
        signer_certificate_der=signer_cert.dump(),
        signer_name=signer_cert.subject.human_friendly,
        signer_email=signing_x509.certificate_email(signer_cert.dump()),
        signing_time=signing_time,
        public_key_fingerprint=hashlib.sha256(spki).digest(),
        certificate_pem=signing_x509.certificate_pem(signer_cert.dump()),
    )
