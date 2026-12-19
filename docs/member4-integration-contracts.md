# SwapCircle – Member 4 Integration Contracts

This document defines how Member 4's self-contained `communication/` package plugs into Member 2's FastAPI backend, consumes Member 3's matching output, and serves Member 1's React/TypeScript frontend.

---

## 1. Plugging Into Member 2's FastAPI Backend (Zero Rewrite)

Member 4 does **not** create a competing production backend (`dev_server.py` is strictly for local Swagger/testing).
To integrate into `backend/app/main.py`:

```python
from fastapi import FastAPI
from communication.router import register_member4_routes
from communication.shared.database import get_db
from communication.shared.auth import get_current_user
from communication.contracts.mocks import (
    get_reservation_port,
    get_ownership_transfer_port,
    get_account_moderation_port,
    get_storage_port,
)

app = FastAPI()
register_member4_routes(app)

# Swap dev/mock dependencies with Member 2's real production implementations:
app.dependency_overrides[get_db] = member2_get_db
app.dependency_overrides[get_current_user] = member2_get_current_user
app.dependency_overrides[get_reservation_port] = lambda: member2_reservation_service
app.dependency_overrides[get_ownership_transfer_port] = lambda: member2_ownership_service
app.dependency_overrides[get_account_moderation_port] = lambda: member2_moderation_service
app.dependency_overrides[get_storage_port] = lambda: member2_supabase_storage_service
```

Set `ALLOW_DEV_HEADER_AUTH=false` in production `.env` so dev headers are never accepted.

---

## 2. Member 2 (Backend / DB / Auth / Reservations / Ownership) Contracts

All external ports are typed `Protocol`s in `communication/contracts/ports.py`:

| Port | Method(s) | Responsibility |
| :--- | :--- | :--- |
| `ReservationPort` | `reserve_items(exchange_id, items, expires_at)`, `release_reservations(exchange_id, reason)`, `get_reservation_state(exchange_id)` | Atomic item locking, conflict detection, release |
| `OwnershipTransferPort` | `transfer_ownership(exchange_id, transfers)` | Atomic ownership transfer after all handover/receipt confirmations (`auto_relisted` MUST stay `False`) |
| `AccountModerationPort` | `apply_account_restriction(user_id, action, reason, admin_id, misconduct_id)` | Warning / temporary / permanent restriction + admin audit log |
| `StoragePort` | `upload_file(bucket, storage_path, content, content_type)`, `generate_signed_url(bucket, storage_path, expires_in_seconds)` | Supabase Storage private uploads + short-lived signed URLs |

### Shared Database Tables (SQLAlchemy `communication.shared.database.Base`)
- **Shared with Member 2:** `exchange_cycles`, `exchange_participants`
- **Member 4 Tables:** `exchange_cancellations`, `exchange_events`, `conversations`, `conversation_members`, `messages`, `notifications`, `reviews`, `disputes`, `dispute_evidence`, `dispute_responses`, `misconduct_records`, `user_appeals`

---

## 3. Member 3 (Matching Engine) Contract

Member 4 consumes candidate cycles via `POST /api/v1/exchanges/proposals` (`CandidateCycleInput` / `CreateProposalRequest`) with **no dependency on NetworkX**:

```json
{
  "exchange_type": "THREE_PERSON",
  "compatibility_score": 92.5,
  "participants": [
    {"user_id": "<uuid-a>", "offered_item_id": "<item-1>", "received_item_id": "<item-2>"},
    {"user_id": "<uuid-b>", "offered_item_id": "<item-2>", "received_item_id": "<item-3>"},
    {"user_id": "<uuid-c>", "offered_item_id": "<item-3>", "received_item_id": "<item-1>"}
  ]
}
```

---

## 4. Member 1 (Frontend) API & WebSocket Summary

### Exchange Lifecycle (`/api/v1/exchanges`)
- Status enum: `PROPOSED`, `AWAITING_ACCEPTANCE`, `AWAITING_OWNER_CONFIRMATION`, `RESERVED`, `READY_FOR_HANDOVER`, `HANDOVER_IN_PROGRESS`, `COMPLETED`, `CANCELLED`, `EXPIRED`, `DISPUTED`
- Endpoints: `POST /proposals`, `GET /`, `GET /{id}`, `POST /{id}/accept`, `POST /{id}/reject`, `POST /{id}/confirm-availability`, `POST /{id}/cancel`, `POST /{id}/expire` (admin), `POST /{id}/initiate-handover`, `POST /{id}/confirm-handover`, `POST /{id}/confirm-receipt`, `POST /{id}/report-handover-failure`, `POST /{id}/complete`

### Chat (`/api/v1/chat`)
- REST: `POST /conversations`, `GET /conversations`, `GET /conversations/{id}/messages`, `POST /conversations/{id}/messages`, `POST /conversations/{id}/read`, `POST /conversations/{id}/attachments`, `GET /conversations/{id}/messages/{msg_id}/attachment-url`
- WebSocket: `WS /api/v1/chat/ws/{conversation_id}?token=<jwt>`
  - Client sends: `{"message_text": "...", "client_message_id": "optional-uuid"}`
  - Server broadcasts: `{"event": "chat.message" | "chat.image", "data": { ...MessageResponse }}`

### Notifications (`/api/v1/notifications`)
- `GET /`, `GET /unread-count`, `GET /{id}`, `POST /{id}/read`, `POST /read-all`, `POST /dispatch` (admin)

### Reviews (`/api/v1/reviews`)
- `POST /`, `GET /exchanges/{exchange_id}`, `GET /users/{user_id}/summary`

### Disputes & Misconduct (`/api/v1/disputes`)
- User: `POST /`, `GET /{id}`, `POST /{id}/evidence`, `POST /{id}/responses`, `POST /misconduct/{misconduct_id}/appeals`
- Public Profile: `GET /users/{user_id}/misconduct-status` (verified active misconduct only)
- Admin: `GET /admin/all`, `PATCH /{id}/status`, `POST /{id}/admin-decision`, `POST /appeals/{appeal_id}/resolve`

### History & Impact (`/api/v1/history`)
- `GET /exchanges/{exchange_id}/events`, `GET /users/{user_id}`, `GET /items/{item_id}/reuse`, `GET /impact/community`, `GET /impact/users/{user_id}`

