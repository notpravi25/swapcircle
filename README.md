# SwapCircle – Smart, Location-Based, Money-Free Item Exchange Platform

**SwapCircle** is a completely money-free, permanent physical item-exchange platform supporting **2-person reciprocal**, **mandatory 3-person circular**, and **extended 4+ person circular exchanges**, with all four team members integrated into one repository.

---

## Full 4-Member Architecture

| Member | Directory | Responsibilities |
| :--- | :--- | :--- |
| **Member 1** | `frontend/` | React 19 + TypeScript + Tailwind CSS v4 + Vite 6 user interface (`HomePage`, `CirclesPage`, `ExchangePage`, `MyItemsPage`, `ImpactPage`) |
| **Member 2** | `backend/` | Core FastAPI foundation, Supabase JWT Auth & RBAC, Users & Items CRUD, EXIF Geotag Verification, Atomic Concurrency-Safe Reservations, Atomic Ownership Transfer, Admin Moderation & Audit Logs, Alembic Migrations (`backend/migrations/`), Dockerfile & `render.yaml` |
| **Member 3** | `matching-engine/` + `backend/app/routers/{locations,matching}.py` | NetworkX graph builder, bounded 2/3/4+ cycle detection, explainable compatibility scoring, PostGIS spatial discovery & wishlist alerts |
| **Member 4** | `communication/` | Exchange Lifecycle state machine & idempotent external orchestration, Private & Group WebSocket Chat + bounded image uploads, Reusable Notifications, Verified Ratings & Reviews, Disputes/Misconduct/Appeals, Immutable Exchange History & Impact Tracker, plus Member 3 ↔ Member 4 live bridge |

---

## Quick Start

### 1. Install Python Dependencies (Members 2, 3 & 4)
```bash
pip install -r requirements.txt
```

### 2. Run Unified FastAPI Backend (All Backend Modules Together)
```bash
python -m uvicorn app.main:app --app-dir backend --reload
```
- Swagger UI: `http://127.0.0.1:8000/docs`
- Health checks: `http://127.0.0.1:8000/health` and `http://127.0.0.1:8000/api/v1/health`

### 3. Run Frontend (Member 1)
```bash
cd frontend
npm ci
npm run dev
```
- UI: `http://localhost:5173`

---

## Running All Test Suites

```bash
# Member 2 + Member 3 backend API tests (run from backend/ using backend/pytest.ini)
cd backend && python -m pytest -v

# Member 3 matching engine + Member 4 + M3<->M4 integration tests (from repo root)
python -m pytest matching-engine/tests communication/tests -v

# Member 1 frontend TypeScript & Vite production build
cd frontend && npm run build
```

---

## Documentation
- [`docs/database.md`](docs/database.md) — Core PostgreSQL/PostGIS database schema (Member 2)
- [`docs/member2-api-contracts.md`](docs/member2-api-contracts.md) — Core backend API contracts & Postman collection (`docs/swapcircle_member2.postman_collection.json`)
- [`docs/api-contracts.md`](docs/api-contracts.md) — Matching engine & location contracts (Member 3)
- [`docs/member4-integration-contracts.md`](docs/member4-integration-contracts.md) — Exchange lifecycle, chat, notifications, reviews, disputes & history contracts (Member 4)
- [`docs/member1-ui-contracts.md`](docs/member1-ui-contracts.md) — Frontend UI contract notes (Member 1)
