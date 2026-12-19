# SwapCircle – Smart, Location-Based, Money-Free Item Exchange Platform

SwapCircle enables permanent, money-free physical item exchanges across **2-person**, **mandatory 3-person circular**, and **extended 4+ person cycles**, combining a React/TypeScript UI, graph-based matching, PostGIS spatial discovery, exchange lifecycle orchestration, real-time chat, notifications, verified reviews, disputes/misconduct, and immutable history tracking.

---

## Integrated Repository Structure (Member 1 + Member 3 + Member 4)

- **`frontend/` (Member 1):** React 19 + TypeScript + Tailwind CSS v4 + Vite 6 user interface (`HomePage`, `CirclesPage`, `ExchangePage`, `MyItemsPage`, `ImpactPage`, reusable components & typed models).
- **`matching-engine/` (Member 3):** Pure-Python NetworkX graph builder, bounded item-consistent cycle detector, explainable compatibility scorer, and coordinate-safe location helpers.
- **`backend/` (Member 3 + Unified FastAPI Entrypoint):**
  - `backend/app/main.py` — Single unified FastAPI `app` (with CORS configured for Vite) mounting **Member 3** (`/api/v1/locations/*`, `/api/v1/matching/*`) AND **Member 4** (`/api/v1/exchanges/*`, `/api/v1/chat/*`, `/api/v1/notifications/*`, `/api/v1/reviews/*`, `/api/v1/disputes/*`, `/api/v1/history/*`, plus `WS /api/v1/chat/ws/{conversation_id}`).
  - PostGIS spatial queries & migration (`backend/app/database/migrations/001_member3_postgis_and_matching.sql`).
- **`communication/` (Member 4):**
  - `exchange_lifecycle/`, `chat/`, `notifications/`, `reviews/`, `disputes/`, `history/`, and `integrations/member3_bridge.py` connecting Member 3's matches & wishlist alerts directly into Member 4.
- **`docs/`:**
  - [`docs/api-contracts.md`](docs/api-contracts.md) — Member 3 matching & location contracts.
  - [`docs/member4-integration-contracts.md`](docs/member4-integration-contracts.md) — Member 4 REST, WebSocket, auth, port, and database contracts.
  - [`docs/member1-ui-contracts.md`](docs/member1-ui-contracts.md) — Member 1 UI contract notes.

---

## Quick Start

### Backend (Member 3 + Member 4 Unified FastAPI)
```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```
Swagger UI: `http://127.0.0.1:8000/docs`

### Frontend (Member 1 React + Vite)
```bash
cd frontend
npm ci
npm run dev
```
App UI: `http://localhost:5173`

---

## Verification & Tests

```bash
# Python backend & integration test suites (Member 3 + Member 4)
python -m pytest matching-engine/tests backend/tests communication/tests -v

# Frontend TypeScript check & production build (Member 1)
cd frontend && npm run build
```
