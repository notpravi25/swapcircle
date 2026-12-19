# SwapCircle – Member 3 Integration & API Contracts

This document defines the shared contracts between **Member 3 (Matching Engine & Location Services)** and Members 1, 2, and 4.

## 1. Handover Hop Convention
Inside the NetworkX graph (`graph_builder.py`), directed edges `A -> B` represent *"User A wants `target_item_id` owned by User B, offering `offered_item_id` in return."*
In API responses (`hops`), Member 3 converts cycles into physical item-movement legs matching the UI (`You → Kabir → Meera → You`):
- `giver_user_id` -> hands `item_id` (`item_name`) -> `receiver_user_id`
- `approximate_distance_km` is rounded to `0.5 km` increments (minimum `1.0 km`) to protect home location privacy. Raw `latitude`/`longitude` are **never** exposed in any response.

## 2. Location Endpoints (`routers/locations.py`)
- `POST /api/v1/locations/search-context`
  - Body: `{ "mode": "gps", "latitude": float, "longitude": float }` OR `{ "mode": "manual", "locality_query": str }`
  - Returns: `{ "location_id": str, "general_locality": str, "default_radius_km": 20.0 }`
- `GET /api/v1/locations/lookup?q=<locality>`
  - Returns: `{ "query": str, "resolved_locality": str, "supported_radii_km": [5, 10, 20, 30, 50] }`
- `GET /api/v1/locations/discover?radius_km=20&category=&condition=&q=&page=1&limit=20`
  - Returns paginated `DiscoveredItemOut` cards (no raw coordinates).

## 3. Matching Endpoints (`routers/matching.py`)
- `POST /api/v1/matching/generate` (optional body: `{ radius_km, max_cycle_length, strict_handover_radius }`)
- `GET /api/v1/matching/cycles` -> ranked non-dismissed `CandidateCycleOut` list.
- `GET /api/v1/matching/cycles/{match_id}` -> cycle details (403 if requester is not a participant).
- `POST /api/v1/matching/cycles/{match_id}/dismiss` -> hides cycle for the current user (`Not this one`).
- `POST /api/v1/matching/validate` -> `{ "match_id": str }` -> `{ "match_id": str, "is_valid": bool, "invalid_reasons": [...] }` (called before Member 2 reserves items).
- `POST /api/v1/matching/alerts/check-listing/{item_id}` -> triggered after Member 2 marks a new listing `verified`.

## 4. Assumed Interfaces for Member 2 & Member 4
- **Member 2:** Replace `app.core.assumed_interfaces.get_current_user` and `InMemoryMatchingRepository` with Supabase JWT validation + SQLAlchemy/PostgreSQL implementation using `backend/app/database/migrations/001_member3_postgis_and_matching.sql` and `backend/app/database/postgis_queries.py`.
- **Member 4:** Implement `NotificationEmitter.emit_new_compatible_item_alert(...)` in `notification_service.py` and call `POST /api/v1/matching/validate` (or `MatchingService.validate_match_for_reservation`) before invoking Member 2's atomic reservation lock.
