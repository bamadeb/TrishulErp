"""Item sales and purchases (GRN valuation) reports.

Item sales     invoice lines of posted invoices dated in the period (cost: the batches' weighted cost the sale
               took, sales_invoice_line.unit_cost), less credit notes dated in the period: a sales return takes
               back quantity, value and cost; a price adjustment or discount only value.
Purchases      accepted GRN lines of posted GRNs dated in the period, at the supplier's price and at the batch
               cost, which includes the freight and other charges of the receipt (landed cost).

Both keep to the user's branches and brands.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.db.models import (
    CreditNote,
    CreditNoteLine,
    Customer,
    Grn,
    GrnLine,
    Item,
    ItemCategory,
    SalesInvoice,
    SalesInvoiceLine,
    StockLot,
    Supplier,
    Uom,
)
from trishul_api.modules.inv.common import ZERO, today, visible_item
from trishul_api.modules.inv.report_schemas import (
    ItemSalesAmounts,
    ItemSalesQuery,
    ItemSalesReport,
    ItemSalesRow,
    PeriodQuery,
    PurchasesAmounts,
    PurchasesQuery,
    PurchasesReport,
    PurchasesRow,
)

_ITEM_SALES_FIELDS = ("qty_sold", "qty_returned", "sales_value", "credited_value", "cost")
_PURCHASE_FIELDS = ("qty_accepted", "qty_rejected", "value", "landed_value")


class ReportService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ item sales

    def item_sales(self, scope: RequestScope, query: ItemSalesQuery) -> ItemSalesReport:
        start, end = _period(query)
        by_customer = query.group_by == "customer"
        key = Customer.id if by_customer else Item.id
        labels = [Customer.code, Customer.name] if by_customer else [Item.item_code, Item.description]
        groups: dict[int, dict[str, Any]] = {}

        def group(row: Any) -> dict[str, Any]:
            return groups.setdefault(
                row.key,
                {"key": row.key, "code": row.code, "name": row.name, "uom_code": None if by_customer else row.uom_code,
                 **dict.fromkeys(_ITEM_SALES_FIELDS, ZERO)},
            )  # fmt: skip

        sold = (
            select(
                key.label("key"),
                labels[0].label("code"),
                labels[1].label("name"),
                (Uom.code if not by_customer else func.min(Uom.code)).label("uom_code"),
                func.sum(SalesInvoiceLine.quantity).label("qty"),
                func.sum(SalesInvoiceLine.taxable_value).label("value"),
                func.sum(SalesInvoiceLine.quantity * func.coalesce(SalesInvoiceLine.unit_cost, 0)).label("cost"),
            )
            .join(SalesInvoice, SalesInvoice.id == SalesInvoiceLine.sales_invoice_id)
            .join(Item, Item.id == SalesInvoiceLine.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .join(Customer, Customer.id == SalesInvoice.customer_id)
            .where(
                SalesInvoice.status.not_in(("Draft", "Cancelled")),
                SalesInvoice.invoice_date >= start,
                SalesInvoice.invoice_date <= end,
            )
        )
        sold = self._filters(sold, scope, query, SalesInvoice.branch_id, Customer.name)
        sold = sold.group_by(key, labels[0], labels[1], *([] if by_customer else [Uom.code]))
        for row in self._db.execute(sold):
            g = group(row)
            g["qty_sold"] += Decimal(row.qty or 0)
            g["sales_value"] += Decimal(row.value or 0)
            g["cost"] += Decimal(row.cost or 0)

        is_return = CreditNote.note_type == "Sales return"
        credited = (
            select(
                key.label("key"),
                labels[0].label("code"),
                labels[1].label("name"),
                (Uom.code if not by_customer else func.min(Uom.code)).label("uom_code"),
                func.sum(case((is_return, CreditNoteLine.quantity), else_=0)).label("qty"),
                func.sum(CreditNoteLine.line_total - CreditNoteLine.tax_amount).label("value"),
                func.sum(
                    case((is_return, CreditNoteLine.quantity * func.coalesce(SalesInvoiceLine.unit_cost, 0)), else_=0)
                ).label("cost"),
            )
            .join(CreditNote, CreditNote.id == CreditNoteLine.credit_note_id)
            .join(SalesInvoiceLine, SalesInvoiceLine.id == CreditNoteLine.sales_invoice_line_id)
            .join(SalesInvoice, SalesInvoice.id == SalesInvoiceLine.sales_invoice_id)
            .join(Item, Item.id == SalesInvoiceLine.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .join(Customer, Customer.id == CreditNote.customer_id)
            .where(CreditNote.status == "Posted", CreditNote.note_date >= start, CreditNote.note_date <= end)
        )
        credited = self._filters(credited, scope, query, SalesInvoice.branch_id, Customer.name)
        credited = credited.group_by(key, labels[0], labels[1], *([] if by_customer else [Uom.code]))
        for row in self._db.execute(credited):
            g = group(row)
            g["qty_returned"] += Decimal(row.qty or 0)
            g["credited_value"] += Decimal(row.value or 0)
            g["cost"] -= Decimal(row.cost or 0)

        rows = [ItemSalesRow.model_validate({**g, **_sales_amounts(g)}) for g in groups.values()]
        rows.sort(key=lambda r: r.code)
        sums = {name: sum((Decimal(getattr(r, name)) for r in rows), ZERO) for name in _ITEM_SALES_FIELDS}
        first = (query.page - 1) * query.page_size
        return ItemSalesReport(
            from_date=start,
            to_date=end,
            group_by=query.group_by,
            rows=rows[first : first + query.page_size],
            total=len(rows),
            page=query.page,
            page_size=query.page_size,
            totals=ItemSalesAmounts.model_validate({**sums, **_sales_amounts(sums)}),
        )

    # ------------------------------------------------------------------ purchases

    def purchases(self, scope: RequestScope, query: PurchasesQuery) -> PurchasesReport:
        start, end = _period(query)
        accepted = GrnLine.qty_accepted
        landed = accepted * func.coalesce(StockLot.unit_cost, GrnLine.unit_cost)
        if query.group_by == "supplier":
            keys: list[Any] = [Supplier.id.label("key"), Supplier.code.label("code"), Supplier.name.label("name")]
        elif query.group_by == "grn":
            keys = [Grn.id.label("key"), Grn.grn_no.label("code"), Supplier.name.label("name"),
                    Grn.grn_date.label("date")]  # fmt: skip
        else:
            keys = [Item.id.label("key"), Item.item_code.label("code"), Item.description.label("name"),
                    Uom.code.label("context")]  # fmt: skip
        statement = (
            select(
                *keys,
                func.count(GrnLine.id).label("lines"),
                func.sum(accepted).label("qty_accepted"),
                func.sum(GrnLine.qty_rejected).label("qty_rejected"),
                func.sum(accepted * GrnLine.unit_cost).label("value"),
                func.sum(landed).label("landed_value"),
            )
            .join(Grn, Grn.id == GrnLine.grn_id)
            .join(Item, Item.id == GrnLine.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .join(Supplier, Supplier.id == Grn.supplier_id)
            .outerjoin(StockLot, StockLot.grn_line_id == GrnLine.id)
            .where(Grn.status == "Posted", Grn.grn_date >= start, Grn.grn_date <= end)
        )
        statement = self._filters(statement, scope, query, Grn.branch_id, Supplier.name)
        if query.supplier_id is not None:
            statement = statement.where(Grn.supplier_id == query.supplier_id)
        statement = statement.group_by(*(k.element for k in keys))
        rows = []
        for row in self._db.execute(statement).mappings():
            amounts = {name: Decimal(row[name] or 0) for name in _PURCHASE_FIELDS}
            rows.append(
                PurchasesRow(
                    key=row["key"],
                    code=row["code"],
                    name=row["name"],
                    date=row.get("date"),
                    context=row.get("context") or (row["name"] if query.group_by == "grn" else None),
                    lines=row["lines"],
                    charges=amounts["landed_value"] - amounts["value"],
                    **amounts,
                )
            )
        if query.group_by == "grn":
            rows.sort(key=lambda r: (r.date or date.min, r.code), reverse=True)
        else:
            rows.sort(key=lambda r: r.code)
        sums = {name: sum((getattr(r, name) for r in rows), ZERO) for name in _PURCHASE_FIELDS}
        first = (query.page - 1) * query.page_size
        return PurchasesReport(
            from_date=start,
            to_date=end,
            group_by=query.group_by,
            rows=rows[first : first + query.page_size],
            total=len(rows),
            page=query.page,
            page_size=query.page_size,
            totals=PurchasesAmounts(charges=sums["landed_value"] - sums["value"], **sums),
        )

    # ------------------------------------------------------------------ helpers

    def _filters(self, statement: Any, scope: RequestScope, query: PeriodQuery, branch: Any, party: Any) -> Any:
        statement = statement.where(visible_item(self._actor, scope))
        if self._actor.branch_ids is not None:
            statement = statement.where(branch.in_(self._actor.branch_ids))
        if query.branch_id is not None:
            statement = statement.where(branch == query.branch_id)
        if query.category_id is not None:
            statement = statement.where(Item.category_id.in_(self._categories(query.category_id)))
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    Item.item_code.contains(term, autoescape=True),
                    Item.description.contains(term, autoescape=True),
                    party.contains(term, autoescape=True),
                )
            )
        return statement

    def _categories(self, category_id: int) -> list[int]:
        parents = dict(self._db.execute(select(ItemCategory.id, ItemCategory.parent_category_id)).all())
        wanted = {category_id}
        grew = True
        while grew:
            grew = False
            for child, parent in parents.items():
                if parent in wanted and child not in wanted:
                    wanted.add(child)
                    grew = True
        return sorted(wanted)


def _period(query: PeriodQuery) -> tuple[date, date]:
    end = query.to_date or today()
    start = query.from_date or end.replace(day=1)
    return start, end


def _sales_amounts(g: dict[str, Any]) -> dict[str, Any]:
    net_sales = g["sales_value"] - g["credited_value"]
    margin = net_sales - g["cost"]
    return {
        "net_qty": g["qty_sold"] - g["qty_returned"],
        "net_sales": net_sales,
        "margin": margin,
        "margin_pct": (margin * 100 / net_sales).quantize(Decimal("0.01")) if net_sales else None,
    }
