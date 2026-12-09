"""Step 4.2a of the accounting module: opening balances (ledger balances, old bills, Trishul documents before the
start date, opening stock) posted as one Opening journal."""

from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import Customer, GlAccount, GlEntry, Journal, Supplier
from trishul_api.main import create_app
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.opening_service import has_posted_bills

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.currency",
    "core.employee",
    "core.customer",
    "core.supplier",
    "core.number_series",
    "core.item_category",
    "core.item",
    "core.app_user",
    "core.audit_log",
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
    "acc.opening_balance",
    "inv.stock_move",
    "sal.sales_invoice",
    "sal.receipt",
    "sal.credit_note",
    "sal.customer_allocation",
    "pur.supplier_invoice",
    "pur.supplier_payment",
    "pur.debit_note",
    "pur.supplier_allocation",
]
TREAD, HO, CLERK = 1, 10, 5
CUSTOMER, SUPPLIER, PARTS, PART = 80, 90, 3, 30
URL = "/api/v1/acc/companies/1/opening-balances"
ALL = frozenset({"acc.report.view", "acc.setup.manage", "acc.coa.manage"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.branch", id=HO, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=CLERK, username="asha@trishul.co", cognito_sub="a")
    insert_row(engine, "core.customer", id=CUSTOMER, company_id=TREAD, code="C80", name="Mahanadi Mines")
    insert_row(engine, "core.supplier", id=SUPPLIER, company_id=TREAD, code="S90", name="Tata Hitachi")
    insert_row(engine, "core.item_category", id=PARTS, code="PARTS", name="Spare parts")
    insert_row(engine, "core.item", id=PART, company_id=TREAD, category_id=PARTS, item_type="Stock", item_code="P1")
    # Opening stock entered in Inventory, and a Trishul invoice dated before the start date (never posted).
    insert_row(engine, "inv.stock_move", id=1, company_id=TREAD, move_at=datetime(2026, 4, 5, 10), movement_type_id=1,
               item_id=PART, location_id=1, quantity=Decimal(3), value=Decimal("3000.00"),
               source_document_type="OPENING", source_document_id=1)  # fmt: skip
    insert_row(engine, "sal.sales_invoice", id=1, company_id=TREAD, branch_id=HO, customer_id=CUSTOMER,
               invoice_no="SI/1", invoice_date=date(2026, 3, 20), total=Decimal(1000), status="Posted")  # fmt: skip
    _seed_standard_chart(engine)
    actor = make_user(id=CLERK, branch_ids=None, permissions=ALL)
    with Session(engine, expire_on_commit=False) as s:
        set_audit_context(s, user_id=CLERK, source="Web", ip_address="127.0.0.1")
        ChartService(s, actor).apply_template(TREAD)
        FiscalYearService(s, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
    return engine


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=CLERK, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    actor = make_user(id=CLERK, permissions=ALL, branch_ids=None)
    api.dependency_overrides[get_current_user] = lambda: actor
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def ledger_ids(client: TestClient) -> dict[str, int]:
    return {x["accountCode"]: x["id"] for x in client.get(URL).json()["ledgerOptions"]}


def fill(client: TestClient) -> None:
    led = ledger_ids(client)
    r = client.post(f"{URL}/ledgers", json={"lines": [
        {"glAccountId": led["3010"], "credit": "100000"},
        {"glAccountId": led["1410"], "debit": "20000"},
        {"glAccountId": led["1020"], "debit": "50000"},
    ]})  # fmt: skip
    assert r.status_code == 200, r.text
    r = client.post(f"{URL}/bills", json={"bills": [
        {"partyType": "Customer", "partyId": CUSTOMER, "branchId": HO, "billNo": "OLD/101",
         "billDate": "2026-02-10", "dueDate": "2026-03-12", "amount": "40000"},
        {"partyType": "Customer", "partyId": CUSTOMER, "billNo": "ADV/7", "billDate": "2026-03-01",
         "amount": "-5000"},
        {"partyType": "Supplier", "partyId": SUPPLIER, "billNo": "TH-555", "billDate": "2026-03-05",
         "amount": "12000"},
    ]})  # fmt: skip
    assert r.status_code == 200, r.text


def test_options_and_automatic_figures(client: TestClient) -> None:
    s = client.get(URL).json()
    assert s["status"] == "Draft" and s["canEdit"] is True and s["startDate"] == "2026-04-01"
    codes = {x["accountCode"] for x in s["ledgerOptions"]}
    assert {"1410", "3010", "2510"} <= codes and not {"1310", "2110", "1210"} & codes
    auto = {(x["kind"], x["accountCode"]): Decimal(x["amount"]) for x in s["automatic"]}
    assert auto == {("Customer", "1310"): Decimal("1000.00"), ("Stock", "1210"): Decimal("3000.00")}


def test_totals_post_and_party_balances(client: TestClient, db: Engine) -> None:
    fill(client)
    s = client.get(URL).json()
    t = {k: Decimal(v) for k, v in s["totals"].items()}
    assert (t["debtors"], t["creditors"], t["stock"]) == (Decimal("36000.00"), Decimal("12000.00"), Decimal("3000"))
    assert (t["debit"], t["credit"], t["difference"]) == (Decimal("113000"), Decimal("116000"), Decimal("-3000"))
    assert [b["amount"] for b in s["bills"]] == ["40000.00", "-5000.00", "12000.00"]

    refused = client.post(f"{URL}/post", json={})
    assert refused.status_code == 400 and "differ" in refused.json()["detail"]
    posted = client.post(f"{URL}/post", json={"differenceToLedger": True})
    assert posted.status_code == 200, posted.text
    body = posted.json()
    assert body["status"] == "Posted" and body["canEdit"] is False and body["journalNo"]
    with Session(db) as session:
        journal = session.get(Journal, body["journalId"])
        assert journal is not None and journal.journal_type == "Opening" and journal.journal_date == date(2026, 4, 1)
        net = {
            code: (dr, cr)
            for code, dr, cr in session.execute(
                select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
                .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
                .where(GlEntry.journal_id == journal.id, GlAccount.account_code.in_(("3030", "1210", "2110")))
            ).all()
        }
        assert net["3030"] == (Decimal("3000.00"), 0) and net["1210"] == (Decimal("3000.00"), 0)
        assert net["2110"] == (0, Decimal("12000.00"))
        debtors = session.execute(
            select(GlEntry.customer_id, GlEntry.branch_id, GlEntry.debit, GlEntry.credit)
            .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
            .where(GlEntry.journal_id == journal.id, GlAccount.account_code == "1310")
            .order_by(GlEntry.debit)
        ).all()
        # per (customer, branch): HO bill 40000; no-branch = advance -5000 + Trishul invoice 1000 = -4000
        assert [tuple(r) for r in debtors] == [
            (CUSTOMER, None, 0, Decimal("4000.00")),
            (CUSTOMER, HO, Decimal("40000.00"), 0),
        ]
        customer, supplier = session.get(Customer, CUSTOMER), session.get(Supplier, SUPPLIER)
        assert customer is not None and supplier is not None
        assert (customer.opening_balance, customer.opening_balance_date) == (Decimal("35000.00"), date(2026, 4, 1))
        assert supplier.opening_balance == Decimal("12000.00")
        assert has_posted_bills(session, customer_id=CUSTOMER) and has_posted_bills(session, supplier_id=SUPPLIER)

    assert client.post(f"{URL}/ledgers", json={"lines": []}).status_code == 409  # posted: undo first


def test_undo_and_post_again(client: TestClient, db: Engine) -> None:
    fill(client)
    first = client.post(f"{URL}/post", json={"differenceToLedger": True}).json()
    undone = client.post(f"{URL}/undo", json={"reason": "wrong share capital"})
    assert undone.status_code == 200 and undone.json()["status"] == "Draft"
    with Session(db) as session:
        assert session.get(Journal, first["journalId"]).status == "Reversed"  # type: ignore[union-attr]
        assert session.get(Customer, CUSTOMER).opening_balance == 0  # type: ignore[union-attr]
    led = ledger_ids(client)
    client.post(f"{URL}/ledgers", json={"lines": [
        {"glAccountId": led["3010"], "credit": "97000"},
        {"glAccountId": led["1410"], "debit": "20000"},
        {"glAccountId": led["1020"], "debit": "50000"},
    ]})  # fmt: skip
    again = client.post(f"{URL}/post", json={})  # 113000 = 97000 + 12000 + 4000
    assert again.status_code == 200, again.text
    assert again.json()["journalId"] != first["journalId"]
    assert client.post(f"{URL}/undo", json={"reason": "x"}).status_code == 422


def test_bad_input_is_refused(client: TestClient, db: Engine) -> None:
    led = ledger_ids(client)
    with Session(db) as session:
        debtors = session.scalar(select(GlAccount.id).where(GlAccount.account_code == "1310"))
    assert client.post(f"{URL}/ledgers", json={"lines": [{"glAccountId": debtors, "debit": "5"}]}).status_code == 400
    both = {"glAccountId": led["1410"], "debit": "5", "credit": "5"}
    assert client.post(f"{URL}/ledgers", json={"lines": [both]}).status_code == 400
    twice = {"partyType": "Customer", "partyId": CUSTOMER, "billNo": "A1", "billDate": "2026-01-01", "amount": "5"}
    assert client.post(f"{URL}/bills", json={"bills": [twice, twice]}).status_code == 400
    with db.begin() as conn:
        conn.execute(text("UPDATE company SET accounting_start_date = NULL WHERE id = 1"))
    no_start = client.post(f"{URL}/post", json={"differenceToLedger": True})
    assert no_start.status_code == 400 and "start date" in no_start.json()["detail"]


def test_read_file(client: TestClient) -> None:
    ledgers_csv = "Code,Name,Debit,Credit\n1410,Cash,20000,\n3010,Capital,,100000\n1310,Debtors,5,\n9999,?,1,\n"
    r = client.post(f"{URL}/read-file", files={"file": ("tb.csv", ledgers_csv.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(x["accountCode"], x["debit"], x["credit"]) for x in body["ledgers"]] == [
        ("1410", "20000.00", "0"),
        ("3010", "0", "100000.00"),
    ]
    assert [e["row"] for e in body["errors"]] == [4, 5]
    bills_csv = (
        "Party type,Party code,Branch code,Bill no,Bill date,Due date,Amount\n"
        "Customer,C80,HO,OLD/1,10/02/2026,12/03/2026,40000\n"
        "Supplier,S90,,TH-1,05-03-2026,,12000\n"
        "Customer,NOPE,,X,01/01/2026,,1\n"
    )
    r = client.post(f"{URL}/read-file", files={"file": ("bills.csv", bills_csv.encode(), "text/csv")})
    body = r.json()
    assert [(b["partyName"], b["billDate"], b["branchId"]) for b in body["bills"]] == [
        ("Mahanadi Mines", "2026-02-10", HO),
        ("Tata Hitachi", "2026-03-05", None),
    ]
    assert len(body["errors"]) == 1 and "NOPE" in body["errors"][0]["message"]


def test_receipts_and_payments_settle_old_bills(client: TestClient, db: Engine) -> None:
    from trishul_api.modules.pur.account_schemas import AllocationCreate, AllocationIn, AllocationReverse
    from trishul_api.modules.pur.account_service import AccountService
    from trishul_api.modules.pur.supplier_service import SupplierService
    from trishul_api.modules.sal.account_schemas import CustomerAllocationCreate, CustomerAllocationIn
    from trishul_api.modules.sal.account_service import SalesAccountService

    fill(client)
    client.post(f"{URL}/post", json={"differenceToLedger": True})
    bills = {b["billNo"]: b["id"] for b in client.get(URL).json()["bills"]}
    insert_row(db, "sal.receipt", id=7, receipt_no="RC/7", branch_id=HO, customer_id=CUSTOMER,
               receipt_date=date(2026, 4, 10), receipt_type="Against invoice", payment_mode="NEFT",
               amount=Decimal(50000), status="Posted")  # fmt: skip
    insert_row(db, "pur.supplier_payment", id=8, payment_no="SP/8", supplier_id=SUPPLIER, branch_id=HO,
               payment_date=date(2026, 4, 11), payment_mode="NEFT", amount=Decimal(5000), status="Posted")  # fmt: skip
    actor = make_user(
        id=CLERK, branch_ids=None,
        permissions=frozenset({"sal.allocation.manage", "pur.allocation.reverse", "pur.payment.manage"}),
    )  # fmt: skip
    with Session(db, expire_on_commit=False) as s:
        set_audit_context(s, user_id=CLERK, source="Web", ip_address="127.0.0.1")
        sales = SalesAccountService(s, actor)
        with pytest.raises(Exception, match="outstanding"):
            sales.allocate(CustomerAllocationCreate(receipt_id=7, allocations=[
                CustomerAllocationIn(opening_balance_id=bills["OLD/101"], amount=Decimal(40001))]))  # fmt: skip
        with pytest.raises(Exception, match="old bill"):  # an advance is not a bill to settle
            sales.allocate(CustomerAllocationCreate(receipt_id=7, allocations=[
                CustomerAllocationIn(opening_balance_id=bills["ADV/7"], amount=Decimal(1))]))  # fmt: skip
        done = sales.allocate(CustomerAllocationCreate(receipt_id=7, allocations=[
            CustomerAllocationIn(opening_balance_id=bills["OLD/101"], amount=Decimal(25000))]))  # fmt: skip
        assert [(a.invoice_no, a.sales_invoice_id, a.invoice_outstanding) for a in done] == [
            ("OLD/101", None, Decimal("15000.00"))
        ]
        purchases = AccountService(s, actor)
        paid = purchases.allocate(AllocationCreate(supplier_payment_id=8, allocations=[
            AllocationIn(opening_balance_id=bills["TH-555"], amount=Decimal(5000))]))  # fmt: skip
        assert paid[0].invoice_outstanding == Decimal("7000.00") and paid[0].opening_balance_id == bills["TH-555"]
        items = SupplierService(s, actor).open_items(SUPPLIER)
        assert [(b.bill_no, b.outstanding) for b in items.old_bills] == [("TH-555", Decimal("7000.00"))]
        purchases.reverse(paid[0].id, AllocationReverse(reason="wrong bill"))
        assert SupplierService(s, actor).open_items(SUPPLIER).old_bills[0].outstanding == Decimal("12000.00")

    s = client.get(URL).json()
    assert {b["billNo"]: b["settled"] for b in s["bills"]}["OLD/101"] == "25000.00"
    blocked = client.post(f"{URL}/undo", json={"reason": "redo"})
    assert blocked.status_code == 409 and "allocations" in blocked.json()["detail"]
