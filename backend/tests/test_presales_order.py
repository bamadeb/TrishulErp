# ruff: noqa: E501, RUF028
"""Pre-sales phase 5: winning a deal turns its accepted quotation into a sales order and moves the advances onto it."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict, Forbidden
from trishul_api.db import set_audit_context
from trishul_api.db.models import (
    ExchangeMachine,
    Opportunity,
    Quotation,
    Receipt,
    SalesOrder,
    SalesOrderLine,
)
from trishul_api.modules.presales.advance_schemas import AdvanceCreate
from trishul_api.modules.presales.advance_service import AdvanceService
from trishul_api.modules.presales.deal_order_schemas import ConvertToOrder, ExchangeIn, InstallationCall
from trishul_api.modules.presales.deal_order_service import DealOrderService
from trishul_api.modules.presales.finance_schemas import FinanceApplicationIn, FinanceNote, FinancerIn
from trishul_api.modules.presales.finance_service import FinanceService
from trishul_api.modules.presales.opportunity_schemas import AdvanceStage, OpportunityUpdate
from trishul_api.modules.presales.opportunity_service import OpportunityService

from .sqlite_db import insert_row
from .test_presales_finance import (
    ALL_TABLES,
    FINANCE_PERMS,
    accounts_user,
    bank_id,
    manager,
    priced_deal,
)
from .test_presales_opportunities import BOSS_PERMS, BRANCH, BRAND, CO, boss_user, build_engine, sales_user

ORDER_TABLES = list(
    dict.fromkeys(
        [
            *ALL_TABLES, "sal.quotation", "sal.quotation_version", "sal.quotation_line", "sal.sales_order",
            "sal.sales_order_line", "sal.exchange_machine", "sal.delivery_note", "sal.delivery_note_line", "sal.sales_invoice_line", "sal.credit_note", "sal.credit_note_line", "core.location", "inv.stock_reservation", "svc.service_call", "core.uom", "core.hsn_sac",
            "acc.gst_rate", "core.item_category", "core.item", "core.payment_terms", "core.state", "core.customer_site",
            "core.number_series", "pre.financer", "pre.finance_application", "pre.order_advance",
        ]
    )
)  # fmt: skip
ORDER_PERMS = BOSS_PERMS | {"sal.order.manage", "sal.quotation.manage", "pre.finance.manage", "svc.call.create"}


def closer(**kw: object):
    return boss_user(permissions=ORDER_PERMS | FINANCE_PERMS | {"pre.master.manage"}, **kw)


@pytest.fixture
def db() -> Session:
    from datetime import date as _date

    engine = build_engine(ORDER_TABLES)
    start = _date(_date.today().year if _date.today().month >= 4 else _date.today().year - 1, 4, 1)
    with engine.begin() as c:
        c.execute(text("update core.company set accounting_start_date = :d"), {"d": start})
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=9, username="accounts@t.co", cognito_sub="s9")
    for doc, prefix in (
        ("CUSTOMER_RECEIPT", "BBSR/RC/"),
        ("SALES_ORDER", "BBSR/SO/"),
        ("FINANCE_APPLICATION", "BBSR/FA/"),
    ):
        insert_row(engine, "core.number_series", company_id=CO, branch_id=BRANCH, document_type=doc, prefix=prefix,
                   next_number=1, padding=3)  # fmt: skip
    insert_row(engine, "core.uom", id=1, code="NOS", name="Numbers")
    insert_row(engine, "core.item_category", id=1, code="MC", name="Machines")
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=9, source="Web", ip_address="127.0.0.1")
    from trishul_api.modules.acc.bank_schemas import BankAccountCreate
    from trishul_api.modules.acc.bank_service import BankService
    from trishul_api.modules.acc.coa_service import ChartService
    from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
    from trishul_api.modules.acc.fiscal_service import FiscalYearService

    from .test_acc_chart import _seed_standard_chart

    _seed_standard_chart(engine)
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


def machine_item(db: Session) -> int:
    return insert_row(db.get_bind(), "core.item", company_id=CO, item_code="EX210", description="Excavator EX210",  # type: ignore[arg-type]
                      principal_id=BRAND, category_id=1, uom_id=1, item_type="Stock", machine_model_id=7)  # fmt: skip


def accepted_quote(db: Session, deal: int, status: str = "Accepted", price: str = "2000000") -> int:
    customer = OpportunityService(db, sales_user()).get(deal).customer_id
    item = machine_item(db)
    quotation = insert_row(
        db.get_bind(), "sal.quotation",  # type: ignore[arg-type]
        quotation_no="BBSR/QT/1", principal_id=BRAND, branch_id=BRANCH, customer_id=customer, quotation_type="Machine",
        quotation_date=date.today(), status=status, current_version=1, subtotal=Decimal(price), discount_total=Decimal(0),
        tax_total=Decimal(0), total=Decimal(price), opportunity_id=deal,
    )  # fmt: skip
    insert_row(
        db.get_bind(), "sal.quotation_line",  # type: ignore[arg-type]
        quotation_id=quotation, version_no=1, line_no=10, item_id=item, description="Excavator EX210", quantity=Decimal(2),
        unit_price=Decimal(price) / 2, discount_pct=Decimal(0), discount_amount=Decimal(0), gst_pct=Decimal(0),
        taxable_value=Decimal(price), tax_amount=Decimal(0), line_total=Decimal(price), uom_id=1,
    )  # fmt: skip
    return quotation


def to_last_stage(db: Session, deal: int) -> None:
    service = OpportunityService(db, closer())
    while service.get(deal).current_stage_name != "Stage 3":
        service.advance(deal, AdvanceStage(override=True, remarks="test"))


def data(quotation: int, **kw: object) -> ConvertToOrder:
    return ConvertToOrder(quotation_id=quotation, customer_po_no="PO-1", **kw)  # type: ignore[arg-type]


# ---------------------------------------------------------------- winning


def test_winning_makes_the_order_marks_the_deal_won_and_moves_the_advances(db: Session) -> None:
    deal = priced_deal(db)
    bank = FinanceService(db, manager()).create_financer(FinancerIn(code="HDFC", name="HDFC", financer_type="Bank")).id
    FinanceService(db, closer()).create(deal, FinanceApplicationIn(financer_id=bank, loan_amount=Decimal(1500000)))
    AdvanceService(db, accounts_user()).create(
        deal, AdvanceCreate(amount=Decimal(100000), payment_mode="NEFT", reference_no="U1", bank_account_id=bank_id(db))
    )
    AdvanceService(db, accounts_user()).create(
        deal, AdvanceCreate(amount=Decimal(50000), payment_mode="NEFT", reference_no="U2", bank_account_id=bank_id(db))
    )
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    result = DealOrderService(db, closer()).convert(
        deal, data(quotation, expected_delivery_date=date.today(), override=True, remarks="test")
    )
    order = db.get(SalesOrder, result.order_id)
    assert result.order_no == "BBSR/SO/001" and order.status == "Draft" and order.quotation_id == quotation
    assert order.customer_po_no == "PO-1" and order.total == Decimal(2000000)
    assert db.scalars(select(SalesOrderLine).where(SalesOrderLine.sales_order_id == order.id)).all()[0].quantity == 2
    assert db.get(Quotation, quotation).status == "Converted"
    won = db.get(Opportunity, deal)
    assert won.status == "Won" and won.won_sales_order_id == order.id and won.closed_at is not None
    assert order.salesperson_employee_id == won.salesperson_employee_id
    assert order.finance_mode == "Financed" and order.finance_application_id is not None
    assert result.finance_application_no == "BBSR/FA/001"
    receipts = db.scalars(select(Receipt).where(Receipt.sales_order_id == order.id)).all()
    assert len(receipts) == 2 and all(r.opportunity_id == deal for r in receipts)
    assert order.advance_received == Decimal(150000) and result.advance_received == Decimal(150000)
    # The deal's advance list now shows the order number.
    items = AdvanceService(db, closer()).summary(deal).items
    assert {i.order_no for i in items} == {order.order_no}


def test_the_sop_must_be_complete_unless_overridden_with_a_reason(db: Session) -> None:
    deal = priced_deal(db)
    quotation = accepted_quote(db, deal)
    with pytest.raises(Conflict, match="SOP is not complete"):
        DealOrderService(db, closer()).convert(deal, data(quotation))
    with pytest.raises(Forbidden, match="override"):
        DealOrderService(db, sales_user(permissions=ORDER_PERMS - {"pre.opportunity.stage.override"})).convert(
            deal, data(quotation, override=True, remarks="x")
        )
    with pytest.raises(ApiError, match="Say why"):
        DealOrderService(db, closer()).convert(deal, data(quotation, override=True))


def test_a_deal_at_the_last_stage_with_nothing_open_needs_no_override(db: Session) -> None:
    deal = priced_deal(db)
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)  # stage 3 has no tasks in the test SOP
    result = DealOrderService(db, closer()).convert(deal, data(quotation))
    assert result.status == "Draft"


def test_only_a_linked_accepted_quotation_can_win(db: Session) -> None:
    deal = priced_deal(db)
    to_last_stage(db, deal)
    draft = accepted_quote(db, deal, status="Draft")
    with pytest.raises(Conflict, match="only an accepted"):
        DealOrderService(db, closer()).convert(deal, data(draft))
    db.execute(text("update sal.quotation set opportunity_id = null"))
    with pytest.raises(ApiError, match="Link the quotation"):
        DealOrderService(db, closer()).convert(deal, data(draft))


def test_winning_needs_both_permissions_and_an_open_deal(db: Session) -> None:
    deal = priced_deal(db)
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    with pytest.raises(Forbidden):
        DealOrderService(db, sales_user()).convert(deal, data(quotation))
    from trishul_api.modules.presales.opportunity_schemas import OpportunityNote

    OpportunityService(db, closer()).hold(deal, OpportunityNote())
    with pytest.raises(Conflict, match="on hold"):
        DealOrderService(db, closer()).convert(deal, data(quotation))


def test_a_won_deal_cannot_be_won_again(db: Session) -> None:
    deal = priced_deal(db)
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    DealOrderService(db, closer()).convert(deal, data(quotation))
    with pytest.raises(Conflict, match="already won"):
        DealOrderService(db, closer()).convert(deal, data(quotation))
    assert db.scalars(select(SalesOrder)).all().__len__() == 1


def test_a_converted_quotation_whose_deal_was_not_marked_won_is_finished_not_duplicated(db: Session) -> None:
    deal = priced_deal(db)
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    first = DealOrderService(db, closer()).convert(deal, data(quotation))
    # The second step failed in the past: the deal is still open though the quotation became an order.
    db.execute(text("update pre.opportunity set status = 'Open', won_sales_order_id = null, closed_at = null"))
    again = DealOrderService(db, closer()).convert(deal, data(quotation))
    assert again.order_id == first.order_id and len(db.scalars(select(SalesOrder)).all()) == 1
    assert db.get(Opportunity, deal).status == "Won"


def test_a_cash_deal_makes_a_cash_order_and_a_rejected_loan_is_not_carried(db: Session) -> None:
    deal = priced_deal(db)
    bank = FinanceService(db, manager()).create_financer(FinancerIn(code="HDFC", name="HDFC", financer_type="Bank")).id
    service = FinanceService(db, closer())
    app = service.create(deal, FinanceApplicationIn(financer_id=bank, loan_amount=Decimal(1000000)))
    service.reject(app.id, FinanceNote(note="no"))
    opportunities = OpportunityService(db, closer())
    view = opportunities.get(deal)
    opportunities.update(
        deal, view.row_version, OpportunityUpdate(quantity=view.quantity, estimated_value=2500000, finance_mode="Cash")
    )
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    result = DealOrderService(db, closer()).convert(deal, data(quotation))
    assert result.finance_mode == "Cash" and result.finance_application_no is None


# ---------------------------------------------------------------- exchange machine and installation


def test_the_exchange_machine_is_recorded_on_the_order(db: Session) -> None:
    deal = priced_deal(db)
    with pytest.raises(Conflict, match="no sales order"):
        DealOrderService(db, closer()).set_exchange(deal, ExchangeIn(make="CAT"))
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    DealOrderService(db, closer()).convert(deal, data(quotation))
    service = DealOrderService(db, closer())
    first = service.set_exchange(
        deal, ExchangeIn(make="CAT", model="320D", year_of_manufacture=2014, evaluated_value=Decimal(900000))
    )
    assert first.status == "Evaluated" and db.get(Opportunity, deal).is_exchange_offered
    second = service.set_exchange(
        deal,
        ExchangeIn(
            make="CAT", model="320D", evaluated_value=Decimal(900000), agreed_value=Decimal(850000), status="Agreed"
        ),
    )
    assert second.id == first.id and second.agreed_value == Decimal(850000)
    assert len(db.scalars(select(ExchangeMachine)).all()) == 1
    assert service.order(deal).exchange.status == "Agreed"
    with pytest.raises(ApiError, match="evaluated value"):
        service.set_exchange(deal, ExchangeIn(make="CAT", agreed_value=Decimal(1)))


def test_installation_call_goes_to_service_once(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    deal = priced_deal(db)
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    DealOrderService(db, closer()).convert(deal, data(quotation))
    for code, value_type in (("CALL_TYPE", ["INSTALLATION", "PDI"]), ("CALL_SOURCE", ["SALES_PERSON"])):
        type_id = insert_row(db.get_bind(), "core.lookup_type", code=code, name=code)  # type: ignore[arg-type]
        for v in value_type:
            insert_row(db.get_bind(), "core.lookup_value", lookup_type_id=type_id, code=v, label=v.title())  # type: ignore[arg-type]
    seen: dict[str, object] = {}

    def fake_create(self: object, scope: object, payload: object) -> object:
        seen["scope"], seen["payload"] = scope, payload
        call_id = insert_row(db.get_bind(), "svc.service_call", call_no="BBSR/SC/1", company_id=CO, branch_id=BRANCH, principal_id=BRAND,  # type: ignore[arg-type]
                             customer_id=payload.customer_id, call_source_lookup_id=1, call_type_lookup_id=1,  # type: ignore[attr-defined]
                             complaint_description="x", caller_phone="9437012345", received_at=date.today(), current_status="Logged")  # fmt: skip
        return type("Item", (), {"id": call_id})()

    monkeypatch.setattr("trishul_api.modules.presales.deal_order_service.ServiceCallService.create", fake_create)
    service = DealOrderService(db, closer())
    with pytest.raises(Forbidden):
        DealOrderService(db, boss_user(permissions=ORDER_PERMS - {"svc.call.create"})).request_installation(
            deal, InstallationCall()
        )
    result = service.request_installation(deal, InstallationCall(notes="Site is ready"))
    assert result.service_call_no == "BBSR/SC/1"
    payload = seen["payload"]
    assert payload.caller_phone == "9437012345" and payload.caller_name == "Ramesh Nayak"  # the deal's contact
    assert (
        "installation of ex210" in payload.complaint_description.lower()
        and "Site is ready" in payload.complaint_description
    )
    assert seen["scope"].branch_id == BRANCH
    with pytest.raises(Conflict, match="already has an installation call"):
        service.request_installation(deal, InstallationCall())


def test_the_order_of_an_open_deal_is_empty(db: Session) -> None:
    deal = priced_deal(db)
    assert DealOrderService(db, closer()).order(deal) is None
    with pytest.raises(Conflict, match="no sales order"):
        DealOrderService(db, closer()).request_installation(deal, InstallationCall())


def test_a_deal_reopens_when_its_order_was_cancelled_and_can_be_won_again(db: Session) -> None:
    from trishul_api.modules.presales.deal_order_schemas import ReopenDeal

    deal = priced_deal(db)
    quotation = accepted_quote(db, deal)
    to_last_stage(db, deal)
    first = DealOrderService(db, closer()).convert(deal, data(quotation))
    with pytest.raises(Conflict, match="not cancelled"):
        DealOrderService(db, closer()).reopen(deal, ReopenDeal(note="customer changed mind"))
    db.execute(text("update sal.sales_order set status = 'Cancelled'"))
    db.commit()
    with pytest.raises(Forbidden):
        DealOrderService(db, boss_user(permissions={"pre.opportunity.view"})).reopen(
            deal, ReopenDeal(note="customer changed mind")
        )
    view = DealOrderService(db, closer()).reopen(deal, ReopenDeal(note="customer changed mind"))
    assert view.status == "Open"
    reopened = db.get(Opportunity, deal)
    assert reopened.won_sales_order_id is None and reopened.closed_at is None
    assert db.get(Quotation, quotation).status == "Accepted"  # it can be converted again, or revised
    history = db.execute(
        text(
            "select remarks from core.status_history where entity_type = 'pre.opportunity' and to_status = 'Open' order by id desc"
        )
    ).first()
    assert history is not None and "cancelled" in history[0] and "customer changed mind" in history[0]
    with pytest.raises(Conflict, match="not won"):
        DealOrderService(db, closer()).reopen(deal, ReopenDeal(note="again"))
    second = DealOrderService(db, closer()).convert(deal, data(quotation))
    assert second.order_id != first.order_id and db.get(Opportunity, deal).status == "Won"
