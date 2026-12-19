from fastapi import status
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.enums import (
    AvailabilityStatus,
    ItemCondition,
    ReservationStatus,
    VerificationStatus,
)
from app.core.exceptions import SwapCircleError
from app.models.admin import PlatformConfig
from app.models.exchange import Reservation
from app.models.item import Item, WantedItem
from app.models.user import User, UserLocation
from app.schemas.item import (
    ItemCreateRequest,
    ItemResponse,
    ItemUpdateRequest,
    WantedItemInput,
)


def get_config_float(db: Session, key: str, default: float) -> float:
    row = db.query(PlatformConfig).filter(PlatformConfig.config_key == key).first()
    if row and isinstance(row.config_value, dict) and "value" in row.config_value:
        try:
            return float(row.config_value["value"])
        except (TypeError, ValueError):
            return default
    return default


def get_config_int(db: Session, key: str, default: int) -> int:
    return int(get_config_float(db, key, float(default)))


def get_item_with_relations(db: Session, item_id: str) -> Item | None:
    return (
        db.query(Item)
        .options(joinedload(Item.images), joinedload(Item.wanted_items))
        .filter(Item.item_id == item_id)
        .first()
    )


def get_item_or_404(db: Session, item_id: str) -> Item:
    item = get_item_with_relations(db, item_id)
    if item is None:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Item listing not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return item


def assert_item_owner(item: Item, user: User) -> None:
    if item.owner_id != user.user_id:
        raise SwapCircleError(
            code="FORBIDDEN",
            message="You can only modify your own item listings.",
            status_code=status.HTTP_403_FORBIDDEN,
        )


def has_active_reservation(db: Session, item_id: str) -> bool:
    return (
        db.query(Reservation.reservation_id)
        .filter(
            Reservation.item_id == item_id,
            Reservation.reservation_status == ReservationStatus.ACTIVE.value,
        )
        .first()
        is not None
    )


def serialize_item(db: Session, item: Item) -> ItemResponse:
    locality: str | None = None
    loc_id = item.declared_location_id
    if loc_id:
        loc = db.query(UserLocation.locality).filter(UserLocation.location_id == loc_id).first()
        if loc:
            locality = loc[0]
    else:
        owner = db.query(User.registered_location_id).filter(User.user_id == item.owner_id).first()
        if owner and owner[0]:
            loc = db.query(UserLocation.locality).filter(UserLocation.location_id == owner[0]).first()
            if loc:
                locality = loc[0]

    return ItemResponse(
        item_id=item.item_id,
        owner_id=item.owner_id,
        item_name=item.item_name,
        category_id=item.category_id,
        description=item.description,
        condition=item.condition,
        defects=item.defects,
        availability_status=item.availability_status,
        verification_status=item.verification_status,
        locality=locality,
        parent_item_id=item.parent_item_id,
        images=item.images,
        wanted_items=item.wanted_items,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _create_wanted_rows(item_id: str, wanted_inputs: list[WantedItemInput]) -> list[WantedItem]:
    return [
        WantedItem(
            item_id=item_id,
            preference_type=w.preference_type.value,
            preferred_item_name=w.preferred_item_name,
            preferred_category=w.preferred_category.value if w.preferred_category else None,
            description=w.description,
            target_item_id=w.target_item_id,
        )
        for w in wanted_inputs
    ]


def create_item(db: Session, owner: User, payload: ItemCreateRequest) -> Item:
    location_id = payload.declared_location_id or owner.registered_location_id
    if payload.declared_location_id:
        owned_loc = (
            db.query(UserLocation)
            .filter(
                UserLocation.location_id == payload.declared_location_id,
                UserLocation.user_id == owner.user_id,
            )
            .first()
        )
        if owned_loc is None:
            raise SwapCircleError(
                code="VALIDATION_ERROR",
                message="Declared location does not belong to the current user.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

    item = Item(
        owner_id=owner.user_id,
        item_name=payload.item_name.strip(),
        category_id=payload.category_id.value,
        description=payload.description.strip(),
        condition=payload.condition.value,
        defects=payload.defects.strip() if payload.defects else None,
        availability_status=payload.availability_status.value,
        verification_status=VerificationStatus.PENDING.value,
        declared_location_id=location_id,
    )
    db.add(item)
    db.flush()

    for row in _create_wanted_rows(item.item_id, payload.wanted_items):
        db.add(row)

    db.commit()
    return get_item_or_404(db, item.item_id)


def update_item(db: Session, item: Item, owner: User, payload: ItemUpdateRequest) -> Item:
    assert_item_owner(item, owner)
    if item.availability_status in {AvailabilityStatus.EXCHANGED.value, AvailabilityStatus.REMOVED.value}:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message=f"Cannot edit a listing with status '{item.availability_status}'.",
            status_code=status.HTTP_409_CONFLICT,
        )

    updates = payload.model_dump(exclude_unset=True)
    if "category_id" in updates and updates["category_id"] is not None:
        updates["category_id"] = updates["category_id"].value
    if "condition" in updates and updates["condition"] is not None:
        updates["condition"] = updates["condition"].value

    resulting_condition = updates.get("condition", item.condition)
    resulting_defects = updates.get("defects", item.defects)
    if resulting_condition == ItemCondition.USABLE_WITH_DEFECTS.value and not (
        resulting_defects and resulting_defects.strip()
    ):
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Defect description is required when condition is 'usable_with_defects'.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    if "declared_location_id" in updates and updates["declared_location_id"] is not None:
        owned_loc = (
            db.query(UserLocation)
            .filter(
                UserLocation.location_id == updates["declared_location_id"],
                UserLocation.user_id == owner.user_id,
            )
            .first()
        )
        if owned_loc is None:
            raise SwapCircleError(
                code="VALIDATION_ERROR",
                message="Declared location does not belong to the current user.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

    for key, value in updates.items():
        setattr(item, key, value)

    db.commit()
    return get_item_or_404(db, item.item_id)


def update_availability(db: Session, item: Item, owner: User, new_status: AvailabilityStatus) -> Item:
    assert_item_owner(item, owner)
    if item.availability_status in {AvailabilityStatus.EXCHANGED.value, AvailabilityStatus.REMOVED.value}:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message=f"Cannot change availability of a listing that is '{item.availability_status}'.",
            status_code=status.HTTP_409_CONFLICT,
        )
    if new_status == AvailabilityStatus.UNAVAILABLE and has_active_reservation(db, item.item_id):
        raise SwapCircleError(
            code="RESERVATION_CONFLICT",
            message="Cannot mark an item unavailable while it has an active reservation.",
            status_code=status.HTTP_409_CONFLICT,
        )
    # Intentionally leaves verification_status untouched (Doc Sec. 3.3).
    item.availability_status = new_status.value
    db.commit()
    return get_item_or_404(db, item.item_id)


def soft_remove_item(db: Session, item: Item, owner: User) -> None:
    assert_item_owner(item, owner)
    if item.availability_status == AvailabilityStatus.EXCHANGED.value:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message="Exchanged listings are historical records and cannot be removed.",
            status_code=status.HTTP_409_CONFLICT,
        )
    if has_active_reservation(db, item.item_id):
        raise SwapCircleError(
            code="RESERVATION_CONFLICT",
            message="Cannot remove an item while it has an active reservation.",
            status_code=status.HTTP_409_CONFLICT,
        )
    item.availability_status = AvailabilityStatus.REMOVED.value
    db.commit()


def replace_wanted_items(
    db: Session,
    item: Item,
    owner: User,
    wanted_inputs: list[WantedItemInput],
) -> Item:
    assert_item_owner(item, owner)
    if item.availability_status in {AvailabilityStatus.EXCHANGED.value, AvailabilityStatus.REMOVED.value}:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message=f"Cannot update wanted items for a '{item.availability_status}' listing.",
            status_code=status.HTTP_409_CONFLICT,
        )
    db.query(WantedItem).filter(WantedItem.item_id == item.item_id).delete()
    for row in _create_wanted_rows(item.item_id, wanted_inputs):
        db.add(row)
    db.commit()
    return get_item_or_404(db, item.item_id)


def get_declared_coordinates(db: Session, item: Item) -> tuple[float | None, float | None, str | None]:
    loc_id = item.declared_location_id
    if not loc_id:
        owner = db.query(User).filter(User.user_id == item.owner_id).first()
        loc_id = owner.registered_location_id if owner else None
    if not loc_id:
        return None, None, None
    loc = db.query(UserLocation).filter(UserLocation.location_id == loc_id).first()
    if loc is None:
        return None, None, None
    return loc.latitude, loc.longitude, loc.location_id


def get_upload_limits(db: Session) -> tuple[int, float]:
    settings = get_settings()
    max_mb = get_config_int(db, "max_image_size_mb", settings.max_image_size_mb)
    tolerance_km = get_config_float(db, "geotag_tolerance_km", settings.geotag_tolerance_km)
    return max_mb * 1024 * 1024, tolerance_km

