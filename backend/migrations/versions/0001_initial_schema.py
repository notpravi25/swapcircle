"""Initial Member 2 SwapCircle schema (core tables + partial unique index + PostGIS).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS postgis;")

    op.create_table(
        "users",
        sa.Column("user_id", sa.String(length=36), primary_key=True),
        sa.Column("auth_user_id", sa.String(length=128), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("profile_image_path", sa.Text(), nullable=True),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("account_status", sa.String(length=32), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("registered_location_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("auth_user_id"),
    )
    op.create_index("ix_users_auth_user_id", "users", ["auth_user_id"], unique=True)
    op.create_index("ix_users_account_status", "users", ["account_status"])

    op.create_table(
        "user_locations",
        sa.Column("location_id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("locality", sa.String(length=160), nullable=False),
        sa.Column("location_type", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_locations_user_id", "user_locations", ["user_id"])
    op.create_index("ix_user_locations_user_type", "user_locations", ["user_id", "location_type"])

    if is_postgres:
        # Spatial column + GIST index for Member 3 PostGIS ST_DWithin / ST_Distance queries.
        op.execute(
            "ALTER TABLE user_locations "
            "ADD COLUMN IF NOT EXISTS geom geography(Point, 4326) "
            "GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography) STORED;"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_user_locations_geom "
            "ON user_locations USING GIST (geom);"
        )
        op.create_foreign_key(
            "fk_users_registered_location",
            "users",
            "user_locations",
            ["registered_location_id"],
            ["location_id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "items",
        sa.Column("item_id", sa.String(length=36), primary_key=True),
        sa.Column("owner_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_name", sa.String(length=160), nullable=False),
        sa.Column("category_id", sa.String(length=48), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("condition", sa.String(length=32), nullable=False),
        sa.Column("defects", sa.Text(), nullable=True),
        sa.Column("availability_status", sa.String(length=32), nullable=False),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("declared_location_id", sa.String(length=36), sa.ForeignKey("user_locations.location_id", ondelete="SET NULL"), nullable=True),
        sa.Column("parent_item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_items_owner_id", "items", ["owner_id"])
    op.create_index("ix_items_category_id", "items", ["category_id"])
    op.create_index("ix_items_condition", "items", ["condition"])
    op.create_index("ix_items_availability_status", "items", ["availability_status"])
    op.create_index("ix_items_verification_status", "items", ["verification_status"])
    op.create_index("ix_items_eligibility", "items", ["availability_status", "verification_status", "category_id"])

    op.create_table(
        "item_images",
        sa.Column("image_id", sa.String(length=36), primary_key=True),
        sa.Column("item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="CASCADE"), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("original_storage_path", sa.Text(), nullable=True),
        sa.Column("image_type", sa.String(length=32), nullable=False),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_item_images_item_id", "item_images", ["item_id"])

    op.create_table(
        "image_verification_records",
        sa.Column("verification_id", sa.String(length=36), primary_key=True),
        sa.Column("image_id", sa.String(length=36), sa.ForeignKey("item_images.image_id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("extracted_latitude", sa.Float(), nullable=True),
        sa.Column("extracted_longitude", sa.Float(), nullable=True),
        sa.Column("declared_location_reference", sa.String(length=36), nullable=True),
        sa.Column("distance_km", sa.Float(), nullable=True),
        sa.Column("verification_result", sa.String(length=32), nullable=False),
        sa.Column("verification_reason", sa.Text(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_image_verification_records_result", "image_verification_records", ["verification_result"])

    op.create_table(
        "wanted_items",
        sa.Column("wanted_id", sa.String(length=36), primary_key=True),
        sa.Column("item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="CASCADE"), nullable=False),
        sa.Column("preferred_item_name", sa.String(length=160), nullable=True),
        sa.Column("preferred_category", sa.String(length=48), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("preference_type", sa.String(length=32), nullable=False),
        sa.Column("target_item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_wanted_items_item_id", "wanted_items", ["item_id"])

    op.create_table(
        "exchange_cycles",
        sa.Column("exchange_id", sa.String(length=36), primary_key=True),
        sa.Column("exchange_type", sa.String(length=24), nullable=False),
        sa.Column("participant_count", sa.Integer(), nullable=False),
        sa.Column("exchange_status", sa.String(length=48), nullable=False),
        sa.Column("confirmation_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_exchange_cycles_status", "exchange_cycles", ["exchange_status"])
    op.create_index("ix_exchange_cycles_deadline", "exchange_cycles", ["confirmation_deadline"])

    op.create_table(
        "exchange_participants",
        sa.Column("participant_id", sa.String(length=36), primary_key=True),
        sa.Column("exchange_id", sa.String(length=36), sa.ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("offered_item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("received_item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("acceptance_status", sa.String(length=24), nullable=False),
        sa.Column("availability_confirmation", sa.Boolean(), nullable=False),
        sa.Column("handover_confirmation", sa.Boolean(), nullable=False),
        sa.Column("receipt_confirmation", sa.Boolean(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("exchange_id", "user_id", name="uq_exchange_participant_user"),
        sa.UniqueConstraint("exchange_id", "offered_item_id", name="uq_exchange_participant_offered"),
    )
    op.create_index("ix_exchange_participants_exchange_id", "exchange_participants", ["exchange_id"])
    op.create_index("ix_exchange_participants_user_id", "exchange_participants", ["user_id"])

    op.create_table(
        "reservations",
        sa.Column("reservation_id", sa.String(length=36), primary_key=True),
        sa.Column("exchange_id", sa.String(length=36), sa.ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("owner_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reservation_status", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_reservations_exchange_id", "reservations", ["exchange_id"])
    op.create_index("ix_reservations_item_id", "reservations", ["item_id"])
    op.create_index("ix_reservations_status", "reservations", ["reservation_status"])
    op.create_index("ix_reservations_expires_at", "reservations", ["expires_at"])
    op.create_index(
        "uq_active_reservation_per_item",
        "reservations",
        ["item_id"],
        unique=True,
        postgresql_where=sa.text("reservation_status = 'active'"),
        sqlite_where=sa.text("reservation_status = 'active'"),
    )

    op.create_table(
        "item_ownership_history",
        sa.Column("ownership_history_id", sa.String(length=36), primary_key=True),
        sa.Column("item_id", sa.String(length=36), sa.ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("previous_owner_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("new_owner_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("exchange_id", sa.String(length=36), sa.ForeignKey("exchange_cycles.exchange_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("transferred_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("item_id", "exchange_id", name="uq_ownership_history_item_exchange"),
    )
    op.create_index("ix_item_ownership_history_item_id", "item_ownership_history", ["item_id"])

    op.create_table(
        "notifications",
        sa.Column("notification_id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("notification_type", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_is_read", "notifications", ["is_read"])

    op.create_table(
        "admin_audit_logs",
        sa.Column("audit_id", sa.String(length=36), primary_key=True),
        sa.Column("administrator_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("affected_entity_type", sa.String(length=48), nullable=False),
        sa.Column("affected_entity_id", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("previous_value", sa.JSON(), nullable=True),
        sa.Column("updated_value", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_admin_audit_logs_admin", "admin_audit_logs", ["administrator_id"])
    op.create_index("ix_admin_audit_logs_entity", "admin_audit_logs", ["affected_entity_type", "affected_entity_id"])
    op.create_index("ix_admin_audit_logs_created_at", "admin_audit_logs", ["created_at"])

    op.create_table(
        "platform_configs",
        sa.Column("config_key", sa.String(length=64), primary_key=True),
        sa.Column("config_value", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("platform_configs")
    op.drop_table("admin_audit_logs")
    op.drop_table("notifications")
    op.drop_table("item_ownership_history")
    op.drop_table("reservations")
    op.drop_table("exchange_participants")
    op.drop_table("exchange_cycles")
    op.drop_table("wanted_items")
    op.drop_table("image_verification_records")
    op.drop_table("item_images")
    op.drop_table("items")
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("fk_users_registered_location", "users", type_="foreignkey")
    op.drop_table("user_locations")
    op.drop_table("users")

