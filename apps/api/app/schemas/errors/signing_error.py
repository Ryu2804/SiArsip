from datetime import datetime

from app.schemas.exceptions import AppError


class SigningKeyLockedError(AppError):
    """Too many wrong PINs: signing is suspended for 15 minutes (TT-09)."""

    status_code = 423
    code = "signing_key_locked"

    def __init__(self, locked_until: datetime | None = None) -> None:
        super().__init__(
            "Kunci tanda tangan terkunci setelah 5 PIN salah. Coba lagi nanti.",
            details={"locked_until": locked_until.isoformat() if locked_until else None},
        )


class InvalidSigningDocumentError(AppError):
    """The chosen file cannot be signed (not a PDF, encrypted, already signed)."""

    status_code = 422
    code = "invalid_signing_document"

    def __init__(self, reason: str) -> None:
        messages = {
            "not_pdf": "Hanya file PDF yang dapat ditandatangani",
            "encrypted": "PDF terlindungi kata sandi tidak dapat ditandatangani",
            "already_signed": "PDF ini sudah bertanda tangan",
            "too_large": "PDF terlalu besar untuk ditandatangani (maks 100 MB)",
            "unreadable": "PDF tidak dapat dibaca",
        }
        super().__init__(
            messages.get(reason, "PDF tidak dapat ditandatangani"),
            details={"reason": reason},
        )
