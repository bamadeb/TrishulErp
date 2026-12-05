from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion, UtcDateTime


class TaskCategoryOut(ApiModel):
    id: int
    code: str
    name: str


class TaskTypeIn(InputModel):
    task_category_id: int
    code: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=120)
    is_customer_contact: bool = Field(False, description="Finishing it counts as having reached the customer.")
    sort_order: int = Field(0, ge=0, le=999)
    is_active: bool = True


class TaskTypeOut(ApiModel):
    id: int
    task_category_id: int
    category_name: str
    code: str
    name: str
    is_customer_contact: bool
    sort_order: int
    is_active: bool
    row_version: RowVersion


class TaskHistoryItem(ApiModel):
    from_status: str | None
    to_status: str
    changed_at: UtcDateTime
    changed_by: str | None
    remarks: str | None
