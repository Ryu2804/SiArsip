"""Queries for share requests and grants.

Like every repository in this project, access control lives in the WHERE clause:
``get_request_for_owner`` never fetches a row first and compares afterwards.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.shares import ShareGrant, ShareGrantFile, ShareRequest

# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def create_request(db: Session, request: ShareRequest) -> ShareRequest:
    db.add(request)
    db.flush()
    return request


def get_request(db: Session, request_id: UUID) -> ShareRequest | None:
    return db.scalar(
        select(ShareRequest)
        .where(ShareRequest.id == request_id)
        .options(
            joinedload(ShareRequest.requester),
            joinedload(ShareRequest.owner),
            selectinload(ShareRequest.grants),
        )
    )


def get_request_for_owner(
    db: Session, request_id: UUID, owner_id: UUID
) -> ShareRequest | None:
    return db.scalar(
        select(ShareRequest)
        .where(ShareRequest.id == request_id, ShareRequest.owner_id == owner_id)
        .options(
            joinedload(ShareRequest.requester),
            joinedload(ShareRequest.owner),
            selectinload(ShareRequest.grants),
        )
    )


def get_request_for_requester(
    db: Session, request_id: UUID, requester_id: UUID
) -> ShareRequest | None:
    return db.scalar(
        select(ShareRequest)
        .where(
            ShareRequest.id == request_id,
            ShareRequest.requester_id == requester_id,
        )
        .options(
            joinedload(ShareRequest.requester),
            joinedload(ShareRequest.owner),
            selectinload(ShareRequest.grants),
        )
    )


def _incoming_filter(owner_id: UUID, email_lower: str):
    """Rows addressed to this owner, including requests made before they signed up."""
    return or_(
        ShareRequest.owner_id == owner_id,
        and_(
            ShareRequest.owner_id.is_(None),
            ShareRequest.owner_email_lower == email_lower,
        ),
    )


def list_incoming(
    db: Session, owner_id: UUID, email_lower: str, limit: int, offset: int
) -> list[ShareRequest]:
    return list(
        db.scalars(
            select(ShareRequest)
            .where(_incoming_filter(owner_id, email_lower))
            .options(
                joinedload(ShareRequest.requester),
                selectinload(ShareRequest.grants).selectinload(ShareGrant.files),
                selectinload(ShareRequest.grants).joinedload(ShareGrant.patient),
            )
            .order_by(ShareRequest.created_at.desc(), ShareRequest.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )


def count_incoming(db: Session, owner_id: UUID, email_lower: str) -> int:
    stmt = select(func.count()).select_from(ShareRequest).where(
        _incoming_filter(owner_id, email_lower)
    )
    return db.scalar(stmt) or 0


def list_outgoing(
    db: Session, requester_id: UUID, limit: int, offset: int
) -> list[ShareRequest]:
    return list(
        db.scalars(
            select(ShareRequest)
            .where(ShareRequest.requester_id == requester_id)
            .options(
                joinedload(ShareRequest.owner),
                selectinload(ShareRequest.grants).selectinload(ShareGrant.files),
            )
            .order_by(ShareRequest.created_at.desc(), ShareRequest.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )


def count_outgoing(db: Session, requester_id: UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(ShareRequest)
        .where(ShareRequest.requester_id == requester_id)
    )
    return db.scalar(stmt) or 0


def claim_unregistered_request(db: Session, request: ShareRequest, owner_id: UUID) -> None:
    """Attach a pre-registration request to the account that now owns the email."""
    request.owner_id = owner_id
    db.flush()


# ---------------------------------------------------------------------------
# Grants
# ---------------------------------------------------------------------------


def create_grant(db: Session, grant: ShareGrant) -> ShareGrant:
    db.add(grant)
    db.flush()
    return grant


def get_grant(db: Session, grant_id: UUID) -> ShareGrant | None:
    return db.scalar(
        select(ShareGrant)
        .where(ShareGrant.id == grant_id)
        .options(
            joinedload(ShareGrant.request),
            joinedload(ShareGrant.patient),
            selectinload(ShareGrant.files).joinedload(ShareGrantFile.file),
        )
    )


def get_grant_for_owner(db: Session, grant_id: UUID, owner_id: UUID) -> ShareGrant | None:
    return db.scalar(
        select(ShareGrant)
        .join(ShareGrant.request)
        .where(ShareGrant.id == grant_id, ShareRequest.owner_id == owner_id)
        .options(
            joinedload(ShareGrant.request),
            joinedload(ShareGrant.patient),
            selectinload(ShareGrant.files).joinedload(ShareGrantFile.file),
        )
    )


def get_grant_for_requester(
    db: Session, grant_id: UUID, requester_id: UUID
) -> ShareGrant | None:
    return db.scalar(
        select(ShareGrant)
        .join(ShareGrant.request)
        .where(
            ShareGrant.id == grant_id,
            ShareRequest.requester_id == requester_id,
        )
        .options(
            joinedload(ShareGrant.request),
            joinedload(ShareGrant.patient),
            selectinload(ShareGrant.files).joinedload(ShareGrantFile.file),
        )
    )


def get_active_grant_for_request(db: Session, request_id: UUID, now: datetime) -> ShareGrant | None:
    return db.scalar(
        select(ShareGrant)
        .where(
            ShareGrant.request_id == request_id,
            ShareGrant.revoked_at.is_(None),
            ShareGrant.expires_at > now,
            ShareGrant.share_key_wrapped.is_not(None),
        )
        .order_by(ShareGrant.created_at.desc())
        .limit(1)
    )


def get_latest_grant_for_request(db: Session, request_id: UUID) -> ShareGrant | None:
    return db.scalar(
        select(ShareGrant)
        .where(ShareGrant.request_id == request_id)
        .options(selectinload(ShareGrant.files))
        .order_by(ShareGrant.created_at.desc())
        .limit(1)
    )


def add_grant_file(db: Session, row: ShareGrantFile) -> ShareGrantFile:
    db.add(row)
    return row


def list_grant_files(db: Session, grant_id: UUID) -> list[ShareGrantFile]:
    return list(
        db.scalars(
            select(ShareGrantFile)
            .where(ShareGrantFile.grant_id == grant_id)
            .options(joinedload(ShareGrantFile.file))
            .order_by(ShareGrantFile.file_id)
        )
    )


def get_grant_file(db: Session, grant_id: UUID, file_id: UUID) -> ShareGrantFile | None:
    return db.scalar(
        select(ShareGrantFile)
        .where(ShareGrantFile.grant_id == grant_id, ShareGrantFile.file_id == file_id)
        .options(joinedload(ShareGrantFile.file))
    )


def delete_grant_files(db: Session, grant_id: UUID) -> None:
    db.execute(delete(ShareGrantFile).where(ShareGrantFile.grant_id == grant_id))


def list_expired_grants(db: Session, now: datetime) -> list[ShareGrant]:
    return list(
        db.scalars(
            select(ShareGrant)
            .where(ShareGrant.expires_at <= now, ShareGrant.revoked_at.is_(None))
            .options(joinedload(ShareGrant.request))
        )
    )
