from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.enums import (
    AccountStatus,
    AvailabilityStatus,
    ExchangeStatus,
    ReservationStatus,
    VerificationStatus,
)
from app.core.exceptions import SwapCircleError
from app.core.permissions import require_admin
from app.database.connection import get_db
from app.models.admin import AdminAuditLog, PlatformConfig
from app.models.exchange import ExchangeCycle, Reservation
from app.models.item import ImageVerificationRecord, Item, ItemImage
from app.models.user import User
from app.schemas.admin import (
    AdminAuditLogResponse,
    AdminListingModerationRequest,
    AdminStatsResponse,
    AdminUserStatusRequest,
    AdminVerificationEvidenceResponse,
    PlatformConfigUpdateRequest,
)
from app.schemas.item import ItemResponse
from app.schemas.user import UserMeResponse
from app.services import item_service
from app.services.audit_service import write_audit_log
from app.services.storage_service import storage_service

# Every route on this router enforces administrator privileges (Doc Sec. 2.2 & 17).
# Note: Intentionally exposes NO endpoint to bypass handover confirmations or transfer ownership.
router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
    dependencies=[Depends(require_admin)],
)


@router.get("/stats", response_model=AdminStatsResponse)
def get_admin_stats(db: Session = Depends(get_db)) -> AdminStatsResponse:
    return AdminStatsResponse(
        total_users=db.query(User).count(),
        active_users=db.query(User).filter(User.account_status == AccountStatus.ACTIVE.value).count(),
        restricted_accounts=db.query(User).filter(User.account_status != AccountStatus.ACTIVE.value).count(),
        total_items=db.query(Item).count(),
        listings_awaiting_verification=db.query(Item).filter(
            Item.verification_status.in_(
                [
                    VerificationStatus.PENDING.value,
                    VerificationStatus.FAILED.value,
                    VerificationStatus.REQUIRES_MANUAL_REVIEW.value,
                ]
            )
        ).count(),
        active_reservations=db.query(Reservation).filter(
            Reservation.reservation_status == ReservationStatus.ACTIVE.value
        ).count(),
        completed_exchanges=db.query(ExchangeCycle).filter(
            ExchangeCycle.exchange_status == ExchangeStatus.COMPLETED.value
        ).count(),
        cancelled_exchanges=db.query(ExchangeCycle).filter(
            ExchangeCycle.exchange_status == ExchangeStatus.CANCELLED.value
        ).count(),
        expired_exchanges=db.query(ExchangeCycle).filter(
            ExchangeCycle.exchange_status == ExchangeStatus.EXPIRED.value
        ).count(),
        disputed_exchanges=db.query(ExchangeCycle).filter(
            ExchangeCycle.exchange_status == ExchangeStatus.DISPUTED.value
        ).count(),
    )


@router.get("/users", response_model=list[UserMeResponse])
def list_users(
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[UserMeResponse]:
    query = db.query(User)
    if q:
        query = query.filter(User.display_name.ilike(f"%{q.strip()}%"))
    users = query.order_by(User.created_at.desc()).offset(offset).limit(limit).all()
    return [UserMeResponse.model_validate(u) for u in users]


@router.patch("/users/{user_id}/status", response_model=UserMeResponse)
def update_user_account_status(
    user_id: str,
    payload: AdminUserStatusRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    target = db.query(User).filter(User.user_id == user_id).first()
    if target is None:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="User not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    previous = {"account_status": target.account_status}
    target.account_status = payload.account_status.value
    write_audit_log(
        db,
        administrator_id=admin.user_id,
        action_type="UPDATE_USER_STATUS",
        affected_entity_type="user",
        affected_entity_id=target.user_id,
        reason=payload.reason,
        previous_value=previous,
        updated_value={"account_status": target.account_status},
    )
    db.commit()
    db.refresh(target)
    return UserMeResponse.model_validate(target)


@router.get("/listings/pending-review", response_model=list[ItemResponse])
def list_pending_review_listings(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ItemResponse]:
    items = (
        db.query(Item)
        .filter(
            Item.verification_status.in_(
                [VerificationStatus.FAILED.value, VerificationStatus.REQUIRES_MANUAL_REVIEW.value]
            )
        )
        .order_by(Item.updated_at.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [item_service.serialize_item(db, item) for item in items]


@router.get(
    "/verifications/{verification_id}/evidence",
    response_model=AdminVerificationEvidenceResponse,
)
def get_verification_evidence(
    verification_id: str,
    db: Session = Depends(get_db),
) -> AdminVerificationEvidenceResponse:
    record = (
        db.query(ImageVerificationRecord)
        .filter(ImageVerificationRecord.verification_id == verification_id)
        .first()
    )
    if record is None:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Verification record not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    image = db.query(ItemImage).filter(ItemImage.image_id == record.image_id).first()
    if image is None or not image.original_storage_path:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Original verification evidence file is unavailable.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    signed_url = storage_service.create_signed_url(
        private_path=image.original_storage_path,
        expires_in_seconds=300,
    )
    return AdminVerificationEvidenceResponse(
        verification_id=record.verification_id,
        image_id=record.image_id,
        item_id=image.item_id,
        signed_original_url=signed_url,
        extracted_latitude=record.extracted_latitude,
        extracted_longitude=record.extracted_longitude,
        distance_km=record.distance_km,
        verification_result=record.verification_result,
        verification_reason=record.verification_reason,
        verified_at=record.verified_at,
    )


@router.patch("/listings/{item_id}/moderate", response_model=ItemResponse)
def moderate_listing(
    item_id: str,
    payload: AdminListingModerationRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ItemResponse:
    item = item_service.get_item_or_404(db, item_id)
    if payload.verification_status is None and payload.availability_status is None:
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Provide at least verification_status or availability_status to moderate.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    if payload.availability_status == AvailabilityStatus.EXCHANGED:
        raise SwapCircleError(
            code="FORBIDDEN",
            message="Administrators cannot mark listings as exchanged outside the verified handover workflow.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    previous = {
        "verification_status": item.verification_status,
        "availability_status": item.availability_status,
    }
    if payload.verification_status is not None:
        item.verification_status = payload.verification_status.value
    if payload.availability_status is not None:
        item.availability_status = payload.availability_status.value

    updated = {
        "verification_status": item.verification_status,
        "availability_status": item.availability_status,
    }
    write_audit_log(
        db,
        administrator_id=admin.user_id,
        action_type="MODERATE_LISTING",
        affected_entity_type="item",
        affected_entity_id=item.item_id,
        reason=payload.reason,
        previous_value=previous,
        updated_value=updated,
    )
    db.commit()
    return item_service.serialize_item(db, item_service.get_item_or_404(db, item_id))


@router.get("/exchanges")
def monitor_exchanges(
    exchange_status: ExchangeStatus | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    query = db.query(ExchangeCycle)
    if exchange_status:
        query = query.filter(ExchangeCycle.exchange_status == exchange_status.value)
    rows = query.order_by(ExchangeCycle.updated_at.desc()).offset(offset).limit(limit).all()
    return [
        {
            "exchange_id": r.exchange_id,
            "exchange_type": r.exchange_type,
            "participant_count": r.participant_count,
            "exchange_status": r.exchange_status,
            "confirmation_deadline": r.confirmation_deadline,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        for r in rows
    ]


@router.get("/reservations")
def monitor_reservations(
    reservation_status: ReservationStatus | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    query = db.query(Reservation)
    if reservation_status:
        query = query.filter(Reservation.reservation_status == reservation_status.value)
    rows = query.order_by(Reservation.created_at.desc()).offset(offset).limit(limit).all()
    return [
        {
            "reservation_id": r.reservation_id,
            "exchange_id": r.exchange_id,
            "item_id": r.item_id,
            "owner_id": r.owner_id,
            "reservation_status": r.reservation_status,
            "created_at": r.created_at,
            "expires_at": r.expires_at,
            "released_at": r.released_at,
        }
        for r in rows
    ]


@router.get("/audit-logs", response_model=list[AdminAuditLogResponse])
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[AdminAuditLogResponse]:
    logs = (
        db.query(AdminAuditLog)
        .order_by(AdminAuditLog.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [AdminAuditLogResponse.model_validate(entry) for entry in logs]


@router.get("/config")
def get_platform_config(db: Session = Depends(get_db)) -> dict[str, object]:
    rows = db.query(PlatformConfig).all()
    return {row.config_key: row.config_value for row in rows}


@router.put("/config")
def update_platform_config(
    payload: PlatformConfigUpdateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    allowed_numeric_positive = {
        "default_search_radius_km",
        "geotag_tolerance_km",
        "max_image_size_mb",
        "reservation_expiry_hours",
        "max_cycle_length",
    }
    previous_snapshot: dict[str, object] = {}
    updated_snapshot: dict[str, object] = {}

    for key, raw_val in payload.configs.items():
        if key not in allowed_numeric_positive:
            raise SwapCircleError(
                code="VALIDATION_ERROR",
                message=f"Unknown or unsupported configuration key '{key}'.",
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        if not isinstance(raw_val, (int, float)) or raw_val <= 0:
            raise SwapCircleError(
                code="VALIDATION_ERROR",
                message=f"Configuration '{key}' must be a positive number.",
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        existing = db.query(PlatformConfig).filter(PlatformConfig.config_key == key).first()
        previous_snapshot[key] = existing.config_value if existing else None
        new_value = {"value": raw_val}
        if existing:
            existing.config_value = new_value
            existing.updated_by = admin.user_id
        else:
            db.add(PlatformConfig(config_key=key, config_value=new_value, updated_by=admin.user_id))
        updated_snapshot[key] = new_value

    write_audit_log(
        db,
        administrator_id=admin.user_id,
        action_type="UPDATE_PLATFORM_CONFIG",
        affected_entity_type="platform_config",
        affected_entity_id="global",
        reason=payload.reason,
        previous_value=previous_snapshot,
        updated_value=updated_snapshot,
    )
    db.commit()
    return updated_snapshot

