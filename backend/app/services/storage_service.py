from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import status

from app.core.config import get_settings
from app.core.exceptions import SwapCircleError


def _safe_relative_path(raw_path: str) -> str:
    cleaned = raw_path.replace("\\", "/").lstrip("/")
    if ".." in Path(cleaned).parts:
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Invalid storage path.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return cleaned


class StorageService:
    """Unified file storage supporting local dev disk and Supabase Storage buckets."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def build_object_key(self, folder: str, extension: str) -> str:
        ext = extension.lower().lstrip(".")
        return f"{folder.strip('/')}/{uuid4().hex}.{ext}"

    def upload_bytes(
        self,
        *,
        bucket: str,
        object_key: str,
        content: bytes,
        content_type: str,
        is_public: bool,
    ) -> str:
        key = _safe_relative_path(object_key)
        if self.settings.storage_backend == "local":
            target = Path(self.settings.local_storage_dir) / bucket / key
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            if is_public:
                return f"{self.settings.public_image_base_url.rstrip('/')}/{bucket}/{key}"
            return f"{bucket}/{key}"

        # Supabase Storage REST upload
        if not self.settings.supabase_url or not self.settings.supabase_service_role_key:
            raise SwapCircleError(
                code="STORAGE_ERROR",
                message="Supabase Storage credentials are not configured.",
                status_code=status.HTTP_502_BAD_GATEWAY,
            )

        url = f"{self.settings.supabase_url.rstrip('/')}/storage/v1/object/{bucket}/{key}"
        headers = {
            "Authorization": f"Bearer {self.settings.supabase_service_role_key}",
            "apikey": self.settings.supabase_service_role_key,
            "Content-Type": content_type,
            "x-upsert": "false",
        }
        try:
            resp = httpx.post(url, headers=headers, content=content, timeout=15.0)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise SwapCircleError(
                code="STORAGE_ERROR",
                message="Failed to upload image to storage.",
                status_code=status.HTTP_502_BAD_GATEWAY,
            ) from exc

        if is_public:
            return f"{self.settings.supabase_url.rstrip('/')}/storage/v1/object/public/{bucket}/{key}"
        return f"{bucket}/{key}"

    def create_signed_url(self, *, private_path: str, expires_in_seconds: int = 300) -> str:
        safe = _safe_relative_path(private_path)
        if self.settings.storage_backend == "local":
            return f"/api/v1/media/private-dev/{safe}"

        if "/" not in safe:
            raise SwapCircleError(
                code="STORAGE_ERROR",
                message="Malformed private storage reference.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        bucket, object_key = safe.split("/", 1)
        url = f"{self.settings.supabase_url.rstrip('/')}/storage/v1/object/sign/{bucket}/{object_key}"
        headers = {
            "Authorization": f"Bearer {self.settings.supabase_service_role_key}",
            "apikey": self.settings.supabase_service_role_key,
        }
        try:
            resp = httpx.post(url, headers=headers, json={"expiresIn": expires_in_seconds}, timeout=10.0)
            resp.raise_for_status()
            signed_path = resp.json().get("signedURL", "")
        except httpx.HTTPError as exc:
            raise SwapCircleError(
                code="STORAGE_ERROR",
                message="Unable to generate signed evidence URL.",
                status_code=status.HTTP_502_BAD_GATEWAY,
            ) from exc
        return f"{self.settings.supabase_url.rstrip('/')}/storage/v1{signed_path}"

    def read_local_public_file(self, bucket: str, object_key: str) -> Path:
        key = _safe_relative_path(object_key)
        allowed_public = {self.settings.supabase_public_bucket}
        if bucket not in allowed_public:
            raise SwapCircleError(
                code="FORBIDDEN",
                message="Public access is denied for this storage bucket.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        base = (Path(self.settings.local_storage_dir) / bucket).resolve()
        target = (base / key).resolve()
        if not str(target).startswith(str(base)) or not target.is_file():
            raise SwapCircleError(
                code="NOT_FOUND",
                message="Image not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return target

    def read_local_private_file(self, bucket: str, object_key: str) -> Path:
        key = _safe_relative_path(object_key)
        allowed_private = {
            self.settings.supabase_private_bucket,
            self.settings.supabase_dispute_bucket,
        }
        if bucket not in allowed_private:
            raise SwapCircleError(
                code="FORBIDDEN",
                message="Invalid private storage bucket.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        base = (Path(self.settings.local_storage_dir) / bucket).resolve()
        target = (base / key).resolve()
        if not str(target).startswith(str(base)) or not target.is_file():
            raise SwapCircleError(
                code="NOT_FOUND",
                message="Private evidence file not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return target

    def upload_dispute_evidence(self, *, dispute_id: str, content: bytes, extension: str, content_type: str) -> str:
        """Shared helper for Member 4 to store private dispute evidence securely."""
        object_key = self.build_object_key(f"disputes/{dispute_id}", extension)
        return self.upload_bytes(
            bucket=self.settings.supabase_dispute_bucket,
            object_key=object_key,
            content=content,
            content_type=content_type,
            is_public=False,
        )


storage_service = StorageService()

