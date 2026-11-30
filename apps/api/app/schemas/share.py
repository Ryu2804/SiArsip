"""Request/response contracts for the Tugas 2 sharing endpoints."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.enums import CipherAlgorithm, FileCategory, PDPClass, ShareRequestStatus
from app.schemas.signing import SignatureSummary

# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


class ShareRequestCreate(BaseModel):
    """Body for POST /share-requests.

    The response is identical whether or not ``owner_email`` belongs to an
    account, so this model must not perform a lookup-dependent validation.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    owner_email: EmailStr
    reason: str = Field(min_length=1, max_length=500)
    # Base64 of the SPKI DER exported by WebCrypto.
    requester_public_key: str = Field(min_length=1, max_length=20_000)


class ShareApproveRequest(BaseModel):
    """Body for POST /share-requests/{id}/approve."""

    model_config = ConfigDict(extra="forbid")

    patient_id: UUID
    file_ids: list[UUID] = Field(min_length=1, max_length=200)
    expires_in_days: Literal[1, 7, 30]
    # The UI requires the owner to tick this after comparing the fingerprint
    # out of band; the server enforces the tick so a direct API call cannot skip it.
    fingerprint_confirmed: bool

    @field_validator("file_ids")
    @classmethod
    def unique_file_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("file_ids tidak boleh berisi duplikat")
        return value


class ShareUnlockRequest(BaseModel):
    """Body for POST /share-grants/{id}/unlock and .../download."""

    model_config = ConfigDict(extra="forbid")

    # Standard base64 of the 32-byte K_share. Never a query parameter (S-05).
    share_key: str = Field(min_length=1, max_length=128)


# ---------------------------------------------------------------------------
# Shared payloads
# ---------------------------------------------------------------------------


class SharePatientSnapshot(BaseModel):
    """Patient data frozen at approval time (S-03 / S-08)."""

    name: str
    mrn: str
    nik: str | None = None
    birth_date: date | None = None
    diagnosis: str | None = None


class ShareFileResponse(BaseModel):
    id: UUID
    original_name: str
    category: FileCategory
    pdp_class: PDPClass
    mime_type: str
    size_bytes: int
    sha256: str
    algorithm: CipherAlgorithm
    signature: SignatureSummary | None = None


class ShareGrantIncomingSummary(BaseModel):
    id: UUID
    patient_id: UUID
    patient_name: str
    expires_at: datetime
    revoked_at: datetime | None
    failed_attempts: int
    file_count: int
    active: bool


class ShareGrantOutgoingSummary(BaseModel):
    id: UUID
    expires_at: datetime
    revoked_at: datetime | None
    failed_attempts: int
    file_count: int
    active: bool


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------


class ShareRequestAccepted(BaseModel):
    """Deliberately minimal: the same body for every email (S-01)."""

    status: Literal["accepted"] = "accepted"


class ShareRequestIncomingResponse(BaseModel):
    id: UUID
    requester_email: str
    requester_name: str
    reason: str
    pubkey_fingerprint: str
    status: ShareRequestStatus
    created_at: datetime
    decided_at: datetime | None
    grant: ShareGrantIncomingSummary | None = None


class ShareRequestOutgoingResponse(BaseModel):
    id: UUID
    owner_email: str
    reason: str
    pubkey_fingerprint: str
    status: ShareRequestStatus
    created_at: datetime
    decided_at: datetime | None
    grant: ShareGrantOutgoingSummary | None = None


class ShareApproveResponse(BaseModel):
    grant_id: UUID
    token: str
    expires_at: datetime
    fingerprint: str
    patient: SharePatientSnapshot
    files: list[ShareFileResponse]


class ShareTokenResponse(BaseModel):
    grant_id: UUID
    token: str
    expires_at: datetime
    fingerprint: str


class ShareGrantActionResponse(BaseModel):
    """Result of reject/revoke: the request and grant state after the action."""

    grant_id: UUID | None
    request_id: UUID
    status: ShareRequestStatus


class ShareUnlockResponse(BaseModel):
    grant_id: UUID
    expires_at: datetime
    patient: SharePatientSnapshot
    files: list[ShareFileResponse]


class ShareGrantLogResponse(BaseModel):
    """One grant-scoped audit row. No patient identity, no file contents."""

    id: int
    action: str
    file_id: UUID | None
    actor_email: str | None
    created_at: datetime
