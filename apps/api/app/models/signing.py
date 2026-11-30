"""Tugas 3: per-user signing keys and the signatures applied to PDFs.

A signing key row owns the public key, certificate, and the *encrypted* private
key. Revoking a key clears ``private_key_encrypted`` but keeps the public half
and certificate so signatures made before the revocation remain verifiable
(TT-10). The partial unique index enforces at most one ``active`` key per user,
while allowing any number of revoked historical keys.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.enums import SigningKeyStatus, _enum_values

if TYPE_CHECKING:
    from app.models.files import Files
    from app.models.user import User

SHA256_BYTES = 32
PUBLIC_KEY_SPKI_BYTES = 422  # RSA-3072 SPKI DER is 422 bytes.
KDF_SALT_BYTES = 16
SIGNING_PIN_MIN_LENGTH = 8
MAX_PIN_ATTEMPTS = 5
PIN_LOCK_MINUTES = 15

__all__ = [
    "SigningKey",
    "DocumentSignature",
    "SHA256_BYTES",
    "PUBLIC_KEY_SPKI_BYTES",
    "KDF_SALT_BYTES",
    "SIGNING_PIN_MIN_LENGTH",
    "MAX_PIN_ATTEMPTS",
    "PIN_LOCK_MINUTES",
]


class SigningKey(Base):
    __tablename__ = "signing_keys"
    __table_args__ = (
        CheckConstraint(
            f"length(fingerprint_sha256) = {SHA256_BYTES}",
            name="ck_signing_keys_fingerprint_len",
        ),
        CheckConstraint(
            f"length(kdf_salt) = {KDF_SALT_BYTES}",
            name="ck_signing_keys_salt_len",
        ),
        CheckConstraint(
            "failed_attempts >= 0",
            name="ck_signing_keys_attempts_non_negative",
        ),
        Index(
            "uq_signing_keys_active_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # DER-encoded SubjectPublicKeyInfo and the CA-issued certificate.
    public_key_spki: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    certificate_der: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    # SHA-256 over the SPKI. Kept as bytes; surfaced as hex in the API.
    fingerprint_sha256: Mapped[bytes] = mapped_column(
        LargeBinary(SHA256_BYTES), nullable=False, unique=True
    )

    # NULL after revocation. Before that: AES-256-GCM(Argon2id(PIN)) then
    # AES-256-GCM(MASTER_KEY), both with AAD = user_id || key_id.
    private_key_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)

    kdf_salt: Mapped[bytes] = mapped_column(LargeBinary(KDF_SALT_BYTES), nullable=False)
    kdf_params: Mapped[dict] = mapped_column(JSON, nullable=False)

    failed_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    status: Mapped[SigningKeyStatus] = mapped_column(
        Enum(SigningKeyStatus, name="signing_key_status", values_callable=_enum_values),
        nullable=False,
        default=SigningKeyStatus.ACTIVE,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship()


class DocumentSignature(Base):
    __tablename__ = "document_signatures"
    __table_args__ = (
        CheckConstraint(
            f"length(document_digest) = {SHA256_BYTES}",
            name="ck_document_signatures_digest_len",
        ),
        CheckConstraint(
            "array_length(byte_range, 1) = 4",
            name="ck_document_signatures_byte_range_len",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    signed_file_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    source_file_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    signing_key_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("signing_keys.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # [0, a, b, c] from the PDF dictionary that was signed.
    byte_range: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), nullable=False)
    document_digest: Mapped[bytes] = mapped_column(LargeBinary(SHA256_BYTES), nullable=False)

    # Server clock, used for the revocation comparison in TT-07.
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # The reason may mention a diagnosis, so it is sealed with MASTER_KEY and
    # never stored in the audit trail.
    reason_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)

    signing_key: Mapped["SigningKey"] = relationship()
    signed_file: Mapped["Files"] = relationship(foreign_keys=[signed_file_id])
    source_file: Mapped["Files | None"] = relationship(foreign_keys=[source_file_id])
