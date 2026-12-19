# SwapCircle – Graph-Based Matching Engine & Location Services (Member 3)

## Modules
- `matching-engine/`: Standalone pure-Python graph matching and distance evaluation package (`models.py`, `graph_builder.py`, `cycle_detector.py`, `scoring.py`, `location.py`).
- `backend/app/`: FastAPI integration (`routers/locations.py`, `routers/matching.py`, `services/location_service.py`, `services/matching_service.py`, `schemas/`, `database/postgis_queries.py`, `database/migrations/001_member3_postgis_and_matching.sql`).

## Running Tests
```bash
python -m pytest matching-engine/tests backend/tests -v
```

## Running the API Locally
```bash
uvicorn app.main:app --app-dir backend --reload
```
Open `http://127.0.0.1:8000/docs` to inspect the Swagger/OpenAPI endpoints.
