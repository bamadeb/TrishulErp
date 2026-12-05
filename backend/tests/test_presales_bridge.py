"""Pre-sales phase 3: quotations, stock and the customer account seen from a deal."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.modules.presales.bridge_service import DealBridgeService
from trishul_api.modules.presales.opportunity_schemas import ConvertLead
from trishul_api.modules.presales.opportunity_service import OpportunityService

from .sqlite_db import insert_row
from .test_presales_opportunities import (
    BRANCH,
    BRAND,
    CO,
    OTHER_BRANCH,
    TABLES,
    boss_user,
    build_engine,
    make_deal,
    qualified_lead,
    sales_user,
)

EXTRA_TABLES = [
    "core.uom", "core.hsn_sac", "acc.gst_rate", "core.item_category", "core.item", "core.location",
    "inv.stock_lot", "inv.lot_balance", "sal.price_list", "sal.price_list_item", "sal.quotation",
]  # fmt: skip


@pytest.fixture
def bridge_db() -> Session:
    from trishul_api.db import set_audit_context

    e = build_engine([*TABLES, *EXTRA_TABLES])
    insert_row(e, "core.uom", id=1, code="NOS", name="Numbers")
    insert_row(e, "core.item_category", id=1, code="MC", name="Machines")
    insert_row(e, "core.location", id=1, branch_id=BRANCH, code="MAIN", name="Main yard", location_type="Warehouse")
    session = Session(e, expire_on_commit=False)
    set_audit_context(session, user_id=5, source="Web", ip_address="127.0.0.1")
    return session


def add_item(db: Session, **kw: object) -> int:
    values = dict(company_id=CO, item_code="EX210-STD", description="Excavator EX210 standard", principal_id=BRAND,
                  category_id=1, uom_id=1, item_type="Stock")  # fmt: skip
    values.update(kw)
    return insert_row(db.get_bind(), "core.item", **values)  # type: ignore[arg-type]


def add_stock(db: Session, item_id: int, qty: int) -> None:
    lot = insert_row(db.get_bind(), "inv.stock_lot", item_id=item_id, lot_no="L1")  # type: ignore[arg-type]
    insert_row(db.get_bind(), "inv.lot_balance", stock_lot_id=lot, item_id=item_id, location_id=1, qty_on_hand=qty)  # type: ignore[arg-type]


def add_quotation(db: Session, deal_customer: int, **kw: object) -> int:
    values = dict(
        quotation_no="BBSR/Q/1", principal_id=BRAND, branch_id=BRANCH, customer_id=deal_customer,
        quotation_type="Machine", quotation_date=date.today(), status="Draft", current_version=1,
        subtotal=Decimal(100), discount_total=Decimal(0), tax_total=Decimal(18), total=Decimal(118),
    )  # fmt: skip
    values.update(kw)
    return insert_row(db.get_bind(), "sal.quotation", **values)  # type: ignore[arg-type]


def deal_for(db: Session) -> tuple[int, int]:
    deal = make_deal(db)
    return deal, OpportunityService(db, sales_user()).get(deal).customer_id


# ---------------------------------------------------------------- quotations


def test_link_list_and_unlink_a_quotation(bridge_db: Session) -> None:
    deal, customer = deal_for(bridge_db)
    quotation = add_quotation(bridge_db, customer)
    bridge = DealBridgeService(bridge_db, sales_user())
    linked = bridge.link(deal, quotation)
    assert [q.quotation_no for q in linked] == ["BBSR/Q/1"] and linked[0].total == Decimal(118)
    assert bridge.link(deal, quotation)[0].id == quotation  # linking twice is harmless
    assert bridge.unlink(deal, quotation) == []


def test_a_quotation_for_another_customer_or_brand_cannot_be_linked(bridge_db: Session) -> None:
    deal, customer = deal_for(bridge_db)
    bridge = DealBridgeService(bridge_db, sales_user())
    with pytest.raises(ApiError, match="another customer"):
        bridge.link(deal, add_quotation(bridge_db, 50, quotation_no="Q-OTHER-CUST"))
    with pytest.raises(ApiError, match="another brand"):
        bridge.link(deal, add_quotation(bridge_db, customer, quotation_no="Q-OTHER-BRAND", principal_id=99))


def test_a_quotation_belongs_to_one_deal(bridge_db: Session) -> None:
    deal, customer = deal_for(bridge_db)
    # A second deal of the same customer (the lead's phone matches the customer just created).
    lead_id = qualified_lead(bridge_db, phone="9437012345", company_name="Nayak Earthmovers")
    second = (
        OpportunityService(bridge_db, sales_user()).convert_lead(lead_id, ConvertLead(existing_customer_id=customer)).id
    )
    quotation = add_quotation(bridge_db, customer)
    bridge = DealBridgeService(bridge_db, sales_user())
    bridge.link(deal, quotation)
    with pytest.raises(Conflict, match="another deal"):
        bridge.link(second, quotation)


def test_a_converted_quotation_stays_linked_and_linking_needs_the_permission(bridge_db: Session) -> None:
    deal, customer = deal_for(bridge_db)
    quotation = add_quotation(bridge_db, customer, status="Converted", opportunity_id=deal)
    with pytest.raises(Conflict, match="stays with its deal"):
        DealBridgeService(bridge_db, sales_user()).unlink(deal, quotation)
    with pytest.raises(Forbidden):
        DealBridgeService(bridge_db, sales_user(permissions=frozenset({"pre.opportunity.view"}))).link(deal, quotation)


def test_submitted_quotation_past_its_validity_shows_expired(bridge_db: Session) -> None:
    deal, customer = deal_for(bridge_db)
    add_quotation(
        bridge_db, customer, status="Submitted", valid_until=date.today() - timedelta(days=2), opportunity_id=deal
    )
    assert DealBridgeService(bridge_db, sales_user()).quotations(deal)[0].state == "Expired"


def test_other_branches_and_other_owners_cannot_reach_the_deal_quotes(bridge_db: Session) -> None:
    deal, customer = deal_for(bridge_db)
    quotation = add_quotation(bridge_db, customer)
    outsider = boss_user(branch_ids=frozenset({OTHER_BRANCH}))
    with pytest.raises(NotFound):
        DealBridgeService(bridge_db, outsider).quotations(deal)
    assert DealBridgeService(bridge_db, boss_user()).link(deal, quotation)


# ---------------------------------------------------------------- stock and price


def test_availability_prefers_items_linked_to_the_model(bridge_db: Session) -> None:
    deal, _ = deal_for(bridge_db)  # quantity 2, model EX210
    linked = add_item(bridge_db, item_code="LINKED", description="Linked machine", machine_model_id=7)
    add_item(bridge_db, item_code="EX210-NOTE", description="Mentions the code only")
    add_stock(bridge_db, linked, 3)
    result = DealBridgeService(bridge_db, sales_user()).availability(deal)
    assert [i.item_code for i in result.items] == ["LINKED"] and result.items[0].matched_by == "Model"
    assert result.total_on_hand == 3 and result.is_enough and result.quantity_needed == 2
    assert result.items[0].stock[0].location_name == "Main yard" and result.note is None


def test_availability_falls_back_to_the_model_code_and_says_so(bridge_db: Session) -> None:
    deal, _ = deal_for(bridge_db)
    only = add_item(bridge_db, item_code="EX210-STD")
    add_stock(bridge_db, only, 1)
    result = DealBridgeService(bridge_db, sales_user()).availability(deal)
    assert result.items[0].matched_by == "Code" and not result.is_enough
    assert "only mention EX210" in (result.note or "")


def test_availability_without_any_item_explains_what_to_do(bridge_db: Session) -> None:
    deal, _ = deal_for(bridge_db)
    result = DealBridgeService(bridge_db, sales_user()).availability(deal)
    assert result.items == [] and not result.is_enough and "Link the item" in (result.note or "")


def test_items_of_another_brand_are_not_offered(bridge_db: Session) -> None:
    deal, _ = deal_for(bridge_db)
    add_item(bridge_db, item_code="EX210-X", principal_id=99, machine_model_id=7)
    assert DealBridgeService(bridge_db, sales_user()).availability(deal).items == []


# ---------------------------------------------------------------- customer account


def test_the_customer_account_needs_a_sales_account_permission(bridge_db: Session) -> None:
    deal, _ = deal_for(bridge_db)
    with pytest.raises(Forbidden):
        DealBridgeService(bridge_db, sales_user()).customer_account(deal)


def test_outstanding_quotations_are_those_the_customer_has_not_answered(bridge_db: Session) -> None:
    deal, customer = deal_for(bridge_db)
    waiting = add_quotation(
        bridge_db, customer, status="Sent", valid_until=date.today() + timedelta(days=5), opportunity_id=deal
    )
    add_quotation(bridge_db, customer, status="Accepted", opportunity_id=deal)
    add_quotation(bridge_db, customer, status="Draft", opportunity_id=deal)
    rows = DealBridgeService(bridge_db, sales_user()).outstanding()
    assert [r.id for r in rows] == [waiting] and rows[0].days_left == 5 and rows[0].state == "Sent"
    assert rows[0].opportunity_id == deal and rows[0].opportunity_no == "BBSR/OP/00001"


def test_availability_covers_every_machine_of_a_deal(bridge_db: Session) -> None:
    from trishul_api.modules.presales.opportunity_schemas import DealItemIn, OpportunityUpdate

    deal, _ = deal_for(bridge_db)
    linked = add_item(bridge_db, item_code="LINKED", description="Linked machine", machine_model_id=7)
    add_stock(bridge_db, linked, 1)
    service = OpportunityService(bridge_db, sales_user())
    view = service.get(deal)
    service.update(
        deal,
        view.row_version,
        OpportunityUpdate(
            contact_id=view.contact_id,
            items=[DealItemIn(machine_model_id=7, quantity=1), DealItemIn(machine_model_id=7, quantity=4)],
        ),
    )
    result = DealBridgeService(bridge_db, sales_user()).availability(deal)
    assert [(line.quantity_needed, line.is_enough) for line in result.lines] == [(1, True), (4, False)]
    assert result.quantity_needed == 1 and result.is_enough is False  # the deal as a whole is not covered
