"""Tugas 3: embed and verify detached CMS/PKCS#7 signatures in PDF bytes.

Signing uses a pypdf *incremental* update: the original bytes are kept verbatim
at the front of the file, and a new revision appends the signature field, a
visible widget on the last page, and a /Sig dictionary. The /ByteRange uses
fixed-width (space padded) numbers and /Contents is a fixed 8.192-byte hex
string, so the ranges can be computed and written without shifting any offset.
The CMS itself is built by :mod:`app.services.signing.cms` and only the raw
signature logic lives in :mod:`app.services.signing.rsa`.

Verification is intentionally strict: every structural irregularity fails
closed. The visible appearance and the byte-level checks are ours; pypdf is
used only to read the object graph and to write the incremental revision.
"""

from __future__ import annotations

import binascii
import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO

from asn1crypto import x509 as asn1_x509
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import (
    ArrayObject,
    ByteStringObject,
    DecodedStreamObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from app.services.signing import cms as signing_cms

CONTENTS_SIZE = 8192
CONTENTS_HEX_SIZE = CONTENTS_SIZE * 2
BYTE_RANGE_WIDTH = 12
MAX_SIGNATURE_OBJECTS = 64
MAX_XREF_SCAN = 20000
MAX_PDF_BYTES = 100 * 1024 * 1024
PDF_MAGIC = b"%PDF-"

__all__ = [
    "CONTENTS_SIZE",
    "MAX_PDF_BYTES",
    "SignatureDraft",
    "SignedPdf",
    "EmbeddedSignature",
    "PdfVerifyResult",
    "build_signature_draft",
    "finalize_signature",
    "sign_pdf",
    "verify_pdf",
    "has_signature",
    "page_count",
]


class PdfSigningError(Exception):
    """Raised when a PDF cannot be signed (not a PDF, encrypted, already signed)."""


@dataclass(frozen=True)
class SignatureDraft:
    """The incremental update before /Contents is filled."""

    data: bytes
    byte_range_start: int
    byte_range_end: int
    contents_start: int
    contents_end: int


@dataclass(frozen=True)
class SignedPdf:
    """A finished signed PDF plus the values recorded in document_signatures."""

    data: bytes
    byte_range: tuple[int, int, int, int]
    document_digest: bytes
    cms_der: bytes


@dataclass(frozen=True)
class EmbeddedSignature:
    """One verified /Sig dictionary together with the bytes it covers."""

    byte_range: tuple[int, int, int, int]
    document_digest: bytes
    cms_der: bytes
    cms: signing_cms.CmsVerification
    name: str | None
    reason: str | None
    trailing_bytes: bool

    @property
    def public_key_fingerprint(self) -> bytes:
        return self.cms.public_key_fingerprint


@dataclass(frozen=True)
class PdfVerifyResult:
    """Fail-closed verification result; ``status`` is one of the Tugas 3 kinds.

    ``status`` is deliberately a plain string here so the low-level module does
    not depend on the database. The service maps it to ``SignatureStatus`` and
    adds the revocation check (which needs ``signing_keys``).
    """

    status: str
    detail: str
    signatures: tuple[EmbeddedSignature, ...] = ()

    @property
    def signature(self) -> EmbeddedSignature | None:
        return self.signatures[0] if self.signatures else None


class _PaddedNumber(NumberObject):
    """NumberObject whose serialized width is fixed, so offsets never shift."""

    def write_to_stream(self, stream) -> None:  # type: ignore[no-untyped-def]
        stream.write(str(int(self)).rjust(BYTE_RANGE_WIDTH).encode("ascii"))


def _byte_range_text(a: int, b: int, c: int) -> bytes:
    numbers = (0, a, b, c)
    return (
        "[ " + " ".join(str(n).rjust(BYTE_RANGE_WIDTH) for n in numbers) + " ]"
    ).encode("ascii")


def _pdf_text(value: str) -> bytes:
    """Escape a string for a PDF literal inside a content stream."""
    text = value.encode("latin-1", "replace").decode("latin-1")
    text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return text.encode("latin-1")


def _format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%d %b %Y %H:%M UTC")


def _human_name(certificate_der: bytes) -> str:
    """Take the Common Name when present, otherwise fall back to the full DN."""
    certificate = asn1_x509.Certificate.load(certificate_der)
    for rdn in certificate.subject.chosen:
        for attribute in rdn:
            if attribute["type"].native == "common_name":
                return str(attribute["value"].native)
    return certificate.subject.human_friendly


def _clip(text: str, size: int) -> str:
    return text if len(text) <= size else text[: size - 1] + "…"


def page_count(data: bytes) -> int:
    return len(PdfReader(BytesIO(data), strict=True).pages)


def _resolve(value):
    if isinstance(value, IndirectObject):
        return value.get_object()
    return value


def has_signature(data: bytes) -> bool:
    """True when the PDF already has a signature field or a /Sig dictionary."""
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        return bool(_collect_signature_dicts(reader, data))
    except Exception:
        # A malformed PDF is rejected by the sign endpoint before this helper.
        return False


def build_signature_draft(
    original: bytes,
    *,
    signer_certificate_der: bytes,
    signing_time: datetime,
    signer_name: str,
    reason: str | None,
    fingerprint: bytes,
) -> SignatureDraft:
    """Write an incremental revision containing an empty signature placeholder."""
    if len(original) > MAX_PDF_BYTES:
        raise PdfSigningError("PDF terlalu besar (maks 100 MB)")
    if not original.startswith(PDF_MAGIC):
        raise PdfSigningError("File bukan PDF")
    if has_signature(original):
        raise PdfSigningError("PDF sudah bertanda tangan")

    reader = PdfReader(BytesIO(original), strict=True)
    if reader.is_encrypted:
        raise PdfSigningError("PDF terlindungi kata sandi tidak dapat ditandatangani")
    writer = PdfWriter(BytesIO(original), incremental=True)

    page = writer.pages[-1]
    page_width = float(page.mediabox.width)
    page_height = float(page.mediabox.height)
    box_width = max(120.0, min(320.0, page_width - 40.0))
    box_height = max(60.0, min(96.0, page_height - 40.0))
    x = max(10.0, page_width - box_width - 20.0)
    y = 20.0

    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )
    font_ref = writer._add_object(font)

    lines = [
        (9, "TANDA TANGAN DIGITAL"),
        (8, f"Oleh: {_clip(signer_name, 44)}"),
        (8, f"Waktu: {_format_time(signing_time)}"),
        (8, f"Alasan: {_clip(reason or '-', 44)}"),
        (8, f"SHA-256: {fingerprint.hex()[:20]}…"),
    ]
    content = bytearray(b"q\n0.92 0.95 1 rg\n0 0 %.1f %.1f re f\n" % (box_width, box_height))
    content += b"0.20 0.35 0.60 RG\n1 w\n0.5 0.5 %.1f %.1f re S\n" % (
        box_width - 1,
        box_height - 1,
    )
    content += b"BT\n0 0 0 rg\n"
    y_pos = box_height - 18.0
    for size, line in lines:
        content += b"/F1 %d Tf\n" % size
        content += b"1 0 0 1 8 %.1f Tm\n" % y_pos
        content += b"(" + _pdf_text(line) + b") Tj\n"
        y_pos -= 13.0
    content += b"ET\nQ\n"

    stream = DecodedStreamObject()
    stream.set_data(bytes(content))
    stream[NameObject("/Type")] = NameObject("/XObject")
    stream[NameObject("/Subtype")] = NameObject("/Form")
    stream[NameObject("/FormType")] = NumberObject(1)
    stream[NameObject("/BBox")] = ArrayObject(
        [
            NumberObject(0),
            NumberObject(0),
            NumberObject(int(box_width)),
            NumberObject(int(box_height)),
        ]
    )
    stream[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    appearance_ref = writer._add_object(stream)

    sig = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Sig"),
            NameObject("/Filter"): NameObject("/Adobe.PPKLite"),
            NameObject("/SubFilter"): NameObject("/adbe.pkcs7.detached"),
            NameObject("/ByteRange"): ArrayObject(
                [
                    _PaddedNumber(0),
                    _PaddedNumber(0),
                    _PaddedNumber(0),
                    _PaddedNumber(0),
                ]
            ),
            NameObject("/Contents"): ByteStringObject(b"\x00" * CONTENTS_SIZE),
            NameObject("/M"): TextStringObject(
                "D:" + signing_time.astimezone(UTC).strftime("%Y%m%d%H%M%SZ")
            ),
            NameObject("/Name"): TextStringObject(_clip(signer_name, 100)),
        }
    )
    if reason:
        sig[NameObject("/Reason")] = TextStringObject(_clip(reason, 200))
    sig_ref = writer._add_object(sig)

    widget = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/FT"): NameObject("/Sig"),
            NameObject("/T"): TextStringObject("SiArsipSignature1"),
            NameObject("/Rect"): ArrayObject(
                [
                    NumberObject(int(x)),
                    NumberObject(int(y)),
                    NumberObject(int(x + box_width)),
                    NumberObject(int(y + box_height)),
                ]
            ),
            NameObject("/F"): NumberObject(132),
            NameObject("/V"): sig_ref,
            NameObject("/AP"): DictionaryObject({NameObject("/N"): appearance_ref}),
        }
    )
    widget_ref = writer._add_object(widget)

    annots = _resolve(page.get("/Annots"))
    page[NameObject("/Annots")] = ArrayObject(
        ([] if annots is None else list(annots)) + [widget_ref]
    )
    root = writer._root_object
    acroform = _resolve(root.get("/AcroForm"))
    if acroform is None:
        root[NameObject("/AcroForm")] = DictionaryObject(
            {
                NameObject("/Fields"): ArrayObject([widget_ref]),
                NameObject("/SigFlags"): NumberObject(3),
            }
        )
    else:
        fields = _resolve(acroform.get("/Fields"))
        acroform[NameObject("/Fields")] = ArrayObject(
            ([] if fields is None else list(fields)) + [widget_ref]
        )
        acroform[NameObject("/SigFlags")] = NumberObject(3)

    out = BytesIO()
    writer.write(out)
    data = out.getvalue()
    if not data.startswith(original):
        raise PdfSigningError("Pembaruan inkremental mengubah byte PDF asli")

    # The last /ByteRange and /Contents belong to the signature we just added.
    br_marker = data.rfind(b"/ByteRange ")
    contents_marker = data.rfind(b"/Contents ")
    if br_marker < 0 or contents_marker < br_marker:
        raise PdfSigningError("Placeholder /ByteRange atau /Contents tidak ditemukan")
    br_start = br_marker + len(b"/ByteRange ")
    br_end = data.find(b"]", br_start)
    if br_end < 0:
        raise PdfSigningError("Placeholder /ByteRange rusak")
    br_end += 1

    contents_start = data.find(b"<", contents_marker)
    contents_end = data.find(b">", contents_start)
    if contents_start < 0 or contents_end < 0:
        raise PdfSigningError("Placeholder /Contents rusak")
    contents_end += 1  # Exclusive end: the gap [a, b) contains <hex> verbatim.
    if contents_end - contents_start - 2 != CONTENTS_HEX_SIZE:
        raise PdfSigningError(
            f"Ukuran /Contents harus {CONTENTS_SIZE} byte, bukan "
            f"{(contents_end - contents_start - 2) // 2}"
        )
    if data[br_start:br_end] != _byte_range_text(0, 0, 0):
        raise PdfSigningError("Placeholder /ByteRange memiliki lebar yang tidak diharapkan")

    return SignatureDraft(data, br_start, br_end, contents_start, contents_end)


def _data_with_byte_range(draft: SignatureDraft) -> tuple[bytes, tuple[int, int, int, int]]:
    a = draft.contents_start
    b = draft.contents_end
    c = len(draft.data) - b
    if a <= 0 or b <= a or c <= 0:
        raise PdfSigningError("Rentang /ByteRange tidak valid")
    byte_range = (0, a, b, c)
    data = (
        draft.data[: draft.byte_range_start]
        + _byte_range_text(*byte_range[1:])
        + draft.data[draft.byte_range_end :]
    )
    if len(data) != len(draft.data):
        raise PdfSigningError("Pengisian /ByteRange mengubah panjang file")
    return data, byte_range


def finalize_signature(draft: SignatureDraft, cms_der: bytes) -> bytes:
    """Write /ByteRange and embed the CMS hex without shifting any offset."""
    if len(cms_der) > CONTENTS_SIZE:
        raise PdfSigningError("CMS lebih besar dari ruang /Contents yang disiapkan")
    padded = b"\x00" * (CONTENTS_SIZE - len(cms_der))
    contents_hex = binascii.hexlify(cms_der + padded)
    data, _ = _data_with_byte_range(draft)
    data = data[: draft.contents_start + 1] + contents_hex + data[draft.contents_end - 1 :]
    if len(data) != len(draft.data):
        raise PdfSigningError("Pengisian /Contents mengubah panjang file")
    return data


def sign_pdf(
    original: bytes,
    *,
    private_key,
    signer_certificate_der: bytes,
    root_certificate_der: bytes,
    signing_time: datetime,
    signer_name: str,
    reason: str | None,
    fingerprint: bytes,
) -> SignedPdf:
    """Sign a plain PDF and return the finished bytes plus verification inputs."""
    draft = build_signature_draft(
        original,
        signer_certificate_der=signer_certificate_der,
        signing_time=signing_time,
        signer_name=signer_name,
        reason=reason,
        fingerprint=fingerprint,
    )
    data_with_ranges, byte_range = _data_with_byte_range(draft)
    _, a, b, length = byte_range
    document_digest = hashlib.sha256(
        data_with_ranges[0:a] + data_with_ranges[b : b + length]
    ).digest()

    cms_der = signing_cms.build_signed_data(
        document_digest=document_digest,
        signing_time=signing_time,
        signer_certificate_der=signer_certificate_der,
        root_certificate_der=root_certificate_der,
        private_key=private_key,
    )
    signed = finalize_signature(draft, cms_der)
    return SignedPdf(signed, byte_range, document_digest, cms_der)


def _signature_dicts_from_acroform(reader: PdfReader) -> list[dict]:
    found: list[dict] = []
    root = _resolve(reader.trailer.get("/Root"))
    if not isinstance(root, dict):
        return found
    acroform = _resolve(root.get("/AcroForm"))
    if not isinstance(acroform, dict):
        return found
    try:
        fields = _resolve(acroform.get("/Fields", []))
        pending = list(fields)
    except Exception:
        return found

    seen: set[int] = set()
    while pending and len(found) < MAX_SIGNATURE_OBJECTS:
        item = pending.pop()
        try:
            obj = item.get_object() if isinstance(item, IndirectObject) else item
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        marker = id(obj)
        if marker in seen:
            continue
        seen.add(marker)
        try:
            kids = _resolve(obj.get("/Kids"))
            if kids is not None:
                pending.extend(list(kids))
            value = _resolve(obj.get("/V"))
        except Exception:
            continue
        if value is None:
            continue
        try:
            value = value.get_object() if isinstance(value, IndirectObject) else value
        except Exception:
            continue
        if isinstance(value, dict):
            found.append(value)
    return found


def _collect_signature_dicts(reader: PdfReader, data: bytes | None = None) -> list[dict]:
    """Every /Sig-like dictionary reachable via AcroForm or raw xref offsets."""
    found = _signature_dicts_from_acroform(reader)

    if data is not None:
        scanned = 0
        for generation, entries in reader.xref.items():
            if generation == 65535:
                continue
            for objnum, offset in entries.items():
                if not isinstance(offset, int) or offset <= 0 or offset >= len(data):
                    continue
                scanned += 1
                if scanned > MAX_XREF_SCAN:
                    break
                chunk = data[offset : offset + 512]
                if b"/Sig" not in chunk and b"/ByteRange" not in chunk:
                    continue
                try:
                    obj = reader.get_object(IndirectObject(objnum, generation, reader))
                except Exception:
                    continue
                if isinstance(obj, dict) and (
                    obj.get("/Type") == "/Sig"
                    or ("/ByteRange" in obj and "/Contents" in obj)
                ):
                    found.append(obj)
                if len(found) >= MAX_SIGNATURE_OBJECTS:
                    break

    unique: list[dict] = []
    keys: set[tuple] = set()
    for obj in found:
        try:
            byte_range = tuple(int(v) for v in obj.get("/ByteRange", []))
            contents = bytes(obj.get("/Contents", b""))
        except Exception:
            key = (id(obj),)
        else:
            key = (byte_range, contents)
        if key not in keys:
            keys.add(key)
            unique.append(obj)
    return unique[:MAX_SIGNATURE_OBJECTS]


def _contents_bytes(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        # pypdf decodes a hex string into a TextStringObject whose original
        # bytes are the signature octets.
        original = getattr(value, "original_bytes", None)
        if isinstance(original, bytes):
            return original
        return value.encode("latin-1", "replace")
    raise PdfSigningError("Isi /Contents bukan string")


def _validate_byte_range(values: object, data: bytes) -> tuple[int, int, int, int]:
    try:
        numbers = [int(v) for v in values]
    except Exception as exc:
        raise PdfSigningError("/ByteRange bukan bilangan") from exc
    if len(numbers) != 4:
        raise PdfSigningError("/ByteRange bukan [0 a b c]")
    start, a, b, length = numbers
    if start != 0 or a <= 0 or b <= a or length <= 0:
        raise PdfSigningError("/ByteRange tidak valid")
    if b + length > len(data):
        raise PdfSigningError("/ByteRange melewati panjang file")
    return start, a, b, length


def verify_pdf(data: bytes, *, root_certificate_der: bytes) -> PdfVerifyResult:
    """Verify every /Sig dictionary found in a PDF. Never trusts parse results."""
    if len(data) > MAX_PDF_BYTES:
        return PdfVerifyResult("unreadable", "PDF terlalu besar (maks 100 MB)")
    if not data.startswith(PDF_MAGIC):
        return PdfVerifyResult("unreadable", "File bukan PDF")

    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            return PdfVerifyResult("unreadable", "PDF terlindungi kata sandi")
        sig_dicts = _collect_signature_dicts(reader, data)
    except (PdfReadError, ValueError, IndexError, TypeError) as exc:
        return PdfVerifyResult("unreadable", f"PDF tidak dapat dibaca: {exc}")
    except Exception as exc:  # pragma: no cover - defensive
        return PdfVerifyResult("unreadable", f"PDF tidak dapat dibaca: {type(exc).__name__}")

    if not sig_dicts:
        return PdfVerifyResult("unsigned", "PDF tidak memiliki tanda tangan")
    if len(sig_dicts) != 1:
        return PdfVerifyResult(
            "unreadable", "PDF memiliki lebih dari satu tanda tangan (tidak didukung)"
        )

    sig = sig_dicts[0]
    try:
        byte_range = _validate_byte_range(sig.get("/ByteRange"), data)
        _, a, b, length = byte_range
        gap = data[a:b]
        if len(gap) < 2 or gap[:1] != b"<" or gap[-1:] != b">":
            raise PdfSigningError("Celah /Contents bukan string hex")
        hex_value = gap[1:-1]
        if any(c not in b"0123456789abcdefABCDEF" for c in hex_value):
            raise PdfSigningError("Celah /Contents bukan hex yang valid")
        gap_bytes = binascii.unhexlify(hex_value)
        contents = _contents_bytes(sig.get("/Contents"))
        if not hmac.compare_digest(gap_bytes, contents):
            raise PdfSigningError("Celah /Contents tidak cocok dengan kamus /Sig")
    except (PdfSigningError, ValueError, TypeError, binascii.Error) as exc:
        return PdfVerifyResult("unreadable", f"Struktur tanda tangan rusak: {exc}")

    document_digest = hashlib.sha256(data[0:a] + data[b : b + length]).digest()
    trailing = b + length < len(data)

    try:
        cms_der = signing_cms.extract_der(contents)
        verification = signing_cms.verify_signed_data(
            cms_der,
            document_digest=document_digest,
            root_certificate_der=root_certificate_der,
        )
    except signing_cms.CmsVerificationError as exc:
        status = "unknown_signer" if exc.kind == "unknown_signer" else "invalid"
        return PdfVerifyResult(status, str(exc))

    name = sig.get("/Name")
    reason = sig.get("/Reason")
    info = EmbeddedSignature(
        byte_range=byte_range,
        document_digest=document_digest,
        cms_der=cms_der,
        cms=verification,
        name=str(name) if name is not None else None,
        reason=str(reason) if reason is not None else None,
        trailing_bytes=trailing,
    )

    if trailing:
        return PdfVerifyResult(
            "modified_after",
            "Ada byte yang ditambahkan setelah tanda tangan",
            (info,),
        )
    return PdfVerifyResult("valid", "Tanda tangan sah", (info,))
