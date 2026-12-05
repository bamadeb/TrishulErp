"""The booking advance of a deal.

The money is an ordinary sales receipt of type Order advance, made by the sales accounts service, so it is posted to the
customer-advance account like any other advance. Until the deal becomes an order the receipt points at the deal
(sal.receipt.opportunity_id); pre.order_advance keeps the link and never a second copy of the amount: what is shown is
read from the receipt.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.db.models import CustomerAllocation, Opportunity, OrderAdvance, Receipt, SalesOrder
from trishul_api.modules.presales.advance_schemas import AdvanceCreate, AdvanceOut, AdvanceSummary
from trishul_api.modules.presales.common import ADVANCE_MANAGE, require, visible_opportunities
from trishul_api.modules.sal.account_schemas import ReceiptCreate
from trishul_api.modules.sal.account_service import SalesAccountService
from trishul_api.modules.sal.common import RECEIPT_MANAGE

ZERO = Decimal(0)


class AdvanceService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def summary(self, opportunity_id: int) -> AdvanceSummary:
        opp = self._deal(opportunity_id)
        rows = self._db.execute(
            select(Receipt, SalesOrder.order_no)
            .outerjoin(SalesOrder, SalesOrder.id == Receipt.sales_order_id)
            .where(Receipt.opportunity_id == opp.id)
            .order_by(Receipt.receipt_date, Receipt.id)
        ).all()
        items: list[AdvanceOut] = []
        total = ZERO
        for receipt, order_no in rows:
            allocated = Decimal(
                self._db.scalar(
                    select(func.coalesce(func.sum(CustomerAllocation.amount), 0)).where(
                        CustomerAllocation.receipt_id == receipt.id, CustomerAllocation.is_active
                    )
                )
                or 0
            )
            if receipt.status in ("Bounced", "Cancelled"):
                status = receipt.status
            else:
                status = "Adjusted" if allocated >= receipt.amount else "Received"
                total += receipt.amount
            items.append(
                AdvanceOut(
                    receipt_id=receipt.id, receipt_no=receipt.receipt_no, receipt_date=receipt.receipt_date,
                    payment_mode=receipt.payment_mode, reference_no=receipt.reference_no, amount=receipt.amount,
                    allocated=allocated, status=status, sales_order_id=receipt.sales_order_id, order_no=order_no,
                )
            )  # fmt: skip
        percent = (total * 100 / opp.estimated_value).quantize(Decimal("0.1")) if opp.estimated_value else None
        return AdvanceSummary(
            items=items, total_received=total, deal_value=opp.estimated_value, percent_of_deal=percent
        )

    def create(self, opportunity_id: int, data: AdvanceCreate) -> AdvanceSummary:
        require(self._actor, ADVANCE_MANAGE, "Taking an advance needs the advance permission.")
        require(self._actor, RECEIPT_MANAGE, "Recording money received needs the receipts permission.")
        opp = self._deal(opportunity_id)
        if opp.status not in ("Open", "On hold"):
            raise Conflict(f"Deal {opp.opportunity_no} is {opp.status.lower()}, so an advance can't be taken for it.")
        receipt = SalesAccountService(self._db, self._actor).create_receipt(
            ReceiptCreate(
                customer_id=opp.customer_id,
                branch_id=opp.branch_id,
                receipt_date=data.receipt_date or date.today(),
                receipt_type="Order advance",
                payment_mode=data.payment_mode,
                amount=data.amount,
                reference_no=data.reference_no,
                bank_name=data.bank_name,
                cheque_date=data.cheque_date,
                bank_account_id=data.bank_account_id,
                remarks=data.remarks or f"Booking advance for deal {opp.opportunity_no}",
            ),
            opportunity_id=opp.id,
        )
        # The receipt is saved and posted; the link row follows. If it fails the advance still shows (the list reads
        # the receipts of the deal), only the pre.order_advance row is missing.
        try:
            self._db.add(
                OrderAdvance(
                    opportunity_id=opp.id, customer_id=opp.customer_id, receipt_id=receipt.id,
                    amount=receipt.amount, received_on=receipt.receipt_date, status="Received",
                    created_by_user_id=self._actor.id,
                )
            )  # fmt: skip
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError(
                f"Receipt {receipt.receipt_no} was recorded, but linking it to the deal failed. "
                "It still shows on the deal; tell the administrator."
            ) from error
        return self.summary(opp.id)

    def _deal(self, opportunity_id: int) -> Opportunity:
        opp = self._db.scalar(
            select(Opportunity).where(Opportunity.id == opportunity_id, *visible_opportunities(self._actor))
        )
        if opp is None:
            raise NotFound("No such deal, or you may not see it.")
        return opp
