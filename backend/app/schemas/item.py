from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.enums import (
    AvailabilityStatus,
    ItemCategory,
    ItemCondition,
    PreferenceType,
)


class WantedItemInput(BaseModel):
    preference_type: PreferenceType = PreferenceType.TEXT
    preferred_item_name: str | None = Field(default=None, max_length=160)
    preferred_category: ItemCategory | None = None
    description: str | None = Field(default=None, max_length=500)
    target_item_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def validate_preference_fields(self) -> "WantedItemInput":
        if self.preference_type == PreferenceType.SPECIFIC_ITEM and not (
            self.target_item_id or self.preferred_item_name
        ):
            raise ValueError("specific_item preference requires target_item_id or preferred_item_name.")
        if self.preference_type == PreferenceType.CATEGORY and not self.preferred_category:
            raise ValueError("category preference requires preferred_category.")
        if not (
            self.target_item_id
            or self.preferred_item_name
            or self.preferred_category
            or self.description
        ):
            raise ValueError("At least one wanted-item detail must be provided.")
        return self


class WantedItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    wanted_id: str
    item_id: str
    preference_type: str
    preferred_item_name: str | None
    preferred_category: str | None
    description: str | None
    target_item_id: str | None


class ItemImageResponse(BaseModel):
    """Public-safe image representation. Never exposes original_storage_path or EXIF GPS."""

    model_config = ConfigDict(from_attributes=True)

    image_id: str
    storage_path: str
    image_type: str
    verification_status: str
    uploaded_at: datetime


class ItemCreateRequest(BaseModel):
    item_name: str = Field(..., min_length=2, max_length=160)
    category_id: ItemCategory
    description: str = Field(..., min_length=5, max_length=2000)
    condition: ItemCondition
    defects: str | None = Field(default=None, max_length=1000)
    availability_status: AvailabilityStatus = AvailabilityStatus.AVAILABLE
    declared_location_id: str | None = None
    wanted_items: list[WantedItemInput] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_creation_rules(self) -> "ItemCreateRequest":
        if self.availability_status not in {
            AvailabilityStatus.AVAILABLE,
            AvailabilityStatus.UNAVAILABLE,
        }:
            raise ValueError("New listings can only start as 'available' or 'unavailable'.")
        if self.condition == ItemCondition.USABLE_WITH_DEFECTS and not (self.defects and self.defects.strip()):
            raise ValueError("Defect description is required when condition is 'usable_with_defects'.")
        return self


class ItemUpdateRequest(BaseModel):
    item_name: str | None = Field(default=None, min_length=2, max_length=160)
    category_id: ItemCategory | None = None
    description: str | None = Field(default=None, min_length=5, max_length=2000)
    condition: ItemCondition | None = None
    defects: str | None = Field(default=None, max_length=1000)
    declared_location_id: str | None = None


class ItemAvailabilityUpdateRequest(BaseModel):
    availability_status: AvailabilityStatus

    @model_validator(mode="after")
    def validate_owner_toggle(self) -> "ItemAvailabilityUpdateRequest":
        if self.availability_status not in {
            AvailabilityStatus.AVAILABLE,
            AvailabilityStatus.UNAVAILABLE,
        }:
            raise ValueError("Owners can only toggle availability between 'available' and 'unavailable'.")
        return self


class WantedItemsReplaceRequest(BaseModel):
    wanted_items: list[WantedItemInput] = Field(..., max_length=20)


class ItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: str
    owner_id: str
    item_name: str
    category_id: str
    description: str
    condition: str
    defects: str | None
    availability_status: str
    verification_status: str
    locality: str | None = None
    parent_item_id: str | None = None
    images: list[ItemImageResponse] = Field(default_factory=list)
    wanted_items: list[WantedItemResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class OwnershipHistoryEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ownership_history_id: str
    item_id: str
    previous_owner_id: str
    new_owner_id: str
    exchange_id: str
    transferred_at: datetime

