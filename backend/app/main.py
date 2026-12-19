"""Unified SwapCircle FastAPI entrypoint (Section 23 & Section 25).

Mounts Member 3's `locations` and `matching` routers AND Member 4's
`communication` routers onto the same FastAPI `app` without running competing
servers. Member 2 mounts core auth, item, reservation, ownership, and admin
routers onto this same application during final integration.
"""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI

# Ensure repository root is importable when launched via `uvicorn app.main:app --app-dir backend`
_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from app.routers import locations, matching
from communication.router import register_member4_routes

app = FastAPI(
    title="SwapCircle API – Integrated Platform (Member 3 + Member 4)",
    version="1.0.0",
    description=(
        "Location-based discovery (PostGIS), graph-based circular exchange matching "
        "(2-way, mandatory 3-way, 4+ cycles), exchange lifecycle orchestration, "
        "private/group WebSocket chat, notifications, verified reviews, disputes, "
        "and immutable exchange history."
    ),
)

# Member 3 routers
app.include_router(locations.router)
app.include_router(matching.router)

# Member 4 routers + domain exception handlers
register_member4_routes(app)


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, object]:
    """Liveness probe."""
    return {
        "status": "ok",
        "modules": [
            "member3-matching-and-location",
            "member4-communication-and-lifecycle",
        ],
    }
