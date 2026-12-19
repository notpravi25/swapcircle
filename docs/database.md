# SwapCircle Database Design (Member 2 Foundation)

Primary database: **PostgreSQL + PostGIS** (Supabase-hosted).  
Local dev/test fallback: **SQLite** (via compatible SQLAlchemy column types).  
Migrations: **Alembic** (`backend/migrations/`).

## Core Tables Included in Initial Migration (`0001_initial_schema`)

| Table | Purpose | Key Constraints & Indexes |
|---|---|---|
| `users` | Account profile linked to Supabase Auth | `user_id` PK, `auth_user_id` UNIQUE, `role` (`user`/`admin`), `account_status` |
| `user_locations` | Private coordinates for discovery & geotag checks | `user_id` FK, `latitude`/`longitude` (never publicly serialized), `locality`, `location_type`; PostGIS `geom` column + `GIST` index added in Postgres |
| `items` | Physical item listings | `owner_id` FK, `availability_status` and `verification_status` **separate**, optional `parent_item_id` FK for post-swap continuity |
| `item_images` | Public sanitized & private original image references | `item_id` FK, `storage_path` (sanitized), `original_storage_path` (private), `verification_status` |
| `image_verification_records` | Restricted EXIF GPS verification evidence | `image_id` FK, `extracted_latitude`/`extracted_longitude` (admin-only), `distance_km`, `verification_result`, `verification_reason` |
| `wanted_items` | Desired exchange preferences per specific listing | `item_id` FK, `preference_type`, optional `target_item_id` FK |
| `exchange_cycles` | Exchange cycle record (2, 3, 4+ participants) | `exchange_status` (10 doc states), `confirmation_deadline` |
| `exchange_participants` | Per-participant offered/received mapping & confirmations | UNIQUE (`exchange_id`, `user_id`), `acceptance_status`, `availability_confirmation`, `handover_confirmation`, `receipt_confirmation` |
| `reservations` | Atomic item commitment ledger | **Partial unique index** `uq_active_reservation_per_item ON reservations (item_id) WHERE reservation_status = 'active'` |
| `item_ownership_history` | Append-only permanent ownership transfer trail | `item_id`, `previous_owner_id`, `new_owner_id`, `exchange_id`, `transferred_at` |
| `notifications` | Base in-app notification table (used by M4) | `user_id` FK, `is_read`, `created_at` |
| `admin_audit_logs` | Immutable audit trail of all admin mutations | `administrator_id`, `action_type`, `previous_value` JSON, `updated_value` JSON |
| `platform_configs` | Dynamic platform rules (Doc Sec. 17.6) | `config_key` PK, `config_value` JSON, `updated_by` FK |

## Planned Coordinated Migration for Member 4 Tables (`0002_m4_tables`)

To avoid schema drift before Member 4 finishes designing their exact fields, the following tables from Doc Sec. 22.11–22.21 will be added via a reviewed migration PR:
- `conversations`, `conversation_members`, `messages`
- `reviews` (with `UNIQUE (exchange_id, reviewer_id, reviewed_user_id)`)
- `disputes`, `dispute_evidence`, `misconduct_records`, `user_appeals`
- `reports`, `blocks` (kept separate from exchange `disputes` per Sec. 22.21)
- `exchange_events`

