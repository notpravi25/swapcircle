# SwapCircle – Smart, Location-Based, Money-Free Item Exchange Platform

SwapCircle enables permanent, money-free physical item exchanges across **2-person**, **mandatory 3-person circular**, and **extended 4+ person cycles** using graph-based matching and PostGIS spatial discovery.

## Repository Structure (Member 3 Implemented)
- `matching-engine/` – Pure-Python NetworkX graph builder, bounded item-consistent cycle detector, explainable compatibility scorer, and coordinate-safe location helpers.
- `backend/` – FastAPI routers (`/api/v1/locations/*`, `/api/v1/matching/*`), Pydantic schemas, PostGIS spatial SQL & migration (`001_member3_postgis_and_matching.sql`), and integration tests.
- `docs/api-contracts.md` – Shared integration contracts for Members 1, 2, 3, and 4.

## Quick Start
```bash
pip install -r requirements.txt
python -m pytest matching-engine/tests backend/tests -v
uvicorn app.main:app --app-dir backend --reload
```
Open `http://127.0.0.1:8000/docs` for interactive Swagger documentation.
