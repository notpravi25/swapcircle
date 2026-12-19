from dataclasses import dataclass
from io import BytesIO
from math import asin, cos, radians, sin, sqrt
from typing import Any

from fastapi import status
from PIL import Image, ImageOps, UnidentifiedImageError

try:
    import exifread
except ImportError:  # pragma: no cover - Pillow EXIF fallback active when ExifRead isn't installed
    exifread = None

from app.core.enums import VerificationStatus
from app.core.exceptions import SwapCircleError

ALLOWED_FORMATS: dict[str, tuple[str, str]] = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}


@dataclass(frozen=True)
class ProcessedImageResult:
    sanitized_bytes: bytes
    extension: str
    content_type: str
    extracted_latitude: float | None
    extracted_longitude: float | None
    distance_km: float | None
    verification_status: VerificationStatus
    verification_reason: str


def _ratio_to_float(value: Any) -> float:
    if hasattr(value, "num") and hasattr(value, "den"):
        num = float(value.num)
        den = float(value.den)
        if den == 0:
            raise ValueError("Zero denominator in GPS ratio.")
        return num / den
    if hasattr(value, "numerator") and hasattr(value, "denominator"):
        num = float(value.numerator)
        den = float(value.denominator)
        if den == 0:
            raise ValueError("Zero denominator in GPS ratio.")
        return num / den
    return float(value)


def _dms_to_decimal(dms_values: list[Any] | tuple[Any, ...], ref: str) -> float:
    degrees = _ratio_to_float(dms_values[0])
    minutes = _ratio_to_float(dms_values[1])
    seconds = _ratio_to_float(dms_values[2])
    decimal = degrees + (minutes / 60.0) + (seconds / 3600.0)
    if ref.upper() in {"S", "W"}:
        decimal = -decimal
    if not (-90.0 <= decimal <= 90.0) if ref.upper() in {"N", "S"} else not (-180.0 <= decimal <= 180.0):
        raise ValueError("Extracted GPS coordinate is out of valid range.")
    return round(decimal, 6)


def extract_gps_from_exif(raw_bytes: bytes) -> tuple[float, float] | None:
    """Extract (latitude, longitude) decimal degrees from image EXIF metadata."""
    if exifread is not None:
        tags = exifread.process_file(BytesIO(raw_bytes), details=False)
        lat_tag = tags.get("GPS GPSLatitude")
        lat_ref = tags.get("GPS GPSLatitudeRef")
        lon_tag = tags.get("GPS GPSLongitude")
        lon_ref = tags.get("GPS GPSLongitudeRef")
        if lat_tag and lat_ref and lon_tag and lon_ref:
            try:
                lat = _dms_to_decimal(lat_tag.values, str(lat_ref.values).strip())
                lon = _dms_to_decimal(lon_tag.values, str(lon_ref.values).strip())
                return (lat, lon)
            except (ValueError, IndexError, AttributeError):
                return None

    # Fallback using Pillow's native GPSInfo IFD (0x8825)
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            gps_ifd = img.getexif().get_ifd(0x8825)
        if not gps_ifd:
            return None
        lat_ref = gps_ifd.get(1)
        lat_vals = gps_ifd.get(2)
        lon_ref = gps_ifd.get(3)
        lon_vals = gps_ifd.get(4)
        if not (lat_ref and lat_vals and lon_ref and lon_vals):
            return None
        lat_ref_str = lat_ref.decode("ascii", errors="ignore").strip() if isinstance(lat_ref, bytes) else str(lat_ref).strip()
        lon_ref_str = lon_ref.decode("ascii", errors="ignore").strip() if isinstance(lon_ref, bytes) else str(lon_ref).strip()
        return (
            _dms_to_decimal(lat_vals, lat_ref_str),
            _dms_to_decimal(lon_vals, lon_ref_str),
        )
    except Exception:
        return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two GPS points."""
    earth_radius_km = 6371.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return round(2 * earth_radius_km * asin(sqrt(a)), 2)


def validate_and_sanitize_image(
    raw_bytes: bytes,
    max_size_bytes: int,
) -> tuple[bytes, str, str, str]:
    """Validate real image bytes, fix orientation, and re-encode WITHOUT EXIF/GPS metadata."""
    if not raw_bytes:
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Uploaded image file is empty.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if len(raw_bytes) > max_size_bytes:
        raise SwapCircleError(
            code="FILE_TOO_LARGE",
            message=f"Image exceeds maximum allowed size of {max_size_bytes // (1024 * 1024)} MB.",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise SwapCircleError(
            code="UNSUPPORTED_MEDIA_TYPE",
            message="File is corrupted or not a valid supported image (JPEG, PNG, WebP).",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        ) from exc

    if fmt not in ALLOWED_FORMATS:
        raise SwapCircleError(
            code="UNSUPPORTED_MEDIA_TYPE",
            message=f"Unsupported image format '{fmt}'. Allowed formats: JPEG, PNG, WebP.",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )

    extension, content_type = ALLOWED_FORMATS[fmt]

    # Re-open to decode pixels, apply orientation, and save cleanly with zero EXIF/metadata.
    with Image.open(BytesIO(raw_bytes)) as img:
        transposed = ImageOps.exif_transpose(img)
        if fmt == "JPEG" and transposed.mode not in ("RGB", "L"):
            clean_img = transposed.convert("RGB")
        else:
            clean_img = transposed.copy()

        # Copying raw pixel data ensures no lingering info/exif/icc chunks survive.
        stripped = Image.new(clean_img.mode, clean_img.size)
        stripped.putdata(list(clean_img.getdata()))

        output = BytesIO()
        save_kwargs: dict[str, Any] = {}
        if fmt == "JPEG":
            save_kwargs = {"quality": 88, "optimize": True}
        elif fmt == "WEBP":
            save_kwargs = {"quality": 88}
        stripped.save(output, format=fmt, **save_kwargs)

    return output.getvalue(), extension, content_type, fmt


def process_item_image_for_verification(
    *,
    raw_bytes: bytes,
    max_size_bytes: int,
    declared_lat: float | None,
    declared_lon: float | None,
    tolerance_km: float,
    is_geotag_image: bool,
) -> ProcessedImageResult:
    """Validate, strip EXIF for public serving, and evaluate GPS geotag evidence."""
    sanitized_bytes, extension, content_type, _fmt = validate_and_sanitize_image(
        raw_bytes, max_size_bytes
    )

    if not is_geotag_image:
        return ProcessedImageResult(
            sanitized_bytes=sanitized_bytes,
            extension=extension,
            content_type=content_type,
            extracted_latitude=None,
            extracted_longitude=None,
            distance_km=None,
            verification_status=VerificationStatus.PENDING,
            verification_reason="Gallery image uploaded (not submitted as geotag evidence).",
        )

    coords = extract_gps_from_exif(raw_bytes)
    if coords is None:
        # Doc Sec. 4.3: NEVER silently mark missing EXIF as verified.
        return ProcessedImageResult(
            sanitized_bytes=sanitized_bytes,
            extension=extension,
            content_type=content_type,
            extracted_latitude=None,
            extracted_longitude=None,
            distance_km=None,
            verification_status=VerificationStatus.REQUIRES_MANUAL_REVIEW,
            verification_reason=(
                "No usable GPS EXIF metadata found. Some browsers or messaging apps strip EXIF data; "
                "upload an original camera photo or wait for administrator review."
            ),
        )

    ext_lat, ext_lon = coords
    if declared_lat is None or declared_lon is None:
        return ProcessedImageResult(
            sanitized_bytes=sanitized_bytes,
            extension=extension,
            content_type=content_type,
            extracted_latitude=ext_lat,
            extracted_longitude=ext_lon,
            distance_km=None,
            verification_status=VerificationStatus.REQUIRES_MANUAL_REVIEW,
            verification_reason="GPS metadata found, but no declared listing location is saved yet.",
        )

    distance = haversine_km(ext_lat, ext_lon, declared_lat, declared_lon)
    if distance <= tolerance_km:
        return ProcessedImageResult(
            sanitized_bytes=sanitized_bytes,
            extension=extension,
            content_type=content_type,
            extracted_latitude=ext_lat,
            extracted_longitude=ext_lon,
            distance_km=distance,
            verification_status=VerificationStatus.VERIFIED,
            verification_reason=(
                f"EXIF GPS matches within {tolerance_km:.1f} km of declared location ({distance:.2f} km away)."
            ),
        )

    return ProcessedImageResult(
        sanitized_bytes=sanitized_bytes,
        extension=extension,
        content_type=content_type,
        extracted_latitude=ext_lat,
        extracted_longitude=ext_lon,
        distance_km=distance,
        verification_status=VerificationStatus.FAILED,
        verification_reason=(
            f"EXIF GPS is {distance:.2f} km from declared location, exceeding allowed {tolerance_km:.1f} km tolerance."
        ),
    )

