"""Tugas 3 use cases: key lifecycle, signing, and fresh verification.

Verification is always recomputed from the PDF bytes; nothing is cached. The
file is decrypted with the same verified path as a normal download, the CMS is
parsed, and the signer's key is looked up by the SHA-256 fingerprint of its
SubjectPublicKeyInfo. Revocation is compared against the server-recorded
``signed_at`` time, not the untrusted signingTime attribute.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.security import verify_password
from app.models.enums import (
    ActivityAction,
    SignatureStatus,
    SigningKeyStatus,
)
from app.models.files import Files
from app.models.signing import DocumentSignature, SigningKey
from app.models.user import User
from app.repositories import activity_repository, file_repository, signing_repository
from app.schemas.errors.common_error import (
    ConflictError,
    IntegrityError,
    InvalidPinError,
    NotFoundError,
)
from app.schemas.errors.signing_error import (
    InvalidSigningDocumentError,
    SigningKeyLockedError,
)
from app.schemas.file import FileResponse
from app.schemas.share import ShareFileResponse
from app.schemas.signing import (
    KeyCreated,
    SignatureSummary,
    SignatureVerification,
)
from app.schemas.signing import (
    SigningKeyStatus as SigningKeyStatusResponse,
)
from app.services import file_crypto, file_service, share_service, storage
from app.services.crypto.envelope import wrap_key
from app.services.signing import ca, keys, pdf, rsa, x509

logger = logging.getLogger(__name__)

MAX_PIN_ATTEMPTS = 5
PIN_LOCK_MINUTES = 15
FILE_NOT_FOUND = "File not found"
SIGNING_KEY_NOT_FOUND = "Belum ada kunci tanda tangan. Buat kunci terlebih dahulu."
SIGNED_NAME_SUFFIX = " (ditandatangani)"

__all__ = [
    "get_key_status",
    "create_key",
    "revoke_key",
    "sign_document",
    "verify_stored_file",
    "verify_shared_file",
    "verify_upload",
    "summary_for_file",
    "summaries_for_files",
]


# ---------- helpers ----------


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _fingerprint_hex(fingerprint: bytes) -> str:
    return fingerprint.hex()


def _ensure_unlocked(db: Session, key: SigningKey) -> None:
    now = _now()
    locked_until = _aware(key.locked_until)
    if locked_until is not None and locked_until > now:
        raise SigningKeyLockedError(locked_until)
    if locked_until is not None:
        # The lock has expired: give the owner a fresh set of attempts.
        key.locked_until = None
        key.failed_attempts = 0
        db.flush()


def _record_pin_failure(db: Session, key: SigningKey, user_id: UUID) -> None:
    key.failed_attempts += 1
    locked = key.failed_attempts >= MAX_PIN_ATTEMPTS
    if locked:
        key.locked_until = _now() + timedelta(minutes=PIN_LOCK_MINUTES)
    activity_repository.record(
        db, action=ActivityAction.SIGN_PIN_FAILED, user_id=user_id
    )
    db.commit()
    if locked:
        raise SigningKeyLockedError(key.locked_until)
    raise InvalidPinError("PIN tanda tangan salah")


def _open_key(db: Session, key: SigningKey, user: User, pin: str):
    _ensure_unlocked(db, key)
    try:
        private_key = keys.open_private_key(
            key.private_key_encrypted or b"",
            pin=pin,
            user_id=key.user_id,
            key_id=key.id,
            params=key.kdf_params,
            salt=key.kdf_salt,
        )
    except InvalidPinError:
        _record_pin_failure(db, key, user.id)
    key.failed_attempts = 0
    key.locked_until = None
    db.flush()
    return private_key


def _sha256_spki(private_key: rsa.RSAPrivateKey) -> bytes:
    return hashlib.sha256(rsa.spki_der(private_key.public_key())).digest()


def _human_signer_name(key: SigningKey) -> str:
    return x509.certificate_common_name(key.certificate_der)


# ---------- key lifecycle ----------


def get_key_status(db: Session, user: User) -> SigningKeyStatusResponse:
    key = signing_repository.get_active_key(db, user.id)
    if key is None:
        return SigningKeyStatusResponse(has_key=False)
    return SigningKeyStatusResponse(
        has_key=True,
        status=key.status,
        key_id=key.id,
        fingerprint=_fingerprint_hex(key.fingerprint_sha256),
        subject=_human_signer_name(key),
        certificate_pem=x509.certificate_pem(key.certificate_der),
        created_at=key.created_at,
        locked_until=_aware(key.locked_until) if key.failed_attempts else None,
        failed_attempts=key.failed_attempts,
    )


def _issue_key(db: Session, user: User, pin: str) -> SigningKey:
    """Create a key + CA-issued certificate; caller commits."""
    if signing_repository.get_active_key(db, user.id) is not None:
        raise ConflictError("Kunci tanda tangan aktif sudah ada")

    # TT-01: the signing PIN must not be the login password.
    try:
        if verify_password(pin, user.password_hash):
            raise ConflictError("PIN tanda tangan tidak boleh sama dengan password login")
    except ValueError:
        pass

    private_key = rsa.generate_private_key()
    key_id = uuid.uuid4()
    ca_certificate_der, ca_private_key = ca.ensure_ca()
    certificate = x509.build_user_certificate(
        user_name=user.name or user.email.split("@", 1)[0],
        user_email=user.email,
        public_key_spki=rsa.spki_der(private_key.public_key()),
        root_certificate_der=ca_certificate_der,
        root_private_key=ca_private_key,
    )
    sealed, salt, params = keys.seal_private_key(
        private_key, pin=pin, user_id=user.id, key_id=key_id
    )
    fingerprint = hashlib.sha256(rsa.spki_der(private_key.public_key())).digest()

    key = SigningKey(
        id=key_id,
        user_id=user.id,
        public_key_spki=rsa.spki_der(private_key.public_key()),
        certificate_der=certificate.der,
        fingerprint_sha256=fingerprint,
        private_key_encrypted=sealed,
        kdf_salt=salt,
        kdf_params=params,
        status=SigningKeyStatus.ACTIVE,
    )
    signing_repository.create_key(db, key)
    activity_repository.record(
        db, action=ActivityAction.SIGN_KEYGEN, user_id=user.id
    )
    db.commit()
    db.refresh(key)
    del private_key, ca_private_key
    return key


def create_key(db: Session, user: User, pin: str) -> KeyCreated:
    key = _issue_key(db, user, pin)
    return KeyCreated(
        key_id=key.id,
        fingerprint=_fingerprint_hex(key.fingerprint_sha256),
        subject=_human_signer_name(key),
        certificate_pem=x509.certificate_pem(key.certificate_der),
    )


def revoke_key(db: Session, user: User, pin: str | None, password: str | None) -> None:
    key = signing_repository.get_active_key(db, user.id)
    if key is None:
        raise NotFoundError(SIGNING_KEY_NOT_FOUND)
    # Either secret is enough. When both are supplied, a correct password must
    # still work even if the PIN is wrong (TT-10: password is the forgotten-PIN
    # fallback). A wrong PIN is still counted/logged before we try the password.
    authorized = False
    problems: list[str] = []
    if pin:
        try:
            _open_key(db, key, user, pin)
            authorized = True
        except (InvalidPinError, SigningKeyLockedError) as exc:
            problems.append(str(exc))
    if not authorized and password:
        try:
            matches = verify_password(password, user.password_hash)
        except ValueError:
            matches = False
        if matches:
            authorized = True
        else:
            activity_repository.record(
                db, action=ActivityAction.SIGN_PIN_FAILED, user_id=user.id
            )
            db.commit()
            problems.append("Password login salah")
    if not authorized:
        raise InvalidPinError(
            " / ".join(dict.fromkeys(problems))
            or "PIN atau password login diperlukan"
        )

    key.status = SigningKeyStatus.REVOKED
    key.revoked_at = _now()
    key.private_key_encrypted = None
    activity_repository.record(
        db, action=ActivityAction.SIGN_KEY_REVOKE, user_id=user.id
    )
    db.commit()


# ---------- signing ----------


def sign_document(
    db: Session, user: User, file_id: UUID, pin: str, reason: str | None, file_pin: str | None
) -> tuple[Files, SignatureVerification]:
    source = file_repository.get_owned(db, file_id, user.id)
    if source is None:
        raise NotFoundError(FILE_NOT_FOUND)

    if source.mime_type != "application/pdf":
        raise InvalidSigningDocumentError("not_pdf")
    content = file_service.decrypt_verified(source, pin=file_pin)
    if not content.startswith(pdf.PDF_MAGIC):
        raise InvalidSigningDocumentError("not_pdf")
    if pdf.has_signature(content):
        raise InvalidSigningDocumentError("already_signed")

    key = signing_repository.get_active_key(db, user.id)
    if key is None:
        if len(pin) < 8:
            raise ConflictError(
                "Buat kunci tanda tangan dengan PIN minimal 8 karakter terlebih dahulu"
            )
        key = _issue_key(db, user, pin)

    private_key = _open_key(db, key, user, pin)
    ca_certificate_der, _ = ca.ensure_ca()
    signing_time = _now()

    try:
        signed = pdf.sign_pdf(
            content,
            private_key=private_key,
            signer_certificate_der=key.certificate_der,
            root_certificate_der=ca_certificate_der,
            signing_time=signing_time,
            signer_name=_human_signer_name(key),
            reason=reason,
            fingerprint=key.fingerprint_sha256,
        )
    finally:
        del private_key

    # Fail closed: never store a signature that our own verifier rejects.
    check = pdf.verify_pdf(signed.data, root_certificate_der=ca_certificate_der)
    if check.status != "valid":
        logger.error("Generated signature failed self-check: %s", check.detail)
        raise IntegrityError("Tanda tangan yang dibuat gagal diverifikasi")

    new_id = uuid.uuid4()
    # The signed copy is always wrapped by MASTER_KEY, not the signing PIN:
    # server verification must work without the signer present.
    algorithm = source.algorithm
    dek = file_crypto.new_dek(algorithm)
    mac_key = file_crypto.new_mac_key(algorithm)
    aad = file_crypto.build_aad(user.id, new_id)
    encrypted = file_crypto.encrypt(algorithm, signed.data, dek, aad, mac_key)

    name = file_crypto.open_name(source.original_name_encrypted)
    if name.lower().endswith(".pdf"):
        name = name[:-4] + SIGNED_NAME_SUFFIX + ".pdf"
    else:
        name = name + SIGNED_NAME_SUFFIX + ".pdf"

    storage_key = storage.archive_key(new_id)
    storage.put_object(storage_key, encrypted.blob)

    row = Files(
        id=new_id,
        owner_id=user.id,
        patient_id=source.patient_id,
        category=source.category,
        pdp_class=source.pdp_class,
        mime_type=source.mime_type,
        size_bytes=len(signed.data),
        original_name_encrypted=file_crypto.seal_name(name),
        sha256_plain=hashlib.sha256(signed.data).digest(),
        algorithm=algorithm,
        format_version=file_service.FORMAT_VERSION_PLAIN,
        iv=encrypted.iv,
        auth_tag=encrypted.tag,
        dek_wrapped=wrap_key(dek),
        mac_key_wrapped=wrap_key(mac_key) if mac_key else None,
        storage_key=storage_key,
        signed_from_file_id=source.id,
    )

    signature_row = DocumentSignature(
        id=uuid.uuid4(),
        signed_file_id=new_id,
        source_file_id=source.id,
        signing_key_id=key.id,
        byte_range=list(signed.byte_range),
        document_digest=signed.document_digest,
        signed_at=signing_time,
        reason_encrypted=file_crypto.seal_name(reason) if reason else None,
    )

    try:
        file_repository.create(db, row)
        signing_repository.create_signature(db, signature_row)
        activity_repository.record(
            db, action=ActivityAction.SIGN_DOCUMENT, user_id=user.id, file_id=new_id
        )
        db.commit()
    except Exception:
        db.rollback()
        try:
            storage.delete_objects([storage_key])
        except Exception:
            logger.exception("Failed to clean up signed object %s", storage_key)
        raise
    db.refresh(row)

    verification = _as_verification(
        db, result=check, stored=signature_row, file_id=new_id
    )
    return row, verification


# ---------- verification ----------


def _as_verification(
    db: Session,
    *,
    result: pdf.PdfVerifyResult,
    stored: DocumentSignature | None,
    file_id: UUID | None,
) -> SignatureVerification:
    """Map a PDF-level result to one of the seven TT-07 statuses."""
    info = result.signature
    status = {
        "valid": SignatureStatus.VALID,
        "modified_after": SignatureStatus.MODIFIED_AFTER,
        "invalid": SignatureStatus.INVALID,
        "unreadable": SignatureStatus.UNREADABLE,
        "unsigned": SignatureStatus.UNSIGNED,
        "unknown_signer": SignatureStatus.UNKNOWN_SIGNER,
    }.get(result.status, SignatureStatus.INVALID)

    if info is not None:
        key = signing_repository.get_key_by_fingerprint(db, info.public_key_fingerprint)
        if key is None:
            status = SignatureStatus.UNKNOWN_SIGNER
        elif result.status != "modified_after":
            signed_at = _aware(stored.signed_at) if stored is not None else info.cms.signing_time
            revoked_at = _aware(key.revoked_at)
            if key.status is SigningKeyStatus.REVOKED:
                if revoked_at is not None and revoked_at > signed_at:
                    status = SignatureStatus.VALID_KEY_REVOKED
                else:
                    # The key was already revoked when this signature was made.
                    status = SignatureStatus.INVALID
            else:
                status = SignatureStatus.VALID

    signer_name = (info.name if info and info.name else (info.cms.signer_name if info else None))
    reason = None
    if stored is not None and stored.reason_encrypted:
        try:
            reason = file_crypto.open_name(stored.reason_encrypted)
        except Exception:
            reason = None
    if reason is None and info is not None:
        reason = info.reason

    verification = SignatureVerification(
        status=status,
        detail=result.detail,
        signer_name=signer_name,
        signer_email=info.cms.signer_email if info else None,
        signing_time=info.cms.signing_time if info else None,
        signed_at=_aware(stored.signed_at) if stored is not None else None,
        reason=reason,
        fingerprint=_fingerprint_hex(info.public_key_fingerprint) if info else None,
        certificate_pem=info.cms.certificate_pem if info else None,
        document_digest=info.document_digest.hex() if info else None,
        signed_file_id=stored.signed_file_id if stored is not None else file_id,
        source_file_id=stored.source_file_id if stored is not None else None,
    )

    return verification


def _verify_content(
    db: Session,
    content: bytes,
    *,
    file_id: UUID | None,
    user_id: UUID,
    stored: DocumentSignature | None,
) -> SignatureVerification:
    root_certificate_der = ca.certificate_der()
    result = pdf.verify_pdf(content, root_certificate_der=root_certificate_der)
    verification = _as_verification(db, result=result, stored=stored, file_id=file_id)
    activity_repository.record(
        db, action=ActivityAction.SIGN_VERIFY, user_id=user_id, file_id=file_id
    )
    db.commit()
    return verification


def verify_stored_file(
    db: Session, user: User, file_id: UUID, pin: str | None = None
) -> SignatureVerification:
    row = file_repository.get_owned(db, file_id, user.id)
    if row is None:
        raise NotFoundError(FILE_NOT_FOUND)
    content = file_service.decrypt_verified(row, pin=pin)
    stored = signing_repository.get_signature_for_file(db, file_id)
    return _verify_content(db, content, file_id=file_id, user_id=user.id, stored=stored)


def verify_shared_file(
    db: Session, user: User, grant_id: UUID, file_id: UUID, share_key: str
) -> SignatureVerification:
    # The Tugas 2 download path already enforces grant ownership, expiry, lockout
    # and share-key equality; reusing it keeps those guarantees in one place.
    downloaded = share_service.download(db, user, grant_id, file_id, share_key)
    stored = signing_repository.get_signature_for_file(db, file_id)
    return _verify_content(
        db, downloaded.content, file_id=file_id, user_id=user.id, stored=stored
    )


def verify_upload(db: Session, user: User, content: bytes) -> SignatureVerification:
    return _verify_content(db, content, file_id=None, user_id=user.id, stored=None)


# ---------- lightweight badges ----------


def _summary(stored: DocumentSignature) -> SignatureSummary:
    key = stored.signing_key
    signed_at = _aware(stored.signed_at) or _now()
    revoked_at = _aware(key.revoked_at) if key else None
    if key is not None and key.status is SigningKeyStatus.REVOKED:
        status = (
            SignatureStatus.VALID_KEY_REVOKED
            if revoked_at is not None and revoked_at > signed_at
            else SignatureStatus.INVALID
        )
    else:
        status = SignatureStatus.VALID
    return SignatureSummary(
        status=status,
        signed_file_id=stored.signed_file_id,
        source_file_id=stored.source_file_id,
        signed_at=signed_at,
        signer_name=_human_signer_name(key) if key else "",
        fingerprint=_fingerprint_hex(key.fingerprint_sha256) if key else "",
    )


def summary_for_file(db: Session, file_id: UUID) -> SignatureSummary | None:
    stored = signing_repository.get_signature_for_file(db, file_id)
    return _summary(stored) if stored is not None else None


def summaries_for_files(
    db: Session, file_ids: list[UUID]
) -> dict[UUID, SignatureSummary]:
    if not file_ids:
        return {}
    rows = list(
        db.scalars(
            select(DocumentSignature)
            .where(DocumentSignature.signed_file_id.in_(file_ids))
            .options(joinedload(DocumentSignature.signing_key))
        )
    )
    return {row.signed_file_id: _summary(row) for row in rows}


def attach_file_signature(
    db: Session, response: FileResponse, file_id: UUID
) -> FileResponse:
    response.signature = summary_for_file(db, file_id)
    return response


def attach_share_signature(
    db: Session, response: ShareFileResponse, file_id: UUID
) -> ShareFileResponse:
    response.signature = summary_for_file(db, file_id)
    return response
