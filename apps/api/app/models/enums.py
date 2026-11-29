"""Enumerations shared by models and schemas.

Values (not member names) are what gets stored: every ``Enum(...)`` column passes
``values_callable=_enum_values`` so the database holds "aes-gcm", not "AES_GCM".
"""

import enum


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    """Persist member *values* ("aes-gcm"), not names ("AES_GCM")."""
    return [member.value for member in enum_cls]


class FileCategory(enum.StrEnum):
    """The four file data types from the PRD."""

    IDENTITY_SCAN = "identity_scan"  # KTP, BPJS: JPG/PNG/PDF
    OFFICE_DOCUMENT = "office_document"  # informed consent, referral: PDF/DOCX/XLSX
    VIDEO = "video"  # wound care, USG: MP4
    CLINICAL_IMAGE = "clinical_image"  # x-ray, wound photo: JPG/PNG (stego share)


class PDPClass(enum.StrEnum):
    """UU PDP Pasal 4: specific (health) vs general personal data."""

    SPECIFIC = "specific"
    GENERAL = "general"


class CipherAlgorithm(enum.StrEnum):
    AES_GCM = "aes-gcm"
    DES_CBC = "des-cbc"
    RC4 = "rc4"


class ActivityAction(enum.Enum):
    UPLOAD = "upload"
    DOWNLOAD = "download"
    VIEW = "view"
    UPDATE = "update"
    DELETE = "delete"
    LOGIN = "login"
    LOGOUT = "logout"
    SHARE_IMAGE = "share_image"
    # Tugas 2: cross-account sharing. The audit trail never carries patient
    # identity or file contents, only the action and the affected ids.
    SHARE_REQUEST = "share_request"
    SHARE_APPROVE = "share_approve"
    SHARE_REJECT = "share_reject"
    SHARE_OPEN = "share_open"
    SHARE_KEY_FAILED = "share_key_failed"
    SHARE_REVOKE = "share_revoke"


class ShareRequestStatus(enum.StrEnum):
    """Lifecycle of an access request (S-01 .. S-10)."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"
    EXPIRED = "expired"
    LOCKED = "locked"
