# Trishul ERP — Pre-Sales Phase 9 Report: closing the gaps against the workflow document

Built and tested locally on `Development`. Nothing is committed, pushed or deployed. Database change applied to **TrishulDev** only (migration `20261209_0074`, applied with `backend/scripts/apply_presales_workflow.py`; do not use `alembic upgrade head`).

## What changed, against your six points

| # | Gap | Now |
|---|---|---|
| 1 | One lead gave one deal | A lead that already became a deal can become **another deal** for the same customer (button *Add another deal* on the lead). The lead page lists all its deals. Each deal keeps its link to the lead. |
| 2 | No "Sent to customer" quotation state | New state **Sent**. *Mark as sent* records when, by whom, how (e-mail, WhatsApp, hand, courier, portal) and to whom. It can be recorded again if the quotation is sent again. A sent quotation that lapses shows Expired like a submitted one. |
| 3 | Customer acceptance had no record | *Accepted* now asks how (e-mail, WhatsApp, phone, signed copy, purchase order, in person), the date, who at the customer, and their PO or letter number. These are kept on the quotation and shown on the quotation page and the deal. A date in the future, or before the quotation was sent, is refused. A revision clears the sent and acceptance records. |
| 4 | No single landing page | New **Pre-Sales dashboard** (first item of the menu and the default page): headline tiles, leads to qualify, follow-ups due, overdue tasks, deals running late, quotations waiting for the customer (with days left), and the month so far. |
| 5 | Task completion % and clickable numbers | Task completion % added to the Input table. Every count on the Performance dashboard (tasks, done, pending, overdue, calls, meetings, leads, qualified, deals, lost, quotations, orders, values, ratings) opens the records behind it, for that person or for the whole team, with a "Showing: …" line and *Show all*. |
| 6 | One machine per deal | A deal has **machine lines** (model, quantity, expected price each). One deal covers one brand, so once the first machine is chosen only models of that brand are offered. If every line has a price and no value was typed, the estimated value is the sum. The deal keeps the first line's model and quantity in its own columns, so reports and alerts that read them are unchanged. Lists show "EX210 +1 more". The stock and price panel shows each machine. |

Also fixed on the way: the lead page had **no button to turn a qualified lead into a deal** (the code for it existed but nothing called it). *Create deal* is back, next to *Add another deal*.

## Database (migration 0074)

- `pre.opportunity_item`: the machine lines. Existing deals each got one line from their model and quantity.
- `sal.quotation`: `sent_at`, `sent_by_user_id`, `sent_via`, `sent_to`, `accepted_on`, `accepted_by_name`, `acceptance_mode`, `customer_reference`, with check constraints on the two lists.

## API

- `POST /sal/quotations/{id}/send` (new); `POST …/accept` now takes the acceptance details (all optional, so older callers still work); quotation detail returns the new fields.
- `GET /pre/quotations/outstanding` (new): quotations of the deals you may see that the customer has not answered.
- Deal update/convert take `items`; deal detail returns `items`; availability returns `lines`; performance rows return `taskCompletionPct`; the drill-down takes `status`.

## Verification

- Backend: new and updated tests for several deals per lead, brand rule, replacing and emptying lines, value from line prices, sent and acceptance records and their rules, outstanding quotations, per-machine stock, completion % and drill status. The pre-sales, sales API, alert and mobile suites pass (about 190 tests).
- Live run on TrishulDev, inside a cleaned-up test: two deals from one lead for one customer, two-line deal, list text "+1 more", line replacement, value from price, stock per line, link, send, outstanding list, acceptance with PO, deal's quotation card, completion % and drill. Everything created was removed and quotation 9 was put back exactly as it was (Submitted, unlinked).
- Frontend: component tests for the dashboard, the performance page (including a click-through), the machine-lines editor and the deal page with two machines; eslint and tsc clean; production build of `erp-web` passes.

## Things to know

1. **Existing callers of deal update** that send only `machineModelId` and `quantity` still work on a deal with one machine. On a deal with several machines they are ignored, and the lines change only through `items`.
2. **A deal cannot mix brands.** Machines of another brand go on a separate deal, which "Add another deal" now allows.
3. **Quotations are still made one per deal action**, from the sales quotation form; the form does not yet prefill its lines from the deal's machines.
4. The sales client was regenerated only for the quotation list, accept and send calls and their models; nothing else in the Sales client changed.
5. Not committed.
