"""Pre-sales phase 4: loan applications and the booking advance (a real receipt, posted by the accounts engine)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.db import set_audit_context
from trishul_api.db.models import BankAccount, GlAccount, GlEntry, Journal, OrderAdvance, Receipt
from trishul_api.modules.acc.bank_schemas import BankAccountCreate
from trishul_api.modules.acc.bank_service import BankService
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.presales.advance_schemas import AdvanceCreate
from trishul_api.modules.presales.advance_service import AdvanceService
from trishul_api.modules.presales.finance_schemas import (
    FinanceApplicationIn,
    FinanceDisbursement,
    FinanceNote,
    FinancerIn,
    FinanceSanction,
)
from trishul_api.modules.presales.finance_service import FinanceService
from trishul_api.modules.presales.opportunity_schemas import OpportunityUpdate
from trishul_api.modules.presales.opportunity_service import OpportunityService
from trishul_api.modules.sal.account_schemas import ReceiptCreate
from trishul_api.modules.sal.account_service import SalesAccountService

from .conftest import make_user
from .sqlite_db import insert_row
from .test_acc_chart import _seed_standard_chart
from .test_acc_cheques import TABLES as ACC_TABLES
from .test_presales_opportunities import (
    BRANCH,
    CO,
    PERMS,
    boss_user,
    build_engine,
    make_deal,
    sales_user,
)
from .test_presales_opportunities import (
    TABLES as PRE_TABLES,
)

ALL_TABLES = list(
    dict.fromkeys([*PRE_TABLES, *ACC_TABLES, "pre.financer", "pre.finance_application", "pre.order_advance"])
)
FINANCE_PERMS = PERMS | {"pre.finance.manage"}
ACCOUNTS_PERMS = frozenset(
    {"pre.opportunity.view.team", "pre.advance.manage", "sal.receipt.manage", "acc.setup.manage", "acc.coa.manage"}
)
TODAY = date.today()


def finance_user(**kw: object):
    return sales_user(permissions=FINANCE_PERMS, **kw)


def manager(**kw: object):
    from .test_presales_opportunities import BOSS_PERMS

    return boss_user(permissions=BOSS_PERMS | {"pre.master.manage", "pre.finance.manage"}, **kw)


def accounts_user(**kw: object):
    return make_user(id=9, employee_id=None, default_branch_id=BRANCH, branch_ids=None, principal_ids=None,
                     permissions=ACCOUNTS_PERMS, **kw)  # fmt: skip


@pytest.fixture
def db() -> Session:
    from sqlalchemy import text

    engine = build_engine(ALL_TABLES)
    start = date(TODAY.year if TODAY.month >= 4 else TODAY.year - 1, 4, 1)
    with engine.begin() as c:
        c.execute(text("update core.company set accounting_start_date = :d"), {"d": start})
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=9, username="accounts@t.co", cognito_sub="s9")
    insert_row(engine, "core.number_series", company_id=CO, branch_id=BRANCH, document_type="CUSTOMER_RECEIPT",
               prefix="BBSR/RC/", next_number=1, padding=3)  # fmt: skip
    insert_row(engine, "core.number_series", company_id=CO, branch_id=BRANCH, document_type="FINANCE_APPLICATION",
               prefix="BBSR/FA/", next_number=1, padding=5)  # fmt: skip
    _seed_standard_chart(engine)
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=9, source="Web", ip_address="127.0.0.1")
    ChartService(session, accounts_user()).apply_template(CO)
    FiscalYearService(session, accounts_user()).create(FiscalYearCreate(company_id=CO, start_year=start.year))
    BankService(session, accounts_user()).create(
        BankAccountCreate(
            company_id=CO,
            account_type="Current",
            bank_name="SBI",
            branch_id=BRANCH,
            account_number="30012345678",
            ifsc="SBIN0001234",
        )  # fmt: skip
    )
    return session


def bank_id(db: Session) -> int:
    return int(db.scalar(select(BankAccount.id).where(BankAccount.account_type == "Current")))


def financer(db: Session, code: str = "HDFC") -> int:
    return (
        FinanceService(db, manager())
        .create_financer(FinancerIn(code=code, name=f"{code} Bank", financer_type="Bank"))
        .id
    )


def priced_deal(db: Session, value: int = 2500000, **kw: object) -> int:
    deal = make_deal(db, **kw)
    service = OpportunityService(db, sales_user())
    view = service.get(deal)
    service.update(
        deal,
        view.row_version,
        OpportunityUpdate(
            contact_id=view.contact_id,
            machine_model_id=view.machine_model_id,
            quantity=view.quantity,
            estimated_value=value,
        ),
    )
    return deal


def application(deal: int, financer_id: int, **kw: object) -> FinanceApplicationIn:
    values = dict(
        financer_id=financer_id, loan_amount=Decimal(1500000), down_payment=Decimal(1000000), tenure_months=48
    )
    values.update(kw)
    return FinanceApplicationIn(**values)  # type: ignore[arg-type]


# ---------------------------------------------------------------- financers and loan applications


def test_financers_are_a_managed_list(db: Session) -> None:
    with pytest.raises(Forbidden):
        FinanceService(db, finance_user()).create_financer(FinancerIn(code="X", name="X", financer_type="NBFC"))
    hdfc = financer(db)
    with pytest.raises(ApiError, match="already exists"):
        financer(db)
    service = FinanceService(db, manager())
    row = service.financers()[0]
    changed = service.update_financer(
        hdfc, row.row_version, FinancerIn(code="hdfc", name="HDFC Bank Ltd", financer_type="Bank", is_active=False)
    )
    assert changed.name == "HDFC Bank Ltd" and service.financers() == []
    assert len(service.financers(include_inactive=True)) == 1


def test_a_loan_application_numbers_itself_and_marks_the_deal_financed(db: Session) -> None:
    deal, bank = priced_deal(db), financer(db)
    created = FinanceService(db, finance_user()).create(deal, application(deal, bank))
    assert created.application_no == "BBSR/FA/00001" and created.status == "Docs pending"
    assert [h.to_status for h in created.history] == ["Docs pending"]
    assert OpportunityService(db, sales_user()).get(deal).finance_mode == "Financed"


def test_a_cash_deal_or_an_oversized_loan_is_refused(db: Session) -> None:
    deal, bank = priced_deal(db), financer(db)
    service = OpportunityService(db, sales_user())
    view = service.get(deal)
    service.update(deal, view.row_version, OpportunityUpdate(quantity=1, estimated_value=2500000, finance_mode="Cash"))
    with pytest.raises(Conflict, match="cash sale"):
        FinanceService(db, finance_user()).create(deal, application(deal, bank))
    view = service.get(deal)
    service.update(
        deal, view.row_version, OpportunityUpdate(quantity=1, estimated_value=2500000, finance_mode="Financed")
    )
    with pytest.raises(ApiError, match="value of the deal"):
        FinanceService(db, finance_user()).create(deal, application(deal, bank, loan_amount=Decimal(3000000)))


def test_one_live_application_per_deal_and_financer(db: Session) -> None:
    deal, bank = priced_deal(db), financer(db)
    service = FinanceService(db, finance_user())
    first = service.create(deal, application(deal, bank))
    with pytest.raises(Conflict, match="already open"):
        service.create(deal, application(deal, bank))
    service.reject(first.id, FinanceNote(note="Low CIBIL"))
    assert service.create(deal, application(deal, bank)).application_no == "BBSR/FA/00002"
    assert financer(db, "ICICI")  # a second financer can be applied to at the same time
    assert service.create(deal, application(deal, financer(db, "AXIS"))).status == "Docs pending"


def test_the_application_moves_from_docs_to_disbursement(db: Session) -> None:
    deal, bank = priced_deal(db), financer(db)
    service = FinanceService(db, finance_user())
    app = service.create(deal, application(deal, bank))
    with pytest.raises(Conflict):
        service.sanction(app.id, FinanceSanction(sanctioned_amount=Decimal(1000000)))
    submitted = service.submit(app.id, FinanceNote())
    assert submitted.status == "Submitted" and submitted.applied_on == TODAY
    with pytest.raises(ApiError, match="more than the loan"):
        service.sanction(app.id, FinanceSanction(sanctioned_amount=Decimal(1600000)))
    sanctioned = service.sanction(
        app.id,
        FinanceSanction(sanctioned_amount=Decimal(1400000), interest_rate=Decimal("9.25"), financer_reference="LN-77"),
    )
    assert sanctioned.status == "Sanctioned" and sanctioned.interest_rate == Decimal("9.25")
    assert sanctioned.financer_reference == "LN-77" and sanctioned.sanctioned_on == TODAY
    with pytest.raises(ApiError, match="more than the sanctioned"):
        service.disburse(app.id, FinanceDisbursement(disbursed_amount=Decimal(1500000)))
    done = service.disburse(app.id, FinanceDisbursement(disbursed_amount=Decimal(1400000)))
    assert done.status == "Disbursed" and done.disbursed_amount == Decimal(1400000)
    assert [h.to_status for h in done.history] == ["Docs pending", "Submitted", "Sanctioned", "Disbursed"]
    with pytest.raises(Conflict):
        service.reject(app.id, FinanceNote(note="late"))


def test_a_rejection_needs_a_reason_and_a_sanctioned_loan_cannot_be_edited(db: Session) -> None:
    deal, bank = priced_deal(db), financer(db)
    service = FinanceService(db, finance_user())
    app = service.create(deal, application(deal, bank))
    with pytest.raises(ApiError, match="why"):
        service.reject(app.id, FinanceNote())
    edited = service.update(app.id, app.row_version, application(deal, bank, loan_amount=Decimal(1200000)))
    assert edited.loan_amount == Decimal(1200000)
    with pytest.raises(ApiError, match="another financer"):
        service.update(app.id, edited.row_version, application(deal, financer(db, "AXIS")))
    service.submit(app.id, FinanceNote())
    current = service.applications(deal)[0]
    service.sanction(app.id, FinanceSanction(sanctioned_amount=Decimal(1000000)))
    with pytest.raises(Conflict):
        service.update(app.id, service.applications(deal)[0].row_version, application(deal, bank))
    assert current.status == "Submitted"


def test_finance_needs_the_permission_and_the_deal_must_be_yours(db: Session) -> None:
    deal, bank = priced_deal(db), financer(db)
    with pytest.raises(Forbidden):
        FinanceService(db, sales_user()).create(deal, application(deal, bank))
    other = finance_user(id=77, employee_id=101)
    with pytest.raises(NotFound):
        FinanceService(db, other).create(deal, application(deal, bank))
    assert FinanceService(db, boss_user()).applications(deal) == []


# ---------------------------------------------------------------- the booking advance


def advance(amount: str = "100000", **kw: object) -> AdvanceCreate:
    values = dict(amount=Decimal(amount), payment_mode="NEFT", reference_no="UTR123")
    values.update(kw)
    return AdvanceCreate(**values)  # type: ignore[arg-type]


def test_a_booking_advance_is_a_posted_order_advance_receipt_linked_to_the_deal(db: Session) -> None:
    deal = priced_deal(db)
    service = AdvanceService(db, accounts_user())
    summary = service.create(deal, advance(bank_account_id=bank_id(db)))
    assert summary.total_received == Decimal(100000) and summary.percent_of_deal == Decimal("4.0")
    item = summary.items[0]
    assert item.status == "Received" and item.order_no is None and item.receipt_no == "BBSR/RC/001"
    receipt = db.get(Receipt, item.receipt_id)
    assert receipt.receipt_type == "Order advance" and receipt.opportunity_id == deal and receipt.sales_order_id is None
    assert receipt.status == "Posted" and receipt.journal_id is not None
    # Posted to the customer advance account (2410), not to debtors.
    entry = db.execute(
        select(GlAccount.account_code, GlEntry.credit)
        .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
        .where(GlEntry.journal_id == receipt.journal_id, GlEntry.credit > 0)
    ).one()
    assert entry == ("2410", Decimal("100000.00"))
    assert db.get(Journal, receipt.journal_id).status == "Posted"
    link = db.scalar(select(OrderAdvance).where(OrderAdvance.receipt_id == receipt.id))
    assert link.opportunity_id == deal and link.amount == receipt.amount and link.status == "Received"


def test_advances_add_up_and_the_list_reads_the_receipts(db: Session) -> None:
    deal = priced_deal(db, value=1000000)
    service = AdvanceService(db, accounts_user())
    service.create(deal, advance("100000", bank_account_id=bank_id(db)))
    summary = service.create(deal, advance("150000", reference_no="UTR456", bank_account_id=bank_id(db)))
    assert [i.amount for i in summary.items] == [Decimal(100000), Decimal(150000)]
    assert summary.total_received == Decimal(250000) and summary.percent_of_deal == Decimal("25.0")
    assert AdvanceService(db, boss_user()).summary(deal).total_received == Decimal(250000)


def test_taking_an_advance_needs_both_permissions_and_an_open_deal(db: Session) -> None:
    deal = priced_deal(db)
    with pytest.raises(Forbidden):
        AdvanceService(db, sales_user()).create(deal, advance())
    only_pre = make_user(id=9, employee_id=None, default_branch_id=BRANCH, branch_ids=None, principal_ids=None,
                         permissions=frozenset({"pre.opportunity.view.team", "pre.advance.manage"}))  # fmt: skip
    with pytest.raises(Forbidden):
        AdvanceService(db, only_pre).create(deal, advance())
    from trishul_api.modules.presales.opportunity_schemas import OpportunityNote

    OpportunityService(db, sales_user()).hold(deal, OpportunityNote())
    AdvanceService(db, accounts_user()).create(deal, advance(bank_account_id=bank_id(db)))  # on hold still takes money


def test_a_lost_deal_takes_no_advance_and_a_reference_is_required_for_a_bank_transfer(db: Session) -> None:
    deal = priced_deal(db)
    with pytest.raises(ApiError, match="reference"):
        AdvanceService(db, accounts_user()).create(deal, advance(reference_no=None))
    from sqlalchemy import text

    db.execute(text("update pre.opportunity set status = 'Lost'"))
    with pytest.raises(Conflict, match="lost"):
        AdvanceService(db, accounts_user()).create(deal, advance())


def test_a_cheque_advance_goes_to_the_cheque_register(db: Session) -> None:
    deal = priced_deal(db)
    summary = AdvanceService(db, accounts_user()).create(
        deal,
        advance(
            payment_mode="Cheque",
            reference_no="000123",
            bank_name="HDFC",
            cheque_date=TODAY,
            bank_account_id=bank_id(db),
        ),
    )
    assert db.get(Receipt, summary.items[0].receipt_id).cheque_id is not None


def test_the_sales_receipt_rules_for_order_advances_still_hold(db: Session) -> None:
    sales = SalesAccountService(db, accounts_user())
    base = dict(customer_id=50, branch_id=BRANCH, receipt_date=TODAY, receipt_type="Order advance", payment_mode="Cash",
                amount=Decimal(500))  # fmt: skip
    with pytest.raises(ApiError, match="which sales order"):
        sales.create_receipt(ReceiptCreate(**base))
    other_type = dict(base, receipt_type="Advance")
    with pytest.raises(ApiError, match="Only an order advance"):
        sales.create_receipt(ReceiptCreate(**other_type), opportunity_id=1)
    with pytest.raises(ApiError, match="not both"):
        sales.create_receipt(ReceiptCreate(**dict(base, sales_order_id=1)), opportunity_id=1)
