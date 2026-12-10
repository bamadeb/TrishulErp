"""Rewards and recognition. JSON uses camelCase. No cash amounts."""

from datetime import date, datetime

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery

HANDBOOK = (
    ("TTPL_CHAMPION", "TTPL Champion Award", "Outstanding performance", "Annual", 1),
    ("EXCELLENCE", "Excellence Award", "Performance", "Annual", 2),
    ("GREAT", "Great Award", "Performance", "Quarterly", 3),
    ("GOOD", "Good Award", "Performance", "Monthly", 4),
    ("SWACHHATA", "Swachhata Award", "Housekeeping", "Annual", 5),
    ("KRIYASHEEL", "Kriyasheel Award", "Technical innovation", "Annual", 6),
)


class AwardNominationWrite(InputModel):
    employee_id: int = Field(gt=0)
    category_id: int = Field(gt=0)
    period_label: str = Field(min_length=4, max_length=30)
    achievement_title: str = Field(min_length=2, max_length=120)
    achievement: str = Field(min_length=2, max_length=2000)
    impact: str = Field("", max_length=1000)
    evidence_note: str = Field("", max_length=500)
    source: str = Field(pattern="^(Manager|HOD|HR|Employee)$")


class AwardReview(InputModel):
    action: str = Field(pattern="^(Recommend|Reject|Clarify|Select)$")
    remarks: str = Field("", max_length=500)


class AwardPublish(InputModel):
    scope: str = Field("Office", pattern="^(Department|Office)$")
    title: str = Field(min_length=2, max_length=160)
    body: str = Field(min_length=2, max_length=1000)
    published_on: date
    expires_on: date | None = None


class AwardNewsletterWrite(InputModel):
    title: str = Field(min_length=2, max_length=160)
    body: str = Field(min_length=2, max_length=2000)
    published_on: date


class AwardPolicyWrite(InputModel):
    workflow: str = Field(min_length=3, max_length=200)
    allow_manager: bool = True
    allow_hod: bool = True
    allow_hr: bool = True
    allow_employee: bool = False
    evidence_required: bool = False
    effective_on: date | None = None


class AwardCategoryWrite(InputModel):
    frequency: str = Field(pattern="^(Annual|Quarterly|Monthly)$")
    is_active: bool


class AwardListQuery(PageQuery):
    audience: str = Field("hr", pattern="^(hr|team|hod|committee|mine)$")
    tab: str = Field("all", max_length=30)
    fiscal_year: str | None = Field(None, max_length=20)
    search: str | None = Field(None, max_length=80)
    category_id: int | None = None
    status: str | None = Field(None, max_length=30)


class AwardCategoryRow(ApiModel):
    id: int
    code: str
    name: str
    description: str
    frequency: str
    nominations: int
    is_active: bool


class AwardRow(ApiModel):
    id: int
    nomination_no: str
    employee_id: int
    employee_code: str
    employee_name: str
    department: str
    designation: str
    category: str
    frequency: str
    period_label: str
    fiscal_year: str
    achievement_title: str
    source: str
    nominated_by: str
    nominated_on: date
    status: str
    current_step: str
    can_review: bool
    pending_with: str = ""
    due_on: date | None = None


class AwardHistoryItem(ApiModel):
    at: datetime
    actor: str
    to_status: str
    remarks: str


class AwardDetail(AwardRow):
    achievement: str
    impact: str
    evidence_note: str
    certificate_no: str | None = None
    certificate_issued_on: date | None = None
    decision_note: str | None = None
    document_name: str | None = None
    history: list[AwardHistoryItem]
    policy_note: str
    committee_name: str = ""
    decision_rule: str = ""
    votes: list["AwardVoteView"] = []


class AwardWinner(ApiModel):
    id: int
    employee_name: str
    employee_code: str
    department: str
    category: str
    period_label: str
    fiscal_year: str


class AwardNoticeRow(ApiModel):
    id: int
    nomination_id: int
    scope: str
    title: str
    body: str
    employee_name: str
    department: str
    category: str
    period_label: str
    published_on: date
    expires_on: date | None = None


class AwardNewsletterRow(ApiModel):
    id: int
    nomination_id: int
    title: str
    body: str
    employee_name: str
    category: str
    period_label: str
    published_on: date


class AwardPolicyRow(ApiModel):
    version: int
    workflow: str
    allow_manager: bool
    allow_hod: bool
    allow_hr: bool
    allow_employee: bool
    evidence_required: bool
    effective_on: date | None = None


class AwardPerson(ApiModel):
    id: int
    employee_code: str
    employee_name: str
    department: str
    designation: str
    roles: str = ""


class AwardDashboard(ApiModel):
    fiscal_year: str
    total: int
    pending: int
    approved: int
    conferred: int
    previous_total: int
    categories: list[AwardCategoryRow]
    recent: list[AwardRow]
    winners: list[AwardWinner]
    policy: AwardPolicyRow


class AwardReport(ApiModel):
    title: str
    rows: list[dict[str, str | int]]


class CommitteeWrite(InputModel):
    code: str = Field(min_length=2, max_length=20)
    name: str = Field(min_length=2, max_length=120)
    description: str = Field("", max_length=500)
    purpose: str = Field(min_length=2, max_length=200)
    effective_from: date
    effective_to: date | None = None
    decision_rule: str = Field(pattern="^(All|Majority|Chairperson)$")
    outcome: str = Field(pattern="^(Unanimous|Majority|Chair)$")
    quorum: int | None = Field(None, ge=1, le=50)
    min_approvals: int | None = Field(None, ge=1, le=50)
    deadline_days: int | None = Field(None, ge=1, le=90)
    allow_abstain: bool = False
    tie_break: str = Field("None", pattern="^(Chairperson|None)$")
    reminder_days: int | None = Field(None, ge=1, le=30)
    escalate_days: int | None = Field(None, ge=1, le=30)
    category_ids: list[int] = Field(min_length=1)
    fiscal_year: str = Field("", max_length=20)


class CommitteeMemberWrite(InputModel):
    employee_id: int = Field(gt=0)
    role: str = Field(pattern="^(Chairperson|Secretary|Voting Member|Non-voting Member)$")
    can_vote: bool = True
    start_on: date
    end_on: date | None = None


class CommitteeMemberEnd(InputModel):
    reason: str = Field(min_length=2, max_length=300)
    replacement_id: int | None = Field(None, gt=0)


class VoteWrite(InputModel):
    decision: str = Field(pattern="^(Recommended|Not recommended|Clarification|Abstain)$")
    remarks: str = Field("", max_length=500)


class CommitteeMemberRow(ApiModel):
    id: int
    employee_id: int
    employee_code: str
    employee_name: str
    department: str
    designation: str
    email: str
    role: str
    can_vote: bool
    start_on: date
    end_on: date | None
    status: str


class CommitteeRow(ApiModel):
    id: int
    code: str
    name: str
    description: str
    purpose: str
    effective_from: date
    effective_to: date | None
    status: str
    decision_rule: str
    outcome: str
    quorum: int | None
    min_approvals: int | None
    deadline_days: int | None
    allow_abstain: bool
    tie_break: str
    reminder_days: int | None
    escalate_days: int | None
    members: int
    chairperson: str
    categories: list[str]
    member_rows: list[CommitteeMemberRow]


class AwardVoteView(ApiModel):
    employee_name: str
    role: str
    decision: str
    decided_on: date | None
    remarks: str


AwardDetail.model_rebuild()
