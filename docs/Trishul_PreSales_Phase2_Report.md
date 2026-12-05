# Pre-Sales – Phase 2 Report (Deals and the SOP pipeline)

Date: 2026-12-05. Status: built, tested locally and against TrishulDev. **Not committed, not deployed.**

## What was built

| Area | Delivered |
|---|---|
| Lead to deal | `POST /pre/leads/{id}/convert`: a Qualified lead becomes a deal. The customer is created (code `CUST0050`, next free number) or an existing one is chosen; the contact is created or reused; the deal starts at the first SOP stage; the lead becomes Converted; the lead's open activities move to the deal. One transaction. A customer with the same phone or GSTIN must be chosen or confirmed, never silently duplicated. |
| Deals | List with filters (status, owner, stage, late), detail with the full SOP progress, edit (model of the deal's brand, quantity, value, chance, expected close, payment mode, exchange, competitor, owner), hold / resume / lose (reason + lost-to competitor). |
| SOP gating | A deal moves to the next stage only when every mandatory task of its current stage is done; a task that needs a document also needs that document attached to the deal. A manager with the override permission may move on with a written reason. Moving back needs a reason. Every move is logged with the days spent in the stage left. |
| Pipeline board | Open deals in a column per stage, count and value per column, oldest first, red when late for the stage. |
| Timeline | Stage moves, status changes, activities and completed tasks of a deal in one list. |
| SOP master | Stages and tasks can be added and changed; a brand may have its own SOP, every other brand uses the default. |
| Documents | Deal documents use the shared document service (`pre.opportunity`), shown on the deal. |
| Screens | Pre-sales menu now has Pipeline, Deals (list and detail), Sales SOP; leads get "Convert to deal" and "Open deal". |

## Database (migration 0070, applied to TrishulDev with `scripts/apply_presales_phase2.py`)

No new tables or columns. Added 5 permissions (`pre.opportunity.view`, `.view.team`, `.manage`, `.stage.override`, `pre.sop.manage`) mapped to the sales roles, an `OPPORTUNITY` number series for each of the 25 branches (`<branch>/OP/00001`), two CHECKs (a lost deal has a reason, a won deal has its sales order), two indexes, and **a starter SOP**.

### The starter SOP is a placeholder

You have not given me the company's SOP yet, so the migration seeded a generic one so the screens work: Enquiry and requirement (2 days), Site visit and needs analysis (5), Demo and product presentation (7), Quotation (3), Negotiation and decision (10), Finance and documents (14), Booking advance (7), with 20 tasks. Change it under Pre-sales > Sales SOP, or send me the real stages, tasks, days and which tasks need a document (and whether it differs by brand), and I will load it. It is only inserted when the company has no SOP at all, so re-running the script never brings it back after you edit it.

## Verification

- 22 new backend tests (`tests/test_presales_opportunities.py`) on top of the 28 from Phase 1: conversion (new and existing customer, duplicates, activities moved, permissions), gating (open tasks, documents of another deal refused, override rules, last stage, back), days in stage, late deals, hold/resume/lose, visibility per role and branch, timeline, board, brand SOP.
- Live run against TrishulDev: created a lead, qualified it, converted it (customer, contact and deal created), moved a stage with override, listed, board, timeline, hold and resume; then deleted all of it and restored the numbers (customers back to 50).
- Frontend: lint passes, TypeScript passes, production build run.

## Things to know

1. A deal can be **Won only through a sales order** (Phase 5); Phase 2 deliberately has no "Won" button, and the last stage stops with a message saying so.
2. Quotations are not yet linked to deals (Phase 3), and the "Quotation" stage tasks are ticked by hand until then.
3. Customers created by conversion get type Company, Individual or Contractor, "Unregistered" GST unless a GSTIN is entered, and no credit terms; the accounts team sets those in Customer accounts.
4. The late-deal list filter looks at the 1,000 newest open deals; the board is the main late-deal view.
5. As in Phase 1, only the Pre-Sales generated API files were added (the full client regeneration is still blocked by older drift).
