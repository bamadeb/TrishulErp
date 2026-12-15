"""Columns the pre-sales migrations added to tables whose classes are generated (the generated classes stay untouched).

sal.receipt.opportunity_id   0071: a booking advance is received for a deal before its sales order exists
sal.quotation.sent_*         0074: when and how a quotation was sent to the customer
sal.quotation.accepted_*     0074: how the customer accepted it (mode, who, date, their purchase order number)
pre.opportunity_item         0074: the machine lines of a deal
pre.lead.lead_date etc.      0086: the client's lead-list fields (date, location, requirement, month note)
pre.lead_feedback            0086: dated remarks on a lead
pre.lead.customer_id         0089: the existing customer an enquiry is from
"""

import datetime as dt
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base
from trishul_api.db.models.generated.pre import Lead, SalesActivity
from trishul_api.db.models.generated.sal import Quotation, Receipt
from trishul_api.db.models.rating import _Standard

if "opportunity_id" not in Receipt.__table__.c:
    # Declarative adds the column to the table and the mapper together.
    Receipt.opportunity_id = sa.Column(  # type: ignore[attr-defined]
        "opportunity_id", sa.BigInteger(), sa.ForeignKey("pre.opportunity.id"), nullable=True
    )

if "task_type_id" not in SalesActivity.__table__.c:
    # 0073: what kind of task this is, how urgent, and a short title for work that is not a call or a visit.
    SalesActivity.task_type_id = sa.Column(  # type: ignore[attr-defined]
        "task_type_id", sa.BigInteger(), sa.ForeignKey("pre.task_type.id"), nullable=True
    )
    SalesActivity.priority = sa.Column(  # type: ignore[attr-defined]
        "priority", sa.NVARCHAR(10), nullable=False, server_default=sa.text("'Normal'")
    )
    SalesActivity.title = sa.Column("title", sa.NVARCHAR(200), nullable=True)  # type: ignore[attr-defined]

if "lead_date" not in Lead.__table__.c:
    Lead.lead_date = sa.Column("lead_date", sa.Date(), nullable=True)  # type: ignore[attr-defined]
    Lead.location_text = sa.Column("location_text", sa.NVARCHAR(200), nullable=True)  # type: ignore[attr-defined]
    Lead.requirement_note = sa.Column("requirement_note", sa.NVARCHAR(300), nullable=True)  # type: ignore[attr-defined]
    Lead.expected_purchase_note = sa.Column(  # type: ignore[attr-defined]
        "expected_purchase_note", sa.NVARCHAR(60), nullable=True
    )
if "customer_id" not in Lead.__table__.c:
    # 0089: the existing customer the enquiry is from.
    Lead.customer_id = sa.Column(  # type: ignore[attr-defined]
        "customer_id", sa.BigInteger(), sa.ForeignKey("core.customer.id"), nullable=True
    )

if "sent_at" not in Quotation.__table__.c:
    Quotation.sent_at = sa.Column("sent_at", mssql.DATETIME2(0), nullable=True)  # type: ignore[attr-defined]
    Quotation.sent_by_user_id = sa.Column(  # type: ignore[attr-defined]
        "sent_by_user_id", sa.BigInteger(), sa.ForeignKey("core.app_user.id"), nullable=True
    )
    Quotation.sent_via = sa.Column("sent_via", sa.NVARCHAR(30), nullable=True)  # type: ignore[attr-defined]
    Quotation.sent_to = sa.Column("sent_to", sa.NVARCHAR(150), nullable=True)  # type: ignore[attr-defined]
    Quotation.accepted_on = sa.Column("accepted_on", sa.Date(), nullable=True)  # type: ignore[attr-defined]
    Quotation.accepted_by_name = sa.Column("accepted_by_name", sa.NVARCHAR(100), nullable=True)  # type: ignore[attr-defined]
    Quotation.acceptance_mode = sa.Column("acceptance_mode", sa.NVARCHAR(30), nullable=True)  # type: ignore[attr-defined]
    Quotation.customer_reference = sa.Column("customer_reference", sa.NVARCHAR(60), nullable=True)  # type: ignore[attr-defined]


class OpportunityItem(_Standard, Base):
    """One machine of a deal: the model, how many and (optionally) the price the salesperson expects."""

    __tablename__ = "opportunity_item"
    __table_args__ = {"schema": "pre"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("pre.opportunity.id"))
    line_no: Mapped[int] = mapped_column(sa.SmallInteger())
    machine_model_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.machine_model.id"))
    quantity: Mapped[int] = mapped_column(sa.Integer())
    expected_unit_price: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))


class LeadFeedback(_Standard, Base):
    """A dated remark on a lead (the client's SO FEEDBACK 1, 2, 3 ...), numbered in the order they were made."""

    __tablename__ = "lead_feedback"
    __table_args__ = {"schema": "pre"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    lead_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("pre.lead.id"))
    sequence_no: Mapped[int] = mapped_column(sa.SmallInteger())
    feedback_date: Mapped[dt.date] = mapped_column(sa.Date())
    feedback_text: Mapped[str] = mapped_column(sa.NVARCHAR(500))
