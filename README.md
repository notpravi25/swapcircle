# SwapCircle – Smart, Location-Based, Money-Free Item Exchange Platform

SwapCircle enables permanent, money-free physical item exchanges across **2-person**, **mandatory 3-person circular**, and **extended 4+ person cycles**, combining graph-based matching, PostGIS spatial discovery, exchange lifecycle orchestration, real-time chat, notifications, verified reviews, disputes/misconduct, and immutable history tracking.

---

## Integrated Repository Structure (Member 3 + Member 4)

- **`matching-engine/` (Member 3):** Pure-Python NetworkX graph builder, bounded item-consistent cycle detector, explainable compatibility scorer, and coordinate-safe location helpers.
- **`backend/` (Member 3 + Unified FastAPI Entrypoint):**
  - `backend/app/main.py` — Single unified FastAPI `app` mounting **Member 3** (`/api/v1/locations/*`, `/api/v1/matching/*`) AND **Member 4** (`/api/v1/exchanges/*`, `/api/v1/chat/*`, `/api/v1/notifications/*`, `/api/v1/reviews/*`, `/api/v1/disputes/*`, `/api/v1/history/*`, plus `WS /api/v1/chat/ws/{conversation_id}`).
  - PostGIS spatial queries & migration (`backend/app/database/migrations/001_member3_postgis_and_matching.sql`).
- **`communication/` (Member 4):**
  - `exchange_lifecycle/` — 10-state exchange machine, single connected cycle validation, durable idempotent Member 2 external operation orchestration.
  - `chat/` — Private & group real-time WebSockets, persistent messaging, bounded Pillow-validated image uploads.
  - `notifications/` — Reusable `NotificationDispatcher` (all 17 event types) + Member 3 `NotificationEmitter` bridge.
  - `reviews/` — Post-completion verified reviews & reputation summaries.
  - `disputes/` — Disputes, bounded image/PDF evidence, admin decisions, verified misconduct, appeals & privacy.
  - `history/` — Immutable sequenced event timelines & impact tracker.
  - `integrations/member3_bridge.py` — Clean adapter bridging Member 3's `CandidateCycleOut` / `NotificationEmitter` into Member 4's `ExchangeLifecycleService` & `NotificationDispatcher` without duplicating matching logic.
- **`docs/`:**
  - [`docs/api-contracts.md`](docs/api-contracts.md) — Member 3 matching & location contracts.
  - [`docs/member4-integration-contracts.md`](docs/member4-integration-contracts.md) — Member 4 REST, WebSocket, auth, port, and database contracts.

---

## Quick Start

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the unified FastAPI server (Member 3 + Member 4):
   ```bash
   uvicorn app.main:app --app-dir backend --reload
   ```
   Open `http://127.0.0.1:8000/docs` for unified Swagger documentation.

---

## Running All Test Suites

```bash
# Run Member 3 matching engine tests + Member 3 API tests + Member 4 tests + M3<->M4 integration tests
python -m pytest matching-engine/tests backend/tests communication/tests -v
```
