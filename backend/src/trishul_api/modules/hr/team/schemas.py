"""Team Management responses. Counts are calculated by the service, never stored as sample data."""

from datetime import date

from trishul_api.common.schemas import ApiModel, UtcDateTime
from trishul_api.modules.hr.former_employees.schemas import RehireRequestRow

class TeamOption(ApiModel):
    id: int
    name: str


class TeamStrength(ApiModel):
    id: int
    name: str
    department: str
    direct: int
    indirect: int
    total: int


class TeamGroup(ApiModel):
    id: int
    name: str
    lead: str
    department: str
    total: int


class TeamDepartmentStrength(ApiModel):
    id: int
    name: str
    hod: str
    total: int


class TeamKpis(ApiModel):
    total_employees: int
    active_employees: int
    departments: int
    hods: int
    managers: int
    teams: int
    without_manager: int
    without_team: int
    direct_reports: int
    indirect_reports: int
    present_today: int
    absent_today: int
    on_leave: int
    missing_punches: int
    pending_leave: int
    pending_regularization: int


class TeamOverview(ApiModel):
    scope: str
    roles: list[str]
    kpis: TeamKpis
    departments: list[TeamDepartmentStrength]
    managers: list[TeamStrength]
    teams: list[TeamGroup]
    unassigned: list[TeamOption]


class TeamDirectoryItem(ApiModel):
    id: int
    code: str
    name: str
    designation: str
    department: str
    department_id: int | None
    branch: str
    branch_id: int
    manager: str
    manager_id: int | None
    hod: str
    team_lead: str
    team: str
    team_id: int | None
    status: str
    attendance_status: str


class TeamDirectory(ApiModel):
    scope: str
    roles: list[str]
    total: int
    page: int
    page_size: int
    items: list[TeamDirectoryItem]
    departments: list[TeamOption]
    branches: list[TeamOption]
    designations: list[TeamOption]
    managers: list[TeamOption]
    teams: list[TeamOption]


class TeamChainPerson(ApiModel):
    id: int
    code: str
    name: str
    designation: str
    department: str


class TeamEmployeeDetail(ApiModel):
    employee: TeamDirectoryItem
    chain: list[TeamChainPerson]
    direct_reports: list[TeamChainPerson]


class TeamPendingItem(ApiModel):
    id: int
    kind: str
    employee_id: int
    employee_code: str
    employee_name: str
    department: str
    designation: str = "—"
    branch: str = "—"
    subject: str = ""
    period: str = ""
    measure: str = ""
    reason: str | None = None
    detail: str
    status: str
    submitted_at: UtcDateTime


class RecruitmentApprovalRow(ApiModel):
    id: int
    candidate_no: str
    candidate_name: str
    job_title: str
    requisition_no: str
    department: str
    department_id: int
    branch: str
    rating: str
    recommendation: str
    submitted_at: UtcDateTime
    status: str
    stage: str
    can_decide: bool


class RecruitmentApprovalPage(ApiModel):
    total: int
    pending_count: int
    page: int
    page_size: int
    items: list[RecruitmentApprovalRow]
    departments: list[TeamOption]


class ReopeningApprovalRow(ApiModel):
    application_id: int
    candidate_id: int
    candidate_no: str
    candidate_name: str
    job_title: str
    department: str
    branch: str
    rejected_by: str
    rejected_at: UtcDateTime | None
    requested_by: str
    requested_at: UtcDateTime
    reason: str
    status: str


class ReopeningApprovalPage(ApiModel):
    total: int
    items: list[ReopeningApprovalRow]


class RecruitmentFeedbackItem(ApiModel):
    round_name: str
    interviewer_name: str
    rating: str
    recommendation: str
    strengths: str | None
    improvements: str | None


class RecruitmentHistoryItem(ApiModel):
    action: str
    actor: str
    remarks: str | None
    at: UtcDateTime


class RecruitmentApprovalDetail(ApiModel):
    selection_id: int
    can_decide: bool
    status: str
    stage: str
    hod_name: str
    hr_owner: str
    recommendation: str
    remarks: str | None
    proposed_salary: str | None
    proposed_joining: date | None
    submitted_by: str
    submitted_at: UtcDateTime
    candidate_no: str
    full_name: str
    email: str | None
    mobile: str | None
    qualification: str | None
    institution: str | None
    total_experience: str | None
    notice_period: str | None
    current_ctc: str | None
    expected_ctc: str | None
    availability_date: date | None
    current_employer: str | None
    current_designation: str | None
    requisition_no: str
    job_title: str
    department: str
    branch: str
    hiring_manager: str
    designation: str | None
    feedback: list[RecruitmentFeedbackItem]
    history: list[RecruitmentHistoryItem]


class RecruitmentDecisionIn(ApiModel):
    action: str
    remarks: str | None = None


class RecruitmentDecisionOut(ApiModel):
    selection_id: int
    status: str


class ReopeningDecisionOut(ApiModel):
    application_id: int
    status: str
    stage: str | None = None


class RehireTeamPage(ApiModel):
    total: int
    items: list[RehireRequestRow]


class TeamPending(ApiModel):
    leave: list[TeamPendingItem]
    regularization: list[TeamPendingItem]
    recruitment: RecruitmentApprovalPage
    reopening: ReopeningApprovalPage
    rehire: RehireTeamPage
    as_of: date
