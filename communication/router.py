"""Single entry point to mount all Member 4 routers on Member 2's FastAPI app."""

from fastapi import FastAPI

from communication.chat.router import router as chat_router
from communication.disputes.router import router as disputes_router
from communication.exchange_lifecycle.router import router as exchange_lifecycle_router
from communication.history.router import router as history_router
from communication.notifications.router import router as notifications_router
from communication.reviews.router import router as reviews_router
from communication.shared.config import settings, validate_runtime_security
from communication.shared.exceptions import register_exception_handlers


def register_member4_routes(app: FastAPI) -> None:
    """Mount all Member 4 routers and exception handlers onto the shared FastAPI app."""
    validate_runtime_security(settings)
    register_exception_handlers(app)
    app.include_router(exchange_lifecycle_router)
    app.include_router(chat_router)
    app.include_router(notifications_router)
    app.include_router(reviews_router)
    app.include_router(disputes_router)
    app.include_router(history_router)
