import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models.generated.pre import OpportunityFinanceMode, OpportunityStatus

CustomerKind = Literal["Company", "Individual", "Contractor"]


class OpportunityQuery(PageQuery):
    status: list[OpportunityStatus] = Field(default_factory=list)
    stage_id: int | None = None
    salesperson_employee_id: int | None = None
    customer_id: int | None = None
    branch_id: int | None = None
    lead_id: int | None = None
    overdue: bool = Field(False, description="Only deals that have stayed in their stage longer than the SOP allows.")


class DealItemIn(InputModel):
    machine_model_id: int
    quantity: int = Field(1, ge=1, le=999)
    expected_unit_price: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    remarks: str | None = Field(None, max_length=300)


class DealItem(ApiModel):
    id: int
    line_no: int
    machine_model_id: int
    machine_model_name: str
    quantity: int
    expected_unit_price: Decimal | None
    remarks: str | None


class OpportunityUpdate(InputModel):
    contact_id: int | None = None
    machine_model_id: int | None = Field(
        None, description="One machine only: used when 'items' is left out. Prefer 'items'."
    )
    quantity: int = Field(1, ge=1, le=999)
    items: list[DealItemIn] | None = Field(
        None,
        max_length=20,
        description="Every machine of the deal; replaces the existing lines. All must be of the deal's brand. "
        "Leave out to keep the lines as they are.",
    )
    estimated_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    probability_pct: Decimal | None = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    expected_close_date: dt.date | None = None
    finance_mode: OpportunityFinanceMode | None = None
    is_exchange_offered: bool = False
    competitor_id: int | None = None
    competitor_price: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    salesperson_employee_id: int | None = Field(
        None, description="Changing the owner needs the lead assign permission."
    )


class AdvanceStage(InputModel):
    remarks: str | None = Field(None, max_length=300)
    override: bool = Field(
        False, description="Move on although mandatory tasks are open (needs the override permission)."
    )


class BackStage(InputModel):
    remarks: str = Field(min_length=1, max_length=300)


class OpportunityNote(InputModel):
    note: str | None = Field(None, max_length=300)


class OpportunityLose(InputModel):
    reason_lookup_id: int
    lost_to_competitor_id: int | None = None
    note: str | None = Field(None, max_length=300)


class ChecklistUpdate(InputModel):
    is_done: bool
    remarks: str | None = Field(None, max_length=300)
    attachment_id: int | None = Field(None, description="A document attached to this deal (Documents panel).")


class ConvertLead(InputModel):
    existing_customer_id: int | None = Field(None, description="Use this customer instead of creating one.")
    customer_type: CustomerKind | None = Field(
        None, description="New customer: default Company if the lead has a firm."
    )
    billing_address: str | None = Field(None, max_length=500)
    gstin: str | None = Field(None, max_length=15)
    allow_duplicate_customer: bool = Field(False, description="Create the customer although the phone or GSTIN exists.")
    salesperson_employee_id: int | None = None
    items: list[DealItemIn] | None = Field(
        None,
        max_length=20,
        description="The machines of this deal (all of one brand). Left out: the lead's own model and quantity. "
        "A lead that already became a deal can become another one this way.",
    )
    estimated_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    expected_close_date: dt.date | None = None
    finance_mode: OpportunityFinanceMode | None = None
    remarks: str | None = Field(None, max_length=300)


class OpportunityListItem(ApiModel):
    id: int
    opportunity_no: str
    customer_id: int
    customer_name: str
    machine_model_name: str | None
    quantity: int
    estimated_value: Decimal | None
    expected_close_date: dt.date | None
    salesperson_name: str
    stage_name: str | None
    stage_sequence: int | None
    days_in_stage: int | None
    is_overdue: bool
    status: OpportunityStatus
    branch_name: str
    principal_name: str
    stars: int | None
    ongoing_trip_by: str | None = Field(
        None, description="The salesperson who is on a trip for this deal now (started, not yet stopped)."
    )
    row_version: RowVersion


class ChecklistView(ApiModel):
    item_id: int
    item_text: str
    is_mandatory: bool
    requires_attachment: bool
    is_done: bool
    done_at: UtcDateTime | None
    done_by: str | None
    remarks: str | None
    attachment_id: int | None


class StageView(ApiModel):
    id: int
    code: str
    name: str
    sequence: int
    expected_days: int | None
    state: Literal["Done", "Current", "Upcoming"]
    items: list[ChecklistView]


class OpportunityDetail(ApiModel):
    id: int
    opportunity_no: str
    principal_id: int
    principal_name: str
    branch_id: int
    branch_name: str
    lead_id: int | None
    lead_no: str | None
    customer_id: int
    customer_name: str
    contact_id: int | None
    contact_name: str | None
    contact_phone: str | None
    machine_model_id: int | None
    machine_model_name: str | None
    quantity: int
    items: list[DealItem]
    estimated_value: Decimal | None
    probability_pct: Decimal | None
    expected_close_date: dt.date | None
    salesperson_employee_id: int
    salesperson_name: str
    finance_mode: OpportunityFinanceMode | None
    is_exchange_offered: bool
    competitor_id: int | None
    competitor_name: str | None
    competitor_price: Decimal | None
    status: OpportunityStatus
    lost_reason: str | None
    lost_to_competitor_name: str | None
    won_sales_order_id: int | None
    closed_at: UtcDateTime | None
    current_stage_id: int | None
    current_stage_name: str | None
    stage_entered_at: UtcDateTime | None
    days_in_stage: int | None
    expected_days: int | None
    is_overdue: bool
    can_advance: bool = Field(description="Every mandatory task of the current stage is done.")
    open_tasks: list[str] = Field(description="Mandatory tasks of the current stage still to do.")
    stages: list[StageView]
    activity_count: int
    created_at: UtcDateTime
    row_version: RowVersion


class TimelineEvent(ApiModel):
    at: UtcDateTime
    kind: Literal["Stage", "Status", "Activity", "Task"]
    title: str
    detail: str | None
    by: str | None


class BoardCard(ApiModel):
    id: int
    opportunity_no: str
    customer_name: str
    machine_model_name: str | None
    quantity: int
    estimated_value: Decimal | None
    salesperson_name: str
    days_in_stage: int
    is_overdue: bool


class BoardColumn(ApiModel):
    sequence: int
    name: str
    expected_days: int | None
    count: int
    value: Decimal
    cards: list[BoardCard]


class Board(ApiModel):
    columns: list[BoardColumn]
    on_hold: int
    truncated: bool


class BoardQuery(ApiModel):
    principal_id: int | None = None
    branch_id: int | None = None
    salesperson_employee_id: int | None = None
