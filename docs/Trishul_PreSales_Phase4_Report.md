# Pre-Sales – Phase 4 Report (Finance applications and the booking advance)

Date: 2026-12-06. Status: built, tested locally and against TrishulDev. **Not committed, not deployed.**

## What was built

| Area | Delivered |
|---|---|
| Financers | Banks / NBFCs / OEM captive finance companies as a managed list (Pre-sales lists > Financers). |
| Loan applications | Per deal and financer, numbered `<branch>/FA/00001`: Docs pending -> Submitted -> Sanctioned -> Disbursed, or Rejected (with a reason). Amount, down payment, tenure, rate, financer's reference; sanctioned amount (not above the loan) and disbursed amount (not above the sanction); full status history. A deal marked Cash cannot take a loan; the first application marks the deal Financed; the loan cannot exceed the deal value; one live application per deal and financer. |
| Booking advance | "Take advance" on the deal records an ordinary sales **receipt of type Order advance**, made by the existing sales-accounts code, so accounting posts it to *Advances from Customers* (account 2410) exactly like any other order advance. The receipt points at the deal until the deal has an order. The deal shows total received and the % of the deal value, each receipt (links to Sales > Receipts), and whether it was set against an invoice, bounced or cancelled. |
| Screens | Deal page gets a Loan applications card (new, edit, submitted, sanctioned, disbursed, rejected) and a Booking advance card; Pre-sales lists gets a Financers tab. |
| Access | `pre.finance.manage` (salesperson, manager, admin); `pre.advance.manage` (accounts, manager, admin) which also needs `sal.receipt.manage`; accounts staff were given `pre.opportunity.view.team` so they can open deals to take the advance. |

## The change to the sales and accounts code (reviewed separately because it is financial)

One small, backward-compatible change in `sal/account_service.py` `create_receipt`:

- A new optional argument `opportunity_id`. An **Order advance** receipt used to *require* a sales order; it now needs an order **or** a deal (never both). Every other receipt type still rejects both. Nothing else in receipt creation, posting, allocation, cheque handling or bounce handling was changed, and the sales API (`ReceiptCreate`) is unchanged.
- New nullable column `sal.receipt.opportunity_id` (foreign key to `pre.opportunity`, filtered index) and a CHECK that an Order advance belongs to an order or a deal. All 12 existing receipts satisfy it.
- Existing sales and accounting tests (cheques, sales posting, sales API, sales returns, statements) all pass unchanged.

The advance receipt waits on the customer's account, unallocated, like any advance on account. When the deal becomes an order (Phase 5) its receipts get the order number and the existing logic that sets order advances against the invoice takes over.

## Database (migration 0071, applied to TrishulDev with `scripts/apply_presales_phase4.py`)

`sal.receipt.opportunity_id` + foreign key + index; CHECK `CK_sal_receipt_advance_link`; CHECKs on finance applications (sanctioned and disbursed need their amounts); unique index of one live application per deal and financer; unique index of one `pre.order_advance` row per receipt; 2 new permissions plus `pre.opportunity.view.team` for ACCOUNTS; a `FINANCE_APPLICATION` number series for each of the 25 branches. The script is idempotent and refuses any database but TrishulDev. The ORM column is added in `db/models/presales.py` (the model generator is already broken for accounting tables, so the project's existing "extend a generated table" pattern was used).

`pre.order_advance` holds only the link and a copy of the amount taken at the time; the screens always read the amount from the receipt (the single source of truth, as the gap analysis required).

## Verification

- 13 new backend tests (`tests/test_presales_finance.py`), running the real accounting posting on an in-memory chart of accounts: financers, application lifecycle and its rules, permissions and visibility, advance posted to 2410 with the right journal, advance totals and percent, cheque advance in the cheque register, both-permission requirement, closed deals refused, and the existing "Order advance needs an order" rules still holding.
- All 85 pre-sales and mobile tests pass, and the 5 existing sales and accounting test files pass.
- Live run on TrishulDev, rolled back so nothing was kept: lead -> deal -> financer -> application through disbursement -> duplicate refused -> a cash advance receipt created with the deal link. Receipts afterwards: still 12.
- Frontend: lint (0 warnings in Pre-Sales), TypeScript, production build.

## Things to know

1. **Accounting is not live on TrishulDev** (no bank accounts, no journals), so on that database an advance is recorded as a receipt but no journal is created, exactly as for the 12 existing receipts. The posting to account 2410 is proven by the tests and will happen once accounting is switched on.
2. **Financer money is not entered here.** "Disbursed" records the loan on the deal; the payment itself is entered by accounts as a normal receipt (payment mode "Finance disbursement", which links to a financer on the receipt). Tying that receipt to the application automatically is a later nicety.
3. **No refund flow for an advance yet.** The `Refunded` status of `pre.order_advance` is not used; a bounced or cancelled receipt shows as such on the deal.
4. **Correction to Phase 3:** I found that the deal page's Quotations, Stock and price, and Customer account cards were never filled in: a text edit to load their data silently did not apply, and the build does not catch it. It is fixed now (lint reported the unused code), and the same slip in the new Financers tab was caught and fixed the same way.
5. Committing: the Pre-Sales work, the Phase 3 and 4 migrations and the one `create_receipt` change are all uncommitted in the working tree, together with your own earlier uncommitted edits.
