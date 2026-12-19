"""Local development/Swagger runner for Member 4 standalone testing.

NOTE: This is NOT a competing production backend. During team integration,
Member 2 mounts ``register_member4_routes(app)`` inside ``backend/app/main.py``
and overrides auth, database, and port dependencies with production implementations.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from communication.router import register_member4_routes
from communication.shared.config import DEV_AUTH_ALLOWED_ENVIRONMENTS, settings
from communication.shared.database import init_db


def _assert_local_dev_harness() -> None:
    if settings.environment not in DEV_AUTH_ALLOWED_ENVIRONMENTS:
        raise RuntimeError(
            "dev_server.py is strictly for local development/test use and must not run "
            f"in environment='{settings.environment}'. Mount communication.router.register_member4_routes "
            "inside Member 2's production backend instead."
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _assert_local_dev_harness()
    init_db()
    yield


app = FastAPI(
    title="SwapCircle – Member 4 Modules (Standalone Dev Harness)",
    version="0.2.0",
    lifespan=lifespan,
)

register_member4_routes(app)


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    return {"status": "ok", "module": "member4-communication"}
