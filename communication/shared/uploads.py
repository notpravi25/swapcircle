"""Bounded upload reader and strict media/PDF content validators."""

import io

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from communication.shared.exceptions import BusinessRuleError, PayloadTooLargeError

# Protect against decompression bombs (25 megapixels max)
Image.MAX_IMAGE_PIXELS = 25_000_000

ALLOWED_IMAGE_MIME_MAP: dict[str, tuple[str, str]] = {
    "image/jpeg": ("jpg", "JPEG"),
    "image/png": ("png", "PNG"),
    "image/webp": ("webp", "WEBP"),
}

ALLOWED_PDF_MIME = "application/pdf"
UPLOAD_CHUNK_BYTES = 64 * 1024  # 64 KB chunks


async def read_upload_bounded(file: UploadFile, max_bytes: int) -> bytes:
    """Stream-read an uploaded file in bounded chunks without loading arbitrary sizes into RAM."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise PayloadTooLargeError(
                f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes."
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if len(data) == 0:
        raise BusinessRuleError("Uploaded file cannot be empty.")
    return data


def validate_image_content(content: bytes, declared_content_type: str, max_bytes: int) -> str:
    """Validate image size, MIME type, Pillow format match, and integrity.

    Returns the safe canonical file extension (``jpg``, ``png``, or ``webp``).
    """
    mime = (declared_content_type or "").split(";")[0].strip().lower()
    mapping = ALLOWED_IMAGE_MIME_MAP.get(mime)
    if mapping is None:
        raise BusinessRuleError(
            "Unsupported image type. Allowed formats: JPEG, PNG, WebP."
        )
    ext, expected_pil_format = mapping

    if len(content) == 0:
        raise BusinessRuleError("Uploaded image file is empty.")
    if len(content) > max_bytes:
        raise PayloadTooLargeError(
            f"Image exceeds maximum allowed size of {max_bytes} bytes."
        )

    try:
        with Image.open(io.BytesIO(content)) as img:
            detected_format = (img.format or "").upper()
            if detected_format != expected_pil_format:
                raise BusinessRuleError(
                    "Image file content does not match the declared media type."
                )
            img.verify()
    except BusinessRuleError:
        raise
    except Image.DecompressionBombError as exc:
        raise BusinessRuleError("Image dimensions exceed safe processing limits.") from exc
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise BusinessRuleError("Corrupted or invalid image file.") from exc

    return ext


def validate_evidence_content(
    content: bytes, declared_content_type: str, max_bytes: int
) -> tuple[str, str]:
    """Validate dispute evidence (JPEG/PNG/WebP image or PDF document).

    Returns ``(extension, evidence_type)``.
    """
    mime = (declared_content_type or "").split(";")[0].strip().lower()
    if mime in ALLOWED_IMAGE_MIME_MAP:
        ext = validate_image_content(content, mime, max_bytes)
        return ext, "IMAGE"

    if mime == ALLOWED_PDF_MIME:
        if len(content) == 0:
            raise BusinessRuleError("Evidence file cannot be empty.")
        if len(content) > max_bytes:
            raise PayloadTooLargeError(
                f"Evidence exceeds maximum size of {max_bytes} bytes."
            )
        if not content.startswith(b"%PDF-"):
            raise BusinessRuleError("Invalid PDF file signature.")
        return "pdf", "DOCUMENT"

    raise BusinessRuleError(
        "Unsupported evidence file type. Allowed: JPEG, PNG, WebP, or PDF."
    )
