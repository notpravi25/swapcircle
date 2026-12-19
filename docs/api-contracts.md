# SwapCircle Shared API Contracts (`v1`)

Base URL prefix: `/api/v1`  
Authentication: `Authorization: Bearer <supabase_access_token>`  
Source of truth: SwapCircle 76-page Project Documentation.  
*(Items marked `[Team Decision]` need final confirmation across M1/M2/M3/M4.)*

## 1. Standard Error Response Envelope

All non-2xx API responses use this structure:

```json
{
  "error": {
    "code": "RESERVATION_CONFLICT",
    "message": "One or more items are already reserved in another exchange.",
    "details": {
      "conflicting_item_ids": ["..."]
    }
  }
}
```

Common error codes:
- `AUTHENTICATION_REQUIRED` (`401`)
- `INVALID_TOKEN` (`401`)
- `FORBIDDEN` (`403`)
- `ACCOUNT_RESTRICTED` (`403`)
- `NOT_FOUND` (`404`)
- `VALIDATION_ERROR` (`422`)
- `RESERVATION_CONFLICT` (`409`)
- `INVALID_STATE_TRANSITION` (`409`)
- `UNSUPPORTED_MEDIA_TYPE` (`415`)
- `FILE_TOO_LARGE` (`413`)
- `STORAGE_ERROR` (`502`)
- `INTERNAL_ERROR` (`500`)

## 2. Canonical Status & Classification Enums

### Item Categories (`ItemCategory`)
`electronics`, `books`, `furniture`, `clothing_accessories`, `sports_equipment`, `stationery`, `home_appliances`, `musical_instruments`, `other`

### Item Condition (`ItemCondition`)
`new`, `like_new`, `good`, `fair`, `usable_with_defects`  
*(Note: UI mockup displays 1–5 ratings; `[Team Decision]` confirm mapping `5→like_new` or `5→new` with Member 1.)*

### Item Availability Status (`AvailabilityStatus`) — *stored separately from verification*
`available`, `unavailable`, `exchanged`, `removed`

### Item Listing Verification Status (`VerificationStatus`)
`pending`, `verified`, `failed`, `requires_manual_review`

### Wanted Preference Type (`PreferenceType`)
`specific_item`, `multiple_items`, `category`, `text`

### Exchange Status (`ExchangeStatus`) — Doc Sec. 10.1
1. `proposed`
2. `awaiting_participant_acceptance`
3. `awaiting_owner_availability_confirmation`
4. `reserved`
5. `ready_for_handover`
6. `handover_in_progress`
7. `completed`
8. `cancelled`
9. `expired`
10. `disputed`

### Reservation Status (`ReservationStatus`) — Doc Sec. 9.3
`active`, `released`, `expired`, `completed`

### User Role & Account Status
- `role`: `user`, `admin`
- `account_status`: `active`, `suspended`, `deactivated`

## 3. Member 2 Endpoint Summary

| Group | Method & Path | Auth | Notes |
|---|---|---|---|
| System | `GET /api/v1/health` | Public | DB connectivity check |
| Auth | `POST /api/v1/auth/sync` | JWT | Idempotently syncs Supabase Auth user → `users` row |
| Users | `GET /api/v1/users/me` | JWT | Own profile + general locality (no secrets) |
| Users | `PATCH /api/v1/users/me` | Active JWT | Update `display_name`, `profile_image_path` |
| Users | `PUT /api/v1/users/me/location` | Active JWT | Stores private coords (`latitude`, `longitude`, `locality`) |
| Users | `GET /api/v1/users/{user_id}/public` | Public | Public profile — **never** exposes exact GPS or email |
| Users | `POST /api/v1/users/me/deactivate` | JWT | Deactivates account (blocked if active handover/dispute) |
| Items | `POST /api/v1/items` | Active JWT | Creates listing (`pending` verification, `available`/`unavailable`) + optional `wanted_items` |
| Items | `GET /api/v1/items/mine` | JWT | Lists all items owned by current user |
| Items | `GET /api/v1/items/{item_id}` | Public | Public item view (sanitized image URLs only) |
| Items | `PATCH /api/v1/items/{item_id}` | Owner JWT | Edit fields (cannot manually set `exchanged` or `verified`) |
| Items | `PATCH /api/v1/items/{item_id}/availability` | Owner JWT | Toggle `available` ↔ `unavailable` without touching `verification_status` |
| Items | `DELETE /api/v1/items/{item_id}` | Owner JWT | Soft-remove (blocked if item has an `active` reservation) |
| Items | `PUT /api/v1/items/{item_id}/wanted` | Owner JWT | Replace wanted-item preferences for this specific listing |
| Images | `POST /api/v1/items/{item_id}/images` | Owner JWT | Multipart upload → validate → EXIF GPS check → private original + sanitized public copy |
| Images | `DELETE /api/v1/items/{item_id}/images/{image_id}` | Owner JWT | Deletes image record |
| History | `GET /api/v1/items/{item_id}/ownership-history` | JWT | Immutable ownership trail |
| Reservations | `POST /api/v1/reservations/validate` | JWT | Dry-run eligibility check for a cycle's `item_ids` |
| Reservations | `POST /api/v1/reservations` | Active JWT | Atomic reservation with sorted row locks + partial unique index |
| Reservations | `GET /api/v1/reservations/{exchange_id}` | Participant/Admin | Reservation records & `expires_at` |
| Reservations | `POST /api/v1/reservations/{exchange_id}/release` | Participant/Admin | Safe pre-handover release only (`409` once handover starts) |
| Jobs | `POST /api/v1/internal/jobs/expire-reservations` | Cron Secret Header | Releases expired pre-handover reservations |
| Admin | `GET /api/v1/admin/stats` | Admin JWT | Overview KPI counts |
| Admin | `GET /api/v1/admin/users` | Admin JWT | Search/filter users |
| Admin | `PATCH /api/v1/admin/users/{user_id}/status` | Admin JWT | Restrict/suspend/restore user (+ mandatory audit log) |
| Admin | `GET /api/v1/admin/listings/pending-review` | Admin JWT | Listings awaiting geotag/manual review |
| Admin | `GET /api/v1/admin/verifications/{verification_id}/evidence` | Admin JWT | Short-lived signed URL for private original + EXIF summary |
| Admin | `PATCH /api/v1/admin/listings/{item_id}/moderate` | Admin JWT | Approve/reject/remove listing (+ mandatory audit log) |
| Admin | `GET /api/v1/admin/exchanges` | Admin JWT | Monitor exchanges by status |
| Admin | `GET /api/v1/admin/reservations` | Admin JWT | Monitor active/expired/released reservations |
| Admin | `GET /api/v1/admin/audit-logs` | Admin JWT | Paginated immutable audit log |
| Admin | `GET /api/v1/admin/config` | Admin JWT | Read platform rules |
| Admin | `PUT /api/v1/admin/config` | Admin JWT | Update platform rules (+ mandatory audit log) |

## 4. Open Team Decisions Before Frontend/Matching/Lifecycle Integration

1. **Reservation timing:** Doc reserves *after all participants accept AND confirm availability*; UI mockup says *on first acceptance*. This backend implements the **doc rule** (`POST /reservations` is invoked after all accept + confirm).
2. **Post-expiry availability:** Doc keeps owner control over availability; mockup auto-resets to `Available`. Because `availability_status` is separate from `reservations`, releasing a reservation makes an already-`available` item unreserved without silently unpausing an `unavailable` item.
3. **Re-listing after handover:** This backend freezes the original listing as `exchanged`, logs `item_ownership_history`, and creates a new **unavailable** `items` record owned by the receiver with `parent_item_id` set so the new owner chooses when to list it.
4. **Geotag distance tolerance:** Configurable via `platform_configs.geotag_tolerance_km` (default `20.0`).

