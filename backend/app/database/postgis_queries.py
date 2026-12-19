"""Parameterized PostgreSQL + PostGIS spatial SQL templates for Member 2 integration.

These queries implement Section 6.5 (ST_DWithin and ST_Distance) using Member 2's
`users`, `user_locations`, `items`, `wanted_items`, and `reservations` tables
while strictly excluding raw GPS coordinates from discovery projections.
"""

NEARBY_ITEMS_POSTGIS_SQL = """
SELECT
    i.item_id,
    i.owner_id,
    i.item_name,
    i.category_id,
    i.description,
    i.condition,
    i.defects,
    i.availability_status,
    i.verification_status,
    u.display_name AS owner_display_name,
    ul.locality AS general_locality,
    ST_Distance(
        ul.geog,
        ST_SetSRID(ST_MakePoint(:search_lon, :search_lat), 4326)::geography
    ) / 1000.0 AS exact_distance_km,
    COALESCE(rev.avg_rating, NULL) AS owner_avg_rating,
    COALESCE(rev.review_count, 0) AS owner_review_count
FROM items i
JOIN users u ON u.user_id = i.owner_id
JOIN user_locations ul ON ul.user_id = u.user_id AND ul.location_type = 'registered'
LEFT JOIN (
    SELECT reviewed_user_id, AVG(overall_rating) AS avg_rating, COUNT(*) AS review_count
    FROM reviews
    GROUP BY reviewed_user_id
) rev ON rev.reviewed_user_id = u.user_id
WHERE u.account_status = 'active'
  AND i.availability_status = 'available'
  AND i.verification_status = 'verified'
  AND i.owner_id <> :current_user_id
  AND NOT EXISTS (
      SELECT 1 FROM reservations r
      WHERE r.item_id = i.item_id AND r.reservation_status = 'active'
  )
  AND ST_DWithin(
      ul.geog,
      ST_SetSRID(ST_MakePoint(:search_lon, :search_lat), 4326)::geography,
      :radius_meters
  )
  AND (:category_id IS NULL OR i.category_id = :category_id)
  AND (:condition IS NULL OR i.condition = :condition)
  AND (:search_query IS NULL OR i.item_name ILIKE :search_pattern OR i.description ILIKE :search_pattern)
ORDER BY exact_distance_km ASC, i.created_at DESC
LIMIT :limit OFFSET :offset;
"""

NEARBY_WISHLIST_CANDIDATE_USERS_SQL = """
SELECT
    w.wanted_id,
    w.item_id AS requester_item_id,
    req_item.owner_id AS requester_user_id,
    w.preferred_item_id,
    w.preferred_item_name,
    w.preferred_category,
    w.description,
    w.preference_type
FROM wanted_items w
JOIN items req_item ON req_item.item_id = w.item_id
JOIN users u ON u.user_id = req_item.owner_id
JOIN user_locations ul ON ul.user_id = u.user_id AND ul.location_type = 'registered'
WHERE u.account_status = 'active'
  AND req_item.availability_status = 'available'
  AND req_item.verification_status = 'verified'
  AND req_item.owner_id <> :new_item_owner_id
  AND ST_DWithin(
      ul.geog,
      ST_SetSRID(ST_MakePoint(:item_lon, :item_lat), 4326)::geography,
      :radius_meters
  );
"""
