import datetime as dt
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models import WarrantyType
from trishul_api.db.models.generated.core import MachineModelProductLine, MachineUnitStatus
from trishul_api.modules.service.machines.cover import FinancerOption

MachineStatusFilter = Literal["active", "inactive", "all"]


class MachineQuery(PageQuery):
    status: MachineStatusFilter = "active"
    customer_id: int | None = None
    model_id: int | None = None
    engineer_id: int | None = Field(None, description="Only machines attached to this engineer.")
    without_engineer: bool = Field(False, description="Only machines with no engineer attached.")


class MachineListItem(ApiModel):
    id: int
    serial_number: str
    model_id: int
    model_code: str
    model_name: str
    product_line: MachineModelProductLine
    customer_id: int | None
    customer_code: str | None
    customer_name: str | None
    customer_site_id: int | None = Field(description="The customer's site where the machine works now.")
    site_name: str | None
    status: MachineUnitStatus
    warranty_end_date: dt.date | None
    current_hmr: float | None
    engineer_employee_id: int | None = Field(description="Service engineer attached: new calls go to them.")
    engineer_name: str | None
    is_active: bool
    created_at: UtcDateTime


class MachineDetail(MachineListItem):
    principal_id: int
    principal_code: str
    engine_number: str | None
    registration_number: str | None
    year_of_manufacture: int | None
    sale_date: dt.date | None
    commissioning_date: dt.date | None
    warranty_start_date: dt.date | None
    warranty_hours_limit: int | None
    warranty_type: WarrantyType | None
    oem_registered_product_id: str | None
    row_version: RowVersion


class MachineCreate(InputModel):
    serial_number: str = Field(min_length=1, max_length=40, description="Unique across all machines.")
    model_id: int = Field(description="The brand is taken from the model.")
    customer_id: int = Field(description="The customer who owns the machine.")
    customer_site_id: int | None = Field(None, description="A site of that customer where the machine works.")
    status: MachineUnitStatus = "Sold"
    engine_number: str | None = Field(None, max_length=40)
    registration_number: str | None = Field(None, max_length=20)
    year_of_manufacture: int | None = Field(None, ge=1950, le=2100)
    sale_date: dt.date | None = None
    commissioning_date: dt.date | None = None
    warranty_start_date: dt.date | None = None
    warranty_end_date: dt.date | None = None
    warranty_hours_limit: int | None = Field(None, ge=1, le=1_000_000, description="Ends the warranty when reached.")
    warranty_type: WarrantyType | None = None
    oem_registered_product_id: str | None = Field(None, max_length=40)
    engineer_employee_id: int | None = Field(
        None, description="Service engineer attached to the machine: new service calls are assigned to them."
    )


class MachineUpdate(InputModel):
    """Only the fields sent are changed. The owner can be changed but not removed."""

    serial_number: str | None = Field(None, min_length=1, max_length=40)
    model_id: int | None = None
    customer_id: int | None = None
    customer_site_id: int | None = Field(
        None, description="Move the machine to this site of its owner (null: at no site). The move is kept in history."
    )
    site_move_reason: str | None = Field(None, max_length=200, description="Why it moved; kept in the history.")
    status: MachineUnitStatus | None = None
    engine_number: str | None = Field(None, max_length=40)
    registration_number: str | None = Field(None, max_length=20)
    year_of_manufacture: int | None = Field(None, ge=1950, le=2100)
    sale_date: dt.date | None = None
    commissioning_date: dt.date | None = None
    warranty_start_date: dt.date | None = None
    warranty_end_date: dt.date | None = None
    warranty_hours_limit: int | None = Field(None, ge=1, le=1_000_000, description="Ends the warranty when reached.")
    warranty_type: WarrantyType | None = None
    oem_registered_product_id: str | None = Field(None, max_length=40)
    engineer_employee_id: int | None = Field(None, description="null takes the attached engineer off.")


class MachineOwnershipHistoryItem(ApiModel):
    """A change of owner: who had the machine before, and who has had it since."""

    id: int
    previous_owner_code: str | None
    previous_owner_name: str | None = Field(description="Null: the first owner recorded for the machine.")
    new_owner_code: str
    new_owner_name: str
    changed_on: dt.date = Field(description="The day the new owner's ownership starts.")
    changed_by_name: str | None = Field(description="Null when it came with older data.")
    reason: str | None


class MachineModelOption(ApiModel):
    id: int
    model_code: str
    model_name: str
    product_line: MachineModelProductLine
    default_warranty_months: int | None
    default_warranty_hours: int | None


class MachineEngineerOption(ApiModel):
    id: int
    name: str
    employee_code: str
    branch_name: str | None


class MachineFormOptions(ApiModel):
    """Everything the add/edit machine form needs: the active models of the selected brand and the service
    engineers that can be attached."""

    models: list[MachineModelOption]
    engineers: list[MachineEngineerOption]
    financers: list[FinancerOption] = Field(description="Banks / NBFCs a machine's loan can be from.")
