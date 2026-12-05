# Pre-Sales – Phase 1 Report (Masters, Leads, Activities, Check-in)

Date: 2026-12-04. Status: built, tested locally and against TrishulDev. **Not committed, not deployed.**

## What was built

| Area | Delivered |
|---|---|
| Masters | Lead sources, campaigns, competitors (list / add / change) and one `GET /pre/form-options` for all dropdowns |
| Leads | Capture (numbered `<branch>/LD/00001`), edit, assign, mark contacted, qualify, lose (with reason), reopen, status history, duplicate check (leads, contacts, customers by phone or GSTIN), same-phone open-lead guard with "save anyway", mobile-safe `clientUuid` retry |
| Activities | Plan / change / start / complete (outcome, notes, next follow-up), follow-ups-due list, a finished call or visit moves a New lead to Contacted |
| Check-in / out | `POST /pre/sales-activities/{id}/check-in` and `/check-out`: distance to the customer site (or where the lead was captured), geofence 200 m, photo reference, same fix sent twice is one check. **Mock GPS and outside-geofence are flagged in the response and stored, never refused.** |
| Tracking link | The trip engine (`trk`, module `PRE`) now also uses a lead's captured location as the visit destination |
| Access | 8 new `pre.*` permissions mapped to SALESPERSON, SALES_MANAGER, ADMIN, MANAGEMENT, BRAND_MANAGER; a salesperson sees only their own leads and activities, a manager the branch |
| Screens | Pre-sales menu: Leads (list with filters), New/Edit lead, Lead detail (actions, activities, history), Activities (planned / follow-ups due / done, check in-out, complete), Pre-sales lists |

## Database (applied to TrishulDev with `scripts/apply_presales_phase1.py`, migration 0069)

No new tables or columns. Added: the 8 permissions and role mapping, a `LEAD` number series for each of the 25 branches, 8 starter lead sources (one per allowed source type: Referral, Walk-in, Campaign, Service engineer, TATA Hitachi, Website, Old customer, Other), CHECKs (lost lead has a reason, converted lead has a customer), and 4 list-screen indexes. The script is idempotent and refuses any database but TrishulDev. `alembic upgrade head` was not used (stale version table, see Phase 0 report).

## Verification

- 28 new backend tests (`tests/test_presales.py`): numbering, duplicates, scope per role and branch, lifecycle, geofence and mock-GPS flags, check-in order, idempotency, masters. Existing mobile and alert tests still pass.
- Live run against TrishulDev (script created a lead, activity, check-in/out, follow-up, lose; then deleted everything and restored the number series): found and fixed one SQL Server-only bug (`IS 1`) that the in-memory tests could not see.
- Frontend: production build of `erp-web` passes, lint passes on both new libraries, 2 unit tests pass.

## Things to know

1. **API client:** the committed `openapi.json` was already out of date with the backend, and the full OpenAPI export currently crashes (it also crashes on a clean checkout of HEAD, so it predates this work). I merged only the `/pre` part into `openapi.json` and kept only the Pre-Sales files in the generated client. Anyone running `nx run core-api:generate` on the whole file will still hit the older drift in HR code.
2. Web check-in uses the browser location, which cannot report mock GPS; the mobile app should send `isMockLocation`.
3. Starter lead-source names are my defaults; edit them under Pre-sales > Pre-sales lists.
4. Not in Phase 1 by design: converting a lead to a customer and opportunity (Phase 2).
