"""Production Supabase Storage adapter implementing StoragePort via httpx.

Uses environment variables only (SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY) —
never expose service-role keys to frontend clients.
"""

from urllib.parse import quote

import httpx

from communication.contracts.ports import StoredObject
from communication.shared.exceptions import BusinessRuleError


class SupabaseStorageAdapter:
    """Uploads private files to Supabase Storage and generates short-lived signed URLs."""

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        timeout_seconds: float = 15.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not supabase_url or not service_role_key:
            raise ValueError("supabase_url and service_role_key are required for SupabaseStorageAdapter.")
        self.base_url = supabase_url.rstrip("/")
        self.service_role_key = service_role_key
        self.timeout_seconds = timeout_seconds
        self._client = client

    def _headers(self, content_type: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.service_role_key}",
            "apikey": self.service_role_key,
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def upload_file(
        self,
        bucket: str,
        storage_path: str,
        content: bytes,
        content_type: str,
    ) -> StoredObject:
        encoded_path = quote(storage_path.lstrip("/"), safe="/")
        url = f"{self.base_url}/storage/v1/object/{bucket}/{encoded_path}"
        headers = self._headers(content_type=content_type)
        headers["x-upsert"] = "false"

        if self._client is not None:
            response = self._client.post(url, content=content, headers=headers)
        else:
            response = httpx.post(
                url, content=content, headers=headers, timeout=self.timeout_seconds
            )

        if response.status_code not in (200, 201):
            raise BusinessRuleError(
                f"Supabase Storage upload failed ({response.status_code}): {response.text}"
            )

        return StoredObject(
            bucket=bucket,
            storage_path=storage_path.lstrip("/"),
            content_type=content_type,
            size_bytes=len(content),
        )

    def generate_signed_url(
        self,
        bucket: str,
        storage_path: str,
        expires_in_seconds: int = 300,
    ) -> str:
        encoded_path = quote(storage_path.lstrip("/"), safe="/")
        url = f"{self.base_url}/storage/v1/object/sign/{bucket}/{encoded_path}"
        headers = self._headers(content_type="application/json")
        body = {"expiresIn": expires_in_seconds}

        if self._client is not None:
            response = self._client.post(url, json=body, headers=headers)
        else:
            response = httpx.post(
                url, json=body, headers=headers, timeout=self.timeout_seconds
            )

        if response.status_code != 200:
            raise BusinessRuleError(
                f"Supabase signed URL generation failed ({response.status_code}): {response.text}"
            )

        data = response.json()
        signed_path = data.get("signedURL") or data.get("signedUrl") or ""
        if signed_path.startswith("http"):
            return signed_path
        return f"{self.base_url}/storage/v1{signed_path}"

