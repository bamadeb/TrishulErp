from typing import Literal

from pydantic import EmailStr, Field

from trishul_api.auth.identity import Delivery, SignInStatus
from trishul_api.common.schemas import MOBILE_PATTERN, ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.modules.core.roles.schemas import SuggestedAccess

UserStatusFilter = Literal["active", "inactive", "all"]
AccessReviewStatus = Literal["open", "kept"]
AccessReviewReason = Literal["JobTitleChanged", "BranchChanged", "RoleDiffers", "NoLoginNeeded"]


class UserQuery(PageQuery):
    status: UserStatusFilter = "active"
    role_id: int | None = None


class RoleGrant(ApiModel):
    """A role, on one branch or (branchId null) on all branches."""

    role_id: int
    role_code: str
    role_name: str
    branch_id: int | None
    branch_name: str | None


class UserListItem(ApiModel):
    id: int
    username: str
    email: str | None
    mobile: str | None = Field(description="The user's own mobile, if set.")
    phone: str | None = Field(description="The user's mobile, else the linked employee's.")
    display_name: str
    employee_id: int | None
    employee_code: str | None
    first_name: str | None
    last_name: str | None
    designation: str | None
    department: str | None
    is_active: bool
    is_locked: bool
    created_at: UtcDateTime
    roles: list[RoleGrant] = Field(default_factory=list)


class UserDetail(UserListItem):
    default_branch_id: int | None
    principal_ids: list[int]
    sign_in_status: SignInStatus
    row_version: RowVersion


class UserCreated(UserDetail):
    temporary_password: str | None = Field(
        None, description="Only when delivery was 'show': give it to the user once; it must be changed at sign-in."
    )


class RoleGrantInput(InputModel):
    role_id: int
    branch_id: int | None = None


class UserCreate(InputModel):
    email: EmailStr = Field(description="Sign-in name; cannot be changed later.")
    employee_id: int | None = Field(None, description="The employee this user signs in as.")
    mobile: str | None = Field(None, pattern=MOBILE_PATTERN)
    default_branch_id: int | None = None
    roles: list[RoleGrantInput] = Field(min_length=1)
    principal_ids: list[int] = Field(min_length=1, description="Brands the user may see; at least one.")
    delivery: Delivery = Field("email", description="email: Cognito sends an invitation; show: return a password.")


class UserUpdate(InputModel):
    """Only the fields sent are changed; roles and principalIds replace the current lists."""

    employee_id: int | None = Field(None, description="null unlinks the employee.")
    mobile: str | None = Field(None, pattern=MOBILE_PATTERN)
    default_branch_id: int | None = None
    roles: list[RoleGrantInput] | None = Field(None, min_length=1)
    principal_ids: list[int] | None = Field(None, min_length=1)


class PasswordResetRequest(InputModel):
    delivery: Delivery = "email"


class PasswordResetResult(ApiModel):
    delivery: Delivery
    temporary_password: str | None
    sign_in_status: SignInStatus


class EmployeeOptionQuery(ApiModel):
    search: str | None = Field(None, max_length=100, description="Code, name, mobile or email.")
    limit: int = Field(20, ge=1, le=50)
    employee_id: int | None = Field(None, gt=0, description="Only this employee.")


class EmployeeOption(ApiModel):
    """An employee to link a user to."""

    id: int
    employee_code: str
    first_name: str
    last_name: str | None
    mobile: str | None
    email: str | None
    designation: str | None
    department: str | None
    branch_name: str | None
    linked_user_id: int | None = Field(description="The user already linked to this employee, if any.")
    branch_id: int | None = None
    suggested_access: SuggestedAccess = Field("Manual", description="What their job title suggests; grants nothing.")
    suggested_role_id: int | None = None
    is_department_head: bool = False


class AccessReviewQuery(ApiModel):
    status: AccessReviewStatus = Field("open", description="open: needs a review; kept: marked as intended.")
    user_id: int | None = Field(None, gt=0, description="Only this user.")


class AccessReviewItem(ApiModel):
    """A login whose access should be checked against the employee's job title or branch."""

    user_id: int
    username: str
    display_name: str
    employee_id: int
    employee_code: str
    designation: str | None
    previous_designation: str | None = Field(description="Set when the job title changed since the last review.")
    branch_name: str | None
    previous_branch_name: str | None = Field(description="Set when the branch changed since the last review.")
    roles: list[RoleGrant]
    suggested_access: SuggestedAccess
    suggested_role_id: int | None
    suggested_role_name: str | None
    reasons: list[AccessReviewReason]
    kept: bool = Field(description="Someone marked the difference as intended.")
    reviewed_at: UtcDateTime | None
    reviewed_by: str | None
    review_key: str = Field(description="Send back when keeping the access: it fails if anything changed since.")


class AccessReviewKeep(InputModel):
    review_key: str = Field(min_length=1, max_length=4000)
