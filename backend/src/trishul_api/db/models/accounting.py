# Hand-written until the model generator is re-run. Keep these columns in step with
# migration 0059_acc_foundations.

"""Accounting set-up per company: the ledger used for each posting role, each GST component and each item category."""

import datetime as dt
from decimal import Decimal
from typing import Literal, get_args

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from trishul_api.db.models.base import Audited, Base

_SCHEMA = {"schema": "acc"}

# The ledger a company uses for each kind of posting. Same list as CK_acc_company_account_account_role.
AccountRole = Literal[
    "DEBTORS",
    "CREDITORS",
    "SALES",
    "SERVICE_INCOME",
    "OTHER_CHARGES_INCOME",
    "PURCHASES",
    "FREIGHT_INWARD",
    "STOCK",
    "GRNI",
    "COGS",
    "STOCK_ADJUSTMENT",
    "ROUND_OFF",
    "DISCOUNT",
    "CUSTOMER_ADVANCE",
    "SUPPLIER_ADVANCE",
    "BANK_CHARGES",
    "TDS_PAYABLE",
    "TDS_RECEIVABLE",
    "RETAINED_EARNINGS",
    "OPENING_DIFFERENCE",
    "CASH_DIFFERENCE",
]
ACCOUNT_ROLES: tuple[str, ...] = get_args(AccountRole)

TaxAccountComponent = Literal["CGST", "SGST", "IGST", "Cess"]
TaxAccountDirection = Literal["Output", "Input", "Reverse charge"]


class _Standard:
    """created/updated/is_active/row_version, as on every Trishul table."""

    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, object]:
        return {"version_id_col": cls.__table__.c.row_version, "version_id_generator": False}  # type: ignore[attr-defined]


class CompanyAccount(Audited, _Standard, Base):
    """The ledger a company posts to for one posting role (debtors, sales, GRNI ...)."""

    __tablename__ = "company_account"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    account_role: Mapped[AccountRole] = mapped_column(sa.NVARCHAR(30), doc="Posting role")
    gl_account_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"), doc="Ledger")


class TaxAccount(Audited, _Standard, Base):
    """The ledger a company posts one GST component to, for output tax, input credit or reverse charge."""

    __tablename__ = "tax_account"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    tax_component: Mapped[TaxAccountComponent] = mapped_column(sa.NVARCHAR(10), doc="GST component")
    direction: Mapped[TaxAccountDirection] = mapped_column(sa.NVARCHAR(20), doc="Output, input or reverse charge")
    gl_account_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"), doc="Ledger")


class ItemCategoryAccount(Audited, _Standard, Base):
    """Optional ledgers for one item category in one company; an empty one falls back to the company default."""

    __tablename__ = "item_category_account"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    item_category_id: Mapped[int] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("core.item_category.id"), doc="Item category"
    )
    sales_gl_account_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"), doc="Sales ledger"
    )
    purchase_gl_account_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"), doc="Purchase ledger"
    )
    stock_gl_account_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"), doc="Stock ledger"
    )
    cogs_gl_account_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"), doc="Cost of goods sold ledger"
    )


VoucherVoucherType = Literal["Payment", "Receipt", "Contra", "Journal"]
VoucherLineEntrySide = Literal["Dr", "Cr"]
VoucherStatus = Literal["Pending approval", "Posted", "Rejected", "Cancelled"]


class Voucher(Audited, _Standard, Base):
    """A payment, receipt, contra or journal voucher (migrations 0064_acc_vouchers, 0079_acc_journal_vouchers)."""

    __tablename__ = "voucher"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"), doc="Branch")
    voucher_type: Mapped[VoucherVoucherType] = mapped_column(sa.NVARCHAR(20), doc="Payment, Receipt or Contra")
    voucher_no: Mapped[str] = mapped_column(sa.NVARCHAR(30), doc="Number")
    voucher_date: Mapped[dt.date] = mapped_column(sa.Date(), doc="Date")
    bank_account_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("acc.bank_account.id"), doc="Paid from / received into / contra from"
    )
    to_bank_account_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("acc.bank_account.id"), doc="Contra: the account the money goes to"
    )
    payment_mode: Mapped[str | None] = mapped_column(sa.NVARCHAR(20), doc="Cash, NEFT, cheque ...")
    reference_no: Mapped[str | None] = mapped_column(sa.NVARCHAR(60), doc="UTR / cheque no / bill no")
    party_name: Mapped[str | None] = mapped_column(sa.NVARCHAR(150), doc="Paid to / received from")
    is_inter_state: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue(), doc="IGST")
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), doc="Total of the lines incl. GST (contra: amount)")
    tds_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), server_default=sa.FetchedValue(), doc="TDS")
    narration: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    status: Mapped[VoucherStatus] = mapped_column(sa.NVARCHAR(20))
    approved_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    approved_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    decision_remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    cancelled_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    cancel_reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    journal_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.journal.id"))
    cheque_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.cheque.id"), doc="0065")
    reverse_on: Mapped[dt.date | None] = mapped_column(sa.Date(), doc="Journal: reversed on this date (0079)")
    reversal_journal_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("acc.journal.id"), doc="Journal: the planned reversal (0079)"
    )


class VoucherLine(Audited, _Standard, Base):
    """A ledger line of a payment or receipt voucher (taxable amount; its GST is in cgst / sgst / igst), or of a
    journal voucher (amount on the entry_side, no GST)."""

    __tablename__ = "voucher_line"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    voucher_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.voucher.id"), doc="Voucher")
    line_no: Mapped[int] = mapped_column(sa.SmallInteger(), doc="Line")
    gl_account_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"), doc="Ledger")
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), doc="Taxable amount")
    gst_pct: Mapped[Decimal] = mapped_column(sa.Numeric(5, 2), server_default=sa.FetchedValue())
    cgst: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), server_default=sa.FetchedValue())
    sgst: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), server_default=sa.FetchedValue())
    igst: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), server_default=sa.FetchedValue())
    cost_centre_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.cost_centre.id"))
    narration: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    entry_side: Mapped[VoucherLineEntrySide | None] = mapped_column(sa.NVARCHAR(2), doc="Journal line (0079)")
    customer_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.customer.id"), doc="0079")
    supplier_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.supplier.id"), doc="0079")


class VoucherTemplate(Audited, _Standard, Base):
    """A quick entry: a saved voucher or journal that fills in the form (migration 0081_acc_voucher_templates)."""

    __tablename__ = "voucher_template"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    name: Mapped[str] = mapped_column(sa.NVARCHAR(100), doc="Name")
    voucher_type: Mapped[VoucherVoucherType] = mapped_column(sa.NVARCHAR(20), doc="Payment, Receipt, Contra, Journal")
    bank_account_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.bank_account.id"))
    to_bank_account_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.bank_account.id"))
    branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    payment_mode: Mapped[str | None] = mapped_column(sa.NVARCHAR(20))
    party_name: Mapped[str | None] = mapped_column(sa.NVARCHAR(150))
    is_inter_state: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2), doc="Contra: fixed amount")
    tds_pct: Mapped[Decimal] = mapped_column(sa.Numeric(5, 2), server_default=sa.FetchedValue(), doc="Payment TDS %")
    reverse_next_month: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    narration: Mapped[str | None] = mapped_column(sa.NVARCHAR(500), doc="May use {month} and {date}")


class VoucherTemplateLine(Audited, _Standard, Base):
    """A line of a quick entry; amount empty = typed each time."""

    __tablename__ = "voucher_template_line"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    voucher_template_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.voucher_template.id"))
    line_no: Mapped[int] = mapped_column(sa.SmallInteger())
    gl_account_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.gl_account.id"))
    entry_side: Mapped[VoucherLineEntrySide | None] = mapped_column(sa.NVARCHAR(2))
    amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    gst_pct: Mapped[Decimal] = mapped_column(sa.Numeric(5, 2), server_default=sa.FetchedValue())
    cost_centre_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.cost_centre.id"))
    customer_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.customer.id"))
    supplier_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.supplier.id"))
    narration: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))


BankStatementImportStatus = Literal["Imported", "Removed"]


class BankStatementImport(Audited, _Standard, Base):
    """One imported bank statement file (migration 0066_acc_bank_statements)."""

    __tablename__ = "bank_statement_import"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    bank_account_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.bank_account.id"), doc="Account")
    file_import_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("int.file_import.id"), doc="File")
    period_from: Mapped[dt.date | None] = mapped_column(sa.Date())
    period_to: Mapped[dt.date | None] = mapped_column(sa.Date())
    opening_balance: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    closing_balance: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    rows_read: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())
    lines_added: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())
    duplicates: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())
    unreadable: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())
    balance_breaks: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())
    notes: Mapped[str | None] = mapped_column(sa.NVARCHAR(2000))
    status: Mapped[BankStatementImportStatus] = mapped_column(sa.NVARCHAR(20))


BankMatchType = Literal["Auto", "Manual", "Voucher", "Pair"]
BankReconciliationStatus = Literal["Closed", "Reopened"]


class BankMatch(Audited, _Standard, Base):
    """Statement line(s) matched with ledger entries of the bank ledger (migration 0076_acc_bank_reconciliation).

    The statement lines point here through bank_statement_line.bank_match_id, the ledger entries through
    bank_txn.bank_match_id. settled_date is the latest date on either side.
    """

    __tablename__ = "bank_match"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    bank_account_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.bank_account.id"), doc="Account")
    match_type: Mapped[BankMatchType] = mapped_column(sa.NVARCHAR(20), doc="Auto, Manual, Voucher or Pair")
    settled_date: Mapped[dt.date] = mapped_column(sa.Date(), doc="Latest date on either side")
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), doc="Net amount (+ in / - out)")
    note: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))


class BankReconciliation(Audited, _Standard, Base):
    """A bank account reconciled up to a date (migration 0076_acc_bank_reconciliation)."""

    __tablename__ = "bank_reconciliation"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), doc="Company")
    bank_account_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("acc.bank_account.id"), doc="Account")
    as_of_date: Mapped[dt.date] = mapped_column(sa.Date(), doc="Reconciled up to")
    statement_balance: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2))
    book_balance: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2))
    uncleared_deposits: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), doc="In the books, not yet in the bank")
    uncleared_payments: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), doc="Paid in the books, not yet in the bank")
    previous_date: Mapped[dt.date | None] = mapped_column(sa.Date(), doc="Reconciled-up-to date before this one")
    status: Mapped[BankReconciliationStatus] = mapped_column(sa.NVARCHAR(20))
    notes: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    reopened_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    reopened_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    reopen_reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
