"""Cross-account sharing endpoints (Tugas 2).

Every route below is scoped to the signed-in user. A request or grant that the
caller does not own/request is reported as 404, exactly like any other missing
row, so ids cannot be probed (F-07).
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.database import get_db
from app.models.user import User
from app.routers.files import DOWNLOAD_HEADERS, content_disposition
from app.schemas.response import Meta, SuccessResponse, ok
from app.schemas.share import (
    ShareApproveRequest,
    ShareApproveResponse,
    ShareGrantActionResponse,
    ShareGrantLogResponse,
    ShareRequestAccepted,
    ShareRequestCreate,
    ShareRequestIncomingResponse,
    ShareRequestOutgoingResponse,
    ShareTokenResponse,
    ShareUnlockRequest,
    ShareUnlockResponse,
)
from app.services import file_service, share_service

router = APIRouter(tags=["Sharing"])


@router.post(
    "/share-requests",
    response_model=SuccessResponse[ShareRequestAccepted],
    status_code=status.HTTP_202_ACCEPTED,
)
def create_share_request(
    body: ShareRequestCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Always 202: the caller cannot learn whether the email has an account."""
    share_service.create_request(db, user, body)
    return ok(
        ShareRequestAccepted(),
        message="Permintaan akses diterima dan akan ditinjau pemilik data",
    )


@router.get(
    "/share-requests/incoming",
    response_model=SuccessResponse[list[ShareRequestIncomingResponse]],
)
def list_incoming_requests(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items, total = share_service.list_incoming(db, user, page, size)
    return ok(items, meta=Meta(page=page, size=size, total=total))


@router.get(
    "/share-requests/outgoing",
    response_model=SuccessResponse[list[ShareRequestOutgoingResponse]],
)
def list_outgoing_requests(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items, total = share_service.list_outgoing(db, user, page, size)
    return ok(items, meta=Meta(page=page, size=size, total=total))


@router.post(
    "/share-requests/{request_id}/approve",
    response_model=SuccessResponse[ShareApproveResponse],
)
def approve_share_request(
    request_id: UUID,
    body: ShareApproveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = share_service.approve(db, user, request_id, body)
    return ok(result, message="Izin berbagi dibuat. Kirim token ke peminta di luar aplikasi.")


@router.post(
    "/share-requests/{request_id}/reject",
    response_model=SuccessResponse[ShareGrantActionResponse],
)
def reject_share_request(
    request_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(share_service.reject(db, user, request_id), message="Permintaan ditolak")


@router.post(
    "/share-grants/{grant_id}/reissue-token",
    response_model=SuccessResponse[ShareTokenResponse],
)
def reissue_share_token(
    grant_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The owner can re-display the token; the plaintext K_share is never shown."""
    return ok(share_service.reissue_token(db, user, grant_id))


@router.post(
    "/share-grants/{grant_id}/revoke",
    response_model=SuccessResponse[ShareGrantActionResponse],
)
def revoke_share_grant(
    grant_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(share_service.revoke(db, user, grant_id), message="Izin berbagi dicabut")


@router.post(
    "/share-grants/{grant_id}/unlock",
    response_model=SuccessResponse[ShareUnlockResponse],
)
def unlock_share_grant(
    grant_id: UUID,
    body: ShareUnlockRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(
        share_service.unlock(db, user, grant_id, body.share_key),
        message="Izin berbagi terbuka",
    )


@router.post("/share-grants/{grant_id}/files/{file_id}/download", response_class=Response)
def download_shared_file(
    grant_id: UUID,
    file_id: UUID,
    body: ShareUnlockRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = share_service.download(db, user, grant_id, file_id, body.share_key)
    return Response(
        content=result.content,
        media_type=result.mime_type,
        headers={
            "Content-Disposition": content_disposition(result.original_name),
            "Repr-Digest": file_service.repr_digest(result.sha256),
            **DOWNLOAD_HEADERS,
        },
    )


@router.get(
    "/share-grants/{grant_id}/logs",
    response_model=SuccessResponse[list[ShareGrantLogResponse]],
)
def list_grant_logs(
    grant_id: UUID,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items, total = share_service.grant_logs(db, user, grant_id, page, size)
    return ok(items, meta=Meta(page=page, size=size, total=total))
