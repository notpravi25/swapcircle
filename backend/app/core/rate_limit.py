from collections import defaultdict, deque
from threading import Lock
import time

from fastapi import Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.core.config import get_settings
from app.core.exceptions import error_response


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter (zero extra dependencies)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Applies basic per-IP limits on API routes (stricter limit on image uploads)."""

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return await call_next(request)

        path = request.url.path
        if not path.startswith(settings.api_v1_prefix) or path.endswith("/health"):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        is_upload = request.method == "POST" and path.endswith("/images")
        limit = settings.upload_rate_limit_per_minute if is_upload else settings.rate_limit_per_minute
        scope = "upload" if is_upload else "api"

        allowed, retry_after = rate_limiter.allow(f"{scope}:{client_ip}", limit=limit, window_seconds=60)
        if not allowed:
            resp = error_response(
                code="RATE_LIMITED",
                message="Too many requests. Please slow down and try again shortly.",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                details={"retry_after_seconds": retry_after},
            )
            resp.headers["Retry-After"] = str(retry_after)
            return resp

        return await call_next(request)

