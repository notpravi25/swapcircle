"""FastAPI router for Module E – Disputes, Misconduct, and Appeals."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.orm import Session

from communication.contracts.mocks import get_account_moderation_port, get_storage_port
from communication.contracts.ports import AccountModerationPort, StoragePort
from communication.disputes.schemas import (
    AdminDisputeDecisionRequest,
    DisputeDetailResponse,
    DisputeEvidenceResponse,
    PublicMisconductSummaryResponse,
    ResolveAppealRequest,
    SubmitAppealRequest,
    SubmitDisputeRequest,
    SubmitDisputeResponseRequest,
    UpdateDisputeStatusRequest,
    UserAppealResponse,
)
from communication.disputes.service import DisputeService
from communication.shared.auth import CurrentUser, get_active_user, get_current_user, require_admin
from communication.shared.config import settings
from communication.shared.database import get_db
from communication.shared.uploads import read_upload_bounded

router = APIRouter(prefix="/api/v1/disputes", tags=["Disputes & Misconduct"])


def get_dispute_service(
    db: Session = Depends(get_db),
    storage_port: StoragePort = Depends(get_storage_port),
    moderation_port: AccountModerationPort = Depends(get_account_moderation_port),
) -> DisputeService:
    return DisputeService(
        db=db,
        storage_port=storage_port,
        moderation_port=moderation_port,
    )


@router.post("", response_model=DisputeDetailResponse, status_code=status.HTTP_201_CREATED)
def submit_dispute(
    payload: SubmitDisputeRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: DisputeService = Depends(get_dispute_service),
) -> DisputeDetailResponse:
    """Submit a dispute for an exchange (restricted to exchange participants)."""
    return service.submit_dispute(payload, actor=current_user)


@router.get("/admin/all", response_model=list[DisputeDetailResponse])
def list_all_disputes_for_admin(
    _admin: CurrentUser = Depends(require_admin),
    service: DisputeService = Depends(get_dispute_service),
) -> list[DisputeDetailResponse]:
    """Retrieve all disputes for authorized administrators."""
    return service.list_all_disputes_admin()


@router.get("/users/{user_id}/misconduct-status", response_model=PublicMisconductSummaryResponse)
def get_public_user_misconduct_status(
    user_id: UUID,
    service: DisputeService = Depends(get_dispute_service),
) -> PublicMisconductSummaryResponse:
    """Retrieve verified misconduct status for a user profile (excludes unverified reports)."""
    return service.get_public_misconduct_summary(user_id)


@router.get("/{dispute_id}", response_model=DisputeDetailResponse)
def get_dispute_detail(
    dispute_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: DisputeService = Depends(get_dispute_service),
) -> DisputeDetailResponse:
    """Retrieve private dispute details and evidence (participants or admins only)."""
    return service.get_dispute(dispute_id, actor=current_user)


@router.post(
    "/{dispute_id}/evidence",
    response_model=DisputeEvidenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_dispute_evidence(
    dispute_id: UUID,
    file: UploadFile = File(...),
    description: str | None = Form(default=None),
    current_user: CurrentUser = Depends(get_active_user),
    service: DisputeService = Depends(get_dispute_service),
) -> DisputeEvidenceResponse:
    """Upload supporting evidence image/PDF securely to Supabase Storage using bounded streaming."""
    content = await read_upload_bounded(file, settings.max_image_size_bytes)
    return service.upload_evidence(
        dispute_id,
        actor=current_user,
        content=content,
        content_type=file.content_type or "",
        description=description,
    )


@router.post(
    "/{dispute_id}/responses",
    response_model=DisputeDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_dispute_response(
    dispute_id: UUID,
    payload: SubmitDisputeResponseRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: DisputeService = Depends(get_dispute_service),
) -> DisputeDetailResponse:
    """Allow involved exchange participants to submit their written response."""
    return service.submit_participant_response(dispute_id, payload, actor=current_user)


@router.patch("/{dispute_id}/status", response_model=DisputeDetailResponse)
def update_dispute_status(
    dispute_id: UUID,
    payload: UpdateDisputeStatusRequest,
    _admin: CurrentUser = Depends(require_admin),
    service: DisputeService = Depends(get_dispute_service),
) -> DisputeDetailResponse:
    """Move a dispute into UNDER_REVIEW or AWAITING_RESPONSE (admin only)."""
    return service.update_dispute_status_admin(dispute_id, payload.status)


@router.post("/{dispute_id}/admin-decision", response_model=DisputeDetailResponse)
def record_admin_decision(
    dispute_id: UUID,
    payload: AdminDisputeDecisionRequest,
    admin_user: CurrentUser = Depends(require_admin),
    service: DisputeService = Depends(get_dispute_service),
) -> DisputeDetailResponse:
    """Record an administrative decision and optionally issue a verified misconduct record."""
    return service.record_admin_decision(dispute_id, payload, admin=admin_user)


@router.post(
    "/misconduct/{misconduct_id}/appeals",
    response_model=UserAppealResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_misconduct_appeal(
    misconduct_id: UUID,
    payload: SubmitAppealRequest,
    current_user: CurrentUser = Depends(get_current_user),
    service: DisputeService = Depends(get_dispute_service),
) -> UserAppealResponse:
    """Submit an appeal contesting an admin-verified misconduct record (restricted users may appeal)."""
    return service.submit_appeal(misconduct_id, payload, actor=current_user)


@router.post("/appeals/{appeal_id}/resolve", response_model=UserAppealResponse)
def resolve_misconduct_appeal(
    appeal_id: UUID,
    payload: ResolveAppealRequest,
    admin_user: CurrentUser = Depends(require_admin),
    service: DisputeService = Depends(get_dispute_service),
) -> UserAppealResponse:
    """Review and resolve a user appeal (admin only)."""
    return service.resolve_appeal(appeal_id, payload, admin=admin_user)

