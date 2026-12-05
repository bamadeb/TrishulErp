# Pre-Sales – Phase 0 Verification Report

Date: 2026-12-04. Target: live `TrishulDev` (RDS, ap-south-1), connected through the app's own secret provider.
Method: read-only script (SELECTs only) comparing the live database with the generated models and the plan's assumptions. No data, schema or code was changed.

## Result: the live database matches the design. Phase 1 can start, with the notes below.

| Check | Result |
|---|---|
| 17 `pre` tables exist, none missing, none extra | ✅ |
| Every column and nullability equals the generated models (`pre.py`) | ✅ no differences |
| 63 outbound FKs from `pre` (66 in DDL minus 3 inbound) | ✅ |
| Inbound FKs: `sal.quotation.opportunity_id`, `sal.sales_order.finance_application_id`, `sal.receipt.financer_id` | ✅ present |
| 12 unique indexes, 12 CHECK constraints, 92 indexes in `pre` | ✅ |
| All 17 `pre` tables are empty (0 rows) | ✅ clean start, no migration of old data |
| `sal.quotation.opportunity_id` used by any quotation | 0 of 9 (confirms gap G2) |
| `IX_sal_quotation_opportunity_id` index | ✅ |
| `trk.trackable_activity_module` has `PRE` -> `pre.sales_activity` | ✅ tracking engine is wired for sales |
| `trk` data: 207 activities, 208 trips, 78,037 GPS points (all service) | ✅ working in production use |
| RLS security policies | none exist (row-level security not enabled; scope is enforced in code) |

## Differences from what the plan assumed

1. **Alembic stamp is behind the real schema.** `alembic_version` holds 11 rows (latest `0039_reporting_close`, plus one id `0035_leave_assignment_status` that has no file in the repo). The repo has 5 heads (`0045`, `0049`, `0056`, `0066`, `0068`), yet tables from those later migrations exist (cheques, bank statement lines, payslip tables). So later changes were applied with the `scripts/apply_*.py` scripts and the stamp was never advanced.
   **Consequence:** do **not** run `alembic upgrade head` on TrishulDev. Phase 1 schema changes will follow the existing pattern: a migration file plus an `apply_presales_*.py` script that is idempotent (`IF NOT EXISTS`), run against dev first.
2. **No Pre-Sales seed data.**
   - `pre.lead_source`, `campaign`, `competitor`, `financer`, `sop_stage`, `sop_checklist_item`: empty. Must be seeded (SOP content from you).
   - `core.number_series` has no `LEAD`, `OPPORTUNITY` or `FINANCE_APPLICATION` rows (it has QUOTATION, SALES_ORDER, CUSTOMER_RECEIPT, etc. for branches). Add per branch.
   - Lookups present: `LEAD_APPLICATION` (6), `ACTIVITY_OUTCOME` (5), `LOST_REASON` (5: price, bought competitor, no budget, postponed, finance not approved), `CALL_SOURCE` (11). Opportunity and lead share `LOST_REASON`; no separate lead-lost list is needed (plan item D7 reduced).
3. **Permissions.** Only `pre.activity.view.assigned` exists for `pre`. `SALESPERSON`, `SALES_MANAGER`, `ADMIN`, `MANAGEMENT` each have it; `ACCOUNTS` has none. Existing `trk.*` permissions: `trk.trip.manage`, `trk.trip.view.team`, `trk.trip.adjust`, `trk.config.manage`. Roles available: 15, including the four sales-related ones above.
4. **Sales data volume.** 9 quotations (all type **Parts**, none Machine), 20 sales orders, 12 receipts; 50 customers, 69 contacts, only 1 customer site, 32 machine models, 25 branches, 18 employees, 2 principals (brands).
5. **Machine sales confirmed unsupported today.** `core.machine_unit.item_id` is set on 0 units, no order line has `allocated_machine_unit_id`, and the only item type is `Stock` (47 items). Gap G6/G7 stands: Phase 5 needs a machine-to-item decision.
6. **Duplicate customers:** 3 phone numbers are shared by more than one customer, so duplicate detection at lead conversion must warn, not block, and must also match GSTIN and contact numbers.
7. **Alert constraints** (`CK_core_alert_alert_type`, `..._entity_type`) exist as planned for Phase 6 changes. Not inspected further, because SQL Server returned no definition text to the app login.
8. **Not checked:** the exact allowed values of `CK_sal_receipt_receipt_type` (definition hidden from this login; the service code uses "Order advance", so it's present); the HR travel-claim handling of sales trips; the mobile app's sales trip flow.

## Plan adjustments

- D7 (lookup seed) shrinks to seeding `lead_source`, SOP stages and number series.
- Delivery mechanism for every schema change: idempotent `apply_presales_*.py` script + Alembic file, **never** `alembic upgrade head` on the dev DB until someone re-stamps it (a separate decision).
- Phase 1 test data goes into TrishulDev only with the existing cleanup convention.

## Decisions still needed before Phase 1 (from the plan)

1. SOP stages and mandatory checklists per brand (content for seeding) – can be added in Phase 2, not required for Phase 1.
2. Lead-source list (`source_type` allows: Referral, Walk in, Campaign, Service engineer, TATA HITACHI, Website, Old customer, Other): confirm the names to seed.
3. Location-privacy policy / mock-GPS rule (needed before the tracking features, Phase 1 check-in endpoint).
4. Whether the stale Alembic stamp should be repaired separately.

## Reproduce

Scripts are in the session scratchpad (`verify_pre.py`); they use `create_secret_provider` and only SELECT.
