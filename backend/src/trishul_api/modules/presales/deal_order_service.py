"""Winning a deal: the accepted quotation becomes a draft sales order, and everything the deal collected moves onto it.

    deal (Open, at the last SOP stage) + accepted quotation --convert--> sales order (Draft) and deal Won

  * the order is made by the sales quotation conversion (same lines, prices and tax), so nothing is retyped;
  * the deal becomes Won and points at the order (pre.opportunity.won_sales_order_id);
  * booking advances received for the deal (receipts pointing at the deal) now point at the order too, and are
    counted in the order's advance_received, so the invoice logic sets them against the bill as for any order advance;
  * the order carries the deal's payment mode, its loan application and its salesperson.

The quotation conversion saves its own transaction, so winning is two steps: if the second fails after the order was
made, asking again finds the converted quotation and finishes the first deal's side (resume), never a second order.
Reserving stock, approving the order (credit check) and delivering stay in Sales and Inventory.
"""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.db.models import (
    Contact,
    Customer,
    ExchangeMachine,
    FinanceApplication,
    LookupType,
    LookupValue,
    MachineModel,
    Opportunity,
    Quotation,
    Receipt,
    SalesOrder,
    ServiceCall,
    StatusHistory,
)
from trishul_api.modules.presales.common import (
    OPP_MANAGE,
    OPP_STAGE_OVERRIDE,
    err,
    now,
    require,
    visible_opportunities,
)
from trishul_api.modules.presales.deal_order_schemas import (
    ConvertToOrder,
    DealOrder,
    ExchangeIn,
    ExchangeOut,
    InstallationCall,
    ReopenDeal,
)
from trishul_api.modules.presales.opportunity_schemas import OpportunityDetail
from trishul_api.modules.presales.opportunity_service import ENTITY, OpportunityService
from trishul_api.modules.sal.common import ORDER_MANAGE
from trishul_api.modules.sal.quotation_schemas import ConvertQuotation
from trishul_api.modules.sal.quotation_service import QuotationService
from trishul_api.modules.service.schemas import ServiceCallCreate
from trishul_api.modules.service.service import ServiceCallService

ZERO = Decimal(0)
_LOAN_PRIORITY = {"Disbursed": 0, "Sanctioned": 1, "Submitted": 2, "Docs pending": 3}
SERVICE_CALL_CREATE = "svc.call.create"


class DealOrderService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ read

    def order(self, opportunity_id: int) -> DealOrder | None:
        opp = self._deal(opportunity_id)
        if opp.won_sales_order_id is None:
            return None
        order = self._db.get(SalesOrder, opp.won_sales_order_id)
        if order is None:
            return None
        app_no = (
            self._db.scalar(
                select(FinanceApplication.application_no).where(FinanceApplication.id == order.finance_application_id)
            )
            if order.finance_application_id
            else None
        )
        call_no = (
            self._db.scalar(select(ServiceCall.call_no).where(ServiceCall.id == order.service_call_id))
            if order.service_call_id
            else None
        )
        exchange = self._db.scalar(
            select(ExchangeMachine).where(ExchangeMachine.sales_order_id == order.id, ExchangeMachine.is_active)
        )
        return DealOrder(
            order_id=order.id,
            order_no=order.order_no,
            order_date=order.order_date,
            status=order.status,
            total=order.total,
            advance_received=order.advance_received,
            credit_check_status=order.credit_check_status,
            expected_delivery_date=order.expected_delivery_date,
            customer_po_no=order.customer_po_no,
            finance_mode=order.finance_mode,
            finance_application_no=app_no,
            service_call_id=order.service_call_id,
            service_call_no=call_no,
            exchange=ExchangeOut.model_validate(exchange) if exchange else None,
            won_at=opp.closed_at,
        )

    # ------------------------------------------------------------------ win

    def convert(self, opportunity_id: int, data: ConvertToOrder) -> DealOrder:
        require(self._actor, OPP_MANAGE, "Winning a deal needs the opportunity permission.")
        require(self._actor, ORDER_MANAGE, "Making a sales order needs the sales order permission.")
        opp = self._deal(opportunity_id)
        if opp.status == "Won":
            raise Conflict(f"Deal {opp.opportunity_no} is already won.")
        if opp.status != "Open":
            raise Conflict(f"Deal {opp.opportunity_no} is {opp.status.lower()}; only an open deal can be won.")
        quotation = self._db.get(Quotation, data.quotation_id)
        if quotation is None or quotation.opportunity_id != opp.id:
            raise err("quotationId", "Link the quotation to this deal first (Quotations on the deal).")

        gaps = OpportunityService(self._db, self._actor).sop_gaps(opp)
        remarks = None
        if gaps:
            if not data.override:
                raise Conflict("The SOP is not complete: " + "; ".join(gaps) + ".")
            if not self._actor.can(OPP_STAGE_OVERRIDE):
                raise Forbidden("Winning a deal with the SOP incomplete needs the stage override permission.")
            if not data.remarks:
                raise err("remarks", "Say why the SOP is skipped.")
            remarks = f"SOP override: {data.remarks}"

        if quotation.status == "Converted":
            order = self._db.scalar(
                select(SalesOrder)
                .where(SalesOrder.quotation_id == quotation.id, SalesOrder.status != "Cancelled")
                .order_by(SalesOrder.id.desc())
            )
            if order is None:
                raise Conflict(f"Quotation {quotation.quotation_no} is converted but its order cannot be found.")
        elif quotation.status == "Accepted":
            made = QuotationService(self._db, self._actor).convert(
                quotation.id,
                ConvertQuotation(
                    customer_po_no=data.customer_po_no,
                    customer_po_date=data.customer_po_date,
                    expected_delivery_date=data.expected_delivery_date,
                    is_prepaid=data.is_prepaid,
                ),
            )
            order = self._db.get(SalesOrder, made.id)
            assert order is not None
        else:
            raise Conflict(
                f"Quotation {quotation.quotation_no} is {quotation.status.lower()}; only an accepted quotation "
                "can become an order. Record the customer's acceptance on the quotation first."
            )
        self._win(opp, order, remarks)
        result = self.order(opp.id)
        assert result is not None
        return result

    def reopen(self, opportunity_id: int, data: ReopenDeal) -> OpportunityDetail:
        """A won deal whose sales order was cancelled is open again, so it can be quoted and won afresh.

        The cancelled order stays on record (in the deal's history). A quotation that only produced cancelled orders
        goes back to Accepted: it can be converted again, or revised first.
        """
        require(self._actor, OPP_MANAGE, "Reopening a deal needs the opportunity permission.")
        opp = self._deal(opportunity_id)
        if opp.status != "Won" or opp.won_sales_order_id is None:
            raise Conflict(f"Deal {opp.opportunity_no} is not won, so there is nothing to reopen.")
        order = self._db.get(SalesOrder, opp.won_sales_order_id)
        if order is None:
            raise NotFound("The deal's sales order was not found.")
        if order.status != "Cancelled":
            raise Conflict(
                f"Order {order.order_no} is {order.status.lower()}, not cancelled. Cancel it in Sales first; "
                "an order that goods have left for is closed, not cancelled, and its deal stays won."
            )
        stamp = now()
        for quotation in self._db.scalars(select(Quotation).where(Quotation.opportunity_id == opp.id)):
            live = self._db.scalar(
                select(SalesOrder.id).where(SalesOrder.quotation_id == quotation.id, SalesOrder.status != "Cancelled")
            )
            if quotation.status == "Converted" and live is None:
                quotation.status = "Accepted"
                quotation.updated_at, quotation.updated_by_user_id = stamp, self._actor.id
        opp.status = "Open"
        opp.won_sales_order_id = None
        opp.closed_at = None
        opp.updated_at, opp.updated_by_user_id = stamp, self._actor.id
        self._db.add(
            StatusHistory(
                entity_type=ENTITY, entity_id=opp.id, from_status="Won", to_status="Open",
                changed_by_user_id=self._actor.id, changed_at=stamp,
                remarks=f"Reopened: order {order.order_no} was cancelled. {data.note}",
            )
        )  # fmt: skip
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError("The deal could not be reopened; someone else changed it. Reload and try again.") from error
        return OpportunityService(self._db, self._actor).get(opp.id)

    def _win(self, opp: Opportunity, order: SalesOrder, remarks: str | None) -> None:
        stamp = now()
        order.salesperson_employee_id = opp.salesperson_employee_id
        order.finance_mode = "Financed" if opp.finance_mode == "Financed" else "Cash"
        application = self._loan(opp)
        if application is not None:
            order.finance_application_id = application.id
        # Advances taken for the deal now belong to its order.
        advances = list(
            self._db.scalars(
                select(Receipt).where(
                    Receipt.opportunity_id == opp.id,  # type: ignore[attr-defined]
                    Receipt.sales_order_id.is_(None),
                    Receipt.receipt_type == "Order advance",
                    Receipt.status == "Posted",
                )
            )
        )
        moved = ZERO
        for receipt in advances:
            receipt.sales_order_id = order.id
            receipt.updated_at, receipt.updated_by_user_id = stamp, self._actor.id
            moved += receipt.amount
        order.advance_received = (order.advance_received or ZERO) + moved
        order.updated_at, order.updated_by_user_id = stamp, self._actor.id
        previous = opp.status
        opp.status = "Won"
        opp.won_sales_order_id = order.id
        opp.closed_at = stamp
        opp.updated_at, opp.updated_by_user_id = stamp, self._actor.id
        note = f"Order {order.order_no}" + (f"; {remarks}" if remarks else "")
        if moved:
            note += f"; advance Rs {moved} moved to the order"
        self._db.add(
            StatusHistory(
                entity_type=ENTITY, entity_id=opp.id, from_status=previous, to_status="Won",
                changed_by_user_id=self._actor.id, changed_at=stamp, remarks=note,
            )
        )  # fmt: skip
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError(
                f"Order {order.order_no} was made but the deal could not be marked won. "
                "Win the deal again with the same quotation to finish."
            ) from error

    def _loan(self, opp: Opportunity) -> FinanceApplication | None:
        apps = list(
            self._db.scalars(
                select(FinanceApplication).where(
                    FinanceApplication.opportunity_id == opp.id, FinanceApplication.status != "Rejected"
                )
            )
        )
        return min(apps, key=lambda a: (_LOAN_PRIORITY.get(a.status, 9), -a.id), default=None)

    # ------------------------------------------------------------------ exchange machine

    def set_exchange(self, opportunity_id: int, data: ExchangeIn) -> ExchangeOut:
        require(self._actor, OPP_MANAGE, "Recording an exchange machine needs the opportunity permission.")
        opp = self._deal(opportunity_id)
        order = self._won_order(opp)
        if order.status in ("Closed", "Cancelled"):
            raise Conflict(f"Order {order.order_no} is {order.status.lower()}.")
        if data.agreed_value is not None and data.evaluated_value is None:
            raise err("evaluatedValue", "Record the evaluated value before the agreed value.")
        row = self._db.scalar(
            select(ExchangeMachine).where(ExchangeMachine.sales_order_id == order.id, ExchangeMachine.is_active)
        )
        if row is None:
            row = ExchangeMachine(
                sales_order_id=order.id, customer_id=opp.customer_id, created_by_user_id=self._actor.id
            )
            self._db.add(row)
        else:
            row.updated_at, row.updated_by_user_id = now(), self._actor.id
        row.make, row.model, row.serial_number = data.make, data.model, data.serial_number
        row.year_of_manufacture, row.hmr = data.year_of_manufacture, data.hmr
        row.evaluated_value, row.agreed_value, row.status = data.evaluated_value, data.agreed_value, data.status
        row.evaluated_by_employee_id = row.evaluated_by_employee_id or self._actor.employee_id
        if not opp.is_exchange_offered:
            opp.is_exchange_offered = True
            opp.updated_at, opp.updated_by_user_id = now(), self._actor.id
        self._db.flush()
        self._db.commit()
        self._db.refresh(row)
        return ExchangeOut.model_validate(row)

    # ------------------------------------------------------------------ installation / PDI

    def request_installation(self, opportunity_id: int, data: InstallationCall) -> DealOrder:
        """Hand the sold machine to the service team: a service call (Installation or PDI) for the customer."""
        require(self._actor, SERVICE_CALL_CREATE, "Logging a service call needs the service call permission.")
        require(self._actor, OPP_MANAGE, "Handing over to service needs the opportunity permission.")
        opp = self._deal(opportunity_id)
        order = self._won_order(opp)
        if order.service_call_id is not None:
            raise Conflict(f"Order {order.order_no} already has an installation call.")
        call_type = lookup_id_by_code(self._db, "CALL_TYPE", data.call_type)
        source = lookup_id_by_code(self._db, "CALL_SOURCE", "SALES_PERSON")
        contact_phone = None
        contact_name = None
        if opp.contact_id is not None:
            contact = self._db.get(Contact, opp.contact_id)
            contact_phone, contact_name = (contact.phone, contact.name) if contact else (None, None)
        customer = self._db.get(Customer, opp.customer_id)
        phone = data.caller_phone or contact_phone or (customer.primary_phone if customer else None)
        if not phone:
            raise err("callerPhone", "Give a phone number the engineer can call.")
        model = self._db.get(MachineModel, opp.machine_model_id) if opp.machine_model_id else None
        what = f"{model.model_code} {model.model_name}".strip() if model else "the machine"
        description = f"{data.call_type.title()} of {what} sold on order {order.order_no}."
        if data.notes:
            description += f" {data.notes}"
        item = ServiceCallService(self._db, self._actor).create(
            RequestScope(branch_id=opp.branch_id, principal_id=opp.principal_id),
            ServiceCallCreate(
                customer_id=opp.customer_id,
                branch_id=opp.branch_id,
                principal_id=opp.principal_id,
                call_type_lookup_id=call_type,
                call_source_lookup_id=source,
                priority=data.priority,
                complaint_description=description[:2000],
                caller_name=data.caller_name or contact_name,
                caller_phone=phone,
            ),
        )
        order.service_call_id = item.id
        order.updated_at, order.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        result = self.order(opp.id)
        assert result is not None
        return result

    # ------------------------------------------------------------------ helpers

    def _won_order(self, opp: Opportunity) -> SalesOrder:
        if opp.status != "Won" or opp.won_sales_order_id is None:
            raise Conflict("This deal has no sales order yet. Win the deal first.")
        order = self._db.get(SalesOrder, opp.won_sales_order_id)
        if order is None:
            raise NotFound("The deal's sales order was not found.")
        return order

    def _deal(self, opportunity_id: int) -> Opportunity:
        opp = self._db.scalar(
            select(Opportunity).where(Opportunity.id == opportunity_id, *visible_opportunities(self._actor))
        )
        if opp is None:
            raise NotFound("No such deal, or you may not see it.")
        return opp


def lookup_id_by_code(db: Session, type_code: str, value_code: str) -> int:
    found = db.scalar(
        select(LookupValue.id)
        .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
        .where(LookupType.code == type_code, LookupValue.code == value_code, LookupValue.is_active)
    )
    if found is None:
        raise ApiError(f"The {type_code} list has no '{value_code}' value. Ask an administrator to add it.")
    return found
