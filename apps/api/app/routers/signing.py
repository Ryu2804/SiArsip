"""Tugas 3 HTTP endpoints. Routers stay thin: all logic is in signing_service."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.database import get_db
from app.models.user import User
from app.schemas.response import SuccessResponse, ok
from app.schemas.share import ShareUnlockRequest
from app.schemas.signing import (
    KeyCreated,
    RevokeKeyRequest,
    SignatureVerification,
    SignDocumentRequest,
    SignDocumentResult,
    SigningKeyRequest,
    SigningKeyStatus,
)
from app.services import file_service, signing_service
from app.services.signing import ca, pdf

router = APIRouter(tags=["Digital Signatures"])

CA_HEADERS = {
    "Cache-Control": "public, max-age=3600",
    "X-Content-Type-Options": "nosniff",
}


# ---------- public ----------


@router.get("/signing/ca.pem", include_in_schema=True)
def download_ca_certificate() -> Response:
    """Public Root CA certificate so third-party PDF readers can trust us."""
    return Response(
        content=ca.certificate_pem(),
        media_type="application/x-pem-file",
        headers={
            **CA_HEADERS,
            "Content-Disposition": 'attachment; filename="siarsip-root-ca.pem"',
        },
    )


# ---------- key lifecycle ----------


@router.get(
    "/signing/key", response_model=SuccessResponse[SigningKeyStatus]
)
def get_signing_key(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(signing_service.get_key_status(db, user))


@router.post(
    "/signing/key",
    response_model=SuccessResponse[KeyCreated],
    status_code=status.HTTP_201_CREATED,
)
def create_signing_key(
    body: SigningKeyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(
        signing_service.create_key(db, user, body.pin),
        message="Kunci tanda tangan dan sertifikat berhasil dibuat",
    )


@router.post("/signing/key/revoke", response_model=SuccessResponse[SigningKeyStatus])
def revoke_signing_key(
    body: RevokeKeyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    signing_service.revoke_key(db, user, body.pin, body.password)
    return ok(
        signing_service.get_key_status(db, user),
        message="Kunci tanda tangan dicabut",
    )


# ---------- signing and verification ----------


@router.post(
    "/files/{file_id}/sign", response_model=SuccessResponse[SignDocumentResult]
)
def sign_file(
    file_id: UUID,
    body: SignDocumentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row, signature = signing_service.sign_document(
        db, user, file_id, body.pin, body.reason, body.file_pin
    )
    return ok(
        SignDocumentResult(file_id=row.id, signature=signature),
        message="PDF berhasil ditandatangani dan disimpan sebagai salinan baru",
    )


@router.get(
    "/files/{file_id}/signature",
    response_model=SuccessResponse[SignatureVerification],
)
def verify_stored_signature(
    file_id: UUID,
    x_file_pin: str | None = Header(default=None, alias="X-File-PIN"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(signing_service.verify_stored_file(db, user, file_id, x_file_pin))


@router.post(
    "/share-grants/{grant_id}/files/{file_id}/signature",
    response_model=SuccessResponse[SignatureVerification],
)
def verify_shared_signature(
    grant_id: UUID,
    file_id: UUID,
    body: ShareUnlockRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(
        signing_service.verify_shared_file(db, user, grant_id, file_id, body.share_key)
    )


@router.post(
    "/signatures/verify", response_model=SuccessResponse[SignatureVerification]
)
async def verify_uploaded_pdf(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    content = await file_service._read_limited(file, limit=pdf.MAX_PDF_BYTES)
    if not content:
        from fastapi.exceptions import RequestValidationError

        raise RequestValidationError(
            [{"loc": ("body", "file"), "msg": "File is empty", "type": "value_error.empty_file"}]
        )
    return ok(signing_service.verify_upload(db, user, content))
