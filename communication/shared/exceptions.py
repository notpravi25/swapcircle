"""Domain exceptions and FastAPI error handlers for Member 4 modules."""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class Member4Error(Exception):
    """Base domain exception mapped to a consistent JSON error payload."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    error_code: str = "MEMBER4_ERROR"

    def __init__(self, detail: str, error_code: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if error_code:
            self.error_code = error_code


class NotFoundError(Member4Error):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "NOT_FOUND"


class UnauthorizedError(Member4Error):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "UNAUTHORIZED"


class ForbiddenError(Member4Error):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "FORBIDDEN"


class UnauthorizedParticipantError(ForbiddenError):
    error_code = "UNAUTHORIZED_PARTICIPANT"


class ConflictError(Member4Error):
    status_code = status.HTTP_409_CONFLICT
    error_code = "CONFLICT"


class InvalidStateTransitionError(ConflictError):
    error_code = "INVALID_STATE_TRANSITION"


class DuplicateCompletionError(ConflictError):
    error_code = "DUPLICATE_COMPLETION"


class ReservationConflictError(ConflictError):
    error_code = "RESERVATION_CONFLICT"


class BusinessRuleError(Member4Error):
    status_code = status.HTTP_400_BAD_REQUEST
    error_code = "BUSINESS_RULE_VIOLATION"


class OwnershipTransferFailedError(Member4Error):
    status_code = status.HTTP_502_BAD_GATEWAY
    error_code = "OWNERSHIP_TRANSFER_FAILED"


class ExternalServiceError(Member4Error):
    status_code = status.HTTP_502_BAD_GATEWAY
    error_code = "EXTERNAL_SERVICE_ERROR"


class PayloadTooLargeError(Member4Error):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    error_code = "PAYLOAD_TOO_LARGE"


def register_exception_handlers(app: FastAPI) -> None:
    """Register consistent Member 4 error responses on the shared FastAPI app."""

    @app.exception_handler(Member4Error)
    async def handle_member4_error(_request: Request, exc: Member4Error) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error_code": exc.error_code,
                "detail": exc.detail,
            },
        )

