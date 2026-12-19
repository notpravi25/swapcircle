-- SwapCircle Supabase Row Level Security (RLS) Baseline
-- Enforces Doc Sec. 20.4 & Sec. 29: All business mutations go through FastAPI
-- (using the service_role key / direct Postgres connection).
-- Direct browser/anon Supabase client access to sensitive tables is blocked.
-- Run this script in the Supabase SQL Editor AFTER `alembic upgrade head`.

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_locations ENABLE ROW LEVEL SECURITY;
ALTER TABLE items ENABLE ROW LEVEL SECURITY;
ALTER TABLE item_images ENABLE ROW LEVEL SECURITY;
ALTER TABLE image_verification_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE wanted_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE exchange_cycles ENABLE ROW LEVEL SECURITY;
ALTER TABLE exchange_participants ENABLE ROW LEVEL SECURITY;
ALTER TABLE reservations ENABLE ROW LEVEL SECURITY;
ALTER TABLE item_ownership_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform_configs ENABLE ROW LEVEL SECURITY;

-- Note: With RLS enabled and NO permissive policies granted to `anon` or
-- `authenticated` roles, PostgreSQL denies all direct browser reads/writes
-- by default. The FastAPI backend connects with `service_role` / DB owner,
-- which bypasses RLS and enforces JWT, RBAC, ownership, and privacy rules.

-- Optional: Supabase Storage bucket reminders (create in Dashboard -> Storage):
--   1. item-public-images          (PUBLIC  - sanitized EXIF-stripped copies)
--   2. item-verification-originals (PRIVATE - admin-only signed URLs)
--   3. dispute-evidence            (PRIVATE - admin/participant signed URLs)
