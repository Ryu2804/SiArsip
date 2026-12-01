"""Tugas 3 tests. Library sign/verify are used only as a comparison oracle."""

import hashlib
import os
from datetime import UTC, datetime
from io import BytesIO

import pytest
from asn1crypto import x509 as asn1_x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from pypdf import PdfWriter

from app.services.signing import ca, cms, keys, pdf, rsa, x509
from app.services.signing.cms import CmsVerificationError

SIGNER = "dr. Sari"
EMAIL = "sari@example.com"


@pytest.fixture(scope="module")
def root_key():
    return rsa.generate_private_key()


@pytest.fixture(scope="module")
def root_cert(root_key):
    return x509.build_root_certificate(root_key)


@pytest.fixture(scope="module")
def signer_key():
    return rsa.generate_private_key()


@pytest.fixture(scope="module")
def signer_cert(root_key, root_cert, signer_key):
    return x509.build_user_certificate(
        user_name=SIGNER,
        user_email=EMAIL,
        public_key_spki=rsa.spki_der(signer_key.public_key()),
        root_certificate_der=root_cert.der,
        root_private_key=root_key,
    )


@pytest.fixture(scope="module")
def plain_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_blank_page(width=612, height=792)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


# ---------- RSA primitives ----------


class TestRSA:
    def test_signature_matches_cryptography(self, signer_key):
        for message in (b"a", b"surat rujukan", os.urandom(128)):
            ours = rsa.sign_digest(signer_key, hashlib.sha256(message).digest())
            theirs = signer_key.sign(message, padding.PKCS1v15(), hashes.SHA256())
            assert ours == theirs

    def test_cross_verification(self, signer_key):
        message = b"informed consent"
        digest = hashlib.sha256(message).digest()
        ours = rsa.sign_digest(signer_key, digest)
        assert (
            signer_key.public_key().verify(ours, message, padding.PKCS1v15(), hashes.SHA256())
            is None
        )
        theirs = signer_key.sign(message, padding.PKCS1v15(), hashes.SHA256())
        assert rsa.verify_digest(signer_key.public_key(), digest, theirs)

    def test_rejects_corrupted_signatures(self, signer_key):
        digest = hashlib.sha256(b"resume medis").digest()
        signature = rsa.sign_digest(signer_key, digest)
        bad_bit = bytearray(signature)
        bad_bit[-1] ^= 1
        assert not rsa.verify_digest(signer_key.public_key(), digest, bytes(bad_bit))
        assert not rsa.verify_digest(signer_key.public_key(), digest, signature[:-1])
        n = signer_key.public_key().public_numbers().n
        assert not rsa.verify_digest(signer_key.public_key(), digest, (n).to_bytes(384, "big"))

    def test_blinding_does_not_change_signature(self, signer_key):
        digest = hashlib.sha256(b"blinding").digest()
        numbers = signer_key.private_numbers()
        n = numbers.public_numbers.n
        d = numbers.d
        em = int.from_bytes(rsa.emsa_pkcs1_v15(digest, 384), "big")
        unblinded = pow(em, d, n).to_bytes(384, "big")
        assert rsa.sign_digest(signer_key, digest) == unblinded


# ---------- X.509 ----------


class TestX509:
    def test_chain_and_usage(self, root_key, root_cert, signer_cert):
        root = asn1_x509.Certificate.load(root_cert.der)
        leaf = asn1_x509.Certificate.load(signer_cert.der)
        assert x509.verify_ca_certificate(root)
        assert x509.verify_certificate_signature(leaf, root)
        assert x509.verify_leaf_certificate(leaf)
        assert x509.verify_certificate_validity(leaf, datetime.now(UTC))
        assert x509.certificate_email(signer_cert.der) == EMAIL
        assert SIGNER in x509.certificate_subject(signer_cert.der)

    def test_foreign_key_cannot_verify(self, signer_cert, root_cert):
        other = rsa.generate_private_key()
        other_root = x509.build_root_certificate(other)
        assert not x509.verify_certificate_signature(
            asn1_x509.Certificate.load(signer_cert.der), asn1_x509.Certificate.load(other_root.der)
        )


# ---------- CMS ----------


class TestCMS:
    def test_roundtrip_and_rejections(self, root_key, root_cert, signer_key, signer_cert):
        digest = hashlib.sha256(b"document").digest()
        now = datetime.now(UTC)
        der = cms.build_signed_data(
            document_digest=digest,
            signing_time=now,
            signer_certificate_der=signer_cert.der,
            root_certificate_der=root_cert.der,
            private_key=signer_key,
        )
        result = cms.verify_signed_data(
            der, document_digest=digest, root_certificate_der=root_cert.der
        )
        assert result.signer_email == EMAIL
        assert result.public_key_fingerprint == hashlib.sha256(
            rsa.spki_der(signer_key.public_key())
        ).digest()
        assert abs((result.signing_time - now).total_seconds()) < 5

        with pytest.raises(CmsVerificationError):
            cms.verify_signed_data(
                der,
                document_digest=hashlib.sha256(b"other").digest(),
                root_certificate_der=root_cert.der,
            )

        foreign_root = rsa.generate_private_key()
        with pytest.raises(CmsVerificationError) as exc:
            cms.verify_signed_data(
                der,
                document_digest=digest,
                root_certificate_der=x509.build_root_certificate(foreign_root).der,
            )
        assert exc.value.kind == "unknown_signer"

        assert cms.extract_der(der + b"\x00" * 100) == der
        with pytest.raises(CmsVerificationError):
            cms.extract_der(der + b"\x01")


# ---------- PDF ----------


class TestPDF:
    def _sign(self, root_cert, root_key, signer_key, signer_cert, plain_pdf, reason="Rujukan"):
        return pdf.sign_pdf(
            plain_pdf,
            private_key=signer_key,
            signer_certificate_der=signer_cert.der,
            root_certificate_der=root_cert.der,
            signing_time=datetime.now(UTC),
            signer_name=SIGNER,
            reason=reason,
            fingerprint=hashlib.sha256(rsa.spki_der(signer_key.public_key())).digest(),
        )

    def test_sign_verify_and_tampering(
        self, root_cert, root_key, signer_key, signer_cert, plain_pdf
    ):
        signed = self._sign(root_cert, root_key, signer_key, signer_cert, plain_pdf)
        assert signed.data.startswith(plain_pdf)
        assert signed.byte_range[0] == 0
        result = pdf.verify_pdf(signed.data, root_certificate_der=root_cert.der)
        assert result.status == "valid"
        assert result.signature is not None
        assert result.signature.document_digest == signed.document_digest
        assert result.signature.reason == "Rujukan"
        assert not result.signature.trailing_bytes

        changed = bytearray(signed.data)
        changed[200] ^= 0xFF
        result = pdf.verify_pdf(bytes(changed), root_certificate_der=root_cert.der)
        assert result.status == "invalid"

        appended = signed.data + b"\n% new content\n"
        assert (
            pdf.verify_pdf(appended, root_certificate_der=root_cert.der).status
            == "modified_after"
        )

        assert pdf.verify_pdf(plain_pdf, root_certificate_der=root_cert.der).status == "unsigned"
        result = pdf.verify_pdf(b"not a pdf", root_certificate_der=root_cert.der)
        assert result.status == "unreadable"

        with pytest.raises(pdf.PdfSigningError):
            self._sign(root_cert, root_key, signer_key, signer_cert, signed.data)

    def test_broken_byte_range_is_unreadable(
        self, root_cert, root_key, signer_key, signer_cert, plain_pdf
    ):
        signed = self._sign(root_cert, root_key, signer_key, signer_cert, plain_pdf)
        broken = bytearray(signed.data)
        marker = broken.rfind(b"/ByteRange ")
        start = marker + len(b"/ByteRange ")
        end = broken.find(b"]", start) + 1
        broken[start:end] = pdf._byte_range_text(10, 20, 30)
        result = pdf.verify_pdf(bytes(broken), root_certificate_der=root_cert.der)
        assert result.status == "unreadable"


# ---------- key sealing and CA ----------


class TestKeyStorage:
    def test_pin_argon2id_seal_and_aad(self):
        from uuid import uuid4

        user_id, key_id = uuid4(), uuid4()
        private_key = rsa.generate_private_key()
        sealed, salt, params = keys.seal_private_key(
            private_key, pin="mainan123", user_id=user_id, key_id=key_id
        )
        assert params["algorithm"] == "argon2id"
        assert params["memory_cost"] == 64 * 1024
        opened = keys.open_private_key(
            sealed, pin="mainan123", user_id=user_id, key_id=key_id, params=params, salt=salt
        )
        assert opened.private_numbers() == private_key.private_numbers()
        from app.schemas.errors.common_error import InvalidPinError

        with pytest.raises(InvalidPinError):
            keys.open_private_key(
                sealed, pin="salah123", user_id=user_id, key_id=key_id, params=params, salt=salt
            )
        with pytest.raises(InvalidPinError):
            keys.open_private_key(
                sealed, pin="mainan123", user_id=uuid4(), key_id=key_id, params=params, salt=salt
            )

    def test_ca_is_idempotent(self, tmp_path, monkeypatch):
        monkeypatch.delenv(ca.ENV_CERTIFICATE, raising=False)
        monkeypatch.delenv(ca.ENV_KEY, raising=False)
        monkeypatch.setattr(ca, "ca_directory", lambda: tmp_path)
        first, key = ca.ensure_ca()
        second, _ = ca.ensure_ca()
        assert first == second
        assert x509.verify_ca_certificate(asn1_x509.Certificate.load(first))
        assert (tmp_path / ca.CERTIFICATE_FILE).exists()
        assert (tmp_path / ca.KEY_FILE).exists()

    def test_ca_loads_from_environment_on_read_only_filesystem(
        self, tmp_path, monkeypatch
    ):
        """Vercel cannot write files; env vars must be enough to load the CA."""
        monkeypatch.delenv(ca.ENV_CERTIFICATE, raising=False)
        monkeypatch.delenv(ca.ENV_KEY, raising=False)
        monkeypatch.setattr(ca, "ca_directory", lambda: tmp_path)
        der, original_key = ca.ensure_ca()
        certificate_pem, encrypted_key = ca.export_environment()

        monkeypatch.setenv(ca.ENV_CERTIFICATE, certificate_pem)
        monkeypatch.setenv(ca.ENV_KEY, encrypted_key)

        def no_filesystem():
            raise AssertionError("ensure_ca must not touch the filesystem here")

        monkeypatch.setattr(ca, "ca_directory", no_filesystem)
        der_from_env, key_from_env = ca.ensure_ca()
        assert der_from_env == der
        assert key_from_env.private_numbers() == original_key.private_numbers()
