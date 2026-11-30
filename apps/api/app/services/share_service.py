"""Cross-account sharing use cases (Tugas 2).

The server never sees a plaintext K_share except while handling one request:
it is generated with ``secrets.token_bytes(32)``, wrapped by MASTER_KEY, and
returned to the owner only inside an RSA-OAEP token for the requester's public
key. The requester's private key stays in their browser.
"""

import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import NoReturn
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models.enums import ActivityAction, ShareRequestStatus
from app.models.files import Files
from app.models.shares import ShareGrant, ShareGrantFile, ShareRequest
from app.models.user import User
from app.repositories import (
    activity_repository,
    file_repository,
    patient_repository,
    share_repository,
    user_repository,
)
from app.schemas.errors.common_error import (
    IntegrityError,
    NotFoundError,
    ShareAlreadyActiveError,
    ShareExpiredError,
    ShareKeyInvalidError,
    ShareLockedError,
    ShareNotAllowedError,
    ShareRequestStateError,
    ShareRevokedError,
    ShareTokenError,
)
from app.schemas.share import (
    ShareApproveRequest,
    ShareApproveResponse,
    ShareFileResponse,
    ShareGrantActionResponse,
    ShareGrantIncomingSummary,
    ShareGrantLogResponse,
    ShareGrantOutgoingSummary,
    SharePatientSnapshot,
    ShareRequestCreate,
    ShareRequestIncomingResponse,
    ShareRequestOutgoingResponse,
    ShareTokenResponse,
    ShareUnlockResponse,
)
from app.services import file_crypto, patient_service, share_crypto, storage
from app.services.crypto.envelope import unwrap_key
from app.services.file_service import FORMAT_VERSION_PIN, DownloadResult

logger = logging.getLogger(__name__)

MAX_SHARE_KEY_ATTEMPTS = 5
SHARE_REQUEST_NOT_FOUND = "Share request not found"
SHARE_GRANT_NOT_FOUND = "Share grant not found"
FILE_NOT_FOUND = "File not found"
INTEGRITY_MESSAGE = "File integrity check failed"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _reason_aad(request_id: UUID, requester_id: UUID) -> bytes:
    return request_id.bytes + requester_id.bytes


def _seal_reason(reason: str, request_id: UUID, requester_id: UUID) -> bytes:
    return share_crypto.seal_with_master_key(
        reason.encode("utf-8"), _reason_aad(request_id, requester_id)
    )


def _open_reason(request: ShareRequest) -> str:
    return share_crypto.open_with_master_key(
        request.reason_encrypted,
        _reason_aad(request.id, request.requester_id),
    ).decode("utf-8")


def _latest_grant(request: ShareRequest) -> ShareGrant | None:
    if not request.grants:
        return None
    return max(
        request.grants,
        key=lambda grant: (grant.created_at or _now(), str(grant.id)),
    )


def _is_active(grant: ShareGrant, now: datetime) -> bool:
    return (
        grant.revoked_at is None
        and grant.share_key_wrapped is not None
        and grant.expires_at > now
        and grant.request.status == ShareRequestStatus.APPROVED
    )


def _as_file_response(file: Files, db: Session, signature=None) -> ShareFileResponse:
    if signature is None:
        # Local import: signing_service uses share_service for shared verification.
        from app.services import signing_service

        signature = signing_service.summary_for_file(db, file.id)
    return ShareFileResponse(
        id=file.id,
        original_name=file_crypto.open_name(file.original_name_encrypted),
        category=file.category,
        pdp_class=file.pdp_class,
        mime_type=file.mime_type,
        size_bytes=file.size_bytes,
        sha256=file.sha256_plain.hex(),
        algorithm=file.algorithm,
        signature=signature,
    )


def _patient_snapshot(data: dict) -> SharePatientSnapshot:
    return SharePatientSnapshot(
        name=data["name"],
        mrn=data["mrn"],
        nik=data.get("nik"),
        birth_date=data.get("birth_date"),
        diagnosis=data.get("diagnosis"),
    )


def _incoming_summary(grant: ShareGrant, now: datetime) -> ShareGrantIncomingSummary:
    # The owner can read the patient row directly; the requester only gets the
    # snapshot inside the grant after unlocking it.
    data = patient_service.read_data(grant.patient)
    return ShareGrantIncomingSummary(
        id=grant.id,
        patient_id=grant.patient_id,
        patient_name=data["name"],
        expires_at=grant.expires_at,
        revoked_at=grant.revoked_at,
        failed_attempts=grant.failed_attempts,
        file_count=len(grant.files),
        active=_is_active(grant, now),
    )


def _outgoing_summary(grant: ShareGrant, now: datetime) -> ShareGrantOutgoingSummary:
    return ShareGrantOutgoingSummary(
        id=grant.id,
        expires_at=grant.expires_at,
        revoked_at=grant.revoked_at,
        failed_attempts=grant.failed_attempts,
        file_count=len(grant.files),
        active=_is_active(grant, now),
    )


def _log(
    db: Session,
    action: ActivityAction,
    user_id: UUID,
    grant_id: UUID | None = None,
    file_id: UUID | None = None,
) -> None:
    activity_repository.record(
        db,
        action=action,
        user_id=user_id,
        file_id=file_id,
        share_grant_id=grant_id,
    )


def _end_grant(
    db: Session,
    grant: ShareGrant,
    status: ShareRequestStatus,
    now: datetime,
) -> None:
    """Crypto-shred a grant: drop DEK copies and the wrapped share key."""
    share_repository.delete_grant_files(db, grant.id)
    grant.share_key_wrapped = None
    grant.patient_snapshot_encrypted = None
    grant.revoked_at = now

    if status is ShareRequestStatus.REVOKED:
        grant.request.status = status
    elif grant.request.status in (
        ShareRequestStatus.APPROVED,
        ShareRequestStatus.PENDING,
    ):
        grant.request.status = status

    # The bulk DELETE bypassed the ORM; make the relationship reflect reality.
    db.expire(grant, ["files"])


def _ensure_active(db: Session, grant: ShareGrant, now: datetime) -> None:
    status = grant.request.status
    if status is ShareRequestStatus.LOCKED:
        raise ShareLockedError()
    if status is ShareRequestStatus.EXPIRED:
        raise ShareExpiredError()
    if status is ShareRequestStatus.REVOKED:
        raise ShareRevokedError()
    if grant.revoked_at is not None or grant.share_key_wrapped is None:
        raise ShareRevokedError()
    if status is not ShareRequestStatus.APPROVED:
        raise ShareRevokedError()

    if grant.expires_at <= now:
        _end_grant(db, grant, ShareRequestStatus.EXPIRED, now)
        if grant.request.owner_id is not None:
            _log(db, ActivityAction.SHARE_REVOKE, grant.request.owner_id, grant.id)
        db.commit()
        raise ShareExpiredError()


def _failed_attempt(db: Session, grant: ShareGrant, user: User, now: datetime) -> NoReturn:
    grant.failed_attempts = (grant.failed_attempts or 0) + 1
    _log(db, ActivityAction.SHARE_KEY_FAILED, user.id, grant.id)

    if grant.failed_attempts >= MAX_SHARE_KEY_ATTEMPTS:
        _end_grant(db, grant, ShareRequestStatus.LOCKED, now)
        db.commit()
        raise ShareLockedError()

    db.commit()
    raise ShareKeyInvalidError(
        attempts_remaining=MAX_SHARE_KEY_ATTEMPTS - grant.failed_attempts
    )


def _open_snapshot(grant: ShareGrant, share_key: bytes) -> SharePatientSnapshot:
    if not grant.patient_snapshot_encrypted:
        raise ShareRevokedError()
    raw = share_crypto.unwrap_with_share_key(
        grant.patient_snapshot_encrypted,
        share_key,
        share_crypto.patient_snapshot_aad(grant.id, grant.patient_id),
    )
    return _patient_snapshot(json.loads(raw))


def _stored_share_key(grant: ShareGrant) -> bytes:
    if not grant.share_key_wrapped:
        raise ShareRevokedError()
    return share_crypto.unwrap_share_key(
        grant.share_key_wrapped,
        grant.id,
        grant.request.owner_id,
        grant.request.requester_id,
    )


# ---------------------------------------------------------------------------
# Expiry job
# ---------------------------------------------------------------------------


def expire_overdue(db: Session, now: datetime | None = None) -> int:
    """Shred every grant whose expiry has passed. Returns the number ended.

    Called at the start of every sharing endpoint and by the daily cron script
    ``scripts/expire_shares.py``. Per-request checks keep the API correct even
    when the cron has not run yet.
    """
    now = now or _now()
    rows = share_repository.list_expired_grants(db, now)
    for grant in rows:
        _end_grant(db, grant, ShareRequestStatus.EXPIRED, now)
        if grant.request.owner_id is not None:
            _log(db, ActivityAction.SHARE_REVOKE, grant.request.owner_id, grant.id)
    if rows:
        db.commit()
    return len(rows)


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def create_request(db: Session, user: User, body: ShareRequestCreate) -> None:
    """Always accepted (S-01): the caller cannot tell whether the email exists."""
    owner_email_lower = str(body.owner_email).lower()
    spki_der, fingerprint = share_crypto.validate_requester_public_key(
        body.requester_public_key
    )

    owner = user_repository.get_by_email_lower(db, owner_email_lower)
    if owner is not None and owner.id == user.id:
        # A self-request would only create an unusable grant; still answer 202.
        return

    request_id = uuid4()
    request = ShareRequest(
        id=request_id,
        requester_id=user.id,
        owner_email_lower=owner_email_lower,
        owner_id=owner.id if owner is not None else None,
        reason_encrypted=_seal_reason(body.reason, request_id, user.id),
        requester_pubkey_spki=spki_der,
        pubkey_fingerprint=fingerprint,
        status=ShareRequestStatus.PENDING,
    )
    share_repository.create_request(db, request)
    _log(db, ActivityAction.SHARE_REQUEST, user.id)
    db.commit()


def list_incoming(
    db: Session, user: User, page: int, size: int
) -> tuple[list[ShareRequestIncomingResponse], int]:
    expire_overdue(db)
    email_lower = user.email.lower()
    rows = share_repository.list_incoming(
        db, user.id, email_lower, limit=size, offset=(page - 1) * size
    )

    # A request made before the owner registered has owner_id = NULL; adopt it
    # now that the email belongs to this account.
    claimed = False
    for request in rows:
        if request.owner_id is None:
            share_repository.claim_unregistered_request(db, request, user.id)
            claimed = True
    if claimed:
        db.commit()

    now = _now()
    items = []
    for request in rows:
        grant = _latest_grant(request)
        items.append(
            ShareRequestIncomingResponse(
                id=request.id,
                requester_email=request.requester.email,
                requester_name=request.requester.name,
                reason=_open_reason(request),
                pubkey_fingerprint=request.pubkey_fingerprint,
                status=request.status,
                created_at=request.created_at,
                decided_at=request.decided_at,
                grant=_incoming_summary(grant, now) if grant else None,
            )
        )

    total = share_repository.count_incoming(db, user.id, email_lower)
    return items, total


def list_outgoing(
    db: Session, user: User, page: int, size: int
) -> tuple[list[ShareRequestOutgoingResponse], int]:
    expire_overdue(db)
    rows = share_repository.list_outgoing(
        db, user.id, limit=size, offset=(page - 1) * size
    )
    now = _now()
    items = []
    for request in rows:
        grant = _latest_grant(request)
        items.append(
            ShareRequestOutgoingResponse(
                id=request.id,
                owner_email=request.owner_email_lower,
                reason=_open_reason(request),
                pubkey_fingerprint=request.pubkey_fingerprint,
                status=request.status,
                created_at=request.created_at,
                decided_at=request.decided_at,
                grant=_outgoing_summary(grant, now) if grant else None,
            )
        )
    total = share_repository.count_outgoing(db, user.id)
    return items, total


def approve(
    db: Session, user: User, request_id: UUID, body: ShareApproveRequest
) -> ShareApproveResponse:
    expire_overdue(db)
    request = share_repository.get_request_for_owner(db, request_id, user.id)
    if request is None:
        raise NotFoundError(SHARE_REQUEST_NOT_FOUND)

    now = _now()
    if share_repository.get_active_grant_for_request(db, request.id, now) is not None:
        raise ShareAlreadyActiveError()

    if request.status not in (
        ShareRequestStatus.PENDING,
        ShareRequestStatus.LOCKED,
        ShareRequestStatus.EXPIRED,
    ):
        raise ShareRequestStateError("Permintaan ini tidak dapat disetujui lagi")

    if not body.fingerprint_confirmed:
        raise ShareNotAllowedError("fingerprint")

    patient = patient_repository.get_owned(db, body.patient_id, user.id)
    if patient is None:
        raise NotFoundError("Patient not found")

    files = file_repository.list_owned_by_ids(
        db, body.file_ids, user.id, patient.id
    )
    if len(files) != len(set(body.file_ids)):
        raise NotFoundError(FILE_NOT_FOUND)
    if not files:
        raise ShareNotAllowedError("empty_files")
    if any(file.format_version == FORMAT_VERSION_PIN for file in files):
        # The DEK of a PIN-protected file is wrapped by the PIN, not MASTER_KEY,
        # so the server cannot make a share copy without the owner's PIN.
        raise ShareNotAllowedError("pin")

    grant_id = uuid4()
    share_key = share_crypto.new_share_key()
    grant = ShareGrant(
        id=grant_id,
        request_id=request.id,
        patient_id=patient.id,
        share_key_wrapped=share_crypto.wrap_share_key(
            share_key, grant_id, user.id, request.requester_id
        ),
        expires_at=now + timedelta(days=body.expires_in_days),
        failed_attempts=0,
    )
    share_repository.create_grant(db, grant)

    for file in files:
        dek = unwrap_key(file.dek_wrapped)
        mac_key = unwrap_key(file.mac_key_wrapped) if file.mac_key_wrapped else None
        share_repository.add_grant_file(
            db,
            ShareGrantFile(
                grant_id=grant_id,
                file_id=file.id,
                dek_wrapped_by_share=share_crypto.wrap_with_share_key(
                    dek, share_key, share_crypto.file_key_aad(grant_id, file.id)
                ),
                mac_key_wrapped_by_share=(
                    share_crypto.wrap_with_share_key(
                        mac_key, share_key, share_crypto.file_key_aad(grant_id, file.id)
                    )
                    if mac_key is not None
                    else None
                ),
            ),
        )

    data = patient_service.read_data(patient)
    snapshot = {
        "name": data["name"],
        "mrn": data["mrn"],
        "nik": data.get("nik"),
        "birth_date": data.get("birth_date"),
        "diagnosis": data.get("diagnosis"),
    }
    grant.patient_snapshot_encrypted = share_crypto.wrap_with_share_key(
        json.dumps(snapshot, separators=(",", ":"), default=str).encode("utf-8"),
        share_key,
        share_crypto.patient_snapshot_aad(grant_id, patient.id),
    )

    request.status = ShareRequestStatus.APPROVED
    request.decided_at = now

    encrypted_key = share_crypto.encrypt_share_key(
        share_key, request.requester_pubkey_spki, grant_id
    )
    token = share_crypto.build_token(grant_id, encrypted_key)

    _log(db, ActivityAction.SHARE_APPROVE, user.id, grant_id)
    db.commit()

    return ShareApproveResponse(
        grant_id=grant_id,
        token=token,
        expires_at=grant.expires_at,
        fingerprint=request.pubkey_fingerprint,
        patient=_patient_snapshot(snapshot),
        files=[_as_file_response(file, db) for file in files],
    )


def reject(db: Session, user: User, request_id: UUID) -> ShareGrantActionResponse:
    request = share_repository.get_request_for_owner(db, request_id, user.id)
    if request is None:
        raise NotFoundError(SHARE_REQUEST_NOT_FOUND)

    if request.status in (ShareRequestStatus.APPROVED, ShareRequestStatus.REVOKED):
        raise ShareRequestStateError("Permintaan ini sudah diputuskan")

    if request.status is not ShareRequestStatus.REJECTED:
        request.status = ShareRequestStatus.REJECTED
        request.decided_at = _now()
        _log(db, ActivityAction.SHARE_REJECT, user.id)
        db.commit()

    return ShareGrantActionResponse(
        grant_id=None, request_id=request.id, status=request.status
    )


# ---------------------------------------------------------------------------
# Grants
# ---------------------------------------------------------------------------


def reissue_token(db: Session, user: User, grant_id: UUID) -> ShareTokenResponse:
    expire_overdue(db)
    grant = share_repository.get_grant_for_owner(db, grant_id, user.id)
    if grant is None:
        raise NotFoundError(SHARE_GRANT_NOT_FOUND)

    _ensure_active(db, grant, _now())
    share_key = _stored_share_key(grant)
    encrypted_key = share_crypto.encrypt_share_key(
        share_key, grant.request.requester_pubkey_spki, grant.id
    )
    return ShareTokenResponse(
        grant_id=grant.id,
        token=share_crypto.build_token(grant.id, encrypted_key),
        expires_at=grant.expires_at,
        fingerprint=grant.request.pubkey_fingerprint,
    )


def revoke(db: Session, user: User, grant_id: UUID) -> ShareGrantActionResponse:
    expire_overdue(db)
    grant = share_repository.get_grant_for_owner(db, grant_id, user.id)
    if grant is None:
        raise NotFoundError(SHARE_GRANT_NOT_FOUND)

    if grant.revoked_at is None:
        _end_grant(db, grant, ShareRequestStatus.REVOKED, _now())
        _log(db, ActivityAction.SHARE_REVOKE, user.id, grant.id)
        db.commit()

    return ShareGrantActionResponse(
        grant_id=grant.id, request_id=grant.request_id, status=grant.request.status
    )


def unlock(
    db: Session, user: User, grant_id: UUID, share_key_b64: str
) -> ShareUnlockResponse:
    expire_overdue(db)
    grant = share_repository.get_grant_for_requester(db, grant_id, user.id)
    if grant is None:
        raise NotFoundError(SHARE_GRANT_NOT_FOUND)

    now = _now()
    _ensure_active(db, grant, now)

    try:
        submitted = share_crypto.decode_key(share_key_b64)
    except ShareTokenError:
        submitted = None
    if submitted is None:
        _failed_attempt(db, grant, user, now)

    stored = _stored_share_key(grant)
    if not share_crypto.keys_equal(submitted, stored):
        _failed_attempt(db, grant, user, now)

    grant.failed_attempts = 0
    snapshot = _open_snapshot(grant, stored)
    rows = share_repository.list_grant_files(db, grant.id)

    _log(db, ActivityAction.SHARE_OPEN, user.id, grant.id)
    db.commit()

    return ShareUnlockResponse(
        grant_id=grant.id,
        expires_at=grant.expires_at,
        patient=snapshot,
        files=[_as_file_response(row.file, db) for row in rows if row.file is not None],
    )


def download(
    db: Session, user: User, grant_id: UUID, file_id: UUID, share_key_b64: str
) -> DownloadResult:
    expire_overdue(db)
    grant = share_repository.get_grant_for_requester(db, grant_id, user.id)
    if grant is None:
        raise NotFoundError(SHARE_GRANT_NOT_FOUND)

    now = _now()
    _ensure_active(db, grant, now)

    row = share_repository.get_grant_file(db, grant.id, file_id)
    if row is None or row.file is None:
        # The file was not selected for this grant (or was deleted): 404, never
        # fall back to the owner-scoped file service.
        raise NotFoundError(FILE_NOT_FOUND)

    try:
        submitted = share_crypto.decode_key(share_key_b64)
    except ShareTokenError:
        submitted = None
    if submitted is None:
        _failed_attempt(db, grant, user, now)

    stored = _stored_share_key(grant)
    if not share_crypto.keys_equal(submitted, stored):
        _failed_attempt(db, grant, user, now)
    grant.failed_attempts = 0

    if row.dek_wrapped_by_share is None:
        raise ShareRevokedError()
    dek = share_crypto.unwrap_with_share_key(
        row.dek_wrapped_by_share,
        stored,
        share_crypto.file_key_aad(grant.id, row.file_id),
    )
    mac_key = (
        share_crypto.unwrap_with_share_key(
            row.mac_key_wrapped_by_share,
            stored,
            share_crypto.file_key_aad(grant.id, row.file_id),
        )
        if row.mac_key_wrapped_by_share is not None
        else None
    )

    try:
        blob = storage.get_object(row.file.storage_key)
    except NotFoundError:
        raise NotFoundError(FILE_NOT_FOUND) from None

    plaintext = file_crypto.decrypt(
        row.file.algorithm,
        blob,
        dek,
        file_crypto.build_aad(row.file.owner_id, row.file.id),
        mac_key,
    )
    digest = hashlib.sha256(plaintext).digest()
    if not hmac.compare_digest(digest, row.file.sha256_plain):
        raise IntegrityError(INTEGRITY_MESSAGE)

    _log(db, ActivityAction.SHARE_OPEN, user.id, grant.id, row.file_id)
    db.commit()

    return DownloadResult(
        content=plaintext,
        mime_type=row.file.mime_type,
        original_name=file_crypto.open_name(row.file.original_name_encrypted),
        sha256=row.file.sha256_plain,
    )


def grant_logs(
    db: Session, user: User, grant_id: UUID, page: int, size: int
) -> tuple[list[ShareGrantLogResponse], int]:
    grant = share_repository.get_grant_for_owner(db, grant_id, user.id)
    if grant is None:
        grant = share_repository.get_grant_for_requester(db, grant_id, user.id)
    if grant is None:
        raise NotFoundError(SHARE_GRANT_NOT_FOUND)

    rows = activity_repository.list_for_grant(
        db, grant_id, limit=size, offset=(page - 1) * size
    )
    total = activity_repository.count_for_grant(db, grant_id)
    return [
        ShareGrantLogResponse(
            id=entry.id,
            action=entry.action.value,
            file_id=entry.file_id,
            actor_email=email,
            created_at=entry.created_at,
        )
        for entry, email in rows
    ], total
