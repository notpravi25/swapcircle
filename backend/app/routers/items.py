from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import (
    AvailabilityStatus,
    ImageType,
    UserRole,
    VerificationStatus,
)
from app.core.exceptions import SwapCircleError
from app.core.permissions import get_current_user, require_active_user
from app.database.connection import get_db
from app.models.exchange import ExchangeParticipant, ItemOwnershipHistory
from app.models.item import ImageVerificationRecord, Item, ItemImage
from app.models.user import User
from app.schemas.item import (
    ItemAvailabilityUpdateRequest,
    ItemCreateRequest,
    ItemImageResponse,
    ItemResponse,
    ItemUpdateRequest,
    OwnershipHistoryEntry,
    WantedItemsReplaceRequest,
)
from app.services import item_service
from app.services.geotag_service import process_item_image_for_verification
from app.services.storage_service import storage_service

router = APIRouter(prefix="/items", tags=["Items"])


@router.post("", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(
    payload: ItemCreateRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ItemResponse:
    item = item_service.create_item(db, current_user, payload)
    return item_service.serialize_item(db, item)


@router.get("/mine", response_model=list[ItemResponse])
def list_my_items(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ItemResponse]:
    items = (
        db.query(Item)
        .filter(
            Item.owner_id == current_user.user_id,
            Item.availability_status != AvailabilityStatus.REMOVED.value,
        )
        .order_by(Item.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [item_service.serialize_item(db, item) for item in items]


@router.get("/{item_id}", response_model=ItemResponse)
def get_item(item_id: str, db: Session = Depends(get_db)) -> ItemResponse:
    item = item_service.get_item_or_404(db, item_id)
    if item.availability_status == AvailabilityStatus.REMOVED.value:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Item listing not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return item_service.serialize_item(db, item)


@router.patch("/{item_id}", response_model=ItemResponse)
def update_item(
    item_id: str,
    payload: ItemUpdateRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ItemResponse:
    item = item_service.get_item_or_404(db, item_id)
    updated = item_service.update_item(db, item, current_user, payload)
    return item_service.serialize_item(db, updated)


@router.patch("/{item_id}/availability", response_model=ItemResponse)
def update_item_availability(
    item_id: str,
    payload: ItemAvailabilityUpdateRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ItemResponse:
    item = item_service.get_item_or_404(db, item_id)
    updated = item_service.update_availability(db, item, current_user, payload.availability_status)
    return item_service.serialize_item(db, updated)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(
    item_id: str,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> Response:
    item = item_service.get_item_or_404(db, item_id)
    item_service.soft_remove_item(db, item, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{item_id}/wanted", response_model=ItemResponse)
def replace_item_wanted(
    item_id: str,
    payload: WantedItemsReplaceRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ItemResponse:
    item = item_service.get_item_or_404(db, item_id)
    updated = item_service.replace_wanted_items(db, item, current_user, payload.wanted_items)
    return item_service.serialize_item(db, updated)


@router.post("/{item_id}/images", response_model=ItemImageResponse, status_code=status.HTTP_201_CREATED)
async def upload_item_image(
    item_id: str,
    file: UploadFile = File(...),
    image_type: ImageType = Form(default=ImageType.GALLERY),
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ItemImageResponse:
    """Validate photo, inspect EXIF GPS (if geotag evidence), store original privately & serve stripped copy."""
    item = item_service.get_item_or_404(db, item_id)
    item_service.assert_item_owner(item, current_user)

    raw_bytes = await file.read()
    max_bytes, tolerance_km = item_service.get_upload_limits(db)
    declared_lat, declared_lon, declared_loc_id = item_service.get_declared_coordinates(db, item)
    is_geotag = image_type == ImageType.GEOTAG_VERIFICATION

    processed = process_item_image_for_verification(
        raw_bytes=raw_bytes,
        max_size_bytes=max_bytes,
        declared_lat=declared_lat,
        declared_lon=declared_lon,
        tolerance_km=tolerance_km,
        is_geotag_image=is_geotag,
    )

    settings = get_settings()
    public_key = storage_service.build_object_key(f"items/{item.item_id}/public", processed.extension)
    public_url = storage_service.upload_bytes(
        bucket=settings.supabase_public_bucket,
        object_key=public_key,
        content=processed.sanitized_bytes,
        content_type=processed.content_type,
        is_public=True,
    )

    original_private_path: str | None = None
    if is_geotag:
        private_key = storage_service.build_object_key(f"items/{item.item_id}/originals", processed.extension)
        original_private_path = storage_service.upload_bytes(
            bucket=settings.supabase_private_bucket,
            object_key=private_key,
            content=raw_bytes,
            content_type=processed.content_type,
            is_public=False,
        )

    image_row = ItemImage(
        item_id=item.item_id,
        storage_path=public_url,
        original_storage_path=original_private_path,
        image_type=image_type.value,
        verification_status=processed.verification_status.value,
    )
    db.add(image_row)
    db.flush()

    if is_geotag:
        db.add(
            ImageVerificationRecord(
                image_id=image_row.image_id,
                extracted_latitude=processed.extracted_latitude,
                extracted_longitude=processed.extracted_longitude,
                declared_location_reference=declared_loc_id,
                distance_km=processed.distance_km,
                verification_result=processed.verification_status.value,
                verification_reason=processed.verification_reason,
            )
        )
        # Update listing verification_status WITHOUT touching availability_status.
        if processed.verification_status == VerificationStatus.VERIFIED:
            item.verification_status = VerificationStatus.VERIFIED.value
        elif item.verification_status != VerificationStatus.VERIFIED.value:
            item.verification_status = processed.verification_status.value

    db.commit()
    db.refresh(image_row)
    return ItemImageResponse.model_validate(image_row)


@router.delete("/{item_id}/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item_image(
    item_id: str,
    image_id: str,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> Response:
    item = item_service.get_item_or_404(db, item_id)
    item_service.assert_item_owner(item, current_user)
    image = (
        db.query(ItemImage)
        .filter(ItemImage.image_id == image_id, ItemImage.item_id == item.item_id)
        .first()
    )
    if image is None:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Item image not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    db.delete(image)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{item_id}/ownership-history", response_model=list[OwnershipHistoryEntry])
def get_item_ownership_history(
    item_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OwnershipHistoryEntry]:
    item = item_service.get_item_or_404(db, item_id)
    history = (
        db.query(ItemOwnershipHistory)
        .filter(ItemOwnershipHistory.item_id == item.item_id)
        .order_by(ItemOwnershipHistory.transferred_at.asc())
        .all()
    )
    is_owner = item.owner_id == current_user.user_id
    is_admin = current_user.role == UserRole.ADMIN.value
    is_historical_party = any(
        h.previous_owner_id == current_user.user_id or h.new_owner_id == current_user.user_id
        for h in history
    )
    is_exchange_participant = (
        db.query(ExchangeParticipant)
        .filter(
            ExchangeParticipant.user_id == current_user.user_id,
            (ExchangeParticipant.offered_item_id == item.item_id)
            | (ExchangeParticipant.received_item_id == item.item_id),
        )
        .first()
        is not None
    )
    if not (is_owner or is_admin or is_historical_party or is_exchange_participant):
        raise SwapCircleError(
            code="FORBIDDEN",
            message="You do not have permission to view this item's ownership history.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return [OwnershipHistoryEntry.model_validate(row) for row in history]

