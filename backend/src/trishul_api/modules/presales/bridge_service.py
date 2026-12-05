"""What a deal needs from the rest of the ERP: its quotations, the stock that could fill it and the customer's account.

Nothing is copied: quotations stay in sal (a deal only points at them through sal.quotation.opportunity_id), stock and
prices are read through the sales item lookup, and the account is the sales account of the customer.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import Conflict, Forbidden, NotFound
from trishul_api.db.models import (
    Branch,
    Customer,
    Employee,
    Item,
    MachineModel,
    Opportunity,
    OpportunityItem,
    Quotation,
)
from trishul_api.modules.inv.common import visible_branch
from trishul_api.modules.presales.bridge_schemas import (
    DealAvailability,
    DealQuotation,
    DealStockItem,
    LineAvailability,
    OutstandingQuotation,
)
from trishul_api.modules.presales.common import OPP_MANAGE, err, now, require, visible_opportunities
from trishul_api.modules.sal.common import ACCOUNT_USERS, CUSTOMER_MANAGE, CUSTOMER_VIEW
from trishul_api.modules.sal.customer_schemas import CustomerAccountDetail
from trishul_api.modules.sal.customer_service import CustomerAccountService

MAX_ITEMS = 8


class DealBridgeService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ quotations

    def quotations(self, opportunity_id: int) -> list[DealQuotation]:
        opp = self._deal(opportunity_id)
        rows = self._db.scalars(
            select(Quotation).where(Quotation.opportunity_id == opp.id).order_by(Quotation.id.desc())
        )
        today = date.today()
        out = []
        for q in rows:
            expired = q.status in ("Submitted", "Sent") and q.valid_until is not None and q.valid_until < today
            state = "Expired" if expired else q.status
            out.append(
                DealQuotation(
                    id=q.id,
                    quotation_no=q.quotation_no,
                    quotation_date=q.quotation_date,
                    valid_until=q.valid_until,
                    current_version=q.current_version,
                    status=q.status,
                    state=state,
                    quotation_type=q.quotation_type,
                    total=q.total,
                    sent_at=q.sent_at,
                    sent_via=q.sent_via,
                    sent_to=q.sent_to,
                    accepted_on=q.accepted_on,
                    acceptance_mode=q.acceptance_mode,
                    accepted_by_name=q.accepted_by_name,
                    customer_reference=q.customer_reference,
                )
            )
        return out

    def outstanding(self) -> list[OutstandingQuotation]:
        """Quotations of the deals this user may see that the customer has not answered yet, oldest first."""
        owner = aliased(Employee)
        rows = self._db.execute(
            select(
                Quotation, Opportunity.id, Opportunity.opportunity_no, Customer.name, owner.first_name, owner.last_name
            )
            .join(Opportunity, Opportunity.id == Quotation.opportunity_id)
            .join(Customer, Customer.id == Quotation.customer_id)
            .join(owner, owner.id == Opportunity.salesperson_employee_id)
            .where(
                *visible_opportunities(self._actor),
                Opportunity.status.in_(("Open", "On hold")),
                Quotation.status.in_(("Submitted", "Sent")),
            )
            .order_by(func.coalesce(Quotation.sent_at, Quotation.created_at))
            .limit(100)
        ).all()
        today = date.today()
        out = []
        for q, deal_id, deal_no, customer, first, last in rows:
            since = q.sent_at or q.created_at
            left = (q.valid_until - today).days if q.valid_until else None
            out.append(
                OutstandingQuotation(
                    id=q.id, quotation_no=q.quotation_no, customer_name=customer, opportunity_id=deal_id,
                    opportunity_no=deal_no, salesperson_name=f"{first} {last or ''}".strip(), total=q.total,
                    status=q.status, state="Expired" if left is not None and left < 0 else q.status,
                    valid_until=q.valid_until, sent_at=q.sent_at,
                    days_waiting=(today - since.date()).days if since else None, days_left=left,
                )
            )  # fmt: skip
        return out

    def link(self, opportunity_id: int, quotation_id: int) -> list[DealQuotation]:
        """Point a quotation at the deal. It must be for the same customer and brand, and not belong to another deal."""
        require(self._actor, OPP_MANAGE, "Linking a quotation needs the opportunity permission.")
        opp = self._deal(opportunity_id)
        if opp.status not in ("Open", "On hold"):
            raise Conflict(f"Deal {opp.opportunity_no} is {opp.status.lower()}, so quotations can't be linked to it.")
        quotation = self._quotation(quotation_id)
        if quotation.customer_id != opp.customer_id:
            raise err("quotationId", "That quotation is for another customer.")
        if quotation.principal_id != opp.principal_id:
            raise err("quotationId", "That quotation is for another brand.")
        if quotation.opportunity_id not in (None, opp.id):
            raise Conflict(f"Quotation {quotation.quotation_no} already belongs to another deal.")
        if quotation.opportunity_id is None:
            quotation.opportunity_id = opp.id
            quotation.updated_at, quotation.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.quotations(opp.id)

    def unlink(self, opportunity_id: int, quotation_id: int) -> list[DealQuotation]:
        require(self._actor, OPP_MANAGE, "Unlinking a quotation needs the opportunity permission.")
        opp = self._deal(opportunity_id)
        quotation = self._quotation(quotation_id)
        if quotation.opportunity_id != opp.id:
            raise NotFound("That quotation is not linked to this deal.")
        if quotation.status == "Converted":
            raise Conflict("A quotation already turned into an order stays with its deal.")
        quotation.opportunity_id = None
        quotation.updated_at, quotation.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.quotations(opp.id)

    # ------------------------------------------------------------------ stock and price

    def availability(self, opportunity_id: int) -> DealAvailability:
        """Stock items for each machine of the deal: linked to its machine model, else carrying its model code."""
        opp = self._deal(opportunity_id)
        wanted = self._db.execute(
            select(OpportunityItem.machine_model_id, OpportunityItem.quantity)
            .where(OpportunityItem.opportunity_id == opp.id, OpportunityItem.is_active)
            .order_by(OpportunityItem.line_no)
        ).all()
        if not wanted and opp.machine_model_id:
            wanted = [(opp.machine_model_id, opp.quantity)]
        lines = [self._line(opp, self._db.get(MachineModel, model_id), quantity) for model_id, quantity in wanted]
        if not lines:
            lines = [self._line(opp, None, opp.quantity)]
        first = lines[0]
        return DealAvailability(
            machine_model_name=first.machine_model_name,
            quantity_needed=first.quantity_needed,
            total_on_hand=first.total_on_hand,
            is_enough=all(line.is_enough for line in lines),
            items=first.items,
            note=first.note,
            lines=lines,
        )

    def _line(self, opp: Opportunity, model: MachineModel | None, quantity: int) -> LineAvailability:
        if model is None:
            return LineAvailability(
                machine_model_name=None, quantity_needed=quantity, total_on_hand=Decimal(0), is_enough=False,
                items=[], note="Set the machine model on the deal to see stock and price.",
            )  # fmt: skip
        base = select(Item).where(
            Item.is_active, or_(Item.principal_id.is_(None), Item.principal_id == opp.principal_id)
        )
        linked = list(
            self._db.scalars(base.where(Item.machine_model_id == model.id).order_by(Item.item_code).limit(MAX_ITEMS))
        )
        matched_by = "Model"
        if not linked:
            pattern = f"%{_escape(model.model_code)}%"
            linked = list(
                self._db.scalars(
                    base.where(
                        or_(Item.item_code.like(pattern, escape="\\"), Item.description.like(pattern, escape="\\"))
                    )
                    .order_by(Item.item_code)
                    .limit(MAX_ITEMS)
                )
            )
            matched_by = "Code"
        sales = CustomerAccountService(self._db, self._actor)
        items: list[DealStockItem] = []
        for item in linked:
            info = sales.item_info(item.id, opp.principal_id)
            on_hand = sum((s.qty_on_hand for s in info.stock), Decimal(0))
            items.append(
                DealStockItem(
                    item_id=info.item_id, item_code=info.item_code, description=info.description, matched_by=matched_by,
                    uom_code=info.uom_code, gst_pct=info.gst_pct, price=info.price, price_list=info.price_list,
                    total_on_hand=on_hand, stock=info.stock,
                )
            )  # fmt: skip
        total = sum((i.total_on_hand for i in items), Decimal(0))
        note = None
        if not items:
            note = (
                f"No stock item is linked to {model.model_code}. Link the item to the machine model "
                "in Inventory > Items to see stock and price here."
            )
        elif matched_by == "Code":
            note = f"These items only mention {model.model_code}; link them to the machine model to be sure."
        return LineAvailability(
            machine_model_name=f"{model.model_code} {model.model_name}".strip(),
            quantity_needed=quantity,
            total_on_hand=total,
            is_enough=bool(items) and total >= quantity,
            items=items,
            note=note,
        )

    # ------------------------------------------------------------------ customer account

    def customer_account(self, opportunity_id: int) -> CustomerAccountDetail:
        """The customer's balance, credit limit, overdue and advances: for those who may see customer accounts."""
        if not self._actor.can(*ACCOUNT_USERS, CUSTOMER_VIEW, CUSTOMER_MANAGE):
            raise Forbidden("Seeing the customer's account needs a sales account permission.")
        opp = self._deal(opportunity_id)
        return CustomerAccountService(self._db, self._actor).get(opp.customer_id)

    # ------------------------------------------------------------------ helpers

    def _deal(self, opportunity_id: int) -> Opportunity:
        opp = self._db.scalar(
            select(Opportunity).where(Opportunity.id == opportunity_id, *visible_opportunities(self._actor))
        )
        if opp is None:
            raise NotFound("No such deal, or you may not see it.")
        return opp

    def _quotation(self, quotation_id: int) -> Quotation:
        statement = (
            select(Quotation)
            .join(Branch, Branch.id == Quotation.branch_id)
            .where(Quotation.id == quotation_id, visible_branch(self._actor))
        )
        if self._actor.principal_ids is not None:
            statement = statement.where(Quotation.principal_id.in_(self._actor.principal_ids))
        quotation = self._db.scalar(statement)
        if quotation is None:
            raise NotFound("No such quotation, or you may not see it.")
        return quotation


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
