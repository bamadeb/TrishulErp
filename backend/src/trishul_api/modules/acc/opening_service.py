"""Opening balances at go-live (step 4.2a).

What the books owe and own on the accounting start date, as one Opening journal dated that day:

  * ledger balances  typed (or read from a file) per ledger, bank and cash included; not the debtors / creditors
                     control ledgers (they come from the bills) nor the stock ledgers (they come from inventory);
  * old bills        the old system's unpaid customer invoices and supplier bills (negative = an advance), per
                     party; they post to Debtors / Creditors with the party, and stay open for allocation;
  * Trishul before   sales / purchase documents already in Trishul dated before the start date never posted, so
                     each party's net (invoices - receipts - credit notes; bills - payments - debit notes) is added;
  * stock            Inventory's opening stock (and any other stock moves dated before the start date), per
                     category stock ledger.

Debits must equal credits; a difference posts only when asked, to Opening Balance Difference. Posting sets each
customer's / supplier's opening balance (Sales / Purchases) to the total of their old bills. While the first month
is open the posting can be undone (the journal is reversed) and done again.
"""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict
from trishul_api.db.models import (
    AccountClass,
    AccountGroup,
    Branch,
    Company,
    CompanyAccount,
    CreditNote,
    Customer,
    CustomerAllocation,
    DebitNote,
    FiscalYear,
    GlAccount,
    GlEntry,
    Item,
    ItemCategoryAccount,
    Journal,
    OpeningBalance,
    Receipt,
    SalesInvoice,
    StockMove,
    Supplier,
    SupplierAllocation,
    SupplierInvoice,
    SupplierPayment,
)
from trishul_api.modules.acc import statement_reader as reader
from trishul_api.modules.acc.common import SETUP_MANAGE, now, require_company
from trishul_api.modules.acc.opening_schemas import (
    OpeningAutoRow,
    OpeningBillFileRow,
    OpeningBillIn,
    OpeningBillRow,
    OpeningBillsSave,
    OpeningFile,
    OpeningFileError,
    OpeningLedgerFileRow,
    OpeningLedgerRow,
    OpeningLedgersSave,
    OpeningOptionBranch,
    OpeningOptionLedger,
    OpeningPost,
    OpeningSummary,
    OpeningTotals,
    OpeningUndo,
)
from trishul_api.modules.acc.posting import ZERO, Line, PostingError, PostingService, money

SOURCE = "OPENING"
_NO_TYPED = ("Receivable", "Payable")
_FILE_TYPES = (".xlsx", ".xls", ".csv")


def _bad(field: str, message: str) -> ApiError:
    return ApiError(message, errors={field: [message]})


class OpeningService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ read
    def summary(self, company_id: int) -> OpeningSummary:
        company = require_company(self._db, self._actor, company_id)
        journal = self._posted(company.id)
        built = self._build(company)
        warnings = list(built["warnings"])
        if journal is not None:
            posted_stock = self._posted_stock(company.id, journal.id)
            if posted_stock != built["totals"].stock:
                warnings.append(
                    f"Inventory's opening stock is now {built['totals'].stock}, but {posted_stock} was posted. "
                    "Undo and post again to bring the books in line."
                )
        return OpeningSummary(
            company_id=company.id,
            start_date=company.accounting_start_date,
            status="Posted" if journal else "Draft",
            journal_id=journal.id if journal else None,
            journal_no=journal.journal_no if journal else None,
            posted_at=journal.posted_at if journal else None,
            can_edit=journal is None and self._actor.can(SETUP_MANAGE),
            ledgers=self._ledger_rows(company.id),
            bills=self._bill_rows(company.id),
            automatic=built["automatic"],
            totals=built["totals"],
            warnings=warnings,
            ledger_options=self._ledger_options(company.id),
            branches=[
                OpeningOptionBranch.model_validate(b)
                for b in self._db.execute(
                    select(Branch.id, Branch.code, Branch.name)
                    .where(Branch.company_id == company.id, Branch.is_active)
                    .order_by(Branch.name)
                ).mappings()
            ],
        )

    # ------------------------------------------------------------------ save
    def save_ledgers(self, company_id: int, data: OpeningLedgersSave) -> OpeningSummary:
        company = self._editable(company_id)
        allowed = {o.id for o in self._ledger_options(company.id)}
        seen: set[int] = set()
        for index, line in enumerate(data.lines):
            field = f"lines[{index}]"
            if line.gl_account_id not in allowed:
                raise _bad(
                    f"{field}.glAccountId",
                    "Pick an active ledger of this company (not debtors, creditors or stock: they come from the "
                    "bills and from inventory).",
                )
            if line.gl_account_id in seen:
                raise _bad(f"{field}.glAccountId", "Each ledger once: add the amounts together.")
            seen.add(line.gl_account_id)
            if (money(line.debit) > 0) and (money(line.credit) > 0):
                raise _bad(f"{field}.debit", "A ledger balance is either a debit or a credit.")
        year = self._year(company)
        self._clear(company.id, bills=False)
        for line in data.lines:
            if not money(line.debit) and not money(line.credit):
                continue
            self._db.add(
                OpeningBalance(
                    company_id=company.id,
                    fiscal_year_id=year,
                    gl_account_id=line.gl_account_id,
                    debit=money(line.debit),
                    credit=money(line.credit),
                    remarks=line.remarks,
                    created_at=now(),
                    created_by_user_id=self._actor.id,
                )
            )
        self._db.commit()
        return self.summary(company.id)

    def save_bills(self, company_id: int, data: OpeningBillsSave) -> OpeningSummary:
        company = self._editable(company_id)
        acc = PostingService(self._db, self._actor.id).accounts(company.id)
        try:
            debtors, creditors = acc.role("DEBTORS"), acc.role("CREDITORS")
        except PostingError as exc:
            raise ApiError(str(exc)) from exc
        branches = set(self._db.scalars(select(Branch.id).where(Branch.company_id == company.id)))
        seen: set[tuple[str, int, str]] = set()
        for index, bill in enumerate(data.bills):
            self._check_bill(bill, f"bills[{index}]", branches, seen)
        year = self._year(company)
        self._clear(company.id, bills=True)
        for bill in data.bills:
            amount = money(bill.amount)
            customer = bill.party_type == "Customer"
            owed_to_us = amount if customer else -amount
            self._db.add(
                OpeningBalance(
                    company_id=company.id,
                    fiscal_year_id=year,
                    gl_account_id=debtors if customer else creditors,
                    party_type=bill.party_type,
                    customer_id=bill.party_id if customer else None,
                    supplier_id=None if customer else bill.party_id,
                    branch_id=bill.branch_id,
                    reference_document_no=bill.bill_no.strip(),
                    document_date=bill.bill_date,
                    due_date=bill.due_date,
                    debit=max(owed_to_us, ZERO),
                    credit=max(-owed_to_us, ZERO),
                    remarks=bill.remarks,
                    created_at=now(),
                    created_by_user_id=self._actor.id,
                )
            )
        self._db.commit()
        return self.summary(company.id)

    # ------------------------------------------------------------------ post / undo
    def post(self, company_id: int, data: OpeningPost) -> OpeningSummary:
        company = self._editable(company_id)
        if company.accounting_start_date is None:
            raise ApiError("Set the accounting start date first (Accounts > Go live): the opening is dated that day.")
        built = self._build(company)
        lines: list[Line] = built["lines"]
        totals: OpeningTotals = built["totals"]
        if not lines:
            raise ApiError("There is nothing to post: enter ledger balances, old bills or opening stock first.")
        if totals.difference:
            if not data.difference_to_ledger:
                raise ApiError(
                    f"Debits ({totals.debit}) and credits ({totals.credit}) differ by {abs(totals.difference)}. "
                    "Correct the balances, or tick to put the difference to Opening Balance Difference.",
                    errors={"differenceToLedger": ["Does not balance."]},
                )
            acc = PostingService(self._db, self._actor.id).accounts(company.id)
            try:
                ledger = acc.role("OPENING_DIFFERENCE")
            except PostingError as exc:
                raise ApiError(str(exc)) from exc
            diff = totals.difference
            lines.append(Line.cr(ledger, diff) if diff > 0 else Line.dr(ledger, -diff))
        start = company.accounting_start_date
        year = self._year(company)
        posting = PostingService(self._db, self._actor.id)
        journal = posting.post(
            company_id=company.id,
            journal_date=start,
            journal_type="Opening",
            source_type=SOURCE,
            source_id=company.id,
            narration=f"Opening balances of {company.code} as at {start:%d %b %Y}",
            lines=lines,
        )
        if journal is None:
            raise ApiError("There is nothing to post: every balance is zero.")
        rows = self._rows(company.id)
        for row in rows:
            row.journal_id = journal.id
            row.fiscal_year_id = year
            row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._db.flush()
        self._sync_parties(rows, start)
        self._db.commit()
        return self.summary(company.id)

    def undo(self, company_id: int, data: OpeningUndo) -> OpeningSummary:
        company = require_company(self._db, self._actor, company_id)
        journal = self._posted(company.id)
        if journal is None:
            raise Conflict("The opening balances are not posted.")
        rows = self._rows(company.id)
        ids = [r.id for r in rows]
        if ids and (
            self._db.scalar(
                select(func.count()).where(CustomerAllocation.opening_balance_id.in_(ids), CustomerAllocation.is_active)
            )
            or self._db.scalar(
                select(func.count()).where(SupplierAllocation.opening_balance_id.in_(ids), SupplierAllocation.is_active)
            )
        ):
            raise Conflict("Receipts or payments are already set against old bills; reverse those allocations first.")
        PostingService(self._db, self._actor.id).reverse(
            source_type=SOURCE,
            source_id=company.id,
            on=journal.journal_date,
            narration=f"Opening balances undone: {data.reason}",
        )
        for row in rows:
            row.journal_id = None
            row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._db.flush()
        self._sync_parties(rows, None)
        self._db.commit()
        return self.summary(company.id)

    # ------------------------------------------------------------------ file
    def read_file(self, company_id: int, file_name: str, raw: bytes) -> OpeningFile:
        company = require_company(self._db, self._actor, company_id)
        extension = "." + file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
        if extension not in _FILE_TYPES:
            raise ApiError("Upload the opening balances as Excel (.xlsx, .xls) or CSV (.csv).")
        if not raw:
            raise ApiError("The file is empty.")
        if len(raw) > reader.MAX_BYTES:
            raise ApiError("The file must be 10 MB or smaller.")
        grid = reader.read_grid(extension, raw)
        for number, cells in enumerate(grid[:15]):
            labels = [reader.norm(c) for c in cells]
            if "partycode" in labels:
                return self._read_bills(company, grid, number, labels)
            if "code" in labels or "ledgercode" in labels:
                return self._read_ledgers(company, grid, number, labels)
        raise ApiError(
            "No heading row found: ledger balances need a 'Code' column, old bills a 'Party code' column "
            "(download the template)."
        )

    def _read_ledgers(self, company: Company, grid: list[list[Any]], header: int, labels: list[str]) -> OpeningFile:
        col = {name: labels.index(name) for name in labels if name}
        code_at = col.get("code", col.get("ledgercode"))
        assert code_at is not None
        options = {o.account_code.upper(): o for o in self._ledger_options(company.id)}
        known = {
            g.account_code.upper(): g.account_type
            for g in self._db.scalars(select(GlAccount).where(GlAccount.company_id == company.id))
        }
        rows: list[OpeningLedgerFileRow] = []
        errors: list[OpeningFileError] = []
        nets: dict[int, Decimal] = {}
        notes: dict[int, str | None] = {}
        for number, cells in enumerate(grid[header + 1 :], start=header + 2):
            code = reader.text(_cell(cells, code_at))
            if not code:
                continue
            option = options.get(code.upper())
            if option is None:
                errors.append(
                    OpeningFileError(
                        row=number,
                        message=f"Ledger {code}: "
                        + (
                            "debtors / creditors / stock come from the bills and from inventory."
                            if code.upper() in known
                            else "no such active ledger in this company."
                        ),
                    )
                )
                continue
            try:
                debit = reader.to_amount(_cell(cells, col.get("debit"))) or ZERO
                credit = reader.to_amount(_cell(cells, col.get("credit"))) or ZERO
            except ValueError as exc:
                errors.append(OpeningFileError(row=number, message=str(exc)))
                continue
            # A negative debit is a credit and the other way round; repeated codes add up.
            nets[option.id] = nets.get(option.id, ZERO) + money(debit) - money(credit)
            notes.setdefault(option.id, reader.text(_cell(cells, col.get("remarks"))))
        by_id = {o.id: o for o in options.values()}
        for ledger_id, net in nets.items():
            if not net:
                continue
            option, remarks = by_id[ledger_id], notes.get(ledger_id)
            rows.append(
                OpeningLedgerFileRow(
                    gl_account_id=ledger_id,
                    account_code=option.account_code,
                    account_name=option.account_name,
                    debit=max(net, ZERO),
                    credit=max(-net, ZERO),
                    remarks=remarks[:200] if remarks else None,
                )
            )
        return OpeningFile(ledgers=rows, bills=[], errors=errors)

    def _read_bills(self, company: Company, grid: list[list[Any]], header: int, labels: list[str]) -> OpeningFile:
        col = {name: labels.index(name) for name in labels if name}
        customers = {
            (c.code or "").upper(): c for c in self._db.scalars(select(Customer).where(Customer.is_active)) if c.code
        }
        suppliers = {
            (s.code or "").upper(): s for s in self._db.scalars(select(Supplier).where(Supplier.is_active)) if s.code
        }
        branches = {
            b.code.upper(): b.id for b in self._db.scalars(select(Branch).where(Branch.company_id == company.id))
        }
        rows: list[OpeningBillFileRow] = []
        errors: list[OpeningFileError] = []
        for number, cells in enumerate(grid[header + 1 :], start=header + 2):
            code = reader.text(_cell(cells, col.get("partycode")))
            bill_no = reader.text(_cell(cells, col.get("billno")))
            if not code and not bill_no:
                continue
            kind = (reader.text(_cell(cells, col.get("partytype"))) or "").strip().lower()
            party_type = "Customer" if kind.startswith("c") else "Supplier" if kind.startswith("s") else None
            if party_type is None:
                errors.append(OpeningFileError(row=number, message="Party type must be Customer or Supplier."))
                continue
            party = (customers if party_type == "Customer" else suppliers).get((code or "").upper())
            if party is None:
                errors.append(OpeningFileError(row=number, message=f"No active {party_type.lower()} with code {code}."))
                continue
            if not bill_no:
                errors.append(OpeningFileError(row=number, message="Bill no is missing."))
                continue
            bill_date = reader.to_date(_cell(cells, col.get("billdate")))
            if bill_date is None:
                errors.append(OpeningFileError(row=number, message="Bill date is missing or not a date."))
                continue
            due = reader.to_date(_cell(cells, col.get("duedate")))
            try:
                amount = reader.to_amount(_cell(cells, col.get("amount")))
            except ValueError as exc:
                errors.append(OpeningFileError(row=number, message=str(exc)))
                continue
            if not amount:
                errors.append(OpeningFileError(row=number, message="Amount is missing or zero."))
                continue
            branch_code = reader.text(_cell(cells, col.get("branchcode")))
            branch_id = branches.get(branch_code.upper()) if branch_code else None
            if branch_code and branch_id is None:
                errors.append(OpeningFileError(row=number, message=f"No branch {branch_code} in {company.code}."))
                continue
            remarks = reader.text(_cell(cells, col.get("remarks")))
            rows.append(
                OpeningBillFileRow(
                    party_type=party_type,
                    party_id=party.id,
                    party_code=party.code,
                    party_name=party.name,
                    branch_id=branch_id,
                    bill_no=bill_no[:40],
                    bill_date=bill_date,
                    due_date=due,
                    amount=money(amount),
                    remarks=remarks[:200] if remarks else None,
                )
            )
        return OpeningFile(ledgers=[], bills=rows, errors=errors)

    # ------------------------------------------------------------------ building the journal
    def _build(self, company: Company) -> dict[str, Any]:
        """The journal lines, the automatic rows and the totals, from what is saved now."""
        acc = PostingService(self._db, self._actor.id).accounts(company.id)
        warnings: list[str] = []
        start = company.accounting_start_date
        if start is None:
            warnings.append(
                "No accounting start date yet: Trishul documents before it cannot be counted, and posting needs it "
                "(Accounts > Go live)."
            )
        lines: list[Line] = []
        ledgers_dr = ledgers_cr = ZERO
        for row in self._rows(company.id, bills=False):
            ledgers_dr += money(row.debit)
            ledgers_cr += money(row.credit)
            lines.append(Line(row.gl_account_id, debit=money(row.debit), credit=money(row.credit)))

        automatic: list[OpeningAutoRow] = []
        roles = self._roles(company.id)
        # Customers / suppliers: old bills per (party, branch), plus the Trishul net before the start date.
        owed: dict[tuple[str, int, int | None], Decimal] = defaultdict(lambda: ZERO)
        for row in self._rows(company.id, ledgers=False):
            if row.customer_id:
                owed[("Customer", row.customer_id, row.branch_id)] += money(row.debit) - money(row.credit)
            elif row.supplier_id:
                owed[("Supplier", row.supplier_id, row.branch_id)] += money(row.credit) - money(row.debit)
        if start is not None:
            for kind, party_id, name, amount, detail in self._trishul_before(company.id, start):
                owed[(kind, party_id, None)] += amount
                role = "DEBTORS" if kind == "Customer" else "CREDITORS"
                control = roles.get(role)
                if control is not None:
                    automatic.append(
                        OpeningAutoRow(
                            kind=kind,
                            party_id=party_id,
                            name=name,
                            gl_account_id=control[0],
                            account_code=control[1],
                            amount=amount,
                            detail=detail,
                        )
                    )
        debtors = creditors = ZERO
        for (kind, party_id, branch_id), amount in owed.items():
            if not amount:
                continue
            party = {"customer_id": party_id} if kind == "Customer" else {"supplier_id": party_id}
            role = "DEBTORS" if kind == "Customer" else "CREDITORS"
            if role not in roles:
                warnings.append(f"The {role.lower()} ledger is not set (Accounts > Posting set-up).")
                continue
            ledger = roles[role][0]
            if kind == "Customer":
                debtors += amount
                lines.append((Line.dr if amount > 0 else Line.cr)(ledger, abs(amount), branch_id=branch_id, **party))
            else:
                creditors += amount
                lines.append((Line.cr if amount > 0 else Line.dr)(ledger, abs(amount), branch_id=branch_id, **party))
        # Stock: inventory's opening stock and anything else that moved before the start date, per stock ledger.
        stock = ZERO
        names = {
            g.id: (g.account_code, g.account_name)
            for g in self._db.scalars(select(GlAccount).where(GlAccount.company_id == company.id))
        }
        by_ledger: dict[int, Decimal] = defaultdict(lambda: ZERO)
        try:
            for category_id, value in self._stock_before(company.id, start):
                by_ledger[acc.for_category(category_id, "stock", "STOCK")] += money(value or ZERO)
        except PostingError as exc:
            warnings.append(str(exc))
        for ledger, value in by_ledger.items():
            if not value:
                continue
            stock += value
            lines.append(Line.dr(ledger, value) if value > 0 else Line.cr(ledger, -value))
            code, name = names.get(ledger, ("", ""))
            automatic.append(
                OpeningAutoRow(
                    kind="Stock",
                    party_id=None,
                    name=name,
                    gl_account_id=ledger,
                    account_code=code,
                    amount=value,
                    detail="Inventory opening stock"
                    + (f" and stock moves before {start:%d %b %Y}" if start else "")
                    + " (Inventory > Opening stock)",
                )
            )
        debit = sum((money(x.debit) for x in lines), ZERO)
        credit = sum((money(x.credit) for x in lines), ZERO)
        totals = OpeningTotals(
            ledgers_debit=ledgers_dr,
            ledgers_credit=ledgers_cr,
            debtors=debtors,
            creditors=creditors,
            stock=stock,
            debit=debit,
            credit=credit,
            difference=debit - credit,
        )
        return {"lines": lines, "automatic": automatic, "totals": totals, "warnings": warnings}

    def _trishul_before(self, company_id: int, start: date) -> list[tuple[str, int, str, Decimal, str]]:
        """(kind, party id, name, amount owed, detail) for each customer / supplier with Trishul documents of this
        company dated before the start date (they never posted)."""
        customer: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
        for party, total in self._db.execute(
            select(SalesInvoice.customer_id, func.sum(SalesInvoice.total))
            .where(
                SalesInvoice.company_id == company_id,
                SalesInvoice.invoice_date < start,
                SalesInvoice.status.not_in(("Cancelled", "Draft")),
            )
            .group_by(SalesInvoice.customer_id)
        ).all():
            customer[party][0] += money(total or ZERO)
        for party, total in self._db.execute(
            select(Receipt.customer_id, func.sum(Receipt.amount))
            .join(Branch, Branch.id == Receipt.branch_id)
            .where(Branch.company_id == company_id, Receipt.receipt_date < start, Receipt.status == "Posted")
            .group_by(Receipt.customer_id)
        ).all():
            customer[party][1] += money(total or ZERO)
        for party, total in self._db.execute(
            select(CreditNote.customer_id, func.sum(CreditNote.total))
            .join(SalesInvoice, SalesInvoice.id == CreditNote.sales_invoice_id)
            .where(SalesInvoice.company_id == company_id, CreditNote.note_date < start, CreditNote.status == "Posted")
            .group_by(CreditNote.customer_id)
        ).all():
            customer[party][2] += money(total or ZERO)
        supplier: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
        for party, total in self._db.execute(
            select(SupplierInvoice.supplier_id, func.sum(SupplierInvoice.total))
            .join(Branch, Branch.id == SupplierInvoice.branch_id)
            .where(
                Branch.company_id == company_id,
                SupplierInvoice.supplier_invoice_date < start,
                SupplierInvoice.status != "Cancelled",
            )
            .group_by(SupplierInvoice.supplier_id)
        ).all():
            supplier[party][0] += money(total or ZERO)
        for party, total in self._db.execute(
            select(SupplierPayment.supplier_id, func.sum(SupplierPayment.amount))
            .join(Branch, Branch.id == SupplierPayment.branch_id)
            .where(
                Branch.company_id == company_id,
                SupplierPayment.payment_date < start,
                SupplierPayment.status == "Posted",
            )
            .group_by(SupplierPayment.supplier_id)
        ).all():
            supplier[party][1] += money(total or ZERO)
        for party, total in self._db.execute(
            select(DebitNote.supplier_id, func.sum(DebitNote.total))
            .join(Branch, Branch.id == DebitNote.branch_id)
            .where(Branch.company_id == company_id, DebitNote.note_date < start, DebitNote.status == "Posted")
            .group_by(DebitNote.supplier_id)
        ).all():
            supplier[party][2] += money(total or ZERO)
        names_c = dict(
            self._db.execute(select(Customer.id, Customer.name).where(Customer.id.in_(list(customer) or [0]))).all()
        )
        names_s = dict(
            self._db.execute(select(Supplier.id, Supplier.name).where(Supplier.id.in_(list(supplier) or [0]))).all()
        )
        out: list[tuple[str, int, str, Decimal, str]] = []
        for party_id, (invoiced, received, credited) in sorted(customer.items()):
            net = invoiced - received - credited
            if net:
                detail = f"Trishul before the start date: invoices {invoiced}, receipts {received}"
                out.append(
                    ("Customer", party_id, names_c.get(party_id, "?"), net,
                     detail + (f", credit notes {credited}" if credited else ""))
                )  # fmt: skip
        for party_id, (billed, paid, noted) in sorted(supplier.items()):
            net = billed - paid - noted
            if net:
                detail = f"Trishul before the start date: bills {billed}, payments {paid}"
                out.append(
                    ("Supplier", party_id, names_s.get(party_id, "?"), net,
                     detail + (f", debit notes {noted}" if noted else ""))
                )  # fmt: skip
        return out

    def _stock_before(self, company_id: int, start: date | None) -> list[tuple[int, Decimal]]:
        moved_before = StockMove.source_document_type == "OPENING"
        if start is not None:
            moved_before = or_(moved_before, StockMove.move_at < datetime(start.year, start.month, start.day))
        return [
            (category, money(value or ZERO))
            for category, value in self._db.execute(
                select(Item.category_id, func.sum(StockMove.value))
                .join(Item, Item.id == StockMove.item_id)
                .where(StockMove.company_id == company_id, moved_before)
                .group_by(Item.category_id)
            ).all()
        ]

    def _posted_stock(self, company_id: int, journal_id: int) -> Decimal:
        stock_ledgers = self._stock_ledgers(company_id)
        value = self._db.scalar(
            select(func.coalesce(func.sum(GlEntry.debit - GlEntry.credit), 0)).where(
                GlEntry.journal_id == journal_id, GlEntry.gl_account_id.in_(stock_ledgers or {0})
            )
        )
        return money(value or ZERO)

    # ------------------------------------------------------------------ party balances in Sales / Purchases
    def _sync_parties(self, rows: list[OpeningBalance], start: date | None) -> None:
        """Each customer's / supplier's opening balance = the total of their posted old bills (all companies)."""
        customers = {r.customer_id for r in rows if r.customer_id}
        suppliers = {r.supplier_id for r in rows if r.supplier_id}
        stamp = now()
        for customer_id in customers:
            customer = self._db.get(Customer, customer_id)
            if customer is None:
                continue
            total = self._db.scalar(
                select(func.coalesce(func.sum(OpeningBalance.debit - OpeningBalance.credit), 0)).where(
                    OpeningBalance.customer_id == customer_id,
                    OpeningBalance.is_active,
                    OpeningBalance.journal_id.is_not(None),
                )
            )
            customer.opening_balance = money(total or ZERO)
            customer.opening_balance_date = start if total else None
            customer.updated_at, customer.updated_by_user_id = stamp, self._actor.id
        for supplier_id in suppliers:
            supplier = self._db.get(Supplier, supplier_id)
            if supplier is None:
                continue
            total = self._db.scalar(
                select(func.coalesce(func.sum(OpeningBalance.credit - OpeningBalance.debit), 0)).where(
                    OpeningBalance.supplier_id == supplier_id,
                    OpeningBalance.is_active,
                    OpeningBalance.journal_id.is_not(None),
                )
            )
            supplier.opening_balance = money(total or ZERO)
            supplier.opening_balance_date = start if total else None
            supplier.updated_at, supplier.updated_by_user_id = stamp, self._actor.id
        self._db.flush()

    # ------------------------------------------------------------------ helpers
    def _editable(self, company_id: int) -> Company:
        company = require_company(self._db, self._actor, company_id)
        if self._posted(company.id) is not None:
            raise Conflict("The opening balances are posted: undo the posting to change them.")
        return company

    def _posted(self, company_id: int) -> Journal | None:
        return self._db.scalar(
            select(Journal).where(
                Journal.source_document_type == SOURCE,
                Journal.source_document_id == company_id,
                Journal.status == "Posted",
                Journal.reversed_journal_id.is_(None),
            )
        )

    def _rows(self, company_id: int, *, bills: bool = True, ledgers: bool = True) -> list[OpeningBalance]:
        statement = select(OpeningBalance).where(OpeningBalance.company_id == company_id, OpeningBalance.is_active)
        if not bills:
            statement = statement.where(OpeningBalance.party_type.is_(None))
        if not ledgers:
            statement = statement.where(OpeningBalance.party_type.is_not(None))
        return list(self._db.scalars(statement.order_by(OpeningBalance.id)).all())

    def _clear(self, company_id: int, *, bills: bool) -> None:
        for row in self._rows(company_id, bills=bills, ledgers=not bills):
            self._db.delete(row)
        self._db.flush()

    def _year(self, company: Company) -> int:
        on = company.accounting_start_date
        statement = select(FiscalYear.id).where(FiscalYear.company_id == company.id, FiscalYear.is_active)
        if on is not None:
            year = self._db.scalar(statement.where(FiscalYear.start_date <= on, FiscalYear.end_date >= on))
            if year is None:
                raise ApiError(f"No financial year covers the start date {on:%d %b %Y}. Add it first.")
            return int(year)
        year = self._db.scalar(statement.order_by(FiscalYear.start_date.desc()))
        if year is None:
            raise ApiError("Add the company's financial year first (Accounts > Financial years).")
        return int(year)

    def _roles(self, company_id: int) -> dict[str, tuple[int, str]]:
        return {
            role: (ledger_id, code)
            for role, ledger_id, code in self._db.execute(
                select(CompanyAccount.account_role, GlAccount.id, GlAccount.account_code)
                .join(GlAccount, GlAccount.id == CompanyAccount.gl_account_id)
                .where(CompanyAccount.company_id == company_id, CompanyAccount.is_active)
            ).all()
        }

    def _stock_ledgers(self, company_id: int) -> set[int]:
        ledgers = {
            ledger_id
            for ledger_id in self._db.scalars(
                select(ItemCategoryAccount.stock_gl_account_id).where(
                    ItemCategoryAccount.company_id == company_id, ItemCategoryAccount.is_active
                )
            )
            if ledger_id
        }
        stock = self._roles(company_id).get("STOCK")
        if stock:
            ledgers.add(stock[0])
        return ledgers

    def _ledger_options(self, company_id: int) -> list[OpeningOptionLedger]:
        stock = self._stock_ledgers(company_id)
        rows = (
            self._db.execute(
                select(
                    GlAccount.id,
                    GlAccount.account_code,
                    GlAccount.account_name,
                    GlAccount.account_type,
                    AccountClass.class_type,
                )
                .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
                .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
                .where(
                    GlAccount.company_id == company_id,
                    GlAccount.is_active,
                    GlAccount.account_type.not_in(_NO_TYPED),
                )
                .order_by(GlAccount.account_code)
            )
            .mappings()
            .all()
        )
        return [OpeningOptionLedger.model_validate(r) for r in rows if r["id"] not in stock]

    def _ledger_rows(self, company_id: int) -> list[OpeningLedgerRow]:
        rows = (
            self._db.execute(
                select(
                    OpeningBalance.id,
                    OpeningBalance.gl_account_id,
                    GlAccount.account_code,
                    GlAccount.account_name,
                    AccountClass.class_type,
                    OpeningBalance.debit,
                    OpeningBalance.credit,
                    OpeningBalance.remarks,
                )
                .join(GlAccount, GlAccount.id == OpeningBalance.gl_account_id)
                .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
                .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
                .where(
                    OpeningBalance.company_id == company_id,
                    OpeningBalance.is_active,
                    OpeningBalance.party_type.is_(None),
                )
                .order_by(GlAccount.account_code)
            )
            .mappings()
            .all()
        )
        return [OpeningLedgerRow.model_validate(r) for r in rows]

    def _bill_rows(self, company_id: int) -> list[OpeningBillRow]:
        settled_c = (
            select(func.coalesce(func.sum(CustomerAllocation.amount), 0))
            .where(CustomerAllocation.opening_balance_id == OpeningBalance.id, CustomerAllocation.is_active)
            .scalar_subquery()
        )
        settled_s = (
            select(func.coalesce(func.sum(SupplierAllocation.amount), 0))
            .where(SupplierAllocation.opening_balance_id == OpeningBalance.id, SupplierAllocation.is_active)
            .scalar_subquery()
        )
        rows = self._db.execute(
            select(
                OpeningBalance,
                Customer.code.label("c_code"),
                Customer.name.label("c_name"),
                Supplier.code.label("s_code"),
                Supplier.name.label("s_name"),
                Branch.name.label("branch_name"),
                settled_c.label("settled_c"),
                settled_s.label("settled_s"),
            )
            .outerjoin(Customer, Customer.id == OpeningBalance.customer_id)
            .outerjoin(Supplier, Supplier.id == OpeningBalance.supplier_id)
            .outerjoin(Branch, Branch.id == OpeningBalance.branch_id)
            .where(
                OpeningBalance.company_id == company_id,
                OpeningBalance.is_active,
                OpeningBalance.party_type.is_not(None),
            )
            .order_by(OpeningBalance.party_type, OpeningBalance.document_date, OpeningBalance.id)
        ).all()
        out = []
        for row in rows:
            b: OpeningBalance = row[0]
            customer = b.party_type == "Customer"
            amount = money(b.debit) - money(b.credit)
            out.append(
                OpeningBillRow(
                    id=b.id,
                    party_type="Customer" if customer else "Supplier",
                    party_id=(b.customer_id if customer else b.supplier_id) or 0,
                    party_code=row.c_code if customer else row.s_code,
                    party_name=(row.c_name if customer else row.s_name) or "?",
                    branch_id=b.branch_id,
                    branch_name=row.branch_name,
                    bill_no=b.reference_document_no or "",
                    bill_date=b.document_date,
                    due_date=b.due_date,
                    amount=amount if customer else -amount,
                    settled=money(row.settled_c if customer else row.settled_s),
                    remarks=b.remarks,
                )
            )
        return out

    def _check_bill(self, bill: OpeningBillIn, field: str, branches: set[int], seen: set[tuple[str, int, str]]) -> None:
        model: Any = Customer if bill.party_type == "Customer" else Supplier
        party = self._db.get(model, bill.party_id)
        if party is None or not party.is_active:
            raise _bad(f"{field}.partyId", f"Pick an active {bill.party_type.lower()}.")
        if bill.branch_id is not None and bill.branch_id not in branches:
            raise _bad(f"{field}.branchId", "Pick a branch of this company.")
        if not money(bill.amount):
            raise _bad(f"{field}.amount", "Enter the amount still owed.")
        if bill.due_date is not None and bill.due_date < bill.bill_date:
            raise _bad(f"{field}.dueDate", "The due date is before the bill date.")
        key = (bill.party_type, bill.party_id, bill.bill_no.strip().upper())
        if key in seen:
            raise _bad(f"{field}.billNo", f"Bill {bill.bill_no} of {party.name} is there twice.")
        seen.add(key)


def has_posted_bills(db: Session, *, customer_id: int | None = None, supplier_id: int | None = None) -> bool:
    """The party has old bills in posted opening balances: their opening balance in Sales / Purchases is set
    from those bills, not typed."""
    party = (
        OpeningBalance.customer_id == customer_id
        if customer_id is not None
        else OpeningBalance.supplier_id == supplier_id
    )
    return bool(
        db.scalar(select(func.count()).where(party, OpeningBalance.is_active, OpeningBalance.journal_id.is_not(None)))
    )


def _cell(cells: list[Any], index: int | None) -> Any:
    if index is None or index >= len(cells):
        return None
    return cells[index]


# ---------------------------------------------------------------------- old bills in Sales / Purchases allocations
def old_bill_settled(db: Session, opening_balance_id: int, *, customer: bool) -> Decimal:
    model: Any = CustomerAllocation if customer else SupplierAllocation
    value = db.scalar(
        select(func.coalesce(func.sum(model.amount), 0)).where(
            model.opening_balance_id == opening_balance_id, model.is_active
        )
    )
    return money(value or ZERO)


def open_old_bills(
    db: Session, *, customer_id: int | None = None, supplier_id: int | None = None
) -> list[tuple[OpeningBalance, str, str | None, Decimal, Decimal]]:
    """Posted old bills of a customer (owed to us) or supplier (owed by us) with something still open:
    (row, company code, branch name, amount, settled)."""
    customer = customer_id is not None
    model: Any = CustomerAllocation if customer else SupplierAllocation
    settled = (
        select(func.coalesce(func.sum(model.amount), 0))
        .where(model.opening_balance_id == OpeningBalance.id, model.is_active)
        .correlate(OpeningBalance)
        .scalar_subquery()
    )
    statement = (
        select(OpeningBalance, Company.code, Branch.name, settled)
        .join(Company, Company.id == OpeningBalance.company_id)
        .outerjoin(Branch, Branch.id == OpeningBalance.branch_id)
        .where(OpeningBalance.is_active, OpeningBalance.journal_id.is_not(None))
        .order_by(OpeningBalance.due_date, OpeningBalance.document_date, OpeningBalance.id)
    )
    if customer:
        statement = statement.where(OpeningBalance.customer_id == customer_id, OpeningBalance.debit > 0)
    else:
        statement = statement.where(OpeningBalance.supplier_id == supplier_id, OpeningBalance.credit > 0)
    out = []
    for row, company, branch, done in db.execute(statement).all():
        amount = money(row.debit if customer else row.credit)
        done = money(done or ZERO)
        if amount - done > 0:
            out.append((row, company, branch, amount, done))
    return out


def old_bill_for_allocation(
    db: Session,
    opening_balance_id: int,
    *,
    customer_id: int | None = None,
    supplier_id: int | None = None,
    company_id: int,
    field: str,
) -> tuple[OpeningBalance, Decimal]:
    """The old bill a receipt / payment of `company_id` is set against, and what is still open on it."""
    row = db.get(OpeningBalance, opening_balance_id)
    customer = customer_id is not None
    ok = (
        row is not None
        and row.is_active
        and row.journal_id is not None
        and row.company_id == company_id
        and (row.customer_id == customer_id if customer else row.supplier_id == supplier_id)
        and money(row.debit if customer else row.credit) > 0
    )
    if not ok or row is None:
        raise _bad(field, f"That is not an open old bill of this {'customer' if customer else 'supplier'} "
                          "in this company.")  # fmt: skip
    amount = money(row.debit if customer else row.credit)
    return row, amount - old_bill_settled(db, row.id, customer=customer)
