
from app.schemas.exceptions import AppError


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    status_code = 404
    code = "not_found"


class UnauthorizedError(AppError):
    """Raised when authentication is missing or invalid."""

    status_code = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    """Raised when the authenticated user lacks permission."""

    status_code = 403
    code = "forbidden"


class ConflictError(AppError):
    """Raised when a request conflicts with the current resource state."""

    status_code = 409
    code = "conflict"


class IntegrityError(AppError):
    """Raised when ciphertext or authenticated data fails integrity verification."""

    status_code = 422
    code = "integrity_failed"


class PinRequiredError(AppError):
    """Raised when accessing a PIN-protected file without providing a PIN."""

    status_code = 403
    code = "pin_required"

    def __init__(self, message: str = "PIN required to access this file") -> None:
        super().__init__(message)


class InvalidPinError(AppError):
    """Raised when the provided PIN is incorrect."""

    status_code = 422
    code = "invalid_pin"

    def __init__(self, message: str = "Invalid PIN: decryption failed") -> None:
        super().__init__(message)


class StorageError(AppError):
    """Raised when an object-storage operation fails or storage is unavailable."""

    status_code = 503
    code = "storage_unavailable"


class NotShareableError(AppError):
    """share-image asked for a file that is not a clinical image, or is too small for the payload."""

    status_code = 400
    code = "not_shareable"

    def __init__(self, reason: str) -> None:
        messages = {
            "category": "File is not shareable: only clinical images can be shared",
            "capacity": "Image is too small to carry the embedded identity",
        }
        super().__init__(messages.get(reason, "File is not shareable"), details={"reason": reason})


class RevealError(AppError):
    """Identity reveal failed: no payload, wrong owner key, or malformed payload."""

    status_code = 422
    code = "reveal_failed"

    def __init__(self, reason: str) -> None:
        messages = {
            "no_data": "No hidden identity found in this image",
            "decryption": "Failed to decrypt the embedded identity",
            "malformed": "The embedded identity is malformed",
        }
        super().__init__(
            messages.get(reason, "Failed to reveal identity"),
            details={"reason": reason},
        )


class UnsupportedImageError(AppError):
    """Reveal accepts only PNG and JPEG images."""

    status_code = 415
    code = "unsupported_image_type"

    def __init__(self) -> None:
        super().__init__("Only PNG and JPEG images can be revealed")


class FileTooLargeError(AppError):
    status_code = 413
    code = "file_too_large"

    def __init__(self, limit_bytes: int) -> None:
        super().__init__(
            "File exceeds the maximum allowed size",
            details={"limit_bytes": limit_bytes},
        )


class UnsupportedFileTypeError(AppError):
    """Magic bytes do not match a MIME type allowed for the chosen category."""

    status_code = 415
    code = "unsupported_file_type"

    def __init__(self, category: str, detected: str, allowed: list[str]) -> None:
        super().__init__(
            "File type not allowed for this category",
            details={"category": category, "detected": detected, "allowed": allowed},
        )


# ---------------------------------------------------------------------------
# Tugas 2: cross-account sharing
# ---------------------------------------------------------------------------


class InvalidPublicKeyError(AppError):
    """The requester public key is not a usable RSA-OAEP 3072-bit SPKI key."""

    status_code = 422
    code = "invalid_public_key"

    def __init__(self, message: str = "Kunci publik peminta tidak valid") -> None:
        super().__init__(message)


class ShareNotAllowedError(AppError):
    """The selected patient/file cannot be shared (e.g. PIN-protected)."""

    status_code = 400
    code = "share_not_allowed"

    def __init__(self, reason: str) -> None:
        messages = {
            "pin": "File ber-PIN tidak dapat dibagikan tanpa PIN pemilik",
            "empty_files": "Pilih setidaknya satu file untuk dibagikan",
            "foreign_file": "File tidak termasuk pasien yang dipilih",
            "fingerprint": "Sidik jari kunci publik harus dicocokkan sebelum menyetujui",
        }
        super().__init__(messages.get(reason, "Data tidak dapat dibagikan"), details={"reason": reason})


class ShareRequestStateError(AppError):
    """The request is not in a state that allows this action."""

    status_code = 409
    code = "share_request_state"

    def __init__(self, message: str = "Status permintaan tidak mengizinkan tindakan ini") -> None:
        super().__init__(message)


class ShareAlreadyActiveError(AppError):
    """An active grant already exists for this request."""

    status_code = 409
    code = "share_already_active"

    def __init__(self) -> None:
        super().__init__("Izin untuk permintaan ini masih aktif")


class ShareKeyInvalidError(AppError):
    """The submitted K_share does not open the grant."""

    status_code = 422
    code = "share_key_invalid"

    def __init__(self, attempts_remaining: int) -> None:
        super().__init__(
            "Kunci berbagi salah",
            details={"attempts_remaining": attempts_remaining},
        )


class ShareLockedError(AppError):
    """Five consecutive wrong keys locked the grant; the owner must re-approve."""

    status_code = 423
    code = "share_locked"

    def __init__(self) -> None:
        super().__init__(
            "Izin terkunci setelah 5 percobaan kunci salah. Pemilik harus menyetujui ulang."
        )


class ShareExpiredError(AppError):
    """The grant has passed its expiry and its key material was shredded."""

    status_code = 410
    code = "share_expired"

    def __init__(self) -> None:
        super().__init__("Izin berbagi sudah kedaluwarsa")


class ShareRevokedError(AppError):
    """The owner revoked the grant and its key material was shredded."""

    status_code = 410
    code = "share_revoked"

    def __init__(self) -> None:
        super().__init__("Izin berbagi sudah dicabut oleh pemilik")


class ShareTokenError(AppError):
    """The token is malformed or belongs to another grant."""

    status_code = 400
    code = "share_token_invalid"

    def __init__(self, message: str = "Token berbagi tidak valid") -> None:
        super().__init__(message)
