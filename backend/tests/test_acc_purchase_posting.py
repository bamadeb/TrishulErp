"""Step 2.4 of the accounting module: what supplier invoices, payments and credit notes post to the ledger."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db import set_audit_context
from trishul_api.db.models import DebitNote, GlAccount, GlEntry, Journal, SupplierInvoice, SupplierPayment
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.posting import PostingError
from trishul_api.modules.acc.purchase_posting import post_credit_note, post_supplier_invoice, post_supplier_payment

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.location",
    "core.supplier",
    "core.employee",
    "core.item",
    "core.item_category",
    "core.currency",
    "core.number_series",
    "core.app_user",
    "core.audit_log",
    "inv.movement_type",
    "inv.stock_move",
    "pur.grn",
    "pur.grn_line",
    "pur.supplier_invoice",
    "pur.supplier_invoice_line",
    "pur.supplier_payment",
    "pur.debit_note",
    "pur.debit_note_line",
    "acc.account_class",
    "acc.account_group",
    "acc.gl_account",
    "acc.company_account",
    "acc.tax_account",
    "acc.item_category_account",
    "acc.fiscal_year",
    "acc.accounting_period",
    "acc.journal",
    "acc.gl_entry",
    "acc.bank_account",
]
TREAD, BRANCH, LOCATION, SUPPLIER, USER = 1, 10, 100, 60, 5
PARTS, PART = 7, 70
DAY = date(2026, 6, 15)


@pytest.fixture
def s() -> Session:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.branch", id=BRANCH, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.location", id=LOCATION, branch_id=BRANCH, code="WH", name="Main store")
    insert_row(engine, "core.supplier", id=SUPPLIER, company_id=TREAD, code="S1", name="Tata Hitachi")
    insert_row(engine, "core.item_category", id=PARTS, code="PARTS", name="Spare parts")
    insert_row(engine, "core.item", id=PART, category_id=PARTS, item_type="Stock", item_code="P1")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "inv.movement_type", id=1, code="PURCHASE_RETURN", name="Purchase return", direction="Out")
    insert_row(engine, "inv.movement_type", id=2, code="GRN", name="Goods receipt", direction="In")
    insert_row(engine, "pur.grn", id=1, grn_no="GRN/1", supplier_id=SUPPLIER, branch_id=BRANCH, grn_date=DAY,
               location_id=LOCATION, status="Posted")  # fmt: skip
    insert_row(engine, "pur.grn_line", id=11, grn_id=1, item_id=PART, qty_accepted=Decimal(10),
               unit_cost=Decimal("95.00"))  # fmt: skip
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    actor = make_user(id=USER, branch_ids=None, permissions=frozenset({"acc.setup.manage", "acc.coa.manage"}))
    ChartService(session, actor).apply_template(TREAD)
    FiscalYearService(session, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
    return session


def ledger(s: Session, code: str) -> int:
    return int(s.scalar(select(GlAccount.id).where(GlAccount.account_code == code)))


def posted(s: Session, journal: Journal) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for code, debit, credit in s.execute(
        select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
        .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
        .where(GlEntry.journal_id == journal.id)
    ):
        out[code] = out.get(code, Decimal(0)) + debit - credit
    return out


def invoice(s: Session, lines: list[dict[str, object]], **over: object) -> SupplierInvoice:
    taxable = sum((Decimal(str(x["taxable_value"])) for x in lines), Decimal(0))
    values = {"id": 1, "invoice_no": "HO/SI/1", "supplier_invoice_no": "TH-77", "supplier_invoice_date": DAY,
              "supplier_id": SUPPLIER, "branch_id": BRANCH, "place_of_supply_state_id": 1, "taxable_value": taxable,
              "cgst": taxable * Decimal("0.09"), "sgst": taxable * Decimal("0.09"), "igst": Decimal(0),
              "cess": Decimal(0), "other_charges": Decimal(0), "round_off": Decimal(0), "tds_amount": Decimal(0),
              "total": taxable * Decimal("1.18"), "status": "Posted"} | over  # fmt: skip
    insert_row(s.get_bind(), "pur.supplier_invoice", **values)  # type: ignore[arg-type]
    for line in lines:
        insert_row(
            s.get_bind(),  # type: ignore[arg-type]
            "pur.supplier_invoice_line",
            supplier_invoice_id=values["id"],
            **({"quantity": 1, "unit_price": line["taxable_value"], "tax_amount": Decimal(0),
                "line_total": line["taxable_value"]} | line),
        )  # fmt: skip
    found = s.get(SupplierInvoice, values["id"])
    assert found is not None
    return found


def test_invoice_against_a_grn_clears_grni_and_books_the_price_difference(s: Session) -> None:
    # 10 received at 95 (GRNI 950 from the GRN); billed at 1,000 -> 50 price difference to Purchases.
    inv = invoice(s, [{"grn_line_id": 11, "item_id": PART, "quantity": 10, "taxable_value": Decimal("1000.00")}])
    journal = post_supplier_invoice(s, inv, USER)
    assert journal is not None and journal.journal_type == "Purchase"
    assert posted(s, journal) == {
        "2510": Decimal("950.00"),  # GRNI cleared at the GRN cost
        "5010": Decimal("50.00"),  # Purchases: price difference
        "1810": Decimal("90.00"),  # input CGST
        "1820": Decimal("90.00"),  # input SGST
        "2110": Decimal("-1180.00"),  # Trade Creditors
    }
    creditor = s.scalar(select(GlEntry).where(GlEntry.journal_id == journal.id, GlEntry.credit > 0))
    assert creditor is not None and creditor.supplier_id == SUPPLIER
    assert inv.journal_id == journal.id


def test_direct_and_expense_lines_charges_and_round_off(s: Session) -> None:
    rent = ledger(s, "6020")
    inv = invoice(
        s,
        [{"gl_account_id": rent, "description": "Godown rent", "taxable_value": Decimal("500.00")},
         {"item_id": PART, "taxable_value": Decimal("200.00")}],
        other_charges=Decimal("100.00"), round_off=Decimal("0.40"), total=Decimal("926.40"),
        cgst=Decimal("63.00"), sgst=Decimal("63.00"),
    )  # fmt: skip
    journal = post_supplier_invoice(s, inv, USER)
    assert journal is not None
    assert posted(s, journal) == {
        "6020": Decimal("500.00"),  # the line's own expense ledger
        "5010": Decimal("200.00"),  # direct item -> Purchases
        "5120": Decimal("100.00"),  # Freight inward
        "1810": Decimal("63.00"),
        "1820": Decimal("63.00"),
        "4230": Decimal("0.40"),  # Round off
        "2110": Decimal("-926.40"),
    }


def test_invoice_before_start_posts_nothing(s: Session) -> None:
    inv = invoice(s, [{"item_id": PART, "taxable_value": Decimal("10.00")}], supplier_invoice_date=date(2026, 3, 1))
    assert post_supplier_invoice(s, inv, USER) is None


def bank_account(s: Session, kind: str = "Current", branch: int | None = None) -> int:
    gl = ledger(s, "1410") if kind == "Cash" else insert_row(
        s.get_bind(), "acc.gl_account", company_id=TREAD, account_code="1510", account_name="SBI",  # type: ignore[arg-type]
        account_group_id=int(s.scalar(select(GlAccount.account_group_id).where(GlAccount.account_code == "1410"))),
        account_type="Bank",
    )  # fmt: skip
    return insert_row(s.get_bind(), "acc.bank_account", company_id=TREAD, gl_account_id=gl, bank_name="SBI",  # type: ignore[arg-type]
                      account_type=kind, currency_id=1, branch_id=branch)  # fmt: skip


def payment(s: Session, **over: object) -> SupplierPayment:
    values = {"id": 1, "payment_no": "HO/PV/1", "supplier_id": SUPPLIER, "branch_id": BRANCH, "payment_date": DAY,
              "payment_mode": "NEFT", "amount": Decimal("1180.00"), "status": "Posted"} | over  # fmt: skip
    insert_row(s.get_bind(), "pur.supplier_payment", **values)  # type: ignore[arg-type]
    found = s.get(SupplierPayment, values["id"])
    assert found is not None
    return found


def test_payment_debits_the_supplier_and_credits_the_bank(s: Session) -> None:
    pay = payment(s, bank_account_id=bank_account(s))
    journal = post_supplier_payment(s, pay, USER)
    assert journal is not None and journal.journal_type == "Payment"
    assert posted(s, journal) == {"2110": Decimal("1180.00"), "1510": Decimal("-1180.00")}


def test_cash_payment_uses_the_branch_cash_and_bank_needs_an_account(s: Session) -> None:
    cash = bank_account(s, "Cash", branch=BRANCH)
    pay = payment(s, payment_mode="Cash")
    journal = post_supplier_payment(s, pay, USER)
    assert journal is not None and pay.bank_account_id == cash and "1410" in posted(s, journal)
    with pytest.raises(PostingError, match="made from"):
        post_supplier_payment(s, payment(s, id=2, payment_no="HO/PV/2"), USER)


def note(s: Session, note_type: str, lines: list[dict[str, object]], **over: object) -> DebitNote:
    taxable = sum((Decimal(str(x["taxable_value"])) for x in lines), Decimal(0))
    tax = taxable * Decimal("0.18")
    values = {"id": 1, "debit_note_no": "HO/DN/1", "supplier_id": SUPPLIER, "note_date": DAY, "note_type": note_type,
              "branch_id": BRANCH, "location_id": LOCATION, "taxable_value": taxable, "tax_amount": tax,
              "cgst": tax / 2, "sgst": tax / 2, "igst": Decimal(0), "total": taxable + tax,
              "status": "Posted"} | over  # fmt: skip
    insert_row(s.get_bind(), "pur.debit_note", **values)  # type: ignore[arg-type]
    for line in lines:
        insert_row(s.get_bind(), "pur.debit_note_line", debit_note_id=values["id"], quantity=1,  # type: ignore[arg-type]
                   unit_price=line["taxable_value"], tax_amount=Decimal(0), line_total=line["taxable_value"],
                   **line)  # fmt: skip
    found = s.get(DebitNote, values["id"])
    assert found is not None
    return found


def test_purchase_return_credits_stock_at_cost(s: Session) -> None:
    # 2 parts sent back, credited at 100 each by the supplier; they left stock at 95 each.
    insert_row(s.get_bind(), "inv.stock_move", company_id=TREAD, move_at=datetime(2026, 6, 15), movement_type_id=1,  # type: ignore[arg-type]
               item_id=PART, location_id=LOCATION, quantity=Decimal(-2), value=Decimal("-190.00"),
               source_document_type="SUPPLIER_CREDIT_NOTE", source_document_id=1)  # fmt: skip
    journal = post_credit_note(s, note(s, "Purchase return", [{"item_id": PART, "taxable_value": Decimal("200.00")}]),
                               USER)  # fmt: skip
    assert journal is not None
    assert posted(s, journal) == {
        "2110": Decimal("236.00"),  # Trade Creditors
        "1210": Decimal("-190.00"),  # Stock out at cost
        "5010": Decimal("-10.00"),  # the rest to Purchases
        "1810": Decimal("-18.00"),  # input CGST reversed
        "1820": Decimal("-18.00"),
    }


def test_price_difference_note_credits_purchases(s: Session) -> None:
    journal = post_credit_note(s, note(s, "Price difference", [{"item_id": PART, "taxable_value": Decimal("50.00")}],
                                       location_id=None), USER)  # fmt: skip
    assert journal is not None
    assert posted(s, journal) == {
        "2110": Decimal("59.00"),
        "5010": Decimal("-50.00"),
        "1810": Decimal("-4.50"),
        "1820": Decimal("-4.50"),
    }


def test_grni_clears_at_the_landed_value(s: Session) -> None:
    # The GRN valued the 10 parts at 970 each (95 x 10 = 950 price + 200 freight spread): GRNI holds 9,700.
    insert_row(s.get_bind(), "inv.stock_move", company_id=TREAD, move_at=datetime(2026, 6, 15), movement_type_id=2,  # type: ignore[arg-type]
               item_id=PART, location_id=LOCATION, quantity=Decimal(10), value=Decimal("9700.00"),
               source_document_type="GRN", source_document_id=1, source_line_id=11)  # fmt: skip
    inv = invoice(s, [{"grn_line_id": 11, "item_id": PART, "quantity": 10, "taxable_value": Decimal("9500.00")}],
                  other_charges=Decimal("200.00"), total=Decimal("11410.00"))  # fmt: skip
    journal = post_supplier_invoice(s, inv, USER)
    assert journal is not None
    booked = posted(s, journal)
    assert booked["2510"] == Decimal("9700.00")  # GRNI cleared in full, freight share included
    assert booked["5010"] == Decimal("-200.00")  # the capitalised freight ...
    assert booked["5120"] == Decimal("200.00")  # ... nets off against the freight billed
