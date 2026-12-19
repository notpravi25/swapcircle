# SwapCircle frontend

## Run locally

From the frontend directory, run `npm install` and `npm run dev`. Open the address printed by Vite.
Run `npm run build` to check TypeScript and produce a production build.

## Current scope

The interface runs as a local demonstration using React state and sample data. Changes reset when the page reloads. Navigation uses URL fragments so browser back and forward work.

- My items supports creating, editing, removing and changing availability for demo listings. Select at least two photos and enter wanted items and defect details. New listings remain unavailable until their simulated verification is reviewed and the owner enables availability.
- Discover filters sample listings by search, category, condition and distance. Locality selection records a label and does not calculate real distances.
- Circles offers two-, three- and four-person examples. Exchange actions simulate each participant separately. Reservation follows acceptance and availability confirmation. Receipt confirmation follows the corresponding handover.
- Activity contains demo notifications, reports, appeals and post-completion reviews.
- Profile and Admin preview provide local interface examples.

## Integration remaining

The repository currently contains partial Member 4 backend modules. There is no complete running backend application or Member 2/3 API implementation in this checkout. The frontend does not yet send requests to those services.

Coordinate with the team on authentication and profile pages, listing and image upload responses, geotag verification, discovery and match results, exchange actions, chat events, notification formats, moderation and reviews. See `../docs/api-contracts.md` for the proposed Member 4 contracts.

Replace sample state with the agreed API responses when the services are available. Photo previews and demo attachment filenames do not upload files. Administrator preview actions are local simulations. The interface has no live account, moderation, or verification service.

## Manual checks

1. Create a listing with a category, condition, defects, wanted items and two photos. Verify it appears under My items.
2. Review the listing in Admin preview, then enable availability from My items.
3. Filter Discover by category, condition and distance.
4. Start a three-person circle. Accept each participant, confirm each owner's availability, and verify the reservation appears only after all confirmations.
5. Confirm handovers and corresponding receipts individually. Open Impact and submit a review in Activity.
6. Submit a demo report, review it in Admin preview, and submit an appeal in Activity.
7. Check the layout at narrow and wide viewport sizes.
