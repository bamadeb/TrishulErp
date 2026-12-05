from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion


class SopStageIn(InputModel):
    principal_id: int | None = Field(None, description="Brand this SOP is for; empty = the default for every brand.")
    sequence: int = Field(ge=1, le=99)
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=80)
    expected_days: int | None = Field(None, ge=0, le=365)
    is_mandatory: bool = True
    is_active: bool = True


class SopItemIn(InputModel):
    sop_stage_id: int
    sequence: int = Field(ge=1, le=99)
    item_text: str = Field(min_length=1, max_length=300)
    requires_attachment: bool = False
    is_mandatory: bool = True
    is_active: bool = True


class SopItemOut(ApiModel):
    id: int
    sop_stage_id: int
    sequence: int
    item_text: str
    requires_attachment: bool
    is_mandatory: bool
    is_active: bool
    row_version: RowVersion


class SopStageOut(ApiModel):
    id: int
    principal_id: int | None
    principal_name: str | None
    sequence: int
    code: str
    name: str
    expected_days: int | None
    is_mandatory: bool
    is_active: bool
    items: list[SopItemOut]
    row_version: RowVersion
