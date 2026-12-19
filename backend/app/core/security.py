import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from fastapi import status

from app.core.config import get_settings
from app.core.exceptions import SwapCircleError

try:
    import jwt as pyjwt
    from jwt import PyJWKClient
except ImportError:  # pragma: no cover - fallback active only when PyJWT is not yet installed
    pyjwt = None
    PyJWKClient = None


@dataclass(frozen=True)
class AuthenticatedIdentity:
    auth_user_id: str
    email: str | None
    email_verified: bool
    display_name_hint: str | None
    raw_claims: dict[str, Any]


@lru_cache
def _get_jwks_client(jwks_url: str):
    return PyJWKClient(jwks_url)


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _decode_hs256_stdlib(token: str, secret: str, audience: str) -> dict[str, Any]:
    """RFC 7519 HS256 verifier used only if PyJWT is unavailable in local offline environments."""
    parts = token.split(".")
    if len(parts) != 3:
        raise SwapCircleError(
            code="INVALID_TOKEN",
            message="Malformed authentication token.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if header.get("alg") != "HS256":
            raise SwapCircleError(
                code="INVALID_TOKEN",
                message="Install PyJWT[crypto] to verify non-HS256 tokens.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise SwapCircleError(
                code="INVALID_TOKEN",
                message="Invalid authentication token signature.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except SwapCircleError:
        raise
    except Exception as exc:
        raise SwapCircleError(
            code="INVALID_TOKEN",
            message="Invalid authentication token.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    exp = payload.get("exp")
    if isinstance(exp, (int, float)) and time.time() >= exp:
        raise SwapCircleError(
            code="INVALID_TOKEN",
            message="Access token has expired.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    if audience:
        token_aud = payload.get("aud")
        aud_matches = token_aud == audience or (isinstance(token_aud, list) and audience in token_aud)
        if not aud_matches:
            raise SwapCircleError(
                code="INVALID_TOKEN",
                message="Invalid token audience.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
    return payload


def decode_supabase_jwt(token: str) -> AuthenticatedIdentity:
    """Validate a Supabase Auth JWT and return a normalized identity."""
    settings = get_settings()
    if pyjwt is not None:
        try:
            unverified_header = pyjwt.get_unverified_header(token)
            alg = unverified_header.get("alg", "HS256")
            decode_kwargs: dict[str, Any] = {
                "algorithms": [alg],
                "options": {"verify_aud": bool(settings.supabase_jwt_audience)},
            }
            if settings.supabase_jwt_audience:
                decode_kwargs["audience"] = settings.supabase_jwt_audience

            if settings.supabase_jwks_url and alg.startswith(("RS", "ES")):
                signing_key = _get_jwks_client(settings.supabase_jwks_url).get_signing_key_from_jwt(token)
                payload = pyjwt.decode(token, signing_key.key, **decode_kwargs)
            elif alg == "HS256":
                payload = pyjwt.decode(token, settings.supabase_jwt_secret, **decode_kwargs)
            else:
                raise SwapCircleError(
                    code="INVALID_TOKEN",
                    message="Unsupported token signing algorithm.",
                    status_code=status.HTTP_401_UNAUTHORIZED,
                )
        except SwapCircleError:
            raise
        except pyjwt.ExpiredSignatureError as exc:
            raise SwapCircleError(
                code="INVALID_TOKEN",
                message="Access token has expired.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            ) from exc
        except pyjwt.PyJWTError as exc:
            raise SwapCircleError(
                code="INVALID_TOKEN",
                message="Invalid authentication token.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            ) from exc
    else:
        payload = _decode_hs256_stdlib(
            token, settings.supabase_jwt_secret, settings.supabase_jwt_audience
        )

    sub = payload.get("sub")
    if not sub or not isinstance(sub, str):
        raise SwapCircleError(
            code="INVALID_TOKEN",
            message="Token is missing a valid subject claim.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    user_meta = payload.get("user_metadata") if isinstance(payload.get("user_metadata"), dict) else {}
    email_verified = bool(payload.get("email_confirmed_at") or user_meta.get("email_verified"))
    name_hint = user_meta.get("display_name") or user_meta.get("full_name") or user_meta.get("name")

    return AuthenticatedIdentity(
        auth_user_id=sub,
        email=payload.get("email"),
        email_verified=email_verified,
        display_name_hint=name_hint if isinstance(name_hint, str) else None,
        raw_claims=payload,
    )
