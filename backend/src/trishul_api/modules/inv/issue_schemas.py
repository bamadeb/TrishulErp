"""Stock issues (parts to an engineer, a service call or a site) and defective parts returned from the field."""

import datetime as dt
from decimal import Decimal

from pydantic import Field, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, UtcDateTime
from trishul_api.db.models import (
    DefectiveReturnDisposition,
    StockIssueDispatchMode,
    StockIssueIssueType,
    StockIssueStatus,
)

# ---------------------------------------------------------------- stock issues


class IssueLineIn(InputModel):
    item_id: int
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=3)
    bin_id: int | None = Field(None, description="Take from this rack / bin; empty = any, oldest batch first.")
    stock_lot_id: int | None = Field(None, description="Take this GRN batch; empty = oldest first.")
    serial_ids: list[int] | None = Field(
        None, max_length=500, description="Serialized items: the units issued; empty = the oldest in stock."
    )
    service_part_request_id: int | None = Field(None, description="The engineer's part request this supplies.")
    remarks: str | None = Field(None, max_length=200)


class IssueCreate(InputModel):
    from_location_id: int
    issue_type: StockIssueIssueType = "Service"
    service_call_id: int | None = Field(None, description="Required for a Service issue.")
    issued_to_employee_id: int | None = Field(None, description="The engineer the parts are handed to.")
    issue_date: dt.date | None = Field(None, description="Default today.")
    remarks: str | None = Field(None, max_length=300)
    lines: list[IssueLineIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _call_for_service(self) -> "IssueCreate":
        if self.issue_type == "Service" and self.service_call_id is None:
            raise ValueError("A Service issue needs serviceCallId.")
        return self


class IssueDispatch(InputModel):
    dispatch_mode: StockIssueDispatchMode
    courier_name: str | None = Field(None, max_length=100, description="Courier or transporter.")
    docket_no: str | None = Field(None, max_length=40, description="Docket / LR number.")


class IssueDeliver(InputModel):
    delivered_to_site_id: int | None = Field(None, description="The customer's site it reached.")
    received_by_name: str | None = Field(None, max_length=100)
    delivered_at: UtcDateTime | None = Field(None, description="Default now.")


class IssueCancel(InputModel):
    reason: str = Field(min_length=3, max_length=200)


class IssueQuery(PageQuery):
    status: StockIssueStatus | None = None
    issue_type: StockIssueIssueType | None = None
    location_id: int | None = None
    service_call_id: int | None = None
    from_date: dt.date | None = None
    to_date: dt.date | None = None


class IssueListItem(ApiModel):
    id: int
    issue_no: str
    issue_date: dt.date
    issue_type: StockIssueIssueType
    status: StockIssueStatus
    from_location_id: int
    from_location_name: str
    branch_name: str
    service_call_id: int | None
    call_no: str | None
    customer_name: str | None
    issued_to_name: str | None
    line_count: int
    total_qty: Decimal
    created_at: UtcDateTime


class IssueLineOut(ApiModel):
    id: int
    item_id: int
    item_code: str
    item_description: str
    uom_code: str
    quantity: Decimal
    unit_cost: Decimal | None
    bin_code: str | None
    service_part_request_id: int | None
    serial_numbers: list[str]
    remarks: str | None


class IssueDetail(IssueListItem):
    issued_to_employee_id: int | None
    remarks: str | None
    dispatch_mode: StockIssueDispatchMode | None
    courier_name: str | None
    docket_no: str | None
    dispatched_at: UtcDateTime | None
    delivered_at: UtcDateTime | None
    delivered_to_site_id: int | None
    delivered_to_site_name: str | None
    received_by_name: str | None
    cancelled_at: UtcDateTime | None
    cancel_reason: str | None
    created_by: str | None
    total_value: Decimal
    lines: list[IssueLineOut]


class IssueEngineer(ApiModel):
    employee_id: int
    name: str
    is_lead: bool


class IssueSite(ApiModel):
    id: int
    site_name: str
    address: str


class IssuePartRequest(ApiModel):
    id: int
    item_id: int | None
    item_code: str | None
    description: str
    quantity: Decimal
    status: str
    reserved_location_id: int | None


class IssueContext(ApiModel):
    """What an issue form needs to know about a service call."""

    service_call_id: int
    call_no: str
    call_status: str
    customer_name: str
    principal_id: int
    branch_id: int
    engineers: list[IssueEngineer]
    sites: list[IssueSite]
    part_requests: list[IssuePartRequest]


# ---------------------------------------------------------------- defective returns


class DefectiveCreate(InputModel):
    received_location_id: int = Field(description="Where the part is received (kept apart from saleable stock).")
    item_id: int
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=3)
    serial_id: int | None = Field(None, description="The serial number returned (serialized items).")
    service_call_id: int | None = None
    stock_issue_id: int | None = Field(None, description="The issue the replacement went out on.")
    returned_by_employee_id: int | None = None
    fault_description: str | None = Field(None, max_length=300)
    remarks: str | None = Field(None, max_length=300)
    received_at: UtcDateTime | None = Field(None, description="Default now.")


class DefectiveDecision(InputModel):
    disposition: DefectiveReturnDisposition
    reference: str | None = Field(None, max_length=60, description="RMA, docket or scrap note number.")
    note: str | None = Field(None, max_length=300)

    @model_validator(mode="after")
    def _decided(self) -> "DefectiveDecision":
        if self.disposition == "Pending":
            raise ValueError("Choose Return to OEM, Scrap or Repair.")
        return self


class DefectiveQuery(PageQuery):
    disposition: DefectiveReturnDisposition | None = None
    location_id: int | None = None
    item_id: int | None = None
    service_call_id: int | None = None


class DefectiveOut(ApiModel):
    id: int
    return_no: str
    received_at: UtcDateTime
    received_location_id: int
    received_location_name: str
    branch_name: str
    item_id: int
    item_code: str
    item_description: str
    uom_code: str
    quantity: Decimal
    serial_id: int | None
    serial_no: str | None
    service_call_id: int | None
    call_no: str | None
    stock_issue_id: int | None
    issue_no: str | None
    returned_by_name: str | None
    fault_description: str | None
    remarks: str | None
    disposition: DefectiveReturnDisposition
    disposition_reference: str | None
    disposition_note: str | None
    disposition_at: UtcDateTime | None
    disposition_by: str | None
    created_by: str | None
