# Pre-Sales – Phase 5 Report (Winning a deal: order, exchange machine, installation)

Date: 2026-12-06. Status: built, tested locally and against TrishulDev. **Not committed, not deployed.**

## What was built

| Step | What happens |
|---|---|
| **Win: make the order** | On a deal with a linked, **accepted** quotation, "Win: make the order" turns that quotation into a draft sales order with the sales module's own conversion (same lines, prices, tax; the quotation becomes Converted). The deal becomes **Won** and points at the order. |
| SOP check | The deal must be at the last SOP stage with its tasks done. A user with the stage-override permission may win it anyway by giving a reason (recorded in the deal history). |
| What moves onto the order | The salesperson; the payment mode (Cash or Financed); the live loan application (best one: disbursed, then sanctioned, submitted, docs pending; rejected ones are not carried); every **booking advance** received for the deal: its receipt now also carries the order number and the order's advance-received is increased by the total, so the existing invoice logic sets it against the bill. |
| Safe to repeat | The quotation conversion saves by itself, so winning is two steps. If the second fails, winning again with the same quotation finishes the deal's side; it never makes a second order. |
| Order card | The won deal shows the order (number, status, total, advance, credit check, PO, delivery date, loan, installation call, exchange machine) with a link to the order in Sales. Approving the order (credit check), reserving stock and delivery continue there. |
| Exchange machine | Record the customer's old machine on the order (make, model, serial, year, hour meter, evaluated and agreed value, Evaluated / Agreed / Received / Cancelled). The agreed value needs an evaluated value first. |
| Hand over to service | One click logs an **Installation** or **PDI** service call for the customer through the service module (source "Sales person", the deal's contact as caller, machine model and order number in the description) and links it to the order. One call per order. Needs the service-call permission. |

New endpoints under `/pre/opportunities/{id}`: `GET order`, `POST convert-to-order`, `PUT exchange-machine`, `POST installation-call`.

## Database

**No change.** Everything needed already existed: `pre.opportunity.won_sales_order_id` and its "a won deal has its order" check (Phase 2), `sal.sales_order.finance_application_id` / `finance_mode` / `service_call_id`, `sal.exchange_machine`, and `sal.receipt.opportunity_id` (Phase 4).

## Verification

- 11 new backend tests (`tests/test_presales_order.py`) that run the real quotation-to-order conversion: order made with its lines and PO; deal Won; salesperson, finance and loan carried; two advances moved and totalled; SOP gaps blocked, override needs permission and reason; unaccepted or unlinked quotation refused; permissions; on-hold deal refused; double win refused with only one order; resume after a half-finished win; cash deal and a rejected loan; exchange machine create and update; installation call created once with the right caller and description.
- All 96 pre-sales and mobile tests pass.
- Live run on TrishulDev, rolled back (nothing kept; orders still 20, receipts 12): lead -> deal -> link a real quotation -> cash advance -> accepted -> win: order BHADRAK/SO/00001 (Rs 21,810.18, advance Rs 5,000 moved onto it), deal Won, receipt now carries the order, exchange machine saved.
- Frontend: TypeScript, lint (0 warnings), production build, and a new component test that renders the deal page with a fake API and checks every card fills (quotations, stock and price, customer account, loan application, advance, history). This test exists because two earlier slips (Phase 3 cards that never loaded) passed the build; it now guards them.

## Things to know

1. **Machine sales still depend on inventory data.** A quotation line must be a stock item to become an order line, and no inventory item is linked to a machine model yet. Until the machines are items in Inventory (and ideally linked to their model), a machine quotation cannot be converted. The Win dialog works as soon as that data exists; nothing in Pre-Sales needs to change.
2. **Won happens when the order is made (as a draft).** If that order is later cancelled in Sales, the deal stays Won and its card shows the order as cancelled. A "reopen deal" action was not built; say if you want it.
3. **Stock reservation is not automatic.** The order is a draft; reserving stock is done from the order or Inventory > Reservations, and the order approval does the credit check, as before.
4. **Installation call has no machine unit yet** (the serial number is only known at delivery); the engineer links the machine on the call, as for any call.
5. The deal update screen replaces all fields, so any other caller of the API must send the contact and machine model as well (the screens do). This is how the earlier phases already worked; it is noted here because it cost a test a contact.
