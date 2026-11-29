"""File repository. Queries are always scoped by owner on ``files`` alone."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import FileCategory
from app.models.files import Files


def get_owned(db: Session, file_id: UUID, owner_id: UUID) -> Files | None:
    """One file, only if it belongs to ``owner_id`` (no join to patients)."""
    return db.scalar(
        select(Files).where(Files.id == file_id, Files.owner_id == owner_id)
    )


def storage_keys_for_patient(db: Session, patient_id: UUID) -> list[str]:
    return list(db.scalars(select(Files.storage_key).where(Files.patient_id == patient_id)))


def list_owned_by_ids(
    db: Session, file_ids: list[UUID], owner_id: UUID, patient_id: UUID
) -> list[Files]:
    """Selected files, scoped to the owner *and* the chosen patient in SQL."""
    if not file_ids:
        return []
    return list(
        db.scalars(
            select(Files).where(
                Files.id.in_(file_ids),
                Files.owner_id == owner_id,
                Files.patient_id == patient_id,
            )
        )
    )


def create(db: Session, file: Files) -> Files:
    db.add(file)
    db.flush()
    return file


def delete_row(db: Session, file: Files) -> None:
    db.delete(file)
    db.flush()

def list_for_patient(
    db: Session,
    patient_id: UUID,
    owner_id: UUID,
    *,
    category: FileCategory | None,
    limit: int,
    offset: int,
) -> list[Files]:
    """Newest first, paginated. Scoped by owner so a foreign patient id returns nothing."""
    stmt = select(Files).where(
        Files.patient_id == patient_id,
        Files.owner_id == owner_id,
    )
    if category is not None:
        stmt = stmt.where(Files.category == category)
    return list(
        db.scalars(
            stmt.order_by(Files.created_at.desc(), Files.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )

def count_for_patient(
    db: Session,
    patient_id: UUID,
    owner_id: UUID,
    *,
    category: FileCategory | None,
) -> int:
    stmt = select(func.count()).select_from(Files).where(
        Files.patient_id == patient_id,
        Files.owner_id == owner_id,
    )
    if category is not None:
        stmt = stmt.where(Files.category == category)
    return db.scalar(stmt) or 0
