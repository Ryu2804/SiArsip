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
    # Tugas 3: digital signatures. The log never carries patient identity or
    # file contents, only the action and the affected file id.
    SIGN_KEYGEN = "sign_keygen"
    SIGN_DOCUMENT = "sign_document"
    SIGN_PIN_FAILED = "sign_pin_failed"
    SIGN_VERIFY = "sign_verify"
    SIGN_KEY_REVOKE = "sign_key_revoke"


class SigningKeyStatus(enum.StrEnum):
    """A signing key is only replaced by revocation + keygen (TT-10)."""

    ACTIVE = "active"
    REVOKED = "revoked"


class SignatureStatus(enum.StrEnum):
    """The seven statuses from TT-07; fail closed on every parse error."""

    VALID = "valid"
    VALID_KEY_REVOKED = "valid_key_revoked"
    MODIFIED_AFTER = "modified_after"
    INVALID = "invalid"
    UNKNOWN_SIGNER = "unknown_signer"
    UNSIGNED = "unsigned"
    UNREADABLE = "unreadable"


class ShareRequestStatus(enum.StrEnum):
    """Lifecycle of an access request (S-01 .. S-10)."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"
    EXPIRED = "expired"
    LOCKED = "locked"
