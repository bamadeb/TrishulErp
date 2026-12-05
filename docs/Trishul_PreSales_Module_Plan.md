# Trishul ERP – Pre-Sales Module: Analysis, Architecture and Roadmap

Status: **DRAFT FOR APPROVAL – no code, migration or database change has been made.**
Basis: read-only review of `database/*.sql`, `backend/src/trishul_api`, `backend/migrations`, `frontend/libs/domains`, `docs/`.
Not verified: the live `TrishulDev` database (no connection made). Everything below about "what exists" is taken from the DDL scripts, the generated SQLAlchemy models and the service code. Step 0 of the roadmap verifies the live DB before anything is built.

---

## 1. Existing system analysis report

### 1.1 The headline finding

**The Pre-Sales module is already designed at the database level; it is only missing its application layer.**

| Layer | State | Evidence |
|---|---|---|
| DB design | ✅ 17 tables in schema `pre` | `database/06_phase5_presales.sql` (9 tables), `07_phase6_presales_completion.sql` (8 tables) |
| ORM models | ✅ generated | `db/models/generated/pre.py` (`Lead`, `Opportunity`, `SopStage`, …) |
| Backend API | ❌ **one endpoint only** | `modules/presales/router.py`: `GET /pre/sales-activities/assigned-to-me` (mobile list) |
| Permissions | ❌ one code only | `pre.activity.view.assigned` (migration `20261028_0005`) |
| Frontend | ❌ none | no `libs/domains/presales`, no route in `app.routes.ts` |
| Reports / alerts | ❌ none | alert catalogue covers service, machine, contract, complaint, item only |

So the plan is **"build the module on the existing `pre` schema"**, not "design new tables". The proposed schema changes (section 5) are small additions and constraints, not new structures.

### 1.2 Stack and conventions to follow

- Backend: FastAPI + SQLAlchemy 2, SQL Server (Amazon RDS), Alembic migrations (baseline `v3_baseline`, head at `20261202_0068`). Modules live in `modules/<code>/` with `router.py`, `*_service.py`, `*_schemas.py`; routes mounted in `main.py` under `/api/v1`.
- Conventions seen in `sal` (the closest sibling): permission-gated routes (`require_permission`), `RowVersion` optimistic concurrency, `ApiModel`/`InputModel` schemas, document numbers from `core.number_series` via `common/numbering.next_document_no`, status machines documented in module docstrings, branch/brand visibility scoping (`RequestScope`).
- Frontend: Angular + Nx, one lib per domain (`libs/domains/<domain>/{data-access,feature-*}`), lazy routes, generated API client in `libs/core/api`.
- Database: every table has `id BIGINT IDENTITY`, audit columns, `is_active`, `row_version`; fixed lists as CHECK constraints, editable lists in `core.lookup_value`; FK indexes.

### 1.3 Existing `pre` schema (17 tables)

| Group | Tables | Purpose |
|---|---|---|
| Masters | `lead_source`, `campaign`, `competitor`, `financer`, `sop_stage`, `sop_checklist_item` | Lookups. SOP stages can be per principal (brand). |
| Lead | `lead` | Enquiry before qualification. Status `New → Contacted → Qualified → Converted / Lost`. Has `converted_customer_id`, `client_uuid` (mobile offline sync), geo capture. |
| Opportunity | `opportunity`, `opportunity_stage_log`, `sop_progress` | Qualified deal on SOP stages; `won_sales_order_id`; `finance_mode` Cash/Financed; exchange flag; competitor + lost-to. |
| Field work | `sales_activity`, `location_check` | Call / Visit / Demo / Meeting / WhatsApp / Email; geofenced check-in/out with photo. |
| Finance | `finance_application`, `order_advance` | Loan application per deal; booking advance. |
| Reporting | `pipeline_snapshot`, `sales_target` | Daily pipeline totals; monthly targets per salesperson/model. |
| Messaging | `whatsapp_log` | Sales WhatsApp history. |

Seeded already (`09_seed_data.sql`): lookup types `LEAD_APPLICATION`, `ACTIVITY_OUTCOME`, lead-lost reasons; roles `SALESPERSON`, `SALES_MANAGER`; KPI `FIN_SALES_VS_TARGET` in `rpt`.

### 1.4 Existing links INTO `pre` from other modules (already in the DDL)

| From | Column | → | Meaning |
|---|---|---|---|
| `sal.quotation` | `opportunity_id` | `pre.opportunity` | Quotation belongs to a deal. **Column exists but the quotation API never sets or reads it** (`grep opportunity modules/sal` → no hits). |
| `sal.sales_order` | `finance_application_id`, `finance_mode` | `pre.finance_application` | Order knows its loan. Not used by the order service yet. |
| `sal.receipt` | `financer_id` | `pre.financer` | Disbursement receipts from a financer. |
| `pre.opportunity` | `won_sales_order_id` | `sal.sales_order` | Deal → order. |
| `pre.order_advance` | `receipt_id` | `sal.receipt` | Deal → advance receipt. |
| `pre.lead` / `opportunity` | `customer_id` etc. | `core.customer`, `core.contact`, `core.machine_model`, `core.employee`, `core.branch`, `core.principal` | CRM masters. |

### 1.5 What each integrating module already provides (verified in code)

**CRM / Customer (`core`)**
- `core.customer` (credit_limit, payment_terms_id, credit_status_id, salesman_employee_id, is_asc_customer, gstin…), `customer_principal` (per-brand account owner), `contact`, `customer_site`. APIs: `/core/customers` CRUD (`modules/core/customers`), `/sal/customers/{id}` account view, sites CRUD.
- **There is no separate CRM module** – CRM = `core.customer/contact/site` + `pre.lead/sales_activity`. No "communication history" table other than `pre.sales_activity`, `pre.whatsapp_log`, `core.notification`, `int.inbound_message`.
- `core.attachment` (generic, entity_type/entity_id) for documents and photos.

**Sales (`sal`) – fully built** (≈6,900 lines)
- Quotation: Draft → Pending approval → Submitted → Accepted/Rejected/Expired → Converted; versions (`quotation_version`), lines with HSN/GST, PDF + signed download link, revise, approve (discount approval by permission `sal.quotation.approve`), convert → draft sales order (`POST /sal/quotations/{id}/convert`). `quotation_type` = Machine / Parts / Service.
- Sales order: draft → submit → approve (**credit check** `credit_check()` against `credit_limit` and customer balance; override needs `sal.credit.override`) → deliver → invoice → close/cancel. Stock **reservation** hooks (`inv.reservations`).
- Receipts incl. **type "Order advance"** (requires a sales order), allocations to invoices, credit notes, customer statement/open-items/overdue, `sal.credit_hold`, `sal.credit_limit_change`, `sal.exchange_machine`, `sal.pdi_installation`, `sal.sales_incentive`, `sal.quotation_price_check` (OEM price check table), `sal.price_list/_item`.
- `GET /sal/items/{id}/sale-info`: unit, selling price (price list), stock by location (lot balances, location-scoped).

**Inventory (`inv`)**
- Items, serials, lot/batch (GRN) balances, `stock_balance` (on hand / reserved / in transit), `stock_reservation` (owner = **sales order OR service call** – exactly one), reservation router (`/inv/reservations`), planning, price import, reports, stock ledger with reservation-aware movement checks.
- `core.machine_unit` (serial, model, warranty, sale invoice) links a sold machine to the customer.

**Accounts (`acc`)**
- Posting engine: sales invoice, receipt (order advance → role `CUSTOMER_ADVANCE` liability, later adjusted against the invoice), allocation, credit note, purchase and stock posting; GST rates/state; vouchers, cheques, bank statements. Pre-Sales never needs to post journals itself – it should **only create `sal.receipt`** and let `acc` post.

**Service (`svc`)** – `svc.service_call` (installation/PDI, warranty, AMC contracts), `sal.pdi_installation`, alerts engine, trip tracking (`trk`). Sales order has `service_call_id`.

**Approval / Notification / Alerts**
- `core.approval_rule` (+ new `approval_type` Value/Discount/Credit/Price override) and `core.approval_request` tables **exist but no sales code uses them** – sal approvals are permission-gated status transitions. (`approval_request` is referenced only in HR code.)
- `core.notification` (outbound), `core.alert_rule` + `modules/alerts` (typed catalogue in code; adding a type needs a migration of two CHECK constraints), `int.inbound_message`, `int.webhook_event`.
- `core.number_series` for numbering (`document_type` e.g. `QUOTATION`, `SALES_ORDER`, `CUSTOMER_RECEIPT`).

**Mobile** – `GET /pre/sales-activities/assigned-to-me` (tested in `test_mobile_api.py`); `core.user_device`; `trk` trip tracking can be reused for visit travel.

### 1.6 Gaps, duplications and conflicts found

| # | Finding | Impact | Resolution proposed |
|---|---|---|---|
| G1 | `pre` has DDL + models but no services/routers/UI | Whole module missing | Build on it (this plan) |
| G2 | `sal.quotation.opportunity_id` is never populated by the API | Quotes untraceable to deals | Add `opportunityId` to `QuotationCreate`; validate customer match |
| G3 | Order-advance receipts **require an existing sales order** (`account_service.py:690`) but `pre.order_advance` is booked **before** the order (end of SOP) | Real workflow conflict | Allow receipt type "Order advance" with `opportunity_id` and no order; link to order on conversion. (Needs `sal.receipt.opportunity_id`, see §5) |
| G4 | `pre.order_advance.amount` duplicates `sal.receipt.amount` | Two truths | Already flagged in `Trishul_DB_Gap_Analysis.md` §6: make `order_advance` a **link only**; amount read from the receipt |
| G5 | `pre.whatsapp_log` overlaps `core.notification` + `int.inbound_message` | Three message stores | Per Gap Analysis: outbound → `core.notification`; keep `whatsapp_log` only for sales conversations or replace by a view. Decision needed (Q4) |
| G6 | Quotation lines allow no machine-model-only lines to convert (`convert()` rejects lines without `item_id`) and `delivery` has no machine-unit allocation in code (`allocated_machine_unit_id` unused) | **Machine sales are not supported end-to-end today**; Sales is effectively a parts flow | Machine-sale support (model → item/serial → machine_unit) is a prerequisite for deal-to-order; scoped as its own phase |
| G7 | Quotation `Machine` type exists but price list/stock logic is item-based | Machine quote needs model ↔ item mapping | Use `core.machine_unit.item_id` / model→item mapping; confirm with business (Q5) |
| G8 | `sal.sales_order.finance_application_id/finance_mode` exist but order service ignores them | Finance deals not reflected on the order | Carry from opportunity at conversion |
| G9 | No credit check at quotation stage; credit enforced only at order approval | Late surprises | Show customer balance/limit at quote time (informational), keep enforcement at order approval |
| G10 | `core.approval_rule/request` unused by sal | Approval workflow inconsistent | Keep sal's permission-gated pattern for Phase 1–3; adopt `approval_request` only if multi-level discount approval is wanted (Q6) |
| G11 | `sal.price_list_item.min_qty` and `quotation_price_check` exist; no UI/API for OEM price check | Pricing control missing | Optional later phase |
| G12 | `pre.sales_target`, `pre.pipeline_snapshot` have no job; `rpt` dashboard has no sales tiles | No pipeline analytics | Snapshot job in `jobs/` + report endpoints |
| G13 | `pre.lead` stores the prospect inline (name/phone) and conversion sets `converted_customer_id`; no dedup against existing `core.customer` / `contact` | Duplicate customers | Phone/GSTIN duplicate check at lead creation and at conversion |
| G14 | Several `pre` tables are insert-only without `is_active/row_version` (`opportunity_stage_log`, `location_check`, `whatsapp_log`, `pipeline_snapshot`) | None – by design | Keep |
| G15 | `pre.opportunity.principal_id` NOT NULL but `lead.principal_id` NULL | Conversion must ask for the brand | Make brand mandatory at qualification |
| G16 | Workspace has unrelated uncommitted edits (`quotation_pdf.py`, `quotation_schemas.py`, `trip-history.*`) | Risk of mixing changes | Branch/commit those first (see Risks) |

---

## 2. Proposed architecture

### 2.1 Submodules

| Submodule | Responsibility | Primary tables (existing) |
|---|---|---|
| **A. Masters & setup** | Lead sources, campaigns, competitors, financers, SOP stages & checklists, targets, lookups | `lead_source`, `campaign`, `competitor`, `financer`, `sop_stage`, `sop_checklist_item`, `sales_target` |
| **B. Leads / Enquiries** | Capture (web, walk-in, mobile, referral), assign, dedupe, qualify, lose, convert | `lead` |
| **C. Activities & follow-ups** | Calls/visits/demos, next-follow-up, my-day list, geofenced check-in | `sales_activity`, `location_check` |
| **D. Opportunities & SOP** | Deal pipeline, stage movement with mandatory checklist gating, ageing, competitor tracking | `opportunity`, `opportunity_stage_log`, `sop_progress` |
| **E. Quotation bridge** | Create/revise quotes from an opportunity, link back, track acceptance | `sal.quotation` (existing) |
| **F. Finance & advance** | Loan application tracking, booking advance, link to receipt | `finance_application`, `order_advance`, `sal.receipt` |
| **G. Deal-to-order** | Won → sales order (+ reservation, credit check) → handover to service for PDI/installation | `sal.sales_order`, `inv.stock_reservation`, `svc.service_call` |
| **H. Communication log** | WhatsApp/email history per lead/deal | `whatsapp_log`, `core.notification` |
| **I. Analytics** | Funnel, pipeline ageing, win/loss, target vs achievement, dashboards | `pipeline_snapshot`, views, `rpt` |

### 2.2 Architecture diagram

```mermaid
flowchart TB
  subgraph UI["Angular web (libs/domains/presales) + Mobile app"]
    L[Leads] --- A[Activities / My day] --- O[Pipeline board] --- Q[Quote] --- F[Finance & advance] --- R[Reports]
  end
  UI -->|REST /api/v1/pre/*| PRE

  subgraph PRE["modules/presales (NEW services on existing pre schema)"]
    LS[lead_service]
    AS[activity_service]
    OS[opportunity_service + SOP engine]
    FS[finance_service]
    CV[conversion_service]
    RP[report_service + snapshot job]
  end

  PRE --> CRM[(core: customer, contact, site, machine_model, employee, branch, principal, lookup, attachment)]
  PRE -->|opportunityId on quote| SAL
  PRE -->|stock availability read, reserve on won| INV
  PRE -->|create advance receipt, read balance/credit| SAL
  PRE -->|PDI / installation call on won| SVC
  PRE --> NOTI[core.notification + alerts engine]
  SAL[sal: quotation → order → delivery → invoice → receipt] --> ACC[acc: posting engine / GL]
  SAL --> INV[inv: items, lots, stock_balance, stock_reservation]
  SVC[svc: service_call, pdi_installation, contracts]
```

### 2.3 Integration contract (who owns what – no duplicated data)

| Data | Single owner | Pre-Sales does |
|---|---|---|
| Customer, contact, site | `core` | Reads; creates customer only at lead conversion through the existing customer service (not raw inserts) |
| Quotation, price, tax | `sal` | Creates/links quotes through `QuotationService`; never stores its own price/tax |
| Stock availability, reservation | `inv` | Read availability; reserve only through `inv.reservations` when an order exists |
| Money received | `sal.receipt` → `acc` journal | Creates receipt via `ReceiptService`; `order_advance` stores only the link |
| Credit limit/balance | `sal` (`credit_check`) | Calls it; shows result; never re-implements |
| Order | `sal.sales_order` | Calls `quotation.convert`; sets `opportunity.won_sales_order_id` |
| Installation | `svc` | Creates a service call (type installation/PDI) from the won order |

### 2.4 Lifecycles

```mermaid
stateDiagram-v2
  [*] --> New
  New --> Contacted
  Contacted --> Qualified
  Qualified --> Converted: creates opportunity (+ customer if new)
  New --> Lost
  Contacted --> Lost
  Qualified --> Lost
```

```mermaid
flowchart LR
  OPEN[Opportunity Open] -->|SOP stages 1..n, mandatory checklist gate| QT[Quotation Submitted/Accepted]
  QT --> FIN{Financed?}
  FIN -->|yes| FA[Finance application: Docs → Submitted → Sanctioned → Disbursed]
  FIN -->|no| ADV
  FA --> ADV[Booking advance = sal.receipt Order advance]
  ADV --> WON[Won → sal.sales_order draft]
  WON --> CC[Order approval: credit check + stock reserve]
  CC --> DEL[Delivery → Invoice → acc posting]
  DEL --> PDI[Service call: PDI / installation]
  OPEN --> LOST[Lost: reason + lost-to competitor]
  OPEN --> HOLD[On hold]
```

### 2.5 Roles and permissions (proposed)

Existing roles reused: `SALESPERSON`, `SALES_MANAGER`, `ADMIN`, `MANAGEMENT` (+ `ACCOUNTS` roles already see money).

| Permission | Salesperson | Sales manager | Admin/Mgmt |
|---|---|---|---|
| `pre.lead.view` / `pre.lead.manage` (own vs all via scope) | own | all in branch | all |
| `pre.lead.assign` | – | ✔ | ✔ |
| `pre.activity.view.assigned` (exists) / `pre.activity.manage` | ✔ own | ✔ | ✔ |
| `pre.opportunity.view` / `.manage` | own | all | all |
| `pre.opportunity.stage.override` (skip mandatory checklist) | – | ✔ | ✔ |
| `pre.finance.manage` | ✔ | ✔ | ✔ |
| `pre.advance.manage` (creates receipt, additionally needs `sal.receipt.manage`) | – | – | accounts |
| `pre.master.manage` (sources, SOP, financers, targets) | – | ✔ | ✔ |
| `pre.report.view` | own | team | all |

Row scope: reuse the visibility pattern used by `sal`/`svc` (branch, brand, "assigned to me", team via reporting manager).

---

## 3. Module integration analysis (exact reuse points)

| Module | Reuse (table / API / code) | New work |
|---|---|---|
| **Inventory** | `GET /sal/items/{id}/sale-info` (price + stock by location); `inv.stock_balance`, `lot_balance`; `inv.reservations` (`Owner(sales_order_id=…)`); reservation router; `inv.planning` for shortfall → purchase request; GRN batches | Machine-model → item mapping; **availability panel on the opportunity** (read-only); *no pre-order reservation* by default (reservation model is order/service-call only – see Q3) |
| **Accounts** | `sal.customer` account endpoints (`/sal/customers/{id}` balance, overdue, credit, advances); `credit_check()`; `sal.receipt` type "Order advance"; `acc.sales_posting.post_receipt` (→ `CUSTOMER_ADVANCE`); GST via `sal.lines` (HSN/GST rate/place of supply) | Receipt w/o order but with opportunity (G3); advance auto-adjust on invoice already exists |
| **CRM** | `core.customer/contact/site` CRUD; `customer_principal.account_owner_employee_id`; `core.attachment`; `core.notification`; `pre.sales_activity` as the communication history | Duplicate detection; customer 360 tab (leads, deals, quotes, activities) |
| **Sales** | Whole quotation → order → delivery → invoice chain; quotation PDF/download link; `sal.exchange_machine`; `sal.sales_incentive`; `price_list` | Link quote ↔ opportunity (G2); machine-sale support (G6); carry finance mode to order (G8) |
| **Service** | `svc.service_call` (source `SALES_PERSON` lookup exists), `sal.pdi_installation`, `trk` trips for visit travel | Auto-create PDI/installation call on delivery |
| **Approvals / notifications** | `core.notification`, alerts engine (add types: follow-up overdue, stage ageing, quote expiring) | Alert types (migration for 2 CHECKs); optional `approval_request` use (Q6) |
| **Reports** | `rpt.dashboard`, `rpt.kpi_*` (KPI `FIN_SALES_VS_TARGET` seeded) | Funnel/ageing/win-loss endpoints, snapshot job, dashboard tiles |

---

## 4. ERD (existing `pre` tables and their external anchors; new items marked)

```mermaid
erDiagram
  LEAD_SOURCE ||--o{ LEAD : source
  CAMPAIGN ||--o{ LEAD : campaign
  LEAD ||--o| OPPORTUNITY : "lead_id"
  LEAD }o--o| CUSTOMER : "converted_customer_id"
  CUSTOMER ||--o{ OPPORTUNITY : customer_id
  CONTACT ||--o{ OPPORTUNITY : contact_id
  MACHINE_MODEL ||--o{ OPPORTUNITY : machine_model_id
  PRINCIPAL ||--o{ OPPORTUNITY : brand
  EMPLOYEE ||--o{ OPPORTUNITY : salesperson
  SOP_STAGE ||--o{ OPPORTUNITY : current_stage
  SOP_STAGE ||--o{ SOP_CHECKLIST_ITEM : has
  OPPORTUNITY ||--o{ OPPORTUNITY_STAGE_LOG : history
  OPPORTUNITY ||--o{ SOP_PROGRESS : tasks
  SOP_CHECKLIST_ITEM ||--o{ SOP_PROGRESS : item
  COMPETITOR ||--o{ OPPORTUNITY : "competitor / lost_to"
  OPPORTUNITY ||--o{ SALES_ACTIVITY : activities
  LEAD ||--o{ SALES_ACTIVITY : activities
  SALES_ACTIVITY ||--o{ LOCATION_CHECK : checkins
  OPPORTUNITY ||--o{ QUOTATION : "sal.quotation.opportunity_id"
  OPPORTUNITY ||--o{ FINANCE_APPLICATION : loan
  FINANCER ||--o{ FINANCE_APPLICATION : financer
  FINANCE_APPLICATION ||--o{ SALES_ORDER : "finance_application_id"
  OPPORTUNITY ||--o{ ORDER_ADVANCE : booking
  ORDER_ADVANCE }o--|| RECEIPT : "receipt_id (amount lives here)"
  OPPORTUNITY }o--o| SALES_ORDER : "won_sales_order_id"
  QUOTATION ||--o| SALES_ORDER : convert
  SALES_ORDER ||--o{ STOCK_RESERVATION : reserves
  SALES_ORDER ||--o{ DELIVERY_NOTE : delivers
  EMPLOYEE ||--o{ SALES_TARGET : target
  OPPORTUNITY ||..o{ PIPELINE_SNAPSHOT : "aggregated daily"
```

---

## 5. Proposed database changes (nothing applied; all via Alembic after approval)

**No new tables are proposed for Phases 1–4.** Existing tables are reused as-is. Proposed changes:

| # | Change | Why | Phase |
|---|---|---|---|
| D1 | *(none)* Lead conversion reuses `opportunity.lead_id` + `lead.converted_customer_id`; no new link column needed | – | – |
| D2 | `CK`: `pre.lead` status `Converted` ⇒ `converted_customer_id IS NOT NULL` (and `Lost` ⇒ `lost_reason_lookup_id`) | integrity | 1 |
| D3 | `CK`: `pre.opportunity` status `Lost` ⇒ `lost_reason_lookup_id`; `Won` ⇒ `won_sales_order_id` | integrity | 3 |
| D4 | `sal.receipt.opportunity_id BIGINT NULL` + FK + index; relax "Order advance needs an order" to "needs order **or** opportunity" | G3 | 4 |
| D5 | `pre.order_advance`: drop reliance on `amount`/`received_on` (keep columns, **populate from receipt**, CHECK equals receipt) or make them nullable | G4 | 4 |
| D6 | Filtered unique index: one open `finance_application` per opportunity+financer | integrity | 4 |
| D7 | Lookup seeds: `LEAD_LOST_REASON`, `OPP_LOST_REASON` (if missing), `ACTIVITY_OUTCOME` completeness | data | 1 |
| D8 | Seed `core.number_series` for `LEAD`, `OPPORTUNITY`, `FINANCE_APPLICATION` for each branch | numbering | 1 |
| D9 | SOP seed: default stages/checklist per brand (content to be supplied by business) | data | 2 |
| D10 | Permissions + role mapping (`pre.*` list in §2.5) | access | each phase |
| D11 | Extend `core.alert_rule` / `core.alert` CHECKs with `pre.*` alert types; `entity_type` add `pre.lead`, `pre.opportunity` | alerts | 6 |
| D12 | Optional: `pre.opportunity_item` (model/accessory lines, qty, expected price) **only if** a deal can hold several machines – today one `machine_model_id` + `quantity` | multi-line deals | Q2 |
| D13 | Optional: `sal.quotation_line.machine_model_id` already exists; add item↔model map if absent | G6/G7 | 5 |
| D14 | Indexes for list screens (lead by status+assignee, opportunity by stage+salesperson, activity by next_follow_up) | performance | 1–3 |

Everything else (columns, FKs, indexes for 17 tables) already exists in `06`/`07` scripts – to be confirmed against the live DB in Step 0.

---

## 6. API development plan (`/api/v1/pre/...`, router `modules/presales`)

| Area | Endpoints (proposed) |
|---|---|
| Masters | CRUD `lead-sources`, `campaigns`, `competitors`, `financers`, `sop-stages` (+ `/checklist-items`), `sales-targets`; `GET /pre/form-options` |
| Leads | `GET/POST /leads`, `GET/PATCH /leads/{id}`, `POST /leads/{id}/assign`, `/contact`, `/qualify`, `/lose`, `/convert` (→ customer + contact + opportunity), duplicate check `GET /leads/duplicates?phone=` |
| Activities | `GET/POST /sales-activities`, `PATCH`, `POST /{id}/start`, `/{id}/end`, `/{id}/check-in`, `/check-out`; existing `assigned-to-me`; `GET /follow-ups/due` |
| Opportunities | `GET/POST /opportunities`, `GET/PATCH`, `POST /{id}/advance-stage`, `/back-stage`, `/hold`, `/lose`, `/win`; `GET /{id}/checklist`, `PUT /{id}/checklist/{itemId}`; `GET /{id}/timeline` (activities + stage log + quotes + advances) |
| Quote bridge | `POST /opportunities/{id}/quotations` (delegates to `QuotationService.create` with `opportunityId`); `GET /opportunities/{id}/quotations`; `GET /opportunities/{id}/availability`; `GET /opportunities/{id}/customer-account` (balance/limit via `sal`) |
| Finance | `GET/POST /opportunities/{id}/finance-applications`, `PATCH`, status transitions (`submit`, `sanction`, `reject`, `disburse`) |
| Advance | `POST /opportunities/{id}/advances` (creates `sal.receipt` through existing receipt service + `order_advance` link) |
| Won → order | `POST /opportunities/{id}/convert-to-order` (from accepted quote → `QuotationService.convert`, sets `won_sales_order_id`, status Won) |
| Reports | `GET /reports/funnel`, `/pipeline`, `/ageing`, `/win-loss`, `/target-vs-actual`, `/activity-summary`; `GET /dashboard` |
| Messages | `GET/POST /leads/{id}/messages`, `/opportunities/{id}/messages` |

Changes in `sal`: `QuotationCreate.opportunity_id`, quotation list filter by opportunity, receipt `opportunityId` (D4). Client regenerated via `scripts/generate_models.py` / openapi → `libs/core/api`.

---

## 7. Phase-wise roadmap

Each phase is independently deployable and testable; tests follow the existing pytest + `sqlite_db` helpers pattern (`backend/tests`).

**Phase 0 – Verification and foundations (no feature code)**
- Objective: confirm the live DB equals the scripts; prepare scaffolding.
- Do: compare TrishulDev `pre.*` and FKs to `06/07`; confirm Alembic head; confirm number-series and lookup seeds; decide open questions (§9).
- DB: none. API: none. UI: none. Exit: signed-off gap list.

**Phase 1 – Masters, Leads, Activities (CRM front door)**
- Features: lead capture/list/detail, assign, duplicate check vs customers, qualify/lose, activities and follow-ups, "my day", masters CRUD.
- DB: D2, D7, D8, D10, D14 (seeds, permissions, indexes, CHECKs).
- API: Masters, Leads, Activities (§6).
- UI: Pre-Sales shell + route `/presales`, Leads list/form/detail, Activities/My-day, Masters admin.
- Integration: `core.customer/contact` dedupe, `core.attachment`, branch/employee scope.
- Depends on: Phase 0. Tests: status machine, scope (own vs team), duplicate detection, number series, optimistic concurrency, mobile list regression.

**Phase 2 – Opportunities and SOP pipeline**
- Features: convert lead → customer/contact + opportunity; stage board; mandatory checklist gating; stage log and ageing; competitor info; lost reasons; hold.
- DB: D3, D9 (default SOP content), indexes.
- API: Opportunities, checklist, timeline.
- UI: Pipeline (Kanban + list), opportunity detail with SOP checklist/timeline/attachments.
- Depends on: Phase 1. Tests: gating rule (cannot advance with open mandatory items; override permission), stage-log days, lead conversion atomicity, brand-specific SOP.

**Phase 3 – Quotation and availability bridge**
- Features: create quote from opportunity, link/trace, revise, show acceptance on the deal; availability and price panel; customer credit/overdue panel (read-only).
- DB: none (column exists) – index on `sal.quotation.opportunity_id` already present.
- API: `QuotationCreate.opportunityId` (+ validation: same customer/branch/brand), bridge endpoints, availability, customer-account.
- UI: "Quotations" tab in opportunity; availability and credit cards.
- Integration: `sal.quotation`, `sal.items/sale-info`, `inv` lot/stock, `credit_check`.
- Depends on: Phase 2. Tests: traceability, no price stored in `pre`, quote revise keeps link, stock by location scope.

**Phase 4 – Finance and booking advance**
- Features: financer applications and lifecycle; booking advance receipt before an order; link and reconciliation.
- DB: D4, D5, D6.
- API: Finance, Advance; `sal` receipt change.
- UI: Finance tab, "Take advance" dialog.
- Integration: `sal.receipt` + `acc.sales_posting` (liability `CUSTOMER_ADVANCE`), advance auto-adjusts on invoice (existing behaviour).
- Depends on: Phase 3. Tests: receipt posted once, journal balanced, amount single source, advance carried to the order at conversion, refund path, bounced cheque.

**Phase 5 – Deal-to-order, stock reservation, handover to service**
- Features: one-click "Won → sales order"; carry finance mode/application and advances; reserve stock at order approval (existing); create PDI/installation call on delivery; exchange machine reference.
- DB: D13 if mapping needed; machine-unit allocation work (G6/G7) – **may be larger; may need own sub-phase**.
- API: `convert-to-order`, service-handover hook.
- UI: "Create order" action, order link on the deal, handover status.
- Depends on: Phase 4 (+ business answers Q3, Q5). Tests: end-to-end deal → order → delivery → invoice → PDI call; credit-limit override path; reservation release on cancel.

**Phase 6 – Reports, targets, alerts, notifications**
- Features: funnel/ageing/win-loss, target vs actual (incl. `sales_incentive` link), daily `pipeline_snapshot` job, dashboard tiles, alerts (overdue follow-up, stage ageing, quote expiring), WhatsApp/email logging.
- DB: D11, optionally snapshot job indexes.
- API: Reports, Messages.
- UI: Dashboard, report pages, alert rules.
- Depends on: Phase 2+. Tests: report totals vs raw data, snapshot idempotency, alert rule evaluation.

**Phase 7 (optional) – Mobile and field verification**
- Geofenced check-in/out with photo (`location_check`), offline sync via `client_uuid`, visit travel from `trk`.

---

## 8. Risks, dependencies and technical challenges

| Risk | Detail | Mitigation |
|---|---|---|
| Live DB drift | Scripts may not equal TrishulDev; baseline is "stamped" | Phase 0 comparison; generate fresh models diff |
| Machine sales gap | Sales module is parts-centric; no machine-unit allocation in delivery code | Treat as a first-class sub-phase (G6/G7), confirm scope first |
| Advance before order (G3) | Requires change in `sal`/`acc` flow – financial code | Small, heavily tested change; reuse existing posting; accounts sign-off |
| Duplicate truth | `order_advance.amount`, message tables | Link-only policy (§2.3) |
| Credit/approval inconsistency | `core.approval_*` unused by sales | Keep permission model; decide Q6 |
| Concurrency | Same deal edited by several users | Use existing `RowVersion` pattern |
| Scope/visibility | Salesperson must not see others' leads | Reuse `RequestScope`; test per role |
| Mobile offline | `client_uuid` idempotency | Unique indexes exist; enforce on insert |
| Workspace hygiene | Uncommitted unrelated edits | Commit/stash before starting |
| Data protection | Leads hold personal phone/email | Same audit/RLS treatment as customers |
| Tests on SQLite vs SQL Server | Repo already has known SQL Server-only bugs (see inventory fix commit) | Run integration tests on TrishulDev too |

---

## 9. Decisions needed from you before I start

1. **Approve the plan, or the phases to include/skip** (esp. Phase 7).
2. **Q1** Is a deal single-machine (current `opportunity.machine_model_id` + `quantity`) or multi-line (needs `pre.opportunity_item`, D12)?
3. **Q2** Is machine sale (serial/unit tracking) in scope now, or is Pre-Sales for parts/service enquiries first?
4. **Q3** Should stock be *reserved before an order exists*? Today reservations belong only to an order or a service call; supporting deal-level reservation needs a schema change in `inv`. My recommendation: **no** – show availability only, reserve at order approval.
5. **Q4** `pre.whatsapp_log`: keep for sales chats, or route through `core.notification`/`int.inbound_message` only?
6. **Q5** Machine-model → item mapping: how are machines represented as items in inventory/price lists?
7. **Q6** Use `core.approval_rule/request` for discount approval, or keep the current permission-based approval?
8. **Q7** SOP stages and mandatory checklists: provide the actual SOP (per brand?) for seeding.
9. **Q8** Should advance be collectable by sales staff, or only by accounts?

**I will not change code, migrations or the database until you approve.**

---

## 10. Added task: Salesperson tracking (Pre-Sales)

### 10.1 What already exists (verified in code)

The `trk` module is a **module-agnostic** trip tracker and already supports Pre-Sales:

| Piece | State |
|---|---|
| `trk.trackable_activity` (module_code `SVC` / `PRE`, source table + id, employee, customer, target lat/lon, geofence radius) | ✅ generic |
| `trk.trip`, `trk.trip_gps_point` (lat/lon, accuracy, speed, battery, **mock-location flag**), `trip_gps_diagnostic`, `trip_distance_adjustment`, `manual_travel` | ✅ |
| `PreSalesActivityHandler` (`modules/trk/handlers.py`): a trip started for a `pre.sales_activity` marks the activity started, resolves the customer's site as destination, and sets arrival on stop | ✅ **already written** |
| Endpoints `POST /trk/trips`, `/trips/{id}/gps-points`, `/stop`, `GET /trips/mine`, `/trips` (team), `/trips/{id}/route`, `/adjust-distance`, `/tracking-config` (phone-side sampling config) | ✅ |
| Permissions `trk.trip.manage` (own), `trk.trip.view.team` | ✅ |
| `pre.location_check` (check-in / check-out, geofence distance, mock flag, photo) | ✅ table only, no API |
| `svc.engineer_duty_log` / duty GPS points (between-trip tracking) | ✅ but service-engineer oriented |

Gaps for salespeople:

| # | Gap | Proposed solution |
|---|---|---|
| T1 | Leads and opportunities have no tracking link: only `sales_activity` can be tracked, and its destination is only the customer's site. A lead has captured lat/lon but no customer | Extend `PreSalesActivityHandler` target resolution: lead `captured_latitude/longitude` -> opportunity site -> customer site. No schema change |
| T2 | `pre.location_check` has no API; check-in/out is not tied to a trip | `POST /pre/sales-activities/{id}/check-in` and `/check-out`: computes distance to target, `is_within_geofence`, stores mock flag + photo (existing `core.attachment`) |
| T3 | No "where is my team now / today's route" screen for sales managers | New read endpoints over `trk.trip` + last GPS point, filtered to `pre` activities |
| T4 | No between-visit (on-duty) tracking for sales; `svc.engineer_duty_log` is service-specific | Phase B (optional, needs decision): reuse or generalise duty log for sales roles. Default: **trip-based tracking only** |
| T5 | Attendance link: field day vs. `hr.attendance` | Show first check-in / last check-out beside attendance; no write to attendance |
| T6 | Visit proof: planned visit vs. actual (late, outside geofence, mock GPS, no GPS gaps) | Visit-verification report using `location_check` + trip points + existing `_with_gps_gaps` logic |
| T7 | Travel claims: sales TA/DA | Reuse `trk.manual_travel` and `trip.adjusted_distance_km` -> HR `tada` module (confirm that module accepts non-service trips - **not yet verified**) |
| T8 | Privacy/consent: continuous location of staff | Track only during an active trip/visit; policy + consent text in mobile app; retention period for GPS points |
| T9 | `trk.manual_travel` is keyed to `service_call_id` | Needs a `sales_activity_id` alternative for sales (small migration + CHECK one-of) |

### 10.2 Architecture addition

```mermaid
flowchart LR
  M[Mobile app: salesperson] -->|start trip for sales_activity| TRK[trk engine]
  M -->|check-in / check-out + photo| PRE[pre: location_check]
  TRK -->|PRE handler: activity started / arrived| SA[pre.sales_activity]
  TRK --> GPS[(trk.trip + trip_gps_point)]
  PRE --> SA
  SA --> OPP[pre.opportunity / lead / customer]
  GPS --> RPT[Sales tracking views: live team, route replay, visit verification]
  PRE --> RPT
  RPT --> MGR[Sales manager web]
  GPS --> TADA[hr tada: travel claims]
```

Ownership rule: **GPS data lives only in `trk`**; `pre.location_check` stores the verified check-in/out event (with a reference to the activity), never a copy of the route.

### 10.3 Database changes (small)

| # | Change |
|---|---|
| T-D1 | `pre.location_check.trk_trip_id BIGINT NULL` + FK + index (links a check-in to the trip, optional) |
| T-D2 | `trk.manual_travel.sales_activity_id BIGINT NULL` + FK; CHECK exactly one of `service_call_id` / `sales_activity_id` (T9) |
| T-D3 | Permissions: `pre.tracking.view.team` (live map, replay), `pre.checkin.manage` (own); reuse `trk.trip.manage` |
| T-D4 | Config rows in `trk.tracking_config` for default geofence radius and visit-verification tolerances (reuse existing config table) |
| T-D5 | Indexes: `pre.location_check (employee_id, captured_at)` |
| T-D6 | (If T4 approved) generalise duty log - separate decision |

### 10.4 API (additions to section 6)

| Endpoint | Purpose |
|---|---|
| `POST /pre/sales-activities/{id}/check-in`, `/check-out` | Geofenced check-in/out with optional photo; idempotent via `client_uuid` |
| `GET /pre/sales-activities/{id}/tracking` | Trip route, check-ins, distance, duration, geofence result for one visit |
| `GET /pre/tracking/team` | Live status per salesperson: on trip / at customer / idle, last location, battery |
| `GET /pre/tracking/{employeeId}/day?date=` | Day route replay: visits, trips, km, time at each customer |
| `GET /pre/reports/visit-verification` | Planned vs actual, outside geofence, mock GPS, late, missed visits |
| `GET /pre/reports/travel` | Km and time per salesperson/period (feeds travel claims) |

Web (Angular): "Team tracking" map page, day-replay page, visit-verification report, check-in panel on the activity. Mobile reuses existing trip endpoints, plus check-in/out.

### 10.5 Where it fits in the roadmap

- **Phase 1** (activities): add T-D1, T-D3, check-in/out endpoints (T2) and handler target extension (T1). Testable alone with existing trip tests (`test_mobile_api.py`, trk tests).
- **Phase 6** (reports): team tracking, day replay, visit verification (T3, T6), travel report and claims link (T7, T-D2).
- **Phase 7** (mobile): offline check-in sync, optional duty tracking (T4).
- Dependencies: Phases 1-2 for lead/opportunity targets; existing `trk` unchanged otherwise.

### 10.6 Risks and decisions

- Staff-privacy and consent policy (T8) must be agreed before enabling manager live view. **Decision S1.**
- Battery/data cost of continuous GPS: reuse `trk.tracking_config` (phone-side sampling already server-controlled).
- Mock-location/spoofing: flag already captured; decide whether it blocks or only flags a check-in. **Decision S2.**
- Is tracking trip-based only (recommended) or all-day duty tracking for salespeople? **Decision S3 (T4).**
- Do sales TA/DA claims need to use tracked km? **Decision S4 (T7).**
- Not yet verified: the HR `tada` module's handling of non-service trips and the mobile app's PRE trip flow beyond the one tested list endpoint.
