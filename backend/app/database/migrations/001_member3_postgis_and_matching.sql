-- SwapCircle Member 3 Proposed Database Migration (PostgreSQL + PostGIS)
-- Coordinates with Member 2's core schema (Section 22 of SWAPCIRCLE_doc.docx).

-- 1. Enable PostGIS extension on Supabase PostgreSQL
CREATE EXTENSION IF NOT EXISTS postgis;

-- 2. Add spatial geography column & GiST index to Member 2's `user_locations` table
-- Stores private coordinates for ST_DWithin / ST_Distance queries (Section 6.5 & 29).
ALTER TABLE IF EXISTS user_locations
    ADD COLUMN IF NOT EXISTS geog GEOGRAPHY(Point, 4326);

UPDATE user_locations
SET geog = ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography
WHERE geog IS NULL AND latitude IS NOT NULL AND longitude IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_user_locations_geog
    ON user_locations USING GIST (geog);

CREATE INDEX IF NOT EXISTS idx_user_locations_user_type
    ON user_locations (user_id, location_type);

-- Trigger to keep `geog` synced whenever latitude/longitude are inserted or updated
CREATE OR REPLACE FUNCTION sync_user_location_geog()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.latitude IS NOT NULL AND NEW.longitude IS NOT NULL THEN
        NEW.geog := ST_SetSRID(ST_MakePoint(NEW.longitude, NEW.latitude), 4326)::geography;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_sync_user_location_geog ON user_locations;
CREATE TRIGGER trg_sync_user_location_geog
    BEFORE INSERT OR UPDATE ON user_locations
    FOR EACH ROW EXECUTE FUNCTION sync_user_location_geog();

-- 3. Proposed Candidate Matches & Dismissal Tables (Section 7.8 & Section 23)
-- Note: Section 22 omitted explicit columns for candidate match records; this
-- schema implements Member 3's match persistence & suggestion dismissal.
CREATE TABLE IF NOT EXISTS candidate_matches (
    match_id UUID PRIMARY KEY,
    cycle_hash VARCHAR(64) NOT NULL UNIQUE,
    exchange_type VARCHAR(32) NOT NULL,
    participant_count INT NOT NULL CHECK (participant_count >= 2),
    participant_ids JSONB NOT NULL,
    item_ids JSONB NOT NULL,
    hops_json JSONB NOT NULL,
    compatibility_score DOUBLE PRECISION NOT NULL,
    score_breakdown_json JSONB NOT NULL,
    reasons_json JSONB NOT NULL,
    max_handover_distance_km DOUBLE PRECISION,
    avg_handover_distance_km DOUBLE PRECISION,
    has_item_conflict BOOLEAN NOT NULL DEFAULT FALSE,
    conflicting_cycle_hashes JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_candidate_matches_score
    ON candidate_matches (compatibility_score DESC);

CREATE TABLE IF NOT EXISTS dismissed_matches (
    user_id UUID NOT NULL,
    cycle_hash VARCHAR(64) NOT NULL,
    dismissed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, cycle_hash)
);
