"""Cross-account sharing: requests, grants, and the per-grant file copies.

The hierarchy is the one from the Tugas 2 PRD:

    share_requests 1 ──< share_grants 1 ──< share_grant_files >── 1 files

A grant owns one fresh AES-256 share key (``K_share``). The key is wrapped by
MASTER_KEY (AAD = grant + owner + requester) and is never stored in the clear.
For every approved file the grant stores a *copy* of that file's DEK (and MAC
key) wrapped by ``K_share``; the archive object itself is never re-encrypted.
Revoking or expiring a grant deletes those copies and clears the wrapped share
key, which makes every previously issued token useless (crypto-shredding).
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.enums import ShareRequestStatus, _enum_values

if TYPE_CHECKING:
    from app.models.files import Files
    from app.models.patients import Patients
    from app.models.user import User

FINGERPRINT_HEX_LENGTH = 32  # first 16 bytes of SHA-256, as 32 hex chars


class ShareRequest(Base):
    __tablename__ = "share_requests"
    __table_args__ = (
        CheckConstraint(
            f"length(pubkey_fingerprint) = {FINGERPRINT_HEX_LENGTH}",
            name="ck_share_requests_fingerprint_len",
        ),
        CheckConstraint(
            "length(requester_pubkey_spki) > 0",
            name="ck_share_requests_pubkey_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    requester_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Lower-cased at write time. Stored even when the account does not exist so the
    # request stays visible to its requester without revealing whether the email
    # belongs to an account (S-01).
    owner_email_lower: Mapped[str] = mapped_column(String(320), nullable=False, index=True)

    # NULL when the email has no account. The owner is resolved at request time.
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Clinical reason: AES-256-GCM under MASTER_KEY, AAD = request_id + requester_id.
    reason_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    # SPKI DER of the requester's RSA-OAEP public key. The private half never
    # leaves the requester's browser.
    requester_pubkey_spki: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    # SHA-256(SPKI)[:16] as hex. Shown to both parties so they can compare it out
    # of band before the owner approves (S-02).
    pubkey_fingerprint: Mapped[str] = mapped_column(String(FINGERPRINT_HEX_LENGTH), nullable=False)

    status: Mapped[ShareRequestStatus] = mapped_column(
        Enum(ShareRequestStatus, name="share_request_status", values_callable=_enum_values),
        nullable=False,
        default=ShareRequestStatus.PENDING,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    requester: Mapped["User"] = relationship(
        "User",
        foreign_keys=[requester_id],
        back_populates="share_requests_made",
    )
    owner: Mapped["User | None"] = relationship(
        "User",
        foreign_keys=[owner_id],
        back_populates="share_requests_received",
    )
    grants: Mapped[list["ShareGrant"]] = relationship(
        "ShareGrant",
        back_populates="request",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ShareGrant.created_at",
    )


class ShareGrant(Base):
    __tablename__ = "share_grants"
    __table_args__ = (
        CheckConstraint("failed_attempts >= 0", name="ck_share_grants_attempts_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("share_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("patients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # K_share wrapped by MASTER_KEY (AES-256-GCM, AAD = grant + owner + requester).
    # NULL after revoke/expire/lock: the token can no longer be used.
    share_key_wrapped: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    # Patient data as it looked when the owner approved, encrypted with K_share
    # (AAD = grant + patient). NULL after the grant ends.
    patient_snapshot_encrypted: Mapped[bytes | None] = mapped_column(
        LargeBinary, nullable=True
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    # Consecutive wrong share keys. A correct key resets it; five lock the grant.
    failed_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    # Set on manual revoke, expiry, or lock. A grant with this set is inactive.
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    request: Mapped["ShareRequest"] = relationship("ShareRequest", back_populates="grants")
    patient: Mapped["Patients"] = relationship("Patients")
    files: Mapped[list["ShareGrantFile"]] = relationship(
        "ShareGrantFile",
        back_populates="grant",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ShareGrantFile(Base):
    __tablename__ = "share_grant_files"

    grant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("share_grants.id", ondelete="CASCADE"),
        primary_key=True,
    )

    file_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("files.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # Copies of the file's DEK and (for des/rc4) MAC key, each wrapped by K_share
    # with AAD = grant_id + file_id. The archive object is not touched.
    dek_wrapped_by_share: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    mac_key_wrapped_by_share: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    grant: Mapped["ShareGrant"] = relationship("ShareGrant", back_populates="files")
    file: Mapped["Files"] = relationship("Files")
