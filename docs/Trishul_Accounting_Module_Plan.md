# Trishul ERP — Accounting Module Plan (Banking & General Ledger)

Status: draft for review · 2026-11-30

## 1. Goal

Make Trishul the book of record for every group company: chart of accounts, double-entry journals,
banking, GST and TDS, and the financial statements. This replaces the Banking & General Ledger screens
of the old system (Karma ERP).

Two rules shape the design:

- **Every company keeps its own books.** It has its own chart of accounts, financial years, bank
  accounts, GST registrations and tax ledgers. Nothing is ever posted across companies.
- **Every company has its own GST set-up.** A company can hold one GSTIN per state and can be Regular,
  Composition or SEZ. It has its own e-invoice switch and its own input and output tax ledgers. The GST
  *rates* (5 %, 12 %, 18 %, 28 %, cess) are national, so one rate table is shared by all companies.

## 2. Where we are today

| Area | State |
|---|---|
| Sales: invoices, receipts, advances, allocations, customer statement | Built and deployed (`/sal`). GST is split CGST/SGST or IGST by place of supply. |
| Purchases: supplier invoices, payments, credit notes, allocations, supplier statement | Built and deployed (`/pur`). |
| Inventory: GRN batches with cost, stock moves, deliveries | Built. Stock value is known per batch. |
| `acc` schema (23 tables: fiscal year, period, chart of accounts, journal, GL entry, bank, cheque, TDS, e-invoice, e-way bill, budget, cash reconciliation) | Designed and created on RDS. Every table is **empty**, and no code uses them. |
| Companies on RDS | 9 companies. 24 of the 25 active branches belong to TREAD (Trishul Tread Pvt Ltd) and 1 to TRISHUL. No company has a state or a GSTIN on record. |
| Live documents | 0 sales invoices, 0 receipts, 0 supplier invoices, 0 payments. Posting can therefore be added without back-posting any history. |
| Payroll | Not built (only attendance finalisation). |

So the plan is mostly **completing the existing `acc` design and connecting it to the documents we
already have**, plus a small number of schema changes for the multi-company and GST needs.

## 3. Old-system screens → Trishul

| Karma ERP screen | Trishul | Phase |
|---|---|---|
| GL Accounts, GL Account Groups, GL Account Classes | Chart of accounts per company, built from a standard template | 1 |
| Bank Accounts | Bank and cash accounts per company and branch | 1 |
| Currencies, Exchange Rates | Currency master (exists) plus a daily rate table. Needed only for foreign purchases (e.g. Hammelmann imports). | 7 |
| Account Tags | Dimensions on every GL line: branch, brand, cost centre | 1 |
| Payments, Deposits | Bank/cash payment and receipt vouchers to *any* account (expenses and other income), besides supplier payments and customer receipts | 3 |
| Bank Account Transfers | Contra voucher (bank ↔ bank, bank ↔ cash) | 3 |
| Reconcile Bank Account | Statement import + auto-match + manual match | 3 |
| Journal Entry | Manual journal, with approval | 4 |
| Quick Entries | Saved voucher templates (bank charges, rent, electricity) | 4 |
| Budget Entry | Monthly budget per account and cost centre | 4 |
| Revenue / Costs Accruals | Recurring or spread journals | 7 |
| Journal / GL / Bank / Tax Inquiry | Inquiry screens with drill-down to the source document | 5 |
| Trial Balance, Balance Sheet, P&L Drilldown | Statements by company, with branch and brand filters | 5 |
| Banking / GL Reports | Cash book, bank book, day book, ledger, ageing, budget vs actual (PDF/Excel) | 5 |
| Closing GL Transactions | Period lock and year-end close | 8 |
| Revaluation of Currency Accounts | Only if foreign-currency balances are kept | 7 |

New compared with the old screen list: GST returns, e-invoice and e-way bill (6); TDS (6); cheque/PDC
register and branch cash reconciliation (3).

## 4. Design

### 4.1 Company set-up (per company)

- **Financial years and monthly periods.** A locked period refuses postings dated in it.
- **Chart of accounts.** Classes (Asset, Liability, Equity, Income, Expense) and standard Tally-style
  groups (Sundry Debtors, Duties & Taxes, …) are shared. A company may add its own groups. Ledgers
  (`gl_account`) always belong to one company. A new company gets a standard chart copied from a
  template, and accounts can be edited afterwards.
- **GST registrations.** One GSTIN per state, with a registration type (Regular / Composition / SEZ),
  an effective date and an e-invoice flag. Each branch points to the GSTIN it invoices under; this
  column already exists.
- **Default accounts ("posting set-up").** For each company, the account to use for each role: Debtors
  control, Creditors control, Sales, Purchases, Stock, Goods received not invoiced, Cost of goods sold,
  Round-off, Freight, Discount, Customer advances, Supplier advances, Bank charges, TDS payable, TDS
  receivable, Retained earnings.
- **Tax ledgers.** For each company: GST component (CGST, SGST, IGST, Cess) × direction (output, input,
  reverse-charge) → GL account. This replaces the single `output_gl_account_id` and `input_gl_account_id`
  on the shared `gst_rate` row, which cannot differ between companies.
- **Item category accounts (optional).** Sales, purchase, stock and COGS accounts per item category per
  company, for P&L by product line. Where none is set, the company defaults apply.
- **Cost centres.** Per company, by branch and line of business (Machines, Parts, Service).

### 4.2 Posting engine (the core)

One `PostingService` turns a business document into a balanced journal:

- It writes the journal **in the same database transaction as the document**. An invoice and its GL
  entry are saved together or not at all.
- Debits must equal credits, the date must fall in an open period, and the number comes from a
  per-company, per-year series.
- A posted journal is **never edited or deleted**. A cancellation posts a reversal that links back to
  the original.
- Every GL line carries its party (customer, supplier or employee), branch, brand and cost centre, so
  ledgers, ageing and branch/brand P&L all come from the same rows.
- Every journal links back to its source document (`source_document_type` and `source_document_id`), so
  any report can drill down to the document.

What each document posts (perpetual inventory):

| Document | Debit | Credit |
|---|---|---|
| GRN | Stock | Goods received not invoiced (GRNI) |
| Supplier invoice (against a GRN) | GRNI, input GST, freight | Supplier (creditors) |
| Supplier invoice (direct, e.g. an expense) | Expense account, input GST | Supplier |
| Supplier payment | Supplier (+ TDS payable when TDS is deducted) | Bank / cash |
| Supplier credit note / purchase return | Supplier | Stock or GRNI, input GST |
| Delivery | Cost of goods sold | Stock (at batch cost) |
| Sales invoice | Customer (debtors) | Sales, output GST, round-off |
| Direct stock sales invoice | as sales invoice + COGS / Stock | |
| Receipt / order advance | Bank / cash | Customer (advance account until set against an invoice) |
| Stock adjustment / count difference | Stock loss or gain | Stock |
| Stock transfer between branches of one company | (no GL effect, or a branch-to-branch transit account if branch balance sheets are needed) | |
| Invoice cancel | Reversal of the original | |

Because no invoices exist yet, posting can be switched on from day one with no back-dated catch-up.

### 4.3 Banking

- **Bank and cash accounts.** A cash account exists for each branch that handles cash. The account
  number is masked on screen.
- **Vouchers.**
  - Payment: pay any account, with a GST and TDS split.
  - Receipt: other income.
  - Contra: transfer between accounts.
  - Every voucher can carry a cheque.
- **Cheque / PDC register.** Statuses: received, deposited, cleared, bounced. A bounce reverses the
  receipt and can raise a charge.
- **Bank reconciliation.**
  1. Import the bank statement (Excel/CSV, one column map per bank).
  2. Auto-match on amount + reference + date window, then match the rest by hand.
  3. Show the reconciled balance against the statement balance.
- **Branch cash reconciliation.** Daily cash count against system cash receipts, per branch and
  collector. A difference needs a reason and an approval. The table already exists.

### 4.4 GST compliance

- **Tax lines.** On every invoice and credit note, write one `doc_tax_line` per line and component,
  carrying the rate, taxable value, tax and ITC eligibility. GST reports read only from these lines.
- **GSTR-1.** Generated per GSTIN per month as JSON for the portal and as Excel. Sections: B2B, B2C,
  credit/debit notes, HSN summary, document summary.
- **GSTR-3B.** Output tax, ITC, reverse charge and net payable per GSTIN.
- **Input tax credit.**
  1. Keep an ITC register.
  2. Import GSTR-2B and match it with supplier invoices: matched, missing in books, missing in 2B,
     value difference.
- **Reverse charge** on supplier invoices that are subject to it.
- **Composition companies.** They issue a "Bill of Supply" with no GST lines.
- **E-invoice and e-way bill** go through a GST Suvidha Provider (GSP) API:
  - The e-invoice gives an IRN and a signed QR code, which print on the invoice.
  - The e-way bill covers invoices, deliveries and stock transfers above the value limit.
  - Credentials are kept per GSTIN in AWS Secrets Manager. The column for that already exists.

### 4.5 TDS

- **Section master** (194C, 194J, 194Q, 194I…) with rates and thresholds. Each supplier gets a default
  section and PAN type.
- **On a supplier invoice or payment,** TDS is deducted automatically once the threshold is crossed.
  The supplier is paid the net amount and TDS goes to TDS payable.
- **Challan entry** records the deposit, and the TDS payable account is cleared from it.
- **Quarterly 26Q data** is exported as Excel for the return utility.
- **TDS deducted by customers** is recorded on receipts, building a TDS receivable / 26AS match.

### 4.6 Reports (all per company; branch, brand and cost-centre filters; PDF and Excel)

- Journal inquiry and day book.
- GL inquiry: the account ledger with opening balance, running balance and drill-down to the source
  document.
- Cash book and bank book.
- Party ledger and ageing. These replace the current statement queries with GL-based ones.
- Trial balance, profit & loss and balance sheet, each with drill-down group → ledger → entries →
  document.
- Branch-wise and brand-wise P&L.
- Budget vs actual.
- Tax inquiry: GST payable or credit per GSTIN per month.

### 4.7 Controls

- **Permissions `acc.*`:**
  - view reports;
  - post vouchers;
  - approve journals;
  - manage the chart of accounts;
  - lock periods;
  - close the year;
  - GST filing exports;
  - bank reconciliation.
- **Maker-checker:**
  - manual journals and vouchers above a set amount need a second user to approve;
  - the approver cannot be the person who created it.
- **Read-only books.** Posted entries are immutable, and every change is a reversal plus a new posting.
  Audit columns are already on every table.
- **Company scoping.** A user sees only the companies of their branches. Head office and accounts
  roles see all.
- **Period lock.** Once a month's GST return is filed, that month is locked.

## 5. Schema changes (on top of the existing `acc` tables)

| Change | Why |
|---|---|
| `account_group.company_id` NULL (NULL = standard group) | Companies can add their own groups |
| `cost_centre.company_id` | Cost centres are per company |
| `bank_account.company_id` and `branch_id` | Per company/branch filtering (today only via the ledger) |
| `gstin_registration.registration_type`, `effective_from`, `e_invoice_from` | Regular / Composition / SEZ; e-invoice start date |
| New `acc.company_account` (company, role, gl_account) | Default accounts per company |
| New `acc.tax_account` (company, component, direction, gl_account) | GST ledgers per company |
| New `acc.item_category_account` (company, category, sales, purchase, stock, COGS) | Optional product-line P&L |
| New `acc.voucher` + `acc.voucher_line` | Payment / receipt / contra / journal vouchers before posting (draft, approval) |
| New `acc.voucher_template` | Quick entries |
| New `acc.exchange_rate` (phase 7) | Foreign-currency purchases |
| `journal`: unique (company, journal_no); `accounting_period_id` | Numbering and period check |
| Indexes on `gl_entry` (account, date), (customer, date), (supplier, date) | Ledger and ageing speed |
| `supplier.tds_section_id`, `pan_type`; `supplier_invoice.is_reverse_charge` | TDS and reverse charge |
| Company `state_id` and `pan` filled in; GSTINs entered for each company | Data, not schema: required before go-live |

## 6. Phases

| # | Phase | Contents | Size |
|---|---|---|---|
| 1 | Foundations | Fiscal years and periods, chart-of-accounts template + per-company COA screens, GSTIN registrations, default accounts, tax ledgers, cost centres, bank/cash accounts | M |
| 2 | Posting engine | PostingService and journal numbering; auto-posting of sales invoice/cancel, receipt, supplier invoice, payment, credit note, GRN, delivery, stock adjustments; `doc_tax_line` | L |
| 3 | Banking | Payment/receipt/contra vouchers, cheque/PDC register, bank statement import and reconciliation, branch cash reconciliation | M |
| 4 | Manual entries & go-live data | Journal entry with approval, quick entries, budgets, opening balances import (trial balance + open bills per customer/supplier) | M |
| 5 | Reports | Inquiries, day/cash/bank book, ledger, ageing, trial balance, P&L, balance sheet with drill-down, branch/brand P&L, budget vs actual | L |
| 6 | GST & TDS compliance | GSTR-1, GSTR-3B, ITC register, GSTR-2B match, reverse charge, composition bills; e-invoice and e-way bill via GSP; TDS deduction, challans, 26Q | L |
| 7 | Extras | Multi-currency and exchange rates, revaluation, accruals | S–M |
| 8 | Year-end | Period close checklist, year close (P&L → retained earnings, carry-forward of balances), reopen with permission | S |
| — | Payroll posting | When payroll is built: salary journal, PF/ESI/PT/TDS liabilities | later |

Phases 1–2 are the minimum to have real books. With 1–5 the accounts team can stop using the old
system. Phase 6 makes GST filing and e-invoicing come from Trishul.

Mobile: no accounting screens planned. Engineers' collections already come through receipts and will
flow into branch cash reconciliation.

## 7. Go-live approach

1. Enter company details (state, PAN) and GSTINs; link each branch to its GSTIN.
2. Load the chart of accounts per company (template, then adjust to match the old system's ledgers).
3. Choose a cut-over date, ideally the start of a month or of the financial year.
4. Import opening balances from the old system as at the cut-over date: trial balance per company, plus
   open customer and supplier bills (so ageing and allocations continue) and stock value, which must
   equal the inventory batches.
5. Run both systems in parallel for one month; compare trial balances, then switch.

## 8. Decisions needed

1. **Which companies first?** TREAD (24 branches) is the obvious start. Do the other 8 companies need
   accounting in Trishul, and when?
2. **Cut-over date and history:** opening balances only (recommended), or migrate past transactions
   from Karma ERP?
3. **Perpetual inventory** (stock and COGS posted with every GRN and delivery, recommended), or stock
   adjusted in the GL only at month end?
4. **Branch balance sheets:** are branch-wise P&Ls enough (recommended), or does each branch need its
   own balance sheet (requires inter-branch accounts)?
5. **E-invoice / e-way bill provider (GSP):** which one, or the government portal's direct API?
   Which companies are above the e-invoice turnover limit?
6. **Approvals:** which vouchers need maker-checker, and above what amount?
7. **Tally:** does the auditor or CA still need a Tally export, or are Trishul reports enough?
8. **Foreign currency:** are there foreign-currency suppliers or customers (e.g. Hammelmann imports)?
