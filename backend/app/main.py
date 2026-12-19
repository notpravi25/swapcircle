"""Unified SwapCircle FastAPI Entrypoint (All 4 Members Integrated).

Single FastAPI backend (Doc Sec. 25):
- Member 2: auth, users, items, geotag verification, reservations, ownership, admin, media
- Member 3: locations (PostGIS discovery) & graph-based matching (NetworkX)
- Member 4: exchange lifecycle, private/group WebSocket chat, notifications, reviews, disputes, history
- Member 1: React/TypeScript/Vite frontend served separately and authorized via CORS
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import sys
from pathlib import Path

from fastapi import Depends, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

# Ensure repository root is importable when launched via `uvicorn app.main:app --app-dir backend`
_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.append(_REPO_ROOT)

from app.core.config import get_settings
from app.core.exceptions import SwapCircleError, register_exception_handlers
from app.core.permissions import require_admin
from app.core.rate_limit import RateLimitMiddleware
from app.database.connection import get_db
from app.models.user import User
from app.routers import admin, auth, items, locations, matching, reservations, users
from app.services.storage_service import storage_service
from communication.integrations.member2_bridge import wire_member2_into_member4
from communication.router import register_member4_routes
from communication.shared.config import (
    DEV_AUTH_ALLOWED_ENVIRONMENTS,
    settings as member4_settings,
)
from communication.shared.database import init_db as init_member4_db

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize Member 4 local SQLite tables in dev/test; production uses Member 2's Alembic."""
    if (
        member4_settings.environment in DEV_AUTH_ALLOWED_ENVIRONMENTS
        and member4_settings.database_url.startswith("sqlite")
    ):
        init_member4_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "SwapCircle unified FastAPI backend integrating Member 2 (auth, RBAC, items, "
        "geotag verification, atomic reservations, ownership transfers, admin audit), "
        "Member 3 (PostGIS location discovery & NetworkX circular matching), and "
        "Member 4 (exchange lifecycle, WebSocket chat, notifications, reviews, disputes, history)."
    ),
    lifespan=lifespan,
)

register_exception_handlers(app)

app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

prefix = settings.api_v1_prefix

# Member 2 routers (core backend, auth, items, reservations, admin)
app.include_router(auth.router, prefix=prefix)
app.include_router(users.router, prefix=prefix)
app.include_router(items.router, prefix=prefix)
app.include_router(reservations.router, prefix=prefix)
app.include_router(admin.router, prefix=prefix)

# Member 3 routers (already prefixed with /api/v1/locations and /api/v1/matching)
app.include_router(locations.router)
app.include_router(matching.router)

# Member 4 routers + domain exception handlers (already prefixed with /api/v1/*)
register_member4_routes(app)

# Wire Member 2's real Supabase JWT auth, item eligibility, atomic reservations,
# atomic ownership transfer, admin moderation/audit, and storage into Member 4!
wire_member2_into_member4(app)


@app.get("/health", tags=["System"])
def root_health_check() -> dict[str, object]:
    """Liveness probe for load balancers and integrated modules."""
    return {
        "status": "ok",
        "service": settings.app_name,
        "modules": [
            "member2-core-auth-items-reservations-admin",
            "member3-matching-and-location",
            "member4-communication-and-lifecycle",
        ],
    }


@app.get(f"{prefix}/health", tags=["System"])
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise SwapCircleError(
            code="DATABASE_UNAVAILABLE",
            message="Database connectivity check failed.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc
    return {"status": "ok", "service": settings.app_name}


@app.get(f"{prefix}/media/public/{{bucket}}/{{object_key:path}}", tags=["Media"])
def serve_local_public_image(bucket: str, object_key: str) -> FileResponse:
    """Serves sanitized public images in local dev mode only (blocks private buckets)."""
    if settings.storage_backend != "local":
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Public local media serving is disabled in production.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    path = storage_service.read_local_public_file(bucket, object_key)
    return FileResponse(path)


@app.get(f"{prefix}/media/private-dev/{{bucket}}/{{object_key:path}}", tags=["Media"])
def serve_local_private_evidence(
    bucket: str,
    object_key: str,
    _admin: User = Depends(require_admin),
) -> FileResponse:
    """Admin-only local dev endpoint for private geotag & dispute evidence."""
    if settings.storage_backend != "local":
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Local private media serving is disabled in production; use Supabase signed URLs.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    path = storage_service.read_local_private_file(bucket, object_key)
    return FileResponse(path)
