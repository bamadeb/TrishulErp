from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, Response, UploadFile

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE, Forbidden, problem_response
from trishul_api.common.schemas import Page
from trishul_api.modules.presales import documents as _documents  # noqa: F401  (registers the document target)
from trishul_api.modules.presales.activity_schemas import (
    ActivityComplete,
    ActivityCreate,
    ActivityListItem,
    ActivityQuery,
    ActivityUpdate,
    CheckIn,
    CheckResult,
    FollowUpQuery,
    LocationCheckOut,
)
from trishul_api.modules.presales.activity_service import ActivityService
from trishul_api.modules.presales.advance_schemas import AdvanceCreate, AdvanceSummary
from trishul_api.modules.presales.advance_service import AdvanceService
from trishul_api.modules.presales.bridge_schemas import DealAvailability, DealQuotation, OutstandingQuotation
from trishul_api.modules.presales.bridge_service import DealBridgeService
from trishul_api.modules.presales.common import (
    ACTIVITY_MANAGE,
    ACTIVITY_VIEW_ASSIGNED,
    ACTIVITY_VIEW_TEAM,
    ADVANCE_MANAGE,
    CHECKIN_MANAGE,
    FINANCE_MANAGE,
    LEAD_ASSIGN,
    LEAD_MANAGE,
    LEAD_VIEW,
    LEAD_VIEW_TEAM,
    MASTER_MANAGE,
    OPP_MANAGE,
    OPP_VIEW,
    OPP_VIEW_TEAM,
    PERFORMANCE_VIEW,
    PRESALES_USERS,
    RATING_MANAGE,
    SOP_MANAGE,
    TARGET_MANAGE,
)
from trishul_api.modules.presales.deal_order_schemas import (
    ConvertToOrder,
    DealOrder,
    ExchangeIn,
    ExchangeOut,
    InstallationCall,
    ReopenDeal,
)
from trishul_api.modules.presales.deal_order_service import DealOrderService
from trishul_api.modules.presales.finance_schemas import (
    FinanceApplicationIn,
    FinanceApplicationOut,
    FinanceDisbursement,
    FinanceNote,
    FinancerIn,
    FinancerOut,
    FinanceSanction,
)
from trishul_api.modules.presales.finance_service import FinanceService
from trishul_api.modules.presales.lead_import_schemas import LeadImportResult
from trishul_api.modules.presales.lead_import_service import MAX_BYTES as LEAD_IMPORT_MAX_BYTES
from trishul_api.modules.presales.lead_import_service import XLSX as LEAD_IMPORT_XLSX
from trishul_api.modules.presales.lead_import_service import LeadImportService
from trishul_api.modules.presales.lead_schemas import (
    DuplicateMatch,
    LeadAssign,
    LeadCreate,
    LeadCustomerOption,
    LeadDetail,
    LeadFeedbackIn,
    LeadFeedbackItem,
    LeadListItem,
    LeadLose,
    LeadNote,
    LeadQualify,
    LeadQuery,
    LeadUpdate,
)
from trishul_api.modules.presales.lead_service import LeadService
from trishul_api.modules.presales.lead_workload_schemas import LeadWorkloadItem
from trishul_api.modules.presales.lead_workload_service import LeadWorkloadService
from trishul_api.modules.presales.master_schemas import (
    CampaignIn,
    CampaignOut,
    CompetitorIn,
    CompetitorOut,
    LeadSourceIn,
    LeadSourceOut,
    PresalesFormOptions,
)
from trishul_api.modules.presales.master_service import MasterService
from trishul_api.modules.presales.opportunity_schemas import (
    AdvanceStage,
    BackStage,
    Board,
    BoardQuery,
    ChecklistUpdate,
    ConvertLead,
    OpportunityDetail,
    OpportunityListItem,
    OpportunityLose,
    OpportunityNote,
    OpportunityQuery,
    OpportunityUpdate,
    TimelineEvent,
)
from trishul_api.modules.presales.opportunity_service import OpportunityService
from trishul_api.modules.presales.performance_schemas import (
    DrillQuery,
    DrillResult,
    PerformanceDashboard,
    PerformanceQuery,
    RatingAnalysis,
)
from trishul_api.modules.presales.performance_service import PerformanceService
from trishul_api.modules.presales.rating_schemas import (
    AssessmentIn,
    CriterionCreate,
    CriterionIn,
    CriterionOut,
    OverrideIn,
    PerformanceItem,
    RatingDetail,
    RatingHistoryItem,
)
from trishul_api.modules.presales.rating_service import RatingService
from trishul_api.modules.presales.report_schemas import (
    ActivityRow,
    FunnelReport,
    MonthQuery,
    Overview,
    PeriodQuery,
    PipelineReport,
    TargetIn,
    TargetOut,
    TeamTodayRow,
    TravelRow,
    VisitCheckReport,
    WinLossReport,
)
from trishul_api.modules.presales.report_service import ReportService
from trishul_api.modules.presales.repository import SalesActivityRepository
from trishul_api.modules.presales.sales_performance_schemas import (
    PerformanceRuleIn,
    PerformanceRuleOut,
    SalesPerformanceDashboard,
    SalesPerformanceQuery,
)
from trishul_api.modules.presales.sales_performance_service import SalesPerformanceService
from trishul_api.modules.presales.schemas import AssignedSalesActivityListItem, AssignedSalesActivityQuery
from trishul_api.modules.presales.snapshot_service import take_snapshot
from trishul_api.modules.presales.sop_schemas import SopItemIn, SopItemOut, SopStageIn, SopStageOut
from trishul_api.modules.presales.sop_service import SopService
from trishul_api.modules.presales.task_schemas import TaskCategoryOut, TaskHistoryItem, TaskTypeIn, TaskTypeOut
from trishul_api.modules.presales.task_service import TaskMasterService
from trishul_api.modules.sal.customer_schemas import CustomerAccountDetail
from trishul_api.modules.trk.schemas import LeadTripHistoryItem

router = APIRouter(prefix="/pre", tags=["presales"])

RowVersionDep = Annotated[bytes, Depends(if_match_row_version)]
LeadId = Annotated[int, Path(alias="leadId", gt=0)]
ActivityId = Annotated[int, Path(alias="activityId", gt=0)]
OpportunityId = Annotated[int, Path(alias="opportunityId", gt=0)]
UPDATE_RESPONSES = {**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES}
ACTION_RESPONSES = {
    **NOT_FOUND_RESPONSE,
    409: problem_response("The status doesn't allow this, or a duplicate was found."),
}

CAN_USE = Depends(require_permission(*PRESALES_USERS))
CAN_SEE_LEADS = Depends(require_permission(LEAD_VIEW, LEAD_VIEW_TEAM, LEAD_MANAGE, LEAD_ASSIGN))
CAN_MANAGE_LEADS = Depends(require_permission(LEAD_MANAGE))
CAN_ASSIGN_LEADS = Depends(require_permission(LEAD_ASSIGN))
CAN_SEE_ACTIVITIES = Depends(require_permission(ACTIVITY_MANAGE, ACTIVITY_VIEW_ASSIGNED, ACTIVITY_VIEW_TEAM))
CAN_MANAGE_ACTIVITIES = Depends(require_permission(ACTIVITY_MANAGE))
CAN_CHECK_IN = Depends(require_permission(CHECKIN_MANAGE))
CAN_MANAGE_MASTERS = Depends(require_permission(MASTER_MANAGE))
CAN_SEE_OPPORTUNITIES = Depends(require_permission(OPP_VIEW, OPP_VIEW_TEAM, OPP_MANAGE))
CAN_MANAGE_OPPORTUNITIES = Depends(require_permission(OPP_MANAGE))
CAN_MANAGE_SOP = Depends(require_permission(SOP_MANAGE))
CAN_MANAGE_FINANCE = Depends(require_permission(FINANCE_MANAGE))
CAN_TAKE_ADVANCE = Depends(require_permission(ADVANCE_MANAGE))
ApplicationId = Annotated[int, Path(alias="applicationId", gt=0)]


def get_sales_activity_repository(db: DbSession) -> SalesActivityRepository:
    return SalesActivityRepository(db)


SalesActivityRepo = Annotated[SalesActivityRepository, Depends(get_sales_activity_repository)]


def _lead_import(db: DbSession, actor: CurrentUserDep) -> LeadImportService:
    return LeadImportService(db, actor)


def _lead_workload(db: DbSession, actor: CurrentUserDep) -> LeadWorkloadService:
    return LeadWorkloadService(db, actor)


def _leads(db: DbSession, actor: CurrentUserDep) -> LeadService:
    return LeadService(db, actor)


def _activities(db: DbSession, actor: CurrentUserDep) -> ActivityService:
    return ActivityService(db, actor)


def _masters(db: DbSession, actor: CurrentUserDep) -> MasterService:
    return MasterService(db, actor)


def _opportunities(db: DbSession, actor: CurrentUserDep) -> OpportunityService:
    return OpportunityService(db, actor)


def _sop(db: DbSession, actor: CurrentUserDep) -> SopService:
    return SopService(db, actor)


def _finance(db: DbSession, actor: CurrentUserDep) -> FinanceService:
    return FinanceService(db, actor)


def _advances(db: DbSession, actor: CurrentUserDep) -> AdvanceService:
    return AdvanceService(db, actor)


Finance = Annotated[FinanceService, Depends(_finance)]
Advances = Annotated[AdvanceService, Depends(_advances)]


def _deal_orders(db: DbSession, actor: CurrentUserDep) -> DealOrderService:
    return DealOrderService(db, actor)


DealOrders = Annotated[DealOrderService, Depends(_deal_orders)]


def _reports(db: DbSession, actor: CurrentUserDep) -> ReportService:
    return ReportService(db, actor)


Reports = Annotated[ReportService, Depends(_reports)]
CAN_MANAGE_TARGETS = Depends(require_permission(TARGET_MANAGE))


def _ratings(db: DbSession, actor: CurrentUserDep) -> RatingService:
    return RatingService(db, actor)


def _performance(db: DbSession, actor: CurrentUserDep) -> PerformanceService:
    return PerformanceService(db, actor)


def _task_master(db: DbSession, actor: CurrentUserDep) -> TaskMasterService:
    return TaskMasterService(db, actor)


Ratings = Annotated[RatingService, Depends(_ratings)]
Performance = Annotated[PerformanceService, Depends(_performance)]


def _sales_performance(db: DbSession, actor: CurrentUserDep) -> SalesPerformanceService:
    return SalesPerformanceService(db, actor)


SalesPerformance = Annotated[SalesPerformanceService, Depends(_sales_performance)]
TaskMaster = Annotated[TaskMasterService, Depends(_task_master)]
CAN_MANAGE_RATINGS = Depends(require_permission(RATING_MANAGE))
CAN_SEE_PERFORMANCE = Depends(require_permission(*PRESALES_USERS))
RatedKind = Annotated[str, Path(alias="subject", pattern="^(leads|opportunities)$")]


def _subject(kind: str) -> str:
    return "Lead" if kind == "leads" else "Opportunity"


def _bridge(db: DbSession, actor: CurrentUserDep) -> DealBridgeService:
    return DealBridgeService(db, actor)


Bridge = Annotated[DealBridgeService, Depends(_bridge)]
Opportunities = Annotated[OpportunityService, Depends(_opportunities)]
Sop = Annotated[SopService, Depends(_sop)]
Leads = Annotated[LeadService, Depends(_leads)]
LeadImports = Annotated[LeadImportService, Depends(_lead_import)]
LeadWorkloads = Annotated[LeadWorkloadService, Depends(_lead_workload)]
Activities = Annotated[ActivityService, Depends(_activities)]
Masters = Annotated[MasterService, Depends(_masters)]


# ---------------------------------------------------------------- mobile list (existing)


@router.get(
    "/sales-activities/assigned-to-me",
    summary="Sales activities assigned to the signed-in salesperson",
    dependencies=[Depends(require_permission("pre.activity.view.assigned"))],
)
def list_assigned_sales_activities(
    query: Annotated[AssignedSalesActivityQuery, Query()],
    user: CurrentUserDep,
    repo: SalesActivityRepo,
) -> Page[AssignedSalesActivityListItem]:
    if user.employee_id is None:
        raise Forbidden("Your account is not linked to an employee, so it has no assigned activities.")
    return repo.list_assigned(user.employee_id, query)


# ---------------------------------------------------------------- masters


@router.get("/form-options", summary="Lists for the pre-sales forms", dependencies=[CAN_USE])
def get_form_options(masters: Masters) -> PresalesFormOptions:
    return masters.form_options()


@router.get("/lead-sources", summary="Lead sources", dependencies=[CAN_USE])
def list_lead_sources(
    masters: Masters, include_inactive: Annotated[bool, Query(alias="includeInactive")] = False
) -> list[LeadSourceOut]:
    return masters.list_sources(include_inactive)


@router.post("/lead-sources", summary="Add a lead source", status_code=201, dependencies=[CAN_MANAGE_MASTERS])
def create_lead_source(data: LeadSourceIn, masters: Masters) -> LeadSourceOut:
    return masters.create_source(data)


@router.put(
    "/lead-sources/{sourceId}",
    summary="Change a lead source",
    dependencies=[CAN_MANAGE_MASTERS],
    responses=UPDATE_RESPONSES,
)
def update_lead_source(
    source_id: Annotated[int, Path(alias="sourceId", gt=0)],
    data: LeadSourceIn,
    row_version: RowVersionDep,
    masters: Masters,
) -> LeadSourceOut:
    return masters.update_source(source_id, row_version, data)


@router.get("/campaigns", summary="Campaigns", dependencies=[CAN_USE])
def list_campaigns(
    masters: Masters, include_inactive: Annotated[bool, Query(alias="includeInactive")] = False
) -> list[CampaignOut]:
    return masters.list_campaigns(include_inactive)


@router.post("/campaigns", summary="Add a campaign", status_code=201, dependencies=[CAN_MANAGE_MASTERS])
def create_campaign(data: CampaignIn, masters: Masters) -> CampaignOut:
    return masters.create_campaign(data)


@router.put(
    "/campaigns/{campaignId}",
    summary="Change a campaign",
    dependencies=[CAN_MANAGE_MASTERS],
    responses=UPDATE_RESPONSES,
)
def update_campaign(
    campaign_id: Annotated[int, Path(alias="campaignId", gt=0)],
    data: CampaignIn,
    row_version: RowVersionDep,
    masters: Masters,
) -> CampaignOut:
    return masters.update_campaign(campaign_id, row_version, data)


@router.get("/competitors", summary="Competitors", dependencies=[CAN_USE])
def list_competitors(
    masters: Masters, include_inactive: Annotated[bool, Query(alias="includeInactive")] = False
) -> list[CompetitorOut]:
    return masters.list_competitors(include_inactive)


@router.post("/competitors", summary="Add a competitor", status_code=201, dependencies=[CAN_MANAGE_MASTERS])
def create_competitor(data: CompetitorIn, masters: Masters) -> CompetitorOut:
    return masters.create_competitor(data)


@router.put(
    "/competitors/{competitorId}",
    summary="Change a competitor",
    dependencies=[CAN_MANAGE_MASTERS],
    responses=UPDATE_RESPONSES,
)
def update_competitor(
    competitor_id: Annotated[int, Path(alias="competitorId", gt=0)],
    data: CompetitorIn,
    row_version: RowVersionDep,
    masters: Masters,
) -> CompetitorOut:
    return masters.update_competitor(competitor_id, row_version, data)


# ---------------------------------------------------------------- leads


@router.get("/leads", summary="Leads, filtered", dependencies=[CAN_SEE_LEADS])
def list_leads(query: Annotated[LeadQuery, Query()], leads: Leads) -> Page[LeadListItem]:
    return leads.search(query)


@router.get(
    "/leads/duplicates",
    summary="Leads, contacts and customers with the same phone or GSTIN",
    dependencies=[CAN_SEE_LEADS],
)
def find_lead_duplicates(
    leads: Leads,
    phone: Annotated[str | None, Query(max_length=15)] = None,
    gstin: Annotated[str | None, Query(max_length=15)] = None,
    exclude_lead_id: Annotated[int | None, Query(alias="excludeLeadId", gt=0)] = None,
) -> list[DuplicateMatch]:
    return leads.duplicates(phone, gstin, exclude_lead_id)


@router.get(
    "/leads/import-template",
    summary="The sample lead list workbook (.xlsx) for importing leads",
    dependencies=[CAN_ASSIGN_LEADS],
    response_class=Response,
    responses={200: {"content": {LEAD_IMPORT_XLSX: {}}}},
)
def get_lead_import_template(imports: LeadImports) -> Response:
    return Response(
        content=imports.template(),
        media_type=LEAD_IMPORT_XLSX,
        headers={
            "Content-Disposition": 'attachment; filename="lead-import-template.xlsx"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get(
    "/leads/customers",
    summary="Existing customers to pick from when capturing a lead (by name, code or phone)",
    dependencies=[CAN_MANAGE_LEADS],
)
def list_lead_customers(
    leads: Leads, search: Annotated[str | None, Query(max_length=100)] = None
) -> list[LeadCustomerOption]:
    return leads.customers(search)


@router.get(
    "/leads/assignment-workload",
    summary="How busy each salesperson is, to choose who a lead goes to",
    dependencies=[CAN_ASSIGN_LEADS],
)
def list_lead_assignment_workload(
    workload: LeadWorkloads,
    branch_id: Annotated[int | None, Query(alias="branchId", gt=0)] = None,
) -> list[LeadWorkloadItem]:
    return workload.team(branch_id)


@router.get(
    "/leads/{leadId}/trips",
    summary="Trips salespeople made for a lead (visits, demos ...), with distance and GPS figures",
    description="A salesperson sees their own trips; reviewers (trk.trip.view.team) see everyone's. The GPS trail of "
    "a trip is /trk/trips/{tripId}/route.",
    dependencies=[CAN_SEE_LEADS],
    responses=NOT_FOUND_RESPONSE,
)
def list_lead_trips(lead_id: LeadId, leads: Leads) -> list[LeadTripHistoryItem]:
    return leads.trips(lead_id)


@router.get(
    "/leads/{leadId}", summary="One lead with its history", dependencies=[CAN_SEE_LEADS], responses=NOT_FOUND_RESPONSE
)
def get_lead(lead_id: LeadId, leads: Leads) -> LeadDetail:
    return leads.get(lead_id)


@router.post(
    "/leads", summary="Capture a lead", status_code=201, dependencies=[CAN_MANAGE_LEADS], responses=ACTION_RESPONSES
)
def create_lead(data: LeadCreate, leads: Leads, response: Response) -> LeadDetail:
    created = leads.create(data)
    response.headers["Location"] = f"leads/{created.id}"
    return created


@router.put("/leads/{leadId}", summary="Change a lead", dependencies=[CAN_MANAGE_LEADS], responses=UPDATE_RESPONSES)
def update_lead(lead_id: LeadId, data: LeadUpdate, row_version: RowVersionDep, leads: Leads) -> LeadDetail:
    return leads.update(lead_id, row_version, data)


@router.post(
    "/leads/{leadId}/assign",
    summary="Assign a lead to a salesperson",
    dependencies=[CAN_ASSIGN_LEADS],
    responses=ACTION_RESPONSES,
)
def assign_lead(lead_id: LeadId, data: LeadAssign, leads: Leads) -> LeadDetail:
    return leads.assign(lead_id, data)


@router.post(
    "/leads/{leadId}/contact",
    summary="Mark a New lead as contacted",
    dependencies=[CAN_MANAGE_LEADS],
    responses=ACTION_RESPONSES,
)
def contact_lead(lead_id: LeadId, data: LeadNote, leads: Leads) -> LeadDetail:
    return leads.contact(lead_id, data)


@router.post(
    "/leads/{leadId}/qualify",
    summary="Qualify a lead (brand and model are needed)",
    dependencies=[CAN_MANAGE_LEADS],
    responses=ACTION_RESPONSES,
)
def qualify_lead(lead_id: LeadId, data: LeadQualify, leads: Leads) -> LeadDetail:
    return leads.qualify(lead_id, data)


@router.post(
    "/leads/{leadId}/lose",
    summary="Close a lead as lost, with the reason",
    dependencies=[CAN_MANAGE_LEADS],
    responses=ACTION_RESPONSES,
)
def lose_lead(lead_id: LeadId, data: LeadLose, leads: Leads) -> LeadDetail:
    return leads.lose(lead_id, data)


@router.post(
    "/leads/{leadId}/reopen", summary="Reopen a lost lead", dependencies=[CAN_MANAGE_LEADS], responses=ACTION_RESPONSES
)
def reopen_lead(lead_id: LeadId, data: LeadNote, leads: Leads) -> LeadDetail:
    return leads.reopen(lead_id, data)


@router.post(
    "/leads/import",
    summary="Import leads from an Excel or CSV lead list; a dry run only checks it",
    dependencies=[CAN_ASSIGN_LEADS],
    responses={400: problem_response("The file cannot be used (type, size or content).")},
)
def import_leads(
    imports: LeadImports,
    file: Annotated[UploadFile, File(description="The lead list (.xlsx or .csv)")],
    dry_run: Annotated[bool, Form(alias="dryRun", description="True: check the file and save nothing.")] = True,
    branch_id: Annotated[int | None, Form(alias="branchId", description="Default: the user's branch.")] = None,
) -> LeadImportResult:
    raw = file.file.read(LEAD_IMPORT_MAX_BYTES + 1)
    return imports.run(file.filename or "leads.xlsx", raw, dry_run, branch_id)


@router.get(
    "/leads/{leadId}/feedback",
    summary="The dated feedback on a lead, oldest first",
    dependencies=[CAN_SEE_LEADS],
    responses=NOT_FOUND_RESPONSE,
)
def list_lead_feedback(lead_id: LeadId, leads: Leads) -> list[LeadFeedbackItem]:
    return leads.feedback(lead_id)


@router.post(
    "/leads/{leadId}/feedback",
    summary="Add dated feedback to a lead",
    dependencies=[CAN_MANAGE_LEADS],
    responses=ACTION_RESPONSES,
)
def create_lead_feedback(lead_id: LeadId, data: LeadFeedbackIn, leads: Leads) -> list[LeadFeedbackItem]:
    return leads.add_feedback(lead_id, data)


@router.delete(
    "/leads/{leadId}/feedback/{feedbackId}",
    summary="Remove a feedback remark",
    status_code=204,
    dependencies=[CAN_MANAGE_LEADS],
    responses=UPDATE_RESPONSES,
)
def delete_lead_feedback(
    lead_id: LeadId,
    feedback_id: Annotated[int, Path(alias="feedbackId", gt=0)],
    row_version: RowVersionDep,
    leads: Leads,
) -> Response:
    leads.remove_feedback(lead_id, feedback_id, row_version)
    return Response(status_code=204)


# ---------------------------------------------------------------- activities


@router.get("/sales-activities", summary="Sales activities, filtered", dependencies=[CAN_SEE_ACTIVITIES])
def list_sales_activities(query: Annotated[ActivityQuery, Query()], activities: Activities) -> Page[ActivityListItem]:
    return activities.search(query)


@router.get("/follow-ups", summary="Follow-ups that have come due", dependencies=[CAN_SEE_ACTIVITIES])
def list_follow_ups(query: Annotated[FollowUpQuery, Query()], activities: Activities) -> Page[ActivityListItem]:
    return activities.follow_ups(query)


@router.post(
    "/sales-activities", summary="Plan or log an activity", status_code=201, dependencies=[CAN_MANAGE_ACTIVITIES]
)
def create_sales_activity(data: ActivityCreate, activities: Activities, response: Response) -> ActivityListItem:
    created = activities.create(data)
    response.headers["Location"] = f"sales-activities/{created.id}"
    return created


@router.get(
    "/sales-activities/{activityId}",
    summary="One activity",
    dependencies=[CAN_SEE_ACTIVITIES],
    responses=NOT_FOUND_RESPONSE,
)
def get_sales_activity(activity_id: ActivityId, activities: Activities) -> ActivityListItem:
    return activities.get(activity_id)


@router.put(
    "/sales-activities/{activityId}",
    summary="Change a planned activity",
    dependencies=[CAN_MANAGE_ACTIVITIES],
    responses=UPDATE_RESPONSES,
)
def update_sales_activity(
    activity_id: ActivityId, data: ActivityUpdate, row_version: RowVersionDep, activities: Activities
) -> ActivityListItem:
    return activities.update(activity_id, row_version, data)


@router.post(
    "/sales-activities/{activityId}/start",
    summary="Start an activity",
    dependencies=[CAN_MANAGE_ACTIVITIES],
    responses=ACTION_RESPONSES,
)
def start_sales_activity(activity_id: ActivityId, activities: Activities) -> ActivityListItem:
    return activities.start(activity_id)


@router.post(
    "/sales-activities/{activityId}/complete",
    summary="Complete an activity with its outcome",
    dependencies=[CAN_MANAGE_ACTIVITIES],
    responses={**UPDATE_RESPONSES, **ACTION_RESPONSES},
)
def complete_sales_activity(
    activity_id: ActivityId, data: ActivityComplete, row_version: RowVersionDep, activities: Activities
) -> ActivityListItem:
    return activities.complete(activity_id, row_version, data)


@router.get(
    "/sales-activities/{activityId}/checks",
    summary="Check-ins and check-outs of an activity",
    dependencies=[CAN_SEE_ACTIVITIES],
    responses=NOT_FOUND_RESPONSE,
)
def list_activity_checks(activity_id: ActivityId, activities: Activities) -> list[LocationCheckOut]:
    return activities.checks(activity_id)


@router.post(
    "/sales-activities/{activityId}/check-in",
    summary="Check in at the customer (location verified)",
    dependencies=[CAN_CHECK_IN],
    responses=ACTION_RESPONSES,
)
def check_in(activity_id: ActivityId, data: CheckIn, activities: Activities) -> CheckResult:
    return activities.check_in(activity_id, data)


@router.post(
    "/sales-activities/{activityId}/check-out",
    summary="Check out of the customer visit",
    dependencies=[CAN_CHECK_IN],
    responses=ACTION_RESPONSES,
)
def check_out(activity_id: ActivityId, data: CheckIn, activities: Activities) -> CheckResult:
    return activities.check_out(activity_id, data)


# ---------------------------------------------------------------- SOP


@router.get("/sop-stages", summary="SOP stages with their tasks", dependencies=[CAN_USE])
def list_sop_stages(
    sop: Sop,
    principal_id: Annotated[int | None, Query(alias="principalId", gt=0)] = None,
    include_inactive: Annotated[bool, Query(alias="includeInactive")] = False,
) -> list[SopStageOut]:
    return sop.list(principal_id, include_inactive)


@router.post("/sop-stages", summary="Add an SOP stage", status_code=201, dependencies=[CAN_MANAGE_SOP])
def create_sop_stage(data: SopStageIn, sop: Sop) -> SopStageOut:
    return sop.create_stage(data)


@router.put(
    "/sop-stages/{stageId}", summary="Change an SOP stage", dependencies=[CAN_MANAGE_SOP], responses=UPDATE_RESPONSES
)
def update_sop_stage(
    stage_id: Annotated[int, Path(alias="stageId", gt=0)], data: SopStageIn, row_version: RowVersionDep, sop: Sop
) -> SopStageOut:
    return sop.update_stage(stage_id, row_version, data)


@router.post("/sop-items", summary="Add a task to an SOP stage", status_code=201, dependencies=[CAN_MANAGE_SOP])
def create_sop_item(data: SopItemIn, sop: Sop) -> SopItemOut:
    return sop.create_item(data)


@router.put(
    "/sop-items/{itemId}", summary="Change an SOP task", dependencies=[CAN_MANAGE_SOP], responses=UPDATE_RESPONSES
)
def update_sop_item(
    item_id: Annotated[int, Path(alias="itemId", gt=0)], data: SopItemIn, row_version: RowVersionDep, sop: Sop
) -> SopItemOut:
    return sop.update_item(item_id, row_version, data)


# ---------------------------------------------------------------- opportunities


@router.get("/opportunities", summary="Deals, filtered", dependencies=[CAN_SEE_OPPORTUNITIES])
def list_opportunities(
    query: Annotated[OpportunityQuery, Query()], opportunities: Opportunities
) -> Page[OpportunityListItem]:
    return opportunities.search(query)


@router.get("/opportunities/board", summary="Open deals by SOP stage", dependencies=[CAN_SEE_OPPORTUNITIES])
def get_opportunity_board(query: Annotated[BoardQuery, Query()], opportunities: Opportunities) -> Board:
    return opportunities.board(query)


@router.get(
    "/opportunities/{opportunityId}",
    summary="One deal with its SOP progress",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def get_opportunity(opportunity_id: OpportunityId, opportunities: Opportunities) -> OpportunityDetail:
    return opportunities.get(opportunity_id)


@router.get(
    "/opportunities/{opportunityId}/trips",
    summary="Trips salespeople made for a deal (visits, demos ...), with distance and GPS figures",
    description="A salesperson sees their own trips; reviewers (trk.trip.view.team) see everyone's. The GPS trail of "
    "a trip is /trk/trips/{tripId}/route.",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def list_opportunity_trips(opportunity_id: OpportunityId, opportunities: Opportunities) -> list[LeadTripHistoryItem]:
    return opportunities.trips(opportunity_id)


@router.get(
    "/opportunities/{opportunityId}/timeline",
    summary="Everything that happened on a deal",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def get_opportunity_timeline(opportunity_id: OpportunityId, opportunities: Opportunities) -> list[TimelineEvent]:
    return opportunities.timeline(opportunity_id)


@router.post(
    "/leads/{leadId}/convert",
    summary="Turn a qualified lead into a deal (creates the customer if new)",
    status_code=201,
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def convert_lead(
    lead_id: LeadId, data: ConvertLead, opportunities: Opportunities, response: Response
) -> OpportunityDetail:
    created = opportunities.convert_lead(lead_id, data)
    response.headers["Location"] = f"opportunities/{created.id}"
    return created


@router.put(
    "/opportunities/{opportunityId}",
    summary="Change a deal",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=UPDATE_RESPONSES,
)
def update_opportunity(
    opportunity_id: OpportunityId, data: OpportunityUpdate, row_version: RowVersionDep, opportunities: Opportunities
) -> OpportunityDetail:
    return opportunities.update(opportunity_id, row_version, data)


@router.post(
    "/opportunities/{opportunityId}/advance-stage",
    summary="Move to the next SOP stage",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def advance_opportunity_stage(
    opportunity_id: OpportunityId, data: AdvanceStage, opportunities: Opportunities
) -> OpportunityDetail:
    return opportunities.advance(opportunity_id, data)


@router.post(
    "/opportunities/{opportunityId}/back-stage",
    summary="Move back to the previous SOP stage",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def back_opportunity_stage(
    opportunity_id: OpportunityId, data: BackStage, opportunities: Opportunities
) -> OpportunityDetail:
    return opportunities.back(opportunity_id, data)


@router.post(
    "/opportunities/{opportunityId}/hold",
    summary="Put a deal on hold",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def hold_opportunity(
    opportunity_id: OpportunityId, data: OpportunityNote, opportunities: Opportunities
) -> OpportunityDetail:
    return opportunities.hold(opportunity_id, data)


@router.post(
    "/opportunities/{opportunityId}/resume",
    summary="Resume a deal on hold",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def resume_opportunity(
    opportunity_id: OpportunityId, data: OpportunityNote, opportunities: Opportunities
) -> OpportunityDetail:
    return opportunities.resume(opportunity_id, data)


@router.post(
    "/opportunities/{opportunityId}/lose",
    summary="Close a deal as lost",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def lose_opportunity(
    opportunity_id: OpportunityId, data: OpportunityLose, opportunities: Opportunities
) -> OpportunityDetail:
    return opportunities.lose(opportunity_id, data)


@router.put(
    "/opportunities/{opportunityId}/tasks/{itemId}",
    summary="Mark an SOP task done or open",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def set_opportunity_task(
    opportunity_id: OpportunityId,
    item_id: Annotated[int, Path(alias="itemId", gt=0)],
    data: ChecklistUpdate,
    opportunities: Opportunities,
) -> OpportunityDetail:
    return opportunities.set_task(opportunity_id, item_id, data)


# ---------------------------------------------------------------- quotations, stock and account of a deal


@router.get(
    "/quotations/outstanding",
    summary="Quotations waiting for the customer's answer",
    dependencies=[CAN_SEE_OPPORTUNITIES],
)
def list_outstanding_quotations(bridge: Bridge) -> list[OutstandingQuotation]:
    return bridge.outstanding()


@router.get(
    "/opportunities/{opportunityId}/quotations",
    summary="Quotations linked to a deal",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def list_opportunity_quotations(opportunity_id: OpportunityId, bridge: Bridge) -> list[DealQuotation]:
    return bridge.quotations(opportunity_id)


@router.put(
    "/opportunities/{opportunityId}/quotations/{quotationId}",
    summary="Link a quotation to a deal",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def link_opportunity_quotation(
    opportunity_id: OpportunityId, quotation_id: Annotated[int, Path(alias="quotationId", gt=0)], bridge: Bridge
) -> list[DealQuotation]:
    return bridge.link(opportunity_id, quotation_id)


@router.delete(
    "/opportunities/{opportunityId}/quotations/{quotationId}",
    summary="Unlink a quotation from a deal",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def unlink_opportunity_quotation(
    opportunity_id: OpportunityId, quotation_id: Annotated[int, Path(alias="quotationId", gt=0)], bridge: Bridge
) -> list[DealQuotation]:
    return bridge.unlink(opportunity_id, quotation_id)


@router.get(
    "/opportunities/{opportunityId}/availability",
    summary="Stock and price of what the deal needs",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def get_opportunity_availability(opportunity_id: OpportunityId, bridge: Bridge) -> DealAvailability:
    return bridge.availability(opportunity_id)


@router.get(
    "/opportunities/{opportunityId}/customer-account",
    summary="The deal customer's balance, credit and overdue",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def get_opportunity_customer_account(opportunity_id: OpportunityId, bridge: Bridge) -> CustomerAccountDetail:
    return bridge.customer_account(opportunity_id)


# ---------------------------------------------------------------- financers, loan applications, booking advance


@router.get("/financers", summary="Banks and NBFCs that finance machines", dependencies=[CAN_USE])
def list_financers(
    finance: Finance, include_inactive: Annotated[bool, Query(alias="includeInactive")] = False
) -> list[FinancerOut]:
    return finance.financers(include_inactive)


@router.post("/financers", summary="Add a financer", status_code=201, dependencies=[CAN_MANAGE_MASTERS])
def create_financer(data: FinancerIn, finance: Finance) -> FinancerOut:
    return finance.create_financer(data)


@router.put(
    "/financers/{financerId}",
    summary="Change a financer",
    dependencies=[CAN_MANAGE_MASTERS],
    responses=UPDATE_RESPONSES,
)
def update_financer(
    financer_id: Annotated[int, Path(alias="financerId", gt=0)],
    data: FinancerIn,
    row_version: RowVersionDep,
    finance: Finance,
) -> FinancerOut:
    return finance.update_financer(financer_id, row_version, data)


@router.get(
    "/opportunities/{opportunityId}/finance-applications",
    summary="Loan applications of a deal",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def list_finance_applications(opportunity_id: OpportunityId, finance: Finance) -> list[FinanceApplicationOut]:
    return finance.applications(opportunity_id)


@router.post(
    "/opportunities/{opportunityId}/finance-applications",
    summary="Start a loan application for a deal",
    status_code=201,
    dependencies=[CAN_MANAGE_FINANCE],
    responses=ACTION_RESPONSES,
)
def create_finance_application(
    opportunity_id: OpportunityId, data: FinanceApplicationIn, finance: Finance
) -> FinanceApplicationOut:
    return finance.create(opportunity_id, data)


@router.put(
    "/finance-applications/{applicationId}",
    summary="Change an application not yet sanctioned",
    dependencies=[CAN_MANAGE_FINANCE],
    responses=UPDATE_RESPONSES,
)
def update_finance_application(
    application_id: ApplicationId, data: FinanceApplicationIn, row_version: RowVersionDep, finance: Finance
) -> FinanceApplicationOut:
    return finance.update(application_id, row_version, data)


@router.post(
    "/finance-applications/{applicationId}/submit",
    summary="Mark the application as submitted to the financer",
    dependencies=[CAN_MANAGE_FINANCE],
    responses=ACTION_RESPONSES,
)
def submit_finance_application(
    application_id: ApplicationId, data: FinanceNote, finance: Finance
) -> FinanceApplicationOut:
    return finance.submit(application_id, data)


@router.post(
    "/finance-applications/{applicationId}/sanction",
    summary="Record the financer's sanction",
    dependencies=[CAN_MANAGE_FINANCE],
    responses=ACTION_RESPONSES,
)
def sanction_finance_application(
    application_id: ApplicationId, data: FinanceSanction, finance: Finance
) -> FinanceApplicationOut:
    return finance.sanction(application_id, data)


@router.post(
    "/finance-applications/{applicationId}/reject",
    summary="Record that the financer rejected the application",
    dependencies=[CAN_MANAGE_FINANCE],
    responses=ACTION_RESPONSES,
)
def reject_finance_application(
    application_id: ApplicationId, data: FinanceNote, finance: Finance
) -> FinanceApplicationOut:
    return finance.reject(application_id, data)


@router.post(
    "/finance-applications/{applicationId}/disburse",
    summary="Record the loan paid out by the financer",
    dependencies=[CAN_MANAGE_FINANCE],
    responses=ACTION_RESPONSES,
)
def disburse_finance_application(
    application_id: ApplicationId, data: FinanceDisbursement, finance: Finance
) -> FinanceApplicationOut:
    return finance.disburse(application_id, data)


@router.get(
    "/opportunities/{opportunityId}/advances",
    summary="Booking advances received for a deal",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def list_opportunity_advances(opportunity_id: OpportunityId, advances: Advances) -> AdvanceSummary:
    return advances.summary(opportunity_id)


@router.post(
    "/opportunities/{opportunityId}/advances",
    summary="Take a booking advance (a receipt posted to the customer advance account)",
    status_code=201,
    dependencies=[CAN_TAKE_ADVANCE],
    responses=ACTION_RESPONSES,
)
def create_opportunity_advance(
    opportunity_id: OpportunityId, data: AdvanceCreate, advances: Advances
) -> AdvanceSummary:
    return advances.create(opportunity_id, data)


# ---------------------------------------------------------------- winning a deal: order, exchange machine, installation


@router.get(
    "/opportunities/{opportunityId}/order",
    summary="The sales order of a won deal",
    dependencies=[CAN_SEE_OPPORTUNITIES],
    responses=NOT_FOUND_RESPONSE,
)
def get_opportunity_order(opportunity_id: OpportunityId, orders: DealOrders) -> DealOrder | None:
    return orders.order(opportunity_id)


@router.post(
    "/opportunities/{opportunityId}/convert-to-order",
    summary="Win the deal: make the sales order from its accepted quotation",
    status_code=201,
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def convert_opportunity_to_order(opportunity_id: OpportunityId, data: ConvertToOrder, orders: DealOrders) -> DealOrder:
    return orders.convert(opportunity_id, data)


@router.post(
    "/opportunities/{opportunityId}/reopen",
    summary="Open a won deal again after its sales order was cancelled",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def reopen_opportunity(opportunity_id: OpportunityId, data: ReopenDeal, orders: DealOrders) -> OpportunityDetail:
    return orders.reopen(opportunity_id, data)


@router.put(
    "/opportunities/{opportunityId}/exchange-machine",
    summary="Record the customer's old machine taken in exchange",
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def set_opportunity_exchange_machine(
    opportunity_id: OpportunityId, data: ExchangeIn, orders: DealOrders
) -> ExchangeOut:
    return orders.set_exchange(opportunity_id, data)


@router.post(
    "/opportunities/{opportunityId}/installation-call",
    summary="Hand the sold machine to service: log an installation or PDI call",
    status_code=201,
    dependencies=[CAN_MANAGE_OPPORTUNITIES],
    responses=ACTION_RESPONSES,
)
def request_opportunity_installation(
    opportunity_id: OpportunityId, data: InstallationCall, orders: DealOrders
) -> DealOrder:
    return orders.request_installation(opportunity_id, data)


# ---------------------------------------------------------------- reports, targets, tracking views


@router.get("/reports/overview", summary="The pre-sales numbers of this month", dependencies=[CAN_USE])
def get_presales_overview(reports: Reports) -> Overview:
    return reports.overview()


@router.get("/reports/funnel", summary="From lead to won deal, with the lead sources", dependencies=[CAN_USE])
def get_funnel_report(query: Annotated[PeriodQuery, Query()], reports: Reports) -> FunnelReport:
    return reports.funnel(query)


@router.get("/reports/pipeline", summary="Open deals by SOP stage, with the trend", dependencies=[CAN_USE])
def get_pipeline_report(query: Annotated[PeriodQuery, Query()], reports: Reports) -> PipelineReport:
    return reports.pipeline(query)


@router.get("/reports/win-loss", summary="Deals won and lost, why and to whom", dependencies=[CAN_USE])
def get_win_loss_report(query: Annotated[PeriodQuery, Query()], reports: Reports) -> WinLossReport:
    return reports.win_loss(query)


@router.get("/reports/activities", summary="What each salesperson did", dependencies=[CAN_USE])
def get_activity_report(query: Annotated[PeriodQuery, Query()], reports: Reports) -> list[ActivityRow]:
    return reports.activities(query)


@router.get(
    "/reports/visit-checks",
    summary="Visits against their check-ins: late, far away, mock location, missed",
    dependencies=[CAN_USE],
)
def get_visit_check_report(query: Annotated[PeriodQuery, Query()], reports: Reports) -> VisitCheckReport:
    return reports.visit_checks(query)


@router.get("/reports/travel", summary="Kilometres and time on sales trips", dependencies=[CAN_USE])
def get_travel_report(query: Annotated[PeriodQuery, Query()], reports: Reports) -> list[TravelRow]:
    return reports.travel(query)


@router.get("/reports/team-today", summary="Where each salesperson is today", dependencies=[CAN_USE])
def get_team_today(reports: Reports) -> list[TeamTodayRow]:
    return reports.team_today()


@router.get("/sales-targets", summary="Targets of a month against what was won", dependencies=[CAN_USE])
def list_sales_targets(query: Annotated[MonthQuery, Query()], reports: Reports) -> list[TargetOut]:
    return reports.targets(query)


@router.put(
    "/sales-targets",
    summary="Set a salesperson's target for a month (replaces the same one)",
    dependencies=[CAN_MANAGE_TARGETS],
)
def set_sales_target(data: TargetIn, reports: Reports) -> TargetOut:
    return reports.set_target(data)


@router.delete(
    "/sales-targets/{targetId}",
    summary="Remove a target",
    status_code=204,
    dependencies=[CAN_MANAGE_TARGETS],
    responses=UPDATE_RESPONSES,
)
def delete_sales_target(
    target_id: Annotated[int, Path(alias="targetId", gt=0)], row_version: RowVersionDep, reports: Reports
) -> Response:
    reports.delete_target(target_id, row_version)
    return Response(status_code=204)


@router.post(
    "/reports/pipeline-snapshot",
    summary="Take today's pipeline snapshot now (the daily job does it too)",
    dependencies=[CAN_MANAGE_TARGETS],
)
def take_pipeline_snapshot(db: DbSession) -> dict[str, int]:
    rows = take_snapshot(db)
    db.commit()
    return {"rows": rows}


# ---------------------------------------------------------------- tasks, ratings and performance


@router.get("/task-categories", summary="Task categories", dependencies=[CAN_USE])
def list_task_categories(tasks: TaskMaster) -> list[TaskCategoryOut]:
    return tasks.categories()


@router.get("/task-types", summary="Task types", dependencies=[CAN_USE])
def list_task_types(
    tasks: TaskMaster, include_inactive: Annotated[bool, Query(alias="includeInactive")] = False
) -> list[TaskTypeOut]:
    return tasks.types(include_inactive)


@router.post("/task-types", summary="Add a task type", status_code=201, dependencies=[CAN_MANAGE_MASTERS])
def create_task_type(data: TaskTypeIn, tasks: TaskMaster) -> TaskTypeOut:
    return tasks.create(data)


@router.put(
    "/task-types/{typeId}", summary="Change a task type", dependencies=[CAN_MANAGE_MASTERS], responses=UPDATE_RESPONSES
)
def update_task_type(
    type_id: Annotated[int, Path(alias="typeId", gt=0)], data: TaskTypeIn, row_version: RowVersionDep, tasks: TaskMaster
) -> TaskTypeOut:
    return tasks.update(type_id, row_version, data)


@router.get(
    "/sales-activities/{activityId}/history",
    summary="What happened to a task",
    dependencies=[CAN_SEE_ACTIVITIES],
    responses=NOT_FOUND_RESPONSE,
)
def get_task_history(activity_id: ActivityId, activities: Activities, tasks: TaskMaster) -> list[TaskHistoryItem]:
    activities.get(activity_id)  # visibility
    return tasks.history(activity_id)


@router.get("/rating-criteria", summary="The rating criteria and their weights", dependencies=[CAN_USE])
def list_rating_criteria(
    ratings: Ratings,
    subject: Annotated[str | None, Query(pattern="^(Lead|Opportunity|Activity)$")] = None,
    include_inactive: Annotated[bool, Query(alias="includeInactive")] = False,
) -> list[CriterionOut]:
    return ratings.criteria(subject, include_inactive)


@router.post(
    "/rating-criteria", summary="Add a criterion assessed by hand", status_code=201, dependencies=[CAN_MANAGE_RATINGS]
)
def create_rating_criterion(data: CriterionCreate, ratings: Ratings) -> CriterionOut:
    return ratings.create_criterion(data)


@router.put(
    "/rating-criteria/{criterionId}",
    summary="Change a criterion's name, weight or use",
    dependencies=[CAN_MANAGE_RATINGS],
    responses=UPDATE_RESPONSES,
)
def update_rating_criterion(
    criterion_id: Annotated[int, Path(alias="criterionId", gt=0)],
    data: CriterionIn,
    row_version: RowVersionDep,
    ratings: Ratings,
) -> CriterionOut:
    return ratings.update_criterion(criterion_id, row_version, data)


@router.get(
    "/ratings/{subject}/{entityId}",
    summary="The rating of a lead or deal and how it was worked out",
    dependencies=[CAN_USE],
    responses=NOT_FOUND_RESPONSE,
)
def get_rating(
    subject: RatedKind, entity_id: Annotated[int, Path(alias="entityId", gt=0)], ratings: Ratings
) -> RatingDetail:
    return ratings.detail(_subject(subject), entity_id)


@router.put(
    "/ratings/{subject}/{entityId}/assessment",
    summary="Assess criteria by hand",
    dependencies=[CAN_USE],
    responses=NOT_FOUND_RESPONSE,
)
def assess_rating(
    subject: RatedKind, entity_id: Annotated[int, Path(alias="entityId", gt=0)], data: AssessmentIn, ratings: Ratings
) -> RatingDetail:
    return ratings.assess(_subject(subject), entity_id, data)


@router.post(
    "/ratings/{subject}/{entityId}/override",
    summary="Override the stars (with a reason)",
    dependencies=[CAN_MANAGE_RATINGS],
    responses=NOT_FOUND_RESPONSE,
)
def override_rating(
    subject: RatedKind, entity_id: Annotated[int, Path(alias="entityId", gt=0)], data: OverrideIn, ratings: Ratings
) -> RatingDetail:
    return ratings.override(_subject(subject), entity_id, data)


@router.delete(
    "/ratings/{subject}/{entityId}/override",
    summary="Go back to the calculated stars",
    dependencies=[CAN_MANAGE_RATINGS],
    responses=ACTION_RESPONSES,
)
def clear_rating_override(
    subject: RatedKind, entity_id: Annotated[int, Path(alias="entityId", gt=0)], ratings: Ratings
) -> RatingDetail:
    return ratings.clear_override(_subject(subject), entity_id)


@router.get(
    "/ratings/{subject}/{entityId}/history",
    summary="Every change of a rating",
    dependencies=[CAN_USE],
    responses=NOT_FOUND_RESPONSE,
)
def get_rating_history(
    subject: RatedKind, entity_id: Annotated[int, Path(alias="entityId", gt=0)], ratings: Ratings
) -> list[RatingHistoryItem]:
    return ratings.history(_subject(subject), entity_id)


@router.post(
    "/ratings/recalculate",
    summary="Work every open rating out again now (the nightly job does it too)",
    dependencies=[CAN_MANAGE_RATINGS],
)
def recalculate_ratings(ratings: Ratings) -> dict[str, int]:
    return {"rated": ratings.refresh_all()}


@router.get(
    "/performance/activity-rating",
    summary="A salesperson's activity-performance rating for a month",
    dependencies=[CAN_USE],
)
def get_activity_rating(
    user: CurrentUserDep,
    ratings: Ratings,
    employee_id: Annotated[int | None, Query(alias="employeeId", gt=0)] = None,
    month: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> PerformanceItem:
    wanted = employee_id if (employee_id is not None and user.can(PERFORMANCE_VIEW)) else user.employee_id
    if wanted is None:
        raise Forbidden("Your account is not linked to an employee.")
    first = None if month is None else date(int(month[:4]), int(month[5:]), 1)
    return ratings.performance(wanted, first)


@router.get(
    "/performance/dashboard",
    summary="Sales input (effort) against output (results) and quality (ratings)",
    dependencies=[CAN_SEE_PERFORMANCE],
)
def get_performance_dashboard(
    query: Annotated[PerformanceQuery, Query()], performance: Performance
) -> PerformanceDashboard:
    return performance.dashboard(query)


@router.get(
    "/performance/rating-analysis",
    summary="Do the ratings predict results, and which tasks produce leads that close",
    dependencies=[CAN_SEE_PERFORMANCE],
)
def get_rating_analysis(query: Annotated[PerformanceQuery, Query()], performance: Performance) -> RatingAnalysis:
    return performance.rating_analysis(query)


@router.get("/performance/drill", summary="The records behind a figure", dependencies=[CAN_SEE_PERFORMANCE])
def drill_performance(query: Annotated[DrillQuery, Query()], performance: Performance) -> DrillResult:
    return performance.drill(query)


@router.get(
    "/performance/sales-rating",
    summary="Lead-generation and deal-conversion ratings, with an overall rating, per person, team and manager",
    dependencies=[CAN_SEE_PERFORMANCE],
)
def get_sales_performance(
    query: Annotated[SalesPerformanceQuery, Query()], performance: SalesPerformance
) -> SalesPerformanceDashboard:
    return performance.dashboard(query)


@router.get(
    "/performance/rules",
    summary="The business rules the sales performance ratings are worked out from",
    dependencies=[CAN_SEE_PERFORMANCE],
)
def list_performance_rules(
    performance: SalesPerformance, include_inactive: Annotated[bool, Query(alias="includeInactive")] = False
) -> list[PerformanceRuleOut]:
    return performance.rules(include_inactive)


@router.put(
    "/performance/rules/{ruleId}",
    summary="Change a rule's weight, the value that scores 1 star or the value that scores 5",
    dependencies=[CAN_MANAGE_RATINGS],
    responses=UPDATE_RESPONSES,
)
def update_performance_rule(
    rule_id: Annotated[int, Path(alias="ruleId", gt=0)],
    data: PerformanceRuleIn,
    row_version: RowVersionDep,
    performance: SalesPerformance,
) -> PerformanceRuleOut:
    return performance.update_rule(rule_id, row_version, data)
