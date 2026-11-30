"""Database queries for signing keys and document signatures.

Ownership checks live in the WHERE clause, exactly like the other repositories.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.enums import SigningKeyStatus
from app.models.signing import DocumentSignature, SigningKey


def get_active_key(db: Session, user_id: UUID) -> SigningKey | None:
    return db.scalar(
        select(SigningKey).where(
            SigningKey.user_id == user_id,
            SigningKey.status == SigningKeyStatus.ACTIVE,
        )
    )


def get_key(db: Session, key_id: UUID) -> SigningKey | None:
    return db.scalar(select(SigningKey).where(SigningKey.id == key_id))


def get_key_by_fingerprint(db: Session, fingerprint: bytes) -> SigningKey | None:
    return db.scalar(
        select(SigningKey).where(SigningKey.fingerprint_sha256 == fingerprint)
    )


def create_key(db: Session, key: SigningKey) -> SigningKey:
    db.add(key)
    db.flush()
    return key


def get_signature_for_file(db: Session, file_id: UUID) -> DocumentSignature | None:
    return db.scalar(
        select(DocumentSignature)
        .where(DocumentSignature.signed_file_id == file_id)
        .options(joinedload(DocumentSignature.signing_key))
    )


def get_signature_by_source(db: Session, source_file_id: UUID) -> DocumentSignature | None:
    return db.scalar(
        select(DocumentSignature)
        .where(DocumentSignature.source_file_id == source_file_id)
        .options(joinedload(DocumentSignature.signing_key))
    )


def create_signature(db: Session, signature: DocumentSignature) -> DocumentSignature:
    db.add(signature)
    db.flush()
    return signature
