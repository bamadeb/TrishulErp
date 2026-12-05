# Pre-Sales – Phase 3 Report (Quotation, stock and account bridge)

Date: 2026-12-05. Status: built, tested locally and against TrishulDev. **Not committed, not deployed.**

## What was built

A deal now shows, and works with, the three things the sales process depends on. Nothing is copied into Pre-Sales: each stays where it belongs and the deal points at it.

| On the deal screen | Where the data lives | How it works |
|---|---|---|
| **Quotations** | `sal.quotation` (its existing `opportunity_id` column, which no screen used before) | "New quotation" opens the normal sales quotation form with the customer, brand and deal filled in; when saved it is linked to the deal. "Link existing" lists the customer's other quotations. "Unlink" and "Use as deal value" (copies the quotation total to the deal). Each row opens the sales quotation page; revising a quotation keeps its link. |
| **Stock and price** | `core.item`, `inv.lot_balance`, `sal` price lists (through the existing sales item lookup) | Items of the deal's brand linked to the deal's machine model; if none is linked, items whose code or description carries the model code, marked as approximate. Shows price, GST and stock by location, and whether the stock covers the quantity. |
| **Customer account** | `sal` customer account (the same figures as Customer accounts) | Outstanding, credit limit, credit left, overdue, advances held, open orders; a warning when the deal value would take the customer over the limit. Shown only to users who may see customer accounts. |

Rules: a quotation can be linked only if it is for the deal's customer and brand and belongs to no other deal; a quotation already turned into an order cannot be unlinked; only open or on-hold deals take new links; branch and brand access is checked on both sides.

New endpoints (all under `/pre/opportunities/{id}`): `GET quotations`, `PUT quotations/{quotationId}` (link), `DELETE quotations/{quotationId}` (unlink), `GET availability`, `GET customer-account`.

## Database

**No change.** Phase 3 needed no migration: it uses `sal.quotation.opportunity_id`, which exists, is indexed and is now filled in by the new screens.

## Changes outside Pre-Sales

- Sales quotation form (`quotation-form.page.ts`): accepts `?opportunityId=` and `?brandId=` and, after saving a new quotation, links it to the deal. If the link fails the quotation is still saved and the user is told to link it from the deal. Nothing else on that form changed. No backend sales code or sales API shape was changed.
- The frontend API client gained only the new Pre-Sales functions and models.

## Verification

- 11 new backend tests (`tests/test_presales_bridge.py`): link, list, unlink, other customer or brand refused, one deal per quotation, converted quotation stays, permission and branch checks, expired state, stock by linked model then by code, wrong-brand items hidden, no items explained, account permission.
- All 61 pre-sales and mobile tests pass.
- Live run on TrishulDev: created a throwaway deal for a customer who has a real quotation, linked it (BHADRAK/QT/00001, Rs 21,810.18), read stock and the customer account (outstanding Rs 37,719, no credit limit), unlinked, and removed everything (contacts back to 69, no linked quotations left).
- Frontend: TypeScript and lint pass; production build run.

## Things to know

1. **Stock matching needs data work.** Today none of the 47 inventory items is linked to a machine model (`core.item.machine_model_id` is empty), so the panel says "No stock item is linked to <model>" until items are linked or carry the model code. Linking items to models is an Inventory data task; the earlier "machine sales" question (how machines are held as items) is the same issue and still gates Phase 5.
2. The stock panel only reads: it does not reserve stock. Reservation happens when the order is approved (Phase 5), as planned.
3. The Quotation-stage SOP tasks are still ticked by hand; the deal shows the linked quotation's status next to them.
4. A quotation does not yet show which deal it belongs to on its own page (that would change the sales API); it is visible from the deal.
