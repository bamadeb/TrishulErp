from datetime import date
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion, UtcDateTime

TeamStatusFilter = Literal["active", "inactive", "all"]


class TeamQuery(ApiModel):
    """Teams are a short list, so it is not paged."""

    status: TeamStatusFilter = "active"
    branch_id: int | None = Field(None, gt=0)
    department_id: int | None = Field(None, gt=0)
    search: str | None = Field(None, max_length=100, description="Team name or lead's name.")


class TeamListItem(ApiModel):
    id: int
    name: str
    department_id: int | None = Field(description="Empty only for teams made before departments were used.")
    department_name: str | None
    branch_id: int
    branch_name: str
    team_lead_employee_id: int
    team_lead_name: str
    is_active: bool
    member_count: int = Field(0, description="Employees currently in the team.")


class TeamMemberItem(ApiModel):
    employee_id: int
    employee_code: str
    name: str
    designation: str | None
    from_date: date


class TeamDetail(TeamListItem):
    members: list[TeamMemberItem]
    created_at: UtcDateTime
    updated_at: UtcDateTime | None
    row_version: RowVersion


class TeamCreate(InputModel):
    name: str = Field(min_length=1, max_length=80)
    department_id: int = Field(gt=0, description="An active department from Organization Management.")
    branch_id: int = Field(gt=0, description="Cannot be changed later.")
    team_lead_employee_id: int = Field(gt=0)
    member_employee_ids: list[int] = Field(default_factory=list, max_length=200)


class TeamUpdate(InputModel):
    """Only the fields sent are changed. memberEmployeeIds, when sent, is the team's complete list."""

    name: str | None = Field(None, min_length=1, max_length=80)
    department_id: int | None = Field(None, gt=0)
    team_lead_employee_id: int | None = Field(None, gt=0)
    member_employee_ids: list[int] | None = Field(None, max_length=200)


class TeamMemberAdd(InputModel):
    """Adds one active membership. Other teams this employee belongs to stay as they are."""

    employee_id: int = Field(gt=0)


class TeamMemberTransfer(InputModel):
    """Moves one active membership from the team in the path to this team."""

    destination_team_id: int = Field(gt=0)


class TeamMembershipQuery(ApiModel):
    employee_id: int = Field(gt=0)


class TeamMembershipItem(ApiModel):
    """One team_member stint, including a closed transfer."""

    team_id: int
    team_name: str
    role: Literal["Member"]
    from_date: date
    to_date: date | None
    status: Literal["Active", "Closed"]


class TeamEmployeeOptionQuery(ApiModel):
    branch_id: int = Field(gt=0)
    department_id: int | None = Field(None, gt=0, description="Only employees of this department.")
    search: str | None = Field(None, max_length=100)
    limit: int = Field(200, ge=1, le=500)


class TeamEmployeeOption(ApiModel):
    id: int
    employee_code: str
    name: str
    designation: str | None
    designation_code: str | None
    can_take_service_calls: bool = Field(False, description="From the job title; the form lists these people first.")
    assigned_teams: list[str] = Field(
        default_factory=list,
        description="Names of the active teams this employee already belongs to, as member or lead.",
    )


class TeamDepartmentOption(ApiModel):
    """An active department a team can belong to (Organization Management)."""

    id: int
    code: str
    name: str
