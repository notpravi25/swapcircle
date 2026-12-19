# SwapCircle – Member 4 Modules (Communication, Exchange Lifecycle & Trust)

Self-contained, independently testable Python/FastAPI package implementing all **Member 4** responsibilities for **SwapCircle – A Smart, Location-Based, Money-Free Item Exchange Platform**.

Designed to plug directly into **Member 2's** shared FastAPI backend with **zero competing backend servers** and **zero merge conflicts**.

---

## Modules Included

| Module | Package | Summary |
| :--- | :--- | :--- |
| **Module A** | `communication/exchange_lifecycle/` | 10-state exchange lifecycle machine, 2/3/4+ cycle validation, participant accept/reject, owner availability confirmation, Member 2 reservation/expiry/ownership transfer hooks, safe cancellation (holds items mid-handover), idempotent completion |
| **Module B** | `communication/chat/` | Private (2-person) & Group (3+ person) real-time FastAPI WebSockets, persistent messages, duplicate idempotency (`client_message_id`), read/unread counts, Pillow-validated image uploads via `StoragePort` + authorized signed URLs |
| **Module C** | `communication/notifications/` | Reusable `NotificationDispatcher` across all 17 event types, deduplication, per-user privacy, read/unread endpoints, extensible `NotificationChannel` hook |
| **Module D** | `communication/reviews/` | Post-`COMPLETED` verified reviews for 2-person and multi-person cycles, duplicate prevention, multi-criteria averages, strictly separate from misconduct |
| **Module E** | `communication/disputes/` | Participant dispute reporting (8 categories), private evidence & responses, admin decisions (`require_admin`), verified misconduct records (unverified reports never create public flags), Member 2 account restriction hook, user appeals |
| **Module F** | `communication/history/` | Immutable append-only `exchange_events` timeline, participant history access control, item reuse count, community/user impact stats with clearly labelled environmental estimates |

---

## Quick Start (Local Development & Swagger UI)

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the standalone dev harness (for local Swagger testing only):
   ```bash
   python -m uvicorn dev_server:app --reload
   ```
3. Open interactive API docs at `http://127.0.0.1:8000/docs`.
4. In dev mode (`ALLOW_DEV_HEADER_AUTH=true`), pass header:
   - `X-User-Id: <uuid>` (required)
   - `X-User-Role: USER` or `ADMIN` (optional, defaults to `USER`)

---

## Running Tests

```bash
python -m pytest -v
```

Tests run against an isolated in-memory SQLite database using SQLAlchemy 2.0 (fully compatible with PostgreSQL in production) and realistic mock adapters for Member 2's reservation, ownership transfer, moderation, and Supabase Storage services.

---

## Team Integration

See [`docs/member4-integration-contracts.md`](docs/member4-integration-contracts.md) for:
- Exact 10-line integration snippet to mount `register_member4_routes(app)` into Member 2's `backend/app/main.py`
- `Protocol` port definitions (`ReservationPort`, `OwnershipTransferPort`, `AccountModerationPort`, `StoragePort`)
- Member 3 candidate cycle JSON schema
- Member 1 REST & WebSocket payload contracts

