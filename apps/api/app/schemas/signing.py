from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import SignatureStatus, SigningKeyStatus

# ---------- requests ----------


class SigningKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: str = Field(min_length=8, max_length=128)


class RevokeKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def require_one_secret(self) -> "RevokeKeyRequest":
        if not self.pin and not self.password:
            raise ValueError("PIN atau password login diperlukan untuk mencabut kunci")
        return self


class SignDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: str = Field(min_length=1, max_length=128)
    reason: str | None = Field(default=None, max_length=200)
    # Only needed when the *source* PDF was uploaded with a Tugas 1 file PIN.
    file_pin: str | None = Field(default=None, max_length=128)


# ---------- responses ----------


class SigningKeyStatus(BaseModel):
    has_key: bool
    status: SigningKeyStatus | None = None
    key_id: UUID | None = None
    fingerprint: str | None = None
    subject: str | None = None
    certificate_pem: str | None = None
    created_at: datetime | None = None
    locked_until: datetime | None = None
    failed_attempts: int = 0


class KeyCreated(BaseModel):
    key_id: UUID
    fingerprint: str
    subject: str
    certificate_pem: str


class SignatureSummary(BaseModel):
    """Lightweight badge data; no PDF bytes are read to build this."""

    status: SignatureStatus
    signed_file_id: UUID
    source_file_id: UUID | None
    signed_at: datetime
    signer_name: str
    fingerprint: str


class SignatureVerification(BaseModel):
    """Full, freshly computed verification result (never cached)."""

    status: SignatureStatus
    detail: str
    signer_name: str | None = None
    signer_email: str | None = None
    signing_time: datetime | None = None
    signed_at: datetime | None = None
    reason: str | None = None
    fingerprint: str | None = None
    certificate_pem: str | None = None
    document_digest: str | None = None
    signed_file_id: UUID | None = None
    source_file_id: UUID | None = None


class SignDocumentResult(BaseModel):
    file_id: UUID
    signature: SignatureVerification
