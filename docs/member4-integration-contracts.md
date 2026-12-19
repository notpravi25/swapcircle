# SwapCircle – Member 4 Integration Contracts & Architecture Specification

This document defines the exact REST, WebSocket, Python `Protocol`, authentication, and database contracts for integrating **Member 4's** `communication/` package with **Member 1 (Frontend)**, **Member 2 (Core Backend, DB & Auth)**, and **Member 3 (Matching Engine)**.

---

## 1. Mounting Member 4 into Member 2's Shared FastAPI Backend

Member 4 does **not** run a competing production backend (`dev_server.py` refuses to start in `staging`/`production`).
Mount Member 4 inside Member 2's `backend/app/main.py`:

```python
from fastapi import FastAPI
from communication.router import register_member4_routes
from communication.shared.database import get_db
from communication.shared.auth import get_current_user, get_ws_authenticator
from communication.contracts.mocks import (
    get_item_eligibility_port,
    get_reservation_port,
    get_ownership_transfer_port,
    get_account_moderation_port,
    get_storage_port,
)

app = FastAPI()
register_member4_routes(app)

# Replace dev/mock dependencies with Member 2's production implementations:
app.dependency_overrides[get_db] = member2_get_db
app.dependency_overrides[get_current_user] = member2_verify_supabase_jwt
app.dependency_overrides[get_ws_authenticator] = lambda: member2_verify_ws_jwt
app.dependency_overrides[get_item_eligibility_port] = lambda: member2_item_eligibility_service
app.dependency_overrides[get_reservation_port] = lambda: member2_reservation_service
app.dependency_overrides[get_ownership_transfer_port] = lambda: member2_ownership_service
app.dependency_overrides[get_account_moderation_port] = lambda: member2_moderation_service
app.dependency_overrides[get_storage_port] = lambda: member2_supabase_storage_adapter
```

### Mandatory Production Environment Settings
- `ENVIRONMENT=production` (default)
- `ALLOW_DEV_HEADER_AUTH=false` (default — **fails closed**; startup raises `RuntimeError` if `ALLOW_DEV_HEADER_AUTH=true` in `staging` or `production`)
- `DATABASE_URL=postgresql+psycopg://...` (supplied by Member 2 / Supabase)
- `SUPABASE_URL`, `SUPABASE_STORAGE_CHAT_BUCKET`, `SUPABASE_STORAGE_DISPUTE_BUCKET` (service-role key passed only to backend `SupabaseStorageAdapter`, never to frontend)

---

## 2. Authentication & Authorization Dependencies (Member 2 Contract)

| Dependency Hook | Signature | Requirements |
| :--- | :--- | :--- |
| `get_current_user` | `() -> CurrentUser(user_id: UUID, role: UserRole, display_name: str \| None, is_active: bool)` | Must verify Supabase JWT and derive `user_id`, `role` (`USER` / `ADMIN` / `SERVICE`), and `is_active` strictly from trusted auth/DB state — NEVER trust client headers. Member 4's `get_active_user` and `require_admin` automatically wrap `get_current_user` to block `is_active=False` and non-admin callers. |
| `get_ws_authenticator` | `() -> Callable[[str \| None], CurrentUser]` | Verifies WebSocket credential extracted from `Authorization: Bearer <jwt>`, `Sec-WebSocket-Protocol: bearer.<jwt>`, or legacy `?token=`. Must raise `UnauthorizedError` on invalid/expired tokens. |

---

## 3. External Service Port Contracts (Member 2)

All contracts live in [`communication/contracts/ports.py`](../communication/contracts/ports.py):

### 3.1 `ItemEligibilityPort`
```python
def validate_items_for_proposal(
    self, items: list[ItemOwnershipCheckSpec]
) -> ItemEligibilityResult
```
- Verifies that each `(owner_id, item_id)` actually belongs to `owner_id`, has `verification_status == VERIFIED`, and `availability_status == AVAILABLE`.
- Returns `ItemEligibilityResult(eligible, invalid_item_ids, message)` without leaking private item metadata belonging to unrelated users.

### 3.2 `ReservationPort`
```python
def reserve_items(
    self,
    exchange_id: UUID,
    items: list[ItemReservationSpec],
    expires_at: datetime | None = None,
    idempotency_key: str | None = None,
) -> ReservationResult

def release_reservations(
    self,
    exchange_id: UUID,
    reason: str,
    idempotency_key: str | None = None,
) -> ReservationReleaseResult

def get_reservation_state(self, exchange_id: UUID) -> ReservationState
```
- Member 2 performs atomic row-locked reservation/release in PostgreSQL and enforces idempotency on `idempotency_key` (`reserve:<exchange_id>`, `release_cancel:<exchange_id>`, `release_expire:<exchange_id>`).
- Member 4 checks `success` and `ambiguous` BEFORE mutating local lifecycle state and tracks durable state in `exchange_external_operations`.

### 3.3 `OwnershipTransferPort`
```python
def transfer_ownership(
    self,
    exchange_id: UUID,
    transfers: list[ItemTransferSpec],
    idempotency_key: str | None = None,
) -> OwnershipTransferResult
```
- Called ONLY after all participants have accepted, confirmed availability, confirmed handover, and confirmed receipt, with no unresolved handover failure.
- Member 2 MUST honor `idempotency_key` (`transfer:<exchange_id>`), atomically transfer ownership + record `item_ownership_history`, mark previous listings `Exchanged`, and keep `auto_relisted = False`.
- If `ambiguous=True` or a network timeout occurs, Member 4 marks the durable operation `AMBIGUOUS` and halts retries until reconciled with Member 2.

### 3.4 `AccountModerationPort`
```python
def apply_account_restriction(
    self,
    user_id: UUID,
    action: MisconductAction,  # NONE | WARNING | TEMPORARY_RESTRICTION | PERMANENT_RESTRICTION
    reason: str,
    admin_id: UUID,
    misconduct_id: UUID,
) -> ModerationResult
```
- Member 4 verifies `ModerationResult.success` before committing verified misconduct or appeal overturns; rolls back cleanly on failure.

### 3.5 `StoragePort`
```python
def upload_file(self, bucket: str, storage_path: str, content: bytes, content_type: str) -> StoredObject
def generate_signed_url(self, bucket: str, storage_path: str, expires_in_seconds: int = 300) -> str
```
- A ready-to-use HTTP implementation exists in [`communication/contracts/supabase_storage.py`](../communication/contracts/supabase_storage.py) (`SupabaseStorageAdapter`).

---

## 4. Matching Engine Integration (Member 3 – LIVE Bridge Implemented)

Member 3's matching engine (`matching-engine/` and `backend/app/routers/matching.py`) and Member 4's lifecycle/notifications (`communication/`) are now mounted together on [`backend/app/main.py`](../backend/app/main.py) and connected via [`communication/integrations/member3_bridge.py`](../communication/integrations/member3_bridge.py):

- **`POST /api/v1/exchanges/proposals/from-match`** accepts Member 3's `CandidateCycleOut` JSON directly (`exchange_type: "two_way" | "three_way" | "extended_circular"` and `hops: [{giver_user_id, receiver_user_id, item_id}]`), converts it via `convert_member3_cycle_to_proposal`, and enforces Member 4's full proposal authorization, single-connected-cycle graph validation, and Member 2 `ItemEligibilityPort` checks.
- **`Member4NotificationEmitter`** implements Member 3's `NotificationEmitter.emit_new_compatible_item_alert(...)` protocol, persisting deduplicated `NEW_MATCH` alerts directly into Member 4's `notifications` table.
- **`POST /api/v1/exchanges/proposals`** remains available for canonical `CreateProposalRequest` payloads from an authenticated `UserRole.SERVICE`/`ADMIN` or participating `UserRole.USER`:

```json
{
  "exchange_type": "THREE_PERSON",
  "compatibility_score": 92.5,
  "confirmation_deadline": "2026-12-21T12:00:00Z",
  "participants": [
    {"user_id": "<uuid-a>", "offered_item_id": "<item-1>", "received_item_id": "<item-2>"},
    {"user_id": "<uuid-b>", "offered_item_id": "<item-2>", "received_item_id": "<item-3>"},
    {"user_id": "<uuid-c>", "offered_item_id": "<item-3>", "received_item_id": "<item-1>"}
  ]
}
```
- Member 4 validates that participants form **one single connected directed cycle** (2, 3, or 4+ participants). Disconnected sub-cycles (e.g., `2+2` or `2+3`), self-exchanges, duplicate users/items, and unowned/ineligible items are strictly rejected (`400`).

---

## 5. Complete REST API & WebSocket Reference (Member 1 Frontend)

### 5.1 Exchange Lifecycle (`/api/v1/exchanges`) — 15 endpoints
| Method & Path | Auth | Purpose |
| :--- | :--- | :--- |
| `POST /api/v1/exchanges/proposals` | Participant / `SERVICE` / `ADMIN` | Create proposal (validates single connected cycle + item eligibility; never reserves items) |
| `GET /api/v1/exchanges` | Active user (`ADMIN` sees all) | List user's exchanges |
| `GET /api/v1/exchanges/{exchange_id}` | Participant / `ADMIN` | Get exchange detail + participants + cancellation |
| `POST /api/v1/exchanges/{exchange_id}/open` | Participant / `ADMIN` | Transition `PROPOSED -> AWAITING_ACCEPTANCE` |
| `POST /api/v1/exchanges/{exchange_id}/accept` | Participant | Record acceptance; moves to `AWAITING_OWNER_CONFIRMATION` when all accept |
| `POST /api/v1/exchanges/{exchange_id}/reject` | Participant | Reject & cancel proposal |
| `POST /api/v1/exchanges/{exchange_id}/confirm-availability` | Participant | Manually confirm offered item availability; triggers Member 2 reservation when all confirm |
| `POST /api/v1/exchanges/{exchange_id}/retry-reservation` | Participant / `ADMIN` | Safely retry Member 2 reservation after a deterministic failure |
| `POST /api/v1/exchanges/{exchange_id}/cancel` | Participant / `ADMIN` | Safe cancel (releases pre-handover reservations; holds reservations & marks `DISPUTED` if handover started) |
| `POST /api/v1/exchanges/{exchange_id}/expire` | `ADMIN` | Process Member 2 expiry event (enforces `confirmation_deadline` & verifies release succeeded) |
| `POST /api/v1/exchanges/{exchange_id}/initiate-handover` | Participant | `READY_FOR_HANDOVER -> HANDOVER_IN_PROGRESS` |
| `POST /api/v1/exchanges/{exchange_id}/confirm-handover` | Participant | Confirm handing over offered item |
| `POST /api/v1/exchanges/{exchange_id}/confirm-receipt` | Participant | Confirm receiving expected item |
| `POST /api/v1/exchanges/{exchange_id}/report-handover-failure` | Participant | Report partial handover/failed receipt (`DISPUTED`, holds reservations) |
| `POST /api/v1/exchanges/{exchange_id}/complete` | Participant | Validate all confirmations, call idempotent Member 2 ownership transfer, mark `COMPLETED` |

### 5.2 Chat (`/api/v1/chat`) — 7 REST endpoints + 1 WebSocket
| Method & Path | Auth | Purpose |
| :--- | :--- | :--- |
| `POST /api/v1/chat/conversations` | Exchange participant | Get or create PRIVATE (2-person) / GROUP (3+ person) chat |
| `GET /api/v1/chat/conversations` | Active user | List user's conversations with SQL unread counts |
| `GET /api/v1/chat/conversations/{conversation_id}/messages` | Conversation member | Paginated chronological message history |
| `POST /api/v1/chat/conversations/{conversation_id}/messages` | Conversation member | Send text message (`client_message_id` idempotent) + WS broadcast |
| `POST /api/v1/chat/conversations/{conversation_id}/read` | Conversation member | Update per-user read cursor |
| `POST /api/v1/chat/conversations/{conversation_id}/attachments` | Conversation member | Bounded chunked upload (JPEG/PNG/WebP verified by Pillow) to StoragePort |
| `GET /api/v1/chat/conversations/{conversation_id}/messages/{message_id}/attachment-url` | Conversation member | Short-lived signed URL for private attachment |
| `WS /api/v1/chat/ws/{conversation_id}` | `Authorization: Bearer <jwt>` or `Sec-WebSocket-Protocol: bearer.<jwt>` *(preferred)*; legacy `?token=` deprecated | Real-time chat stream. Client sends `{"message_text": "...", "client_message_id": "..."}`. Server emits `{"event": "chat.message" \| "chat.image" \| "chat.error", ...}`. |

> **WebSocket Token Security Note for Member 1:** Prefer `Sec-WebSocket-Protocol: bearer.<short-lived-token>` (browser-compatible) or `Authorization: Bearer <token>` over `?token=` query parameters to avoid exposing JWTs in proxy/server access logs.

### 5.3 Notifications (`/api/v1/notifications`) — 6 endpoints
- `GET /api/v1/notifications?unread_only=false`, `GET /api/v1/notifications/unread-count`, `GET /api/v1/notifications/{notification_id}`, `POST /api/v1/notifications/{notification_id}/read`, `POST /api/v1/notifications/read-all`, `POST /api/v1/notifications/dispatch` (`ADMIN`).

### 5.4 Ratings & Reviews (`/api/v1/reviews`) — 3 endpoints
- `POST /api/v1/reviews` (post-`COMPLETED` participants only; prevents self-review & duplicates), `GET /api/v1/reviews/exchanges/{exchange_id}` (participants/`ADMIN`), `GET /api/v1/reviews/users/{user_id}/summary` (public verified summary).

### 5.5 Disputes & Misconduct (`/api/v1/disputes`) — 10 endpoints
- User: `POST /api/v1/disputes`, `GET /api/v1/disputes/{dispute_id}`, `POST /api/v1/disputes/{dispute_id}/evidence` (JPEG/PNG/WebP/PDF bounded & signature-checked), `POST /api/v1/disputes/{dispute_id}/responses`, `POST /api/v1/disputes/misconduct/{misconduct_id}/appeals`.
- Public Profile: `GET /api/v1/disputes/users/{user_id}/misconduct-status` (returns **only** active admin-verified misconduct with neutral fields: `category`, `verified_reason`, `action_taken`, `created_at` — no `administrator_id`, `dispute_id`, or `moderation_audit_ref`).
- Admin (`require_admin`): `GET /api/v1/disputes/admin/all`, `PATCH /api/v1/disputes/{dispute_id}/status`, `POST /api/v1/disputes/{dispute_id}/admin-decision`, `POST /api/v1/disputes/appeals/{appeal_id}/resolve`.

### 5.6 History & Impact (`/api/v1/history`) — 5 endpoints
- `GET /api/v1/history/exchanges/{exchange_id}/events` (participants/`ADMIN`; deterministic `sequence_number` ordering)
- `GET /api/v1/history/users/{user_id}` (self/`ADMIN`)
- `GET /api/v1/history/items/{item_id}/reuse` (public reuse count; `completed_exchange_ids` populated only for authorized participants/`ADMIN`)
- `GET /api/v1/history/impact/community` (public reuse stats + clearly labelled environmental estimates)
- `GET /api/v1/history/impact/users/{user_id}` (public completed reuse stats; `cancelled_exchanges` populated only for self/`ADMIN`)

---

## 6. Database Tables, Constraints & Required Member 2 Alembic Migrations

Member 2 owns Alembic migrations for the shared PostgreSQL database. Member 4 defines **15 SQLAlchemy 2.0 tables** on `communication.shared.database.Base`:

| Table | Key Unique Constraints & Indexes |
| :--- | :--- |
| `exchange_cycles` | PK `exchange_id`, idx `exchange_status` |
| `exchange_participants` | PK `participant_id`, FK `exchange_id`, UQ `(exchange_id, user_id)`, idx `user_id`, idx `offered_item_id`, idx `received_item_id` |
| `exchange_cancellations` | PK `cancellation_id`, FK unique `exchange_id` |
| `exchange_external_operations` | PK `operation_id`, FK `exchange_id`, UQ `(exchange_id, operation_type)` (`uq_exchange_external_operation_type`), UQ `idempotency_key` |
| `exchange_events` | PK `event_id`, FK `exchange_id`, UQ `(exchange_id, sequence_number)` (`uq_exchange_event_seq`), idx `(exchange_id, sequence_number)`, append-only (no UPDATE/DELETE) |
| `conversations` | PK `conversation_id`, FK unique `exchange_id` |
| `conversation_members` | PK `conversation_member_id`, FK `conversation_id`, UQ `(conversation_id, user_id)` |
| `messages` | PK `message_id`, FK `conversation_id`, UQ `(conversation_id, sender_id, client_message_id)`, idx `(conversation_id, created_at)` |
| `notifications` | PK `notification_id`, UQ `(user_id, dedup_key)` (`uq_notification_user_dedup`), idx `(user_id, is_read, created_at)` |
| `reviews` | PK `review_id`, FK `exchange_id`, UQ `(exchange_id, reviewer_id, reviewed_user_id)`, CHECK ratings 1..5 |
| `disputes` | PK `dispute_id`, FK `exchange_id`, idx `reporter_id`, `reported_user_id`, `dispute_status` |
| `dispute_evidence` | PK `evidence_id`, FK `dispute_id` |
| `dispute_responses` | PK `response_id`, FK `dispute_id` |
| `misconduct_records` | PK `misconduct_id`, FK `exchange_id`, FK `dispute_id`, idx `user_id` |
| `user_appeals` | PK `appeal_id`, FK `misconduct_id`, FK `dispute_id`, idx `user_id`, `appeal_status` |

### Member 2 Migration Checklist
1. Ensure PostgreSQL `psycopg` (or `psycopg2-binary`) is installed in `backend/requirements.txt`.
2. Add foreign keys from `user_id` / `offered_item_id` / `received_item_id` columns to Member 2's `users(user_id)` and `items(item_id)` tables during Alembic migration generation.
3. Verify PostgreSQL partial-null unique behavior on `notifications(user_id, dedup_key)` and `messages(conversation_id, sender_id, client_message_id)` (PostgreSQL treats `NULL` values as distinct by default, matching SQLite).
4. Add DB-level trigger/revoke on `exchange_events` in PostgreSQL to complement SQLAlchemy's `before_update`/`before_delete` immutability listeners.

---

## 7. Live Member 2 ↔ Member 4 Service Integration (`communication/integrations/member2_bridge.py`)

In the unified FastAPI entrypoint (`backend/app/main.py`), `wire_member2_into_member4(app)` replaces all Member 4 development mocks and fail-closed auth defaults with live adapters wired directly into Member 2's authoritative backend services:

| Member 4 Port / Auth Hook | Live Adapter (`communication/integrations/member2_bridge.py`) | Member 2 Authoritative Service / Table |
| :--- | :--- | :--- |
| `get_current_user` | `member2_current_user_dependency` | `app.core.permissions.get_current_user` (Supabase JWT verification + `users` sync) |
| `get_optional_active_user` | `member2_optional_active_user_dependency` | `app.core.security.decode_supabase_jwt` + `get_or_sync_user` (returns `None` if anonymous/inactive) |
| `get_ws_authenticator` | `make_member2_ws_authenticator` | `app.core.security.decode_supabase_jwt` + `get_or_sync_user` + `ensure_active_user` |
| `ItemEligibilityPort` | `Member2ItemEligibilityAdapter` | `app.services.reservation_service.validate_items_eligibility` + `app.models.item.Item` + active `User` check |
| `ReservationPort` | `Member2ReservationAdapter` | `app.services.reservation_service.reserve_cycle_items` & `release_reservations` (idempotent + conflict-safe) |
| `OwnershipTransferPort` | `Member2OwnershipTransferAdapter` | `app.services.ownership_service.execute_atomic_ownership_transfer` (state-guarded, atomic, no auto-relist) |
| `AccountModerationPort` | `Member2AccountModerationAdapter` | `app.models.user.User.account_status` (`suspended`/`deactivated`/`active`) + `app.services.audit_service.write_audit_log` |
| `StoragePort` | `Member2StorageAdapter` | `app.services.storage_service.StorageService` (`upload_bytes` + `create_signed_url`) |

### Important Cross-Service Behaviour Notes
- **Active-reservation conflicts:** `Member2ItemEligibilityAdapter` validates existence, ownership, active owner status, `availability_status == "available"`, and `verification_status == "verified"`. Overlapping reservation locks are enforced atomically by `Member2ReservationAdapter` → `reservation_service.reserve_cycle_items` (returning `409 Conflict` and recording `RESERVATION_CONFLICT` history events).
- **Restricted-user appeals:** `POST /api/v1/disputes/misconduct/{misconduct_id}/appeals` authenticates via `get_current_user` (not `get_active_user`) so a legitimately suspended user can still appeal their own active misconduct record while blocked (`403`) from all operational endpoints.
- **Ambiguous external errors:** Unexpected non-domain exceptions in `Member2ReservationAdapter` or `Member2OwnershipTransferAdapter` return `ambiguous=True` so Member 4 marks `exchange_external_operations.status = "AMBIGUOUS"` and halts uncontrolled blind retries until reconciled.

---

## 8. Known Limitations & Unresolved External Dependencies

1. **PostgreSQL runtime verification:** Local development lacks `psql`, `psycopg`, and `psycopg2`; all automated unit and live Member 2 ↔ Member 4 integration tests (including multi-threaded concurrency and partial unique index conflict enforcement) currently execute against SQLite. Real PostgreSQL `SELECT ... FOR UPDATE` row-locking and Alembic migration verification MUST be executed against PostgreSQL before production deployment.
2. **Overlapping Table Definitions in Shared PostgreSQL (Alembic Consolidation Required):** Both Member 2 (`backend/app/models/exchange.py`) and Member 4 (`communication/exchange_lifecycle/models.py`, `communication/notifications/models.py`) define tables named `exchange_cycles`, `exchange_participants`, and `notifications` with differing column types (`String(36)` + lowercase enums vs `Uuid(as_uuid=True)` + uppercase enums). In the local dual-SQLite setup, `member2_bridge.py` synchronizes the mirror rows across databases; before sharing a single PostgreSQL database, Member 2's Alembic migration must unify those 3 overlapping table definitions and foreign keys.
3. **Local-mode Chat Attachment Serving:** In `STORAGE_BACKEND=local`, Member 2's `StorageService.read_local_private_file` currently allowlists only `item-verification-originals` and `dispute-evidence` (not `chat-attachments`), and `/api/v1/media/private-dev/...` is admin-only. In production (`STORAGE_BACKEND=supabase`), Supabase Storage signed URLs support any configured private bucket (including `chat-attachments`) once provisioned.
4. **Multi-worker WebSocket pub/sub:** `ChatConnectionManager` tracks live sockets in process memory; if deployed across multiple Render worker instances, Member 2/4 should back broadcasts with Redis Pub/Sub or Supabase Realtime.
5. **Ambiguous external operation reconciliation endpoint:** `AMBIGUOUS` states in `exchange_external_operations` intentionally halt blind retries; once Member 2 exposes a status-lookup endpoint by `idempotency_key`, an admin/reconciler job can resolve `AMBIGUOUS` rows automatically.
