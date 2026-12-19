# SwapCircle — Backend, Database, Auth & Reservation Infrastructure

SwapCircle is a smart, location-based, completely money-free platform for **permanent physical item exchanges** supporting direct (2-person), mandatory 3-person circular, and longer (4+-person) exchange cycles.

This repository currently holds the **Member 2** foundation:

- Single central **FastAPI** backend (`backend/`)
- **PostgreSQL + PostGIS** schema & **Alembic** migrations (`backend/migrations/`)
- **Supabase Auth** JWT verification, identity mapping & RBAC (`user` / `admin`)
- **Item, wanted-item & availability APIs** (keeping verification and availability separate)
- **Geotag image verification** with `ExifRead` + `Pillow` (private originals, EXIF-stripped public copies)
- **Atomic reservation engine** (sorted row-level locking + partial unique index + expiry sweep)
- **Atomic ownership transfer & immutable ownership history** (no auto re-listing)
- **Admin backend support & immutable audit logs**
- Shared team integration contracts in [`docs/`](docs/)

> **Strict platform rules:** No buying/selling, payments, monetary adjustments, lending, or borrowing.

## Quick Start (Local Development)

### 1. Create virtual environment & install dependencies

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables

Copy `backend/.env.example` to `backend/.env` and fill in your Supabase credentials (or use a local PostgreSQL/PostGIS URL for dev/tests).

### 3. Run migrations & optional seed data

```powershell
alembic upgrade head
python scripts/seed_dev.py
```

### 4. Start the FastAPI server

```powershell
uvicorn app.main:app --reload
```

Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs`.

### 5. Run tests

```powershell
pytest -v
```

> **Note on concurrency testing:** The default test suite runs cleanly against SQLite (using a local file DB and in-memory mocks for Supabase Auth/Storage). To exercise PostgreSQL-specific `SELECT ... FOR UPDATE` row locking and PostGIS `ST_DWithin` spatial queries, set `TEST_DATABASE_URL` to a PostgreSQL/PostGIS database and re-run `pytest -v`.

## Project Layout

```text
swapCircle/
├── docs/
│   ├── api-contracts.md       # Shared API contract & status enums (M1/M2/M3/M4)
│   └── database.md            # Table ownership, constraints & ERD notes
├── backend/
│   ├── alembic.ini
│   ├── migrations/            # Alembic schema migrations
│   ├── scripts/seed_dev.py    # Sample You / Kabir / Meera circular exchange data
│   ├── app/
│   │   ├── main.py            # Single FastAPI app & router mounts
│   │   ├── core/              # Config, enums, exceptions, JWT security, RBAC
│   │   ├── database/          # SQLAlchemy engine, sessions, base mixin
│   │   ├── models/            # ORM models (M2 core + shared M3/M4 table foundations)
│   │   ├── schemas/           # Pydantic request/response contracts
│   │   ├── services/          # Business logic (items, geotag, storage, reservations, ownership, admin, audit, expiry)
│   │   └── routers/           # REST endpoints (auth, users, items, reservations, admin)
│   └── tests/                 # Unit, security/privacy, concurrency & rollback tests
└── README.md
```

## Team Integration (Single Backend Rule)

Per the SwapCircle documentation (Sec. 25), the team maintains **one** FastAPI backend:

- **Member 1 (Frontend):** Consumes `/api/v1/*` documented at `/docs` and in `docs/api-contracts.md`.
- **Member 3 (Matching & Location):** Plugs matching and location routers into `backend/app/main.py` and reads eligible items + private coordinates server-side.
- **Member 4 (Lifecycle, Chat, Trust):** Plugs exchange, chat/WebSocket, notification, review, and dispute routers into `backend/app/main.py` and invokes Member 2's `reserve_cycle_items()`, `release_reservations()`, `execute_atomic_ownership_transfer()`, and `write_audit_log()` services.

