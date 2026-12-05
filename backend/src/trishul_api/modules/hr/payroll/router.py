"""Salary component routes, shown in Swagger under the payroll tag."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Header, Path, Query, Response, UploadFile

from trishul_api.auth import SIGNED_IN_USERS, CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.hr.payroll.bank_schemas import (
    BankDecisionWrite,
    BankDetailsWrite,
    BankListItem,
    BankListQuery,
    BankMine,
    BankReminderResult,
    BankReview,
    BankSummary,
)
from trishul_api.modules.hr.payroll.bank_service import BankDetailsService
from trishul_api.modules.hr.payroll.dashboard_schemas import PayrollDashboard
from trishul_api.modules.hr.payroll.dashboard_service import PayrollDashboardService
from trishul_api.modules.hr.payroll.payment_ops import PayrollPaymentService, excel_csv_bytes
from trishul_api.modules.hr.payroll.payslip_doc import payslip_document, payslip_list, payslip_pdf
from trishul_api.modules.hr.payroll.payslip_schemas import PayslipDocument, PayslipListItem
from trishul_api.modules.hr.payroll.register_ops import load_register, lock_payroll, mark_register
from trishul_api.modules.hr.payroll.workflow_ops import generate_payslips, load_workflow
from trishul_api.modules.hr.payroll.workflow_schemas import PayrollRegister, PayrollWorkflow, PayslipGenerateIn
from trishul_api.modules.hr.payroll.payment_schemas import (
    PaymentActionResult,
    PaymentConfirmResult,
    PaymentDetail,
    PaymentPage,
    PaymentPrepareIn,
    PaymentQuery,
)
from trishul_api.modules.hr.payroll.run_schemas import (
    PayrollApprovalDecision,
    PayrollApprovalDecisionIn,
    PayrollApprovalDetail,
    PayrollApprovalPage,
    PayrollApprovalQuery,
    PayrollEmployeeDetail,
    PayrollPreview,
    PayrollRunItem,
    PayrollRunRequest,
    PayrollValidation,
)
from trishul_api.modules.hr.payroll.run_service import PayrollRunService
from trishul_api.modules.hr.payroll.schemas import (
    SalaryComponentDetail,
    SalaryComponentListItem,
    SalaryComponentQuery,
    SalaryComponentStatus,
    SalaryComponentSummary,
    SalaryComponentUpdate,
    SalaryComponentWrite,
)
from trishul_api.modules.hr.payroll.service import SalaryComponentService
from trishul_api.modules.hr.payroll.statutory_schemas import (
    Scheme,
    StatutoryContribution,
    StatutoryContributionQuery,
    StatutoryRule,
    StatutoryRuleWrite,
    StatutorySummary,
    StatutorySummaryQuery,
)
from trishul_api.modules.hr.payroll.statutory_service import StatutoryService
from trishul_api.modules.hr.payroll.structure_schemas import (
    SalaryStructureDetail,
    SalaryStructureListItem,
    SalaryStructureQuery,
    SalaryStructureSummary,
    SalaryStructureWrite,
    SalaryWorkflowWrite,
)
from trishul_api.modules.hr.payroll.structure_service import SalaryStructureService
from trishul_api.modules.hr.payroll.template_schemas import (
    SalaryTemplateDetail,
    SalaryTemplateListItem,
    SalaryTemplateQuery,
    SalaryTemplateStatusWrite,
    SalaryTemplateSummary,
    SalaryTemplateWrite,
)
from trishul_api.modules.hr.payroll.template_service import SalaryTemplateService

router = APIRouter(prefix="/hr", tags=["payroll"])

CAN_VIEW = Depends(
    require_permission(
        "hr.salary_component.view",
        "hr.salary_component.manage",
        "core.employee.view",
        "core.employee.manage",
    )
)
CAN_MANAGE = Depends(require_permission("hr.salary_component.manage", "core.employee.manage"))
ComponentId = Annotated[int, Path(alias="componentId", gt=0)]
QueryModel = Annotated[SalaryComponentQuery, Query()]
Match = Annotated[bytes, Depends(if_match_row_version)]


def get_salary_component_service(db: DbSession) -> SalaryComponentService:
    return SalaryComponentService(db)


Components = Annotated[SalaryComponentService, Depends(get_salary_component_service)]


@router.get("/salary-components/summary", summary="Salary component counts", dependencies=[CAN_VIEW])
def salary_component_summary(components: Components) -> SalaryComponentSummary:
    return components.summary()


@router.get("/salary-components", summary="Salary components, filtered and paged", dependencies=[CAN_VIEW])
def list_salary_components(query: QueryModel, components: Components) -> Page[SalaryComponentListItem]:
    return components.list_components(query)


@router.get(
    "/salary-components/{componentId}",
    summary="One salary component",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_salary_component(component_id: ComponentId, components: Components) -> SalaryComponentDetail:
    return components.get_component(component_id)


@router.post("/salary-components", summary="Add a salary component", status_code=201, dependencies=[CAN_MANAGE])
def create_salary_component(
    data: SalaryComponentWrite, actor: CurrentUserDep, components: Components, response: Response
) -> SalaryComponentDetail:
    created = components.create_component(actor, data)
    response.headers["Location"] = f"salary-components/{created.id}"
    return created


@router.patch(
    "/salary-components/{componentId}",
    summary="Change a salary component",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_salary_component(
    component_id: ComponentId,
    data: SalaryComponentUpdate,
    actor: CurrentUserDep,
    components: Components,
    row_version: Match,
) -> SalaryComponentDetail:
    return components.update_component(actor, component_id, row_version, data)


@router.patch(
    "/salary-components/{componentId}/status",
    summary="Activate or deactivate a salary component",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def set_salary_component_status(
    component_id: ComponentId,
    data: SalaryComponentStatus,
    actor: CurrentUserDep,
    components: Components,
    row_version: Match,
) -> SalaryComponentDetail:
    return components.set_status(actor, component_id, row_version, data)


def get_salary_structure_service(db: DbSession) -> SalaryStructureService:
    return SalaryStructureService(db)


Structures = Annotated[SalaryStructureService, Depends(get_salary_structure_service)]
EmployeeId = Annotated[int, Path(alias="employeeId", gt=0)]
StructureQuery = Annotated[SalaryStructureQuery, Query()]


@router.get("/salary-structures/summary", summary="Salary structure counts", dependencies=[CAN_VIEW])
def salary_structure_summary(structures: Structures) -> SalaryStructureSummary:
    return structures.summary()


@router.get("/salary-structures", summary="Employees and their salary structures", dependencies=[CAN_VIEW])
def list_salary_structures(query: StructureQuery, structures: Structures) -> Page[SalaryStructureListItem]:
    return structures.list_structures(query)


@router.get(
    "/salary-structures/{employeeId}",
    summary="One employee salary structure",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_salary_structure(employee_id: EmployeeId, actor: CurrentUserDep, structures: Structures) -> SalaryStructureDetail:
    return structures.get_structure(actor, employee_id)


@router.post(
    "/salary-structures/{employeeId}",
    summary="Add an employee salary structure",
    status_code=201,
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def create_salary_structure(
    employee_id: EmployeeId,
    data: SalaryStructureWrite,
    actor: CurrentUserDep,
    structures: Structures,
    response: Response,
) -> SalaryStructureDetail:
    created = structures.save_structure(actor, employee_id, None, data)
    response.headers["Location"] = f"salary-structures/{created.employee_id}"
    return created


@router.patch(
    "/salary-structures/{employeeId}",
    summary="Change an employee salary structure",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_salary_structure(
    employee_id: EmployeeId,
    data: SalaryStructureWrite,
    actor: CurrentUserDep,
    structures: Structures,
    row_version: Match,
) -> SalaryStructureDetail:
    return structures.save_structure(actor, employee_id, row_version, data)


@router.post(
    "/salary-structures/{employeeId}/workflow",
    summary="Submit, approve, reject or return an employee salary",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def decide_salary_structure(
    employee_id: EmployeeId,
    data: SalaryWorkflowWrite,
    actor: CurrentUserDep,
    structures: Structures,
    row_version: Match,
) -> SalaryStructureDetail:
    return structures.decide(actor, employee_id, row_version, data)


def get_salary_template_service(db: DbSession) -> SalaryTemplateService:
    return SalaryTemplateService(db)


Templates = Annotated[SalaryTemplateService, Depends(get_salary_template_service)]
TemplateQuery = Annotated[SalaryTemplateQuery, Query()]
TemplateId = Annotated[int, Path(alias="templateId", gt=0)]


@router.get("/salary-templates/summary", summary="Salary template counts", dependencies=[CAN_VIEW])
def salary_template_summary(templates: Templates) -> SalaryTemplateSummary:
    return templates.summary()


@router.get("/salary-templates", summary="Salary templates", dependencies=[CAN_VIEW])
def list_salary_templates(query: TemplateQuery, templates: Templates) -> Page[SalaryTemplateListItem]:
    return templates.list_templates(query)


@router.get(
    "/salary-templates/{templateId}",
    summary="One salary template",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_salary_template(template_id: TemplateId, templates: Templates) -> SalaryTemplateDetail:
    return templates.get_template(template_id)


@router.post("/salary-templates", summary="Add a salary template", status_code=201, dependencies=[CAN_MANAGE])
def create_salary_template(
    data: SalaryTemplateWrite, actor: CurrentUserDep, templates: Templates
) -> SalaryTemplateDetail:
    return templates.create(actor, data)


@router.patch(
    "/salary-templates/{templateId}",
    summary="Change a salary template",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_salary_template(
    template_id: TemplateId,
    data: SalaryTemplateWrite,
    actor: CurrentUserDep,
    templates: Templates,
    row_version: Match,
) -> SalaryTemplateDetail:
    return templates.update(actor, template_id, row_version, data)


@router.patch(
    "/salary-templates/{templateId}/status",
    summary="Activate or deactivate a salary template",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def set_salary_template_status(
    template_id: TemplateId,
    data: SalaryTemplateStatusWrite,
    actor: CurrentUserDep,
    templates: Templates,
    row_version: Match,
) -> SalaryTemplateDetail:
    return templates.set_status(actor, template_id, row_version, data)


def get_statutory_service(db: DbSession) -> StatutoryService:
    return StatutoryService(db)


Statutory = Annotated[StatutoryService, Depends(get_statutory_service)]
SummaryQuery = Annotated[StatutorySummaryQuery, Query()]
ContributionQuery = Annotated[StatutoryContributionQuery, Query()]
RuleId = Annotated[int, Path(alias="ruleId", gt=0)]


@router.get("/statutory/summary", summary="Statutory compliance for a month", dependencies=[CAN_VIEW])
def statutory_summary(query: SummaryQuery, statutory: Statutory) -> StatutorySummary:
    return statutory.summary(query)


@router.get("/statutory/rules", summary="Saved statutory rules", dependencies=[CAN_VIEW])
def list_statutory_rules(
    statutory: Statutory, scheme: Annotated[Scheme | None, Query()] = None
) -> list[StatutoryRule]:
    return statutory.rules(scheme)


@router.post("/statutory/rules", summary="Add a statutory rule", status_code=201, dependencies=[CAN_MANAGE])
def create_statutory_rule(data: StatutoryRuleWrite, actor: CurrentUserDep, statutory: Statutory) -> StatutoryRule:
    return statutory.save_rule(actor, data)


@router.patch(
    "/statutory/rules/{ruleId}",
    summary="Change a statutory rule",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_statutory_rule(
    rule_id: RuleId,
    data: StatutoryRuleWrite,
    actor: CurrentUserDep,
    statutory: Statutory,
    row_version: Match,
) -> StatutoryRule:
    return statutory.update_rule(actor, rule_id, row_version, data)


@router.get("/statutory/contributions", summary="Employees for a statutory scheme", dependencies=[CAN_VIEW])
def list_statutory_contributions(query: ContributionQuery, statutory: Statutory) -> Page[StatutoryContribution]:
    return statutory.contributions(query)


def get_payroll_run_service(db: DbSession) -> PayrollRunService:
    return PayrollRunService(db)


Runs = Annotated[PayrollRunService, Depends(get_payroll_run_service)]


@router.get("/payroll-runs", summary="Processed payroll months", dependencies=[CAN_VIEW])
def list_payroll_runs(runs: Runs) -> list[PayrollRunItem]:
    return runs.list_runs()


@router.post("/payroll-runs", summary="Process a payroll month", status_code=201, dependencies=[CAN_MANAGE])
def process_payroll_run(data: PayrollRunRequest, actor: CurrentUserDep, runs: Runs) -> list[PayrollRunItem]:
    return runs.process(actor, data)


@router.get("/payroll-runs/workflow", summary="Shared payroll workflow for one month", dependencies=[CAN_VIEW])
def payroll_workflow(month: Annotated[date, Query()], db: DbSession) -> PayrollWorkflow:
    return load_workflow(db, month)


@router.post("/payroll-runs/payslips/generate", summary="Issue payslips after bank payment", dependencies=[CAN_MANAGE])
def issue_payslips(
    month: Annotated[date, Query()],
    body: PayslipGenerateIn,
    actor: CurrentUserDep,
    db: DbSession,
) -> PayrollWorkflow:
    return generate_payslips(db, actor.id, month, body.employee_ids)


@router.get("/payroll-runs/payslips", summary="Payslips for a reconciled payroll month", dependencies=[CAN_VIEW])
def list_month_payslips(month: Annotated[date, Query()], db: DbSession) -> list[PayslipListItem]:
    return payslip_list(db, month)


@router.get("/payroll-runs/register", summary="Payroll register for one month", dependencies=[CAN_VIEW])
def payroll_register(month: Annotated[date, Query()], db: DbSession) -> PayrollRegister:
    return load_register(db, month)


@router.post("/payroll-runs/register/reconcile", summary="Mark a matched payroll register reconciled", dependencies=[CAN_MANAGE])
def reconcile_payroll_register(month: Annotated[date, Query()], actor: CurrentUserDep, db: DbSession) -> PayrollWorkflow:
    return mark_register(db, actor.id, month)


@router.post("/payroll-runs/lock", summary="Close and lock a reconciled payroll month", dependencies=[CAN_MANAGE])
def close_payroll_month(month: Annotated[date, Query()], actor: CurrentUserDep, db: DbSession) -> PayrollWorkflow:
    return lock_payroll(db, actor.id, month)


@router.get("/payroll-runs/payslips/{employeeId}/pdf", summary="Payslip PDF for one employee", dependencies=[CAN_VIEW])
def download_payslip_pdf(employee_id: Annotated[int, Path(alias="employeeId", gt=0)], month: Annotated[date, Query()], db: DbSession) -> Response:
    document = payslip_document(db, month, employee_id)
    filename = f"payslip-{document.employee_code}-{document.period_month:%Y-%m}.pdf"
    return Response(
        content=payslip_pdf(document),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/payroll-runs/payslips/{employeeId}", summary="Payslip preview for one employee", dependencies=[CAN_VIEW])
def read_payslip(employee_id: Annotated[int, Path(alias="employeeId", gt=0)], month: Annotated[date, Query()], db: DbSession) -> PayslipDocument:
    return payslip_document(db, month, employee_id)


@router.get("/payroll-runs/validation", summary="Pre-processing checks for a payroll month", dependencies=[CAN_VIEW])
def payroll_validation(month: Annotated[date, Query()], runs: Runs) -> PayrollValidation:
    return runs.validate(month)


@router.post("/payroll-runs/validation", summary="Revalidate a payroll month", dependencies=[CAN_MANAGE])
def recheck_payroll_validation(data: PayrollRunRequest, actor: CurrentUserDep, runs: Runs) -> PayrollValidation:
    return runs.revalidate(actor, data.month)


@router.post(
    "/payroll-runs/validation/proceed",
    summary="Open payroll calculation without creating a run",
    dependencies=[CAN_MANAGE],
)
def open_payroll_calculation(data: PayrollRunRequest, actor: CurrentUserDep, runs: Runs) -> PayrollValidation:
    return runs.open_calculation(actor, data.month)


@router.get("/payroll-runs/approval", summary="Paged payroll approval for one month", dependencies=[CAN_VIEW])
def payroll_approval(
    month: Annotated[date, Query()],
    query: Annotated[PayrollApprovalQuery, Query()],
    runs: Runs,
) -> PayrollApprovalPage:
    return runs.approval_page(month, query)


@router.post(
    "/payroll-runs/approval/decide",
    summary="Approve, hold, release, return or reject payslips in a processed run",
    dependencies=[CAN_MANAGE],
)
def decide_payroll_approval(
    month: Annotated[date, Query()],
    body: PayrollApprovalDecisionIn,
    actor: CurrentUserDep,
    runs: Runs,
) -> PayrollApprovalDecision:
    return runs.decide_approval(actor, month, body)


@router.get(
    "/payroll-runs/approval/{employeeId}",
    summary="One employee payroll approval detail",
    dependencies=[CAN_VIEW],
)
def payroll_approval_detail(
    employee_id: Annotated[int, Path(alias="employeeId", gt=0)],
    month: Annotated[date, Query()],
    query: Annotated[PayrollApprovalQuery, Query()],
    runs: Runs,
) -> PayrollApprovalDetail:
    return runs.approval_detail(month, employee_id, query)


def get_payment_service(db: DbSession) -> PayrollPaymentService:
    return PayrollPaymentService(db)


Payments = Annotated[PayrollPaymentService, Depends(get_payment_service)]


@router.get("/payroll-runs/payments", summary="Paged bank payment rows for one payroll month", dependencies=[CAN_VIEW])
def payroll_payments(month: Annotated[date, Query()], query: Annotated[PaymentQuery, Query()], payments: Payments) -> PaymentPage:
    return payments.page(month, query)


@router.get(
    "/payroll-runs/payments/file",
    summary="Download a generated bank file",
    dependencies=[CAN_MANAGE],
)
def download_payroll_payment_file(
    month: Annotated[date, Query()],
    batch_key: Annotated[str, Query(alias="batchKey")],
    payments: Payments,
) -> Response:
    file_name, text = payments.download(month, batch_key)
    return Response(
        content=excel_csv_bytes(text),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


@router.get(
    "/payroll-runs/payments/{employeeId}",
    summary="One employee bank payment detail",
    dependencies=[CAN_VIEW],
)
def payroll_payment_detail(
    employee_id: Annotated[int, Path(alias="employeeId", gt=0)],
    month: Annotated[date, Query()],
    payments: Payments,
) -> PaymentDetail:
    return payments.detail(month, employee_id)


@router.post("/payroll-runs/payments/draft", summary="Save a payment draft without releasing it", dependencies=[CAN_MANAGE])
def save_payroll_payment_draft(
    month: Annotated[date, Query()],
    body: PaymentPrepareIn,
    actor: CurrentUserDep,
    payments: Payments,
) -> PaymentActionResult:
    return payments.save_draft(actor, month, body)


@router.post("/payroll-runs/payments/file", summary="Generate a bank file for eligible employees", dependencies=[CAN_MANAGE])
def generate_payroll_payment_file(
    month: Annotated[date, Query()],
    body: PaymentPrepareIn,
    actor: CurrentUserDep,
    payments: Payments,
) -> PaymentActionResult:
    return payments.generate_file(actor, month, body)


@router.post("/payroll-runs/payments/release", summary="Mark prepared payments as processing", dependencies=[CAN_MANAGE])
def release_payroll_payment(
    month: Annotated[date, Query()],
    body: PaymentPrepareIn,
    actor: CurrentUserDep,
    payments: Payments,
) -> PaymentActionResult:
    return payments.release(actor, month, body)


@router.post("/payroll-runs/payments/reconcile", summary="Complete bank payment when every payable employee succeeded", dependencies=[CAN_MANAGE])
def reconcile_payroll_payment(
    month: Annotated[date, Query()],
    actor: CurrentUserDep,
    payments: Payments,
) -> PaymentActionResult:
    return payments.reconcile(actor, month)


@router.post("/payroll-runs/payments/confirmation", summary="Apply a verified bank confirmation", dependencies=[CAN_MANAGE])
async def confirm_payroll_payment(
    month: Annotated[date, Query()],
    actor: CurrentUserDep,
    payments: Payments,
    file: Annotated[UploadFile, File()],
) -> PaymentConfirmResult:
    raw = await file.read()
    if len(raw) > 1_000_000:
        from trishul_api.common.errors import ApiError

        raise ApiError("The confirmation file is too large.")
    return payments.confirm(actor, month, raw.decode("utf-8-sig"))


@router.post(
    "/payroll-runs/payments/{employeeId}/retry",
    summary="Return a failed payment to pending when no success exists",
    dependencies=[CAN_MANAGE],
)
def retry_payroll_payment(
    employee_id: Annotated[int, Path(alias="employeeId", gt=0)],
    month: Annotated[date, Query()],
    actor: CurrentUserDep,
    payments: Payments,
) -> PaymentActionResult:
    return payments.retry(actor, month, employee_id)


RunId = Annotated[int, Path(alias="runId", gt=0)]


@router.get(
    "/payroll-runs/{runId}",
    summary="Employee payslips in a payroll month",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_payroll_run(run_id: RunId, runs: Runs) -> list[PayrollEmployeeDetail]:
    return runs.details(run_id)


@router.get(
    "/payroll-runs/{runId}/preview",
    summary="Show what recalculation would change",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def preview_payroll_run(run_id: RunId, runs: Runs) -> PayrollPreview:
    return runs.preview(run_id)


@router.post(
    "/payroll-runs/{runId}/recalculate",
    summary="Recalculate a draft or processed payroll month",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def recalculate_payroll_run(run_id: RunId, actor: CurrentUserDep, runs: Runs) -> PayrollRunItem:
    return runs.recalculate(actor, run_id)


def get_payroll_dashboard_service(db: DbSession) -> PayrollDashboardService:
    return PayrollDashboardService(db)


Dashboard = Annotated[PayrollDashboardService, Depends(get_payroll_dashboard_service)]


@router.get("/payroll-dashboard", summary="Payroll dashboard for the current month", dependencies=[CAN_VIEW])
def payroll_dashboard(actor: CurrentUserDep, dashboard: Dashboard) -> PayrollDashboard:
    return dashboard.dashboard(actor)


def get_bank_service(db: DbSession) -> BankDetailsService:
    return BankDetailsService(db)


Banks = Annotated[BankDetailsService, Depends(get_bank_service)]
BankQuery = Annotated[BankListQuery, Query()]
_SIGNED = {"openapi_extra": SIGNED_IN_USERS}


@router.get("/bank-details/me", summary="The signed-in employee's bank details", **_SIGNED)
def my_bank_details(actor: CurrentUserDep, banks: Banks) -> BankMine:
    return banks.mine(actor)


def optional_row_version(if_match: Annotated[str | None, Header()] = None) -> bytes | None:
    if not if_match:
        return None
    return if_match_row_version(if_match)


@router.put("/bank-details/me", summary="Save the signed-in employee's bank details as a draft", **_SIGNED)
def save_my_bank_details(
    data: BankDetailsWrite,
    actor: CurrentUserDep,
    banks: Banks,
    row_version: Annotated[bytes | None, Depends(optional_row_version)],
) -> BankMine:
    return banks.save(actor, data, row_version, False)


@router.post("/bank-details/me/submit", summary="Submit the signed-in employee's bank details", **_SIGNED)
def submit_my_bank_details(data: BankDetailsWrite, actor: CurrentUserDep, banks: Banks, row_version: Match) -> BankMine:
    return banks.save(actor, data, row_version, True)


@router.post("/bank-details/me/proof", summary="Upload a cancelled cheque or bank proof", **_SIGNED)
async def upload_my_bank_proof(
    actor: CurrentUserDep, banks: Banks, file: Annotated[UploadFile, File()]
) -> BankMine:
    raw = await file.read(storage_limit())
    return banks.upload_proof(actor, file.filename or "", raw)


def storage_limit() -> int:
    from trishul_api.modules.core.documents.storage import MAX_BYTES

    return MAX_BYTES + 1


@router.get("/bank-details/summary", summary="Bank-detail workflow counts", dependencies=[CAN_VIEW])
def bank_details_summary(banks: Banks) -> BankSummary:
    return banks.summary()


@router.get("/bank-details", summary="Employee bank details for HR review", dependencies=[CAN_VIEW])
def list_bank_details(query: BankQuery, banks: Banks) -> Page[BankListItem]:
    return banks.list_details(query)


@router.post("/bank-details/initiate", summary="Ask employees who have not started to submit bank details", dependencies=[CAN_MANAGE])
def initiate_bank_details(actor: CurrentUserDep, banks: Banks) -> BankSummary:
    return banks.initiate(actor)


@router.post("/bank-details/remind", summary="Queue a reminder for employees who still need to submit", dependencies=[CAN_MANAGE])
def remind_bank_details(actor: CurrentUserDep, banks: Banks) -> BankReminderResult:
    return banks.remind(actor)


@router.get("/bank-details/{employeeId}", summary="Review one employee's bank details", dependencies=[CAN_VIEW])
def review_bank_details(employee_id: EmployeeId, actor: CurrentUserDep, banks: Banks) -> BankReview:
    return banks.review(employee_id, actor)


@router.post("/bank-details/{employeeId}/decide", summary="Approve, reject or return bank details", dependencies=[CAN_MANAGE])
def decide_bank_details(
    employee_id: EmployeeId, data: BankDecisionWrite, actor: CurrentUserDep, banks: Banks
) -> BankReview:
    return banks.decide(employee_id, actor, data)


@router.get("/bank-details/{employeeId}/proof", summary="Download the cancelled cheque or bank proof", **_SIGNED)
def bank_proof(employee_id: EmployeeId, actor: CurrentUserDep, banks: Banks) -> Response:
    file_name, content_type, raw = banks.proof(employee_id, actor)
    return Response(content=raw, media_type=content_type, headers={"Content-Disposition": f'inline; filename="{file_name}"'})
