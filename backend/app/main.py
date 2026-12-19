"""Unified SwapCircle FastAPI entrypoint (Section 23 & Section 25).

Mounts Member 3's `locations` and `matching` routers cleanly; Member 2 & Member 4
routers mount onto this same FastAPI `app` without running competing servers.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.routers import locations, matching

app = FastAPI(
    title="SwapCircle API – Matching Engine & Location Services (Member 3)",
    version="1.0.0",
    description=(
        "Location-based discovery (PostGIS) and graph-based circular exchange "
        "matching engine (2-way, mandatory 3-way, and bounded 4+ cycles)."
    ),
)

app.include_router(locations.router)
app.include_router(matching.router)


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "module": "member3-matching-and-location"}
