# Pre-Sales – Phase 6 Report (Reports, targets, alerts, tracking views)

Date: 2026-12-07. Status: built, tested locally and against TrishulDev. **Not committed, not deployed.**

## What was built

**Pre-sales > Reports** (one page, tabs; every report takes a from/to date, and a manager can pick one salesperson)

| Tab | Shows |
|---|---|
| Tiles (top) | Leads this month, open deals and their value, deals late for their stage, won this month, target reached, follow-ups overdue |
| Funnel | Leads captured -> contacted -> qualified -> deals -> won / lost, with lead-to-deal and deal-to-won %, and the same by lead source |
| Pipeline | Open deals per SOP stage: count, value, weighted value (value x chance of winning), average days, late; plus a 30-day trend from the daily snapshots |
| Won and lost | Won and lost counts and value, win rate, average days to win, why deals were lost, and to which competitor |
| Activities | Per salesperson: calls, visits, demos, meetings, messages, done, still planned, follow-ups overdue, leads, deals created and won |
| Targets | A month's targets per salesperson, brand and (optionally) model, against what was won (units and rupees) with a progress bar; managers set and remove targets here |
| Visit checks | Each visit, demo and meeting against its check-in, with the flags: no check-in, away from the customer, mock location, late, missed, no customer location |
| Travel | Trips, kilometres and minutes per salesperson for trips made for sales activities (adjusted distance where an admin corrected it) |
| Team today | Per salesperson: on a trip, at the customer, idle or not started; visits planned and done today; last seen, battery and a map link |

Rules: a salesperson sees their own numbers only; managers see their branches and brands. Team today, and choosing other people's visit checks and travel, need the new tracking permission; targets are set with the new target permission.

**Daily pipeline snapshot.** `pre.pipeline_snapshot` is filled every night at 18:45 UTC (00:15 IST) by the TrishulJobs service (and by "Take today's pipeline snapshot" on the Reports page). Running it twice on a day replaces that day's rows.

**Alerts** (through the existing alert engine, shown under Administration > Alert rules)

| Alert | Raised when | Who is told |
|---|---|---|
| Sales follow-up overdue | A finished call or visit set a follow-up date that passed (default 24 hours ago) and nothing followed it up | the salesperson and the sales managers |
| Deal late for its SOP stage | An open deal has been in its stage longer than the stage allows (plus optional extra days); a new alert for each stage | the deal's salesperson and the sales managers |
| Quotation of a deal about to expire | A sent quotation of an open deal expires within 3 days (or already has) with no answer | the deal's salesperson and the sales managers |

One active rule of each type was created for the first company with these defaults; change or switch them off in Alert rules. Each alert clears itself when the situation is resolved.

## Database (migration 0072, applied to TrishulDev with `scripts/apply_presales_phase6.py`)

No new tables. Added: permissions `pre.target.manage` and `pre.tracking.view.team`; the three alert types and their record types in the alert checks; the three starter alert rules with their recipients. The generated alert type lists in `db/models/generated/core.py` were extended by hand to match, because the model generator is already broken for other tables.

## Verification

- 14 new backend tests (`tests/test_presales_reports.py`): funnel and sources, per-person scope, pipeline with late deals and the snapshot trend (and replacing a day's rows), win/loss reasons and competitors, targets (set, replace, per-model, measured, removed, rules), activity report, visit-check flags (good, far, mock, late, no check-in, missed), travel of sales trips only, team today states, the overview tiles, and the three alert conditions. The existing alert tests pass (their list of alert types was extended).
- Live run on TrishulDev, rolled back so nothing was kept: all reports on empty data, and again with a throwaway lead, deal and mock-location visit: the late deal, the overdue follow-up, the mock-location flag, "At the customer", the snapshot and its trend all came back correctly.
- Frontend: TypeScript, lint, production build, and a component test of the Reports page.

## Not done, and why

1. **No map or route replay.** The team-today table links each person's last position to a map; drawing routes on a map in the app needs a map component that does not exist in the project yet. Individual trip routes remain in the existing trip screens.
2. **WhatsApp / e-mail logging** (planned for this phase) was not built: it waits for the decision on whether sales messages use the existing notification tables or `pre.whatsapp_log`, and for a messaging provider.
3. **Alerts to the salesperson show the recipient type "Assigned engineer"** in the alert-rule screen (that type's name is fixed by the existing alert module; for these three types it means the record's salesperson, as the alert's description says). A proper "Record owner" type would need a change to the shared alert module.
4. **Quarter and year targets** are not supported; targets are monthly as in the original design.
