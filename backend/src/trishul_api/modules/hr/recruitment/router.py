"""Recruitment routes. Permission checks also run inside the service."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.modules.hr.recruitment.service import RECRUITMENT_PERMISSIONS, RecruitmentService

router = APIRouter(
    prefix="/hr/recruitment",
    tags=["recruitment"],
    dependencies=[Depends(require_permission("hr.management.view", *RECRUITMENT_PERMISSIONS))],
)


def get_service(db: DbSession) -> RecruitmentService:
    return RecruitmentService(db)


Service = Annotated[RecruitmentService, Depends(get_service)]


def _filters(
    search: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    department_id: Annotated[int | None, Query(alias="departmentId")] = None,
    branch_id: Annotated[int | None, Query(alias="branchId")] = None,
    recruiter_id: Annotated[int | None, Query(alias="recruiterId")] = None,
    financial_year: Annotated[str | None, Query(alias="financialYear")] = None,
    joining_month: Annotated[str | None, Query(alias="joiningMonth")] = None,
    requisition_id: Annotated[int | None, Query(alias="requisitionId")] = None,
    candidate_id: Annotated[int | None, Query(alias="candidateId")] = None,
    designation_id: Annotated[int | None, Query(alias="designationId")] = None,
    mine: Annotated[int, Query()] = 0,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 25,
) -> dict[str, Any]:
    return {
        "search": search,
        "status": status,
        "departmentId": department_id,
        "branchId": branch_id,
        "recruiterId": recruiter_id,
        "financialYear": financial_year,
        "joiningMonth": joining_month,
        "requisitionId": requisition_id,
        "candidateId": candidate_id,
        "designationId": designation_id,
        "mine": mine,
        "page": page,
        "pageSize": page_size,
    }


Filters = Annotated[dict[str, Any], Depends(_filters)]


@router.get("/lookups", summary="Departments, people and recruitment configuration")
def recruitment_lookups(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.lookups(actor)


@router.get("/dashboard", summary="Recruitment dashboard from live records")
def recruitment_dashboard(
    actor: CurrentUserDep,
    service: Service,
    filters: Filters,
    date_from: Annotated[str | None, Query(alias="dateFrom")] = None,
    date_to: Annotated[str | None, Query(alias="dateTo")] = None,
    job_status: Annotated[str | None, Query(alias="jobStatus")] = None,
    job_search: Annotated[str | None, Query(alias="jobSearch")] = None,
    job_department: Annotated[int | None, Query(alias="jobDepartment")] = None,
    job_page: Annotated[int, Query(alias="jobPage", ge=1)] = 1,
) -> dict[str, Any]:
    return service.dashboard(actor, {
        **filters,
        "dateFrom": date_from,
        "dateTo": date_to,
        "jobStatus": job_status,
        "jobSearch": job_search,
        "jobDepartment": job_department,
        "jobPage": job_page,
    })


@router.get("/summaries", summary="Live recruitment counts for each screen")
def recruitment_summaries(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.summaries(actor)


@router.get("/plans", summary="Manpower plans")
def recruitment_plans(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.plans(actor, filters)


@router.post("/plans", summary="Create a manpower plan", status_code=201)
def recruitment_create_plan(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_plan(actor, body, None)


@router.put("/plans/{plan_id}", summary="Update a manpower plan")
def recruitment_update_plan(actor: CurrentUserDep, service: Service, plan_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_plan(actor, body, plan_id)


@router.post("/plans/{plan_id}/decide", summary="Approve, reject, send back or hold a manpower plan")
def recruitment_decide_plan(actor: CurrentUserDep, service: Service, plan_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.decide(actor, "plan", plan_id, body)


@router.get("/requests", summary="Manpower requests")
def recruitment_requests(
    actor: CurrentUserDep,
    service: Service,
    filters: Filters,
    period: Annotated[str | None, Query()] = None,
    mine: Annotated[int | None, Query()] = None,
) -> dict[str, Any]:
    return service.requests(actor, {**filters, "period": period, "mine": mine})


@router.post("/requests", summary="Create a manpower request", status_code=201)
def recruitment_create_request(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_request(actor, body, None)


@router.put("/requests/{request_id}", summary="Update a manpower request")
def recruitment_update_request(actor: CurrentUserDep, service: Service, request_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_request(actor, body, request_id)


@router.post("/requests/{request_id}/submit", summary="Submit a manpower request for approval")
def recruitment_submit_request(actor: CurrentUserDep, service: Service, request_id: int) -> dict[str, Any]:
    return service.submit_request(actor, request_id)


@router.post("/requests/{request_id}/decide", summary="Approve, reject, send back or hold a manpower request")
def recruitment_decide_request(actor: CurrentUserDep, service: Service, request_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.decide(actor, "request", request_id, body)


@router.get("/requisitions", summary="Job requisitions")
def recruitment_requisitions(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.requisitions(actor, filters)


@router.post("/requisitions", summary="Create a requisition from an approved request", status_code=201)
def recruitment_create_requisition(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_requisition(actor, body, None)


@router.put("/requisitions/{requisition_id}", summary="Update a requisition")
def recruitment_update_requisition(actor: CurrentUserDep, service: Service, requisition_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_requisition(actor, body, requisition_id)


@router.post("/requisitions/{requisition_id}/status", summary="Hold, reopen, close or cancel a requisition")
def recruitment_requisition_status(actor: CurrentUserDep, service: Service, requisition_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.requisition_status(actor, requisition_id, str(body.get("status") or ""), body)


@router.get("/postings", summary="Job postings")
def recruitment_postings(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.postings(actor, filters)


@router.post("/postings", summary="Create a job posting", status_code=201)
def recruitment_create_posting(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_posting(actor, body, None)


@router.put("/postings/{posting_id}", summary="Update a job posting")
def recruitment_update_posting(actor: CurrentUserDep, service: Service, posting_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_posting(actor, body, posting_id)


@router.get("/candidates", summary="Candidates")
def recruitment_candidates(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.candidates(actor, filters)


@router.post("/candidates", summary="Add a candidate", status_code=201)
def recruitment_create_candidate(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_candidate(actor, body, None)


@router.put("/candidates/{candidate_id}", summary="Update a candidate")
def recruitment_update_candidate(actor: CurrentUserDep, service: Service, candidate_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_candidate(actor, body, candidate_id)


@router.post("/candidates/{candidate_id}/reopen", summary="Reopen a rejected candidate")
def recruitment_reopen_candidate(actor: CurrentUserDep, service: Service, candidate_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.reopen_candidate(actor, candidate_id, body)


@router.post("/candidates/{candidate_id}/hold", summary="Place a candidate on hold")
def recruitment_hold_candidate(actor: CurrentUserDep, service: Service, candidate_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.hold_candidate(actor, candidate_id, body)


@router.post("/candidates/{candidate_id}/resume", summary="Resume a candidate who is on hold")
def recruitment_resume_candidate(actor: CurrentUserDep, service: Service, candidate_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.resume_candidate(actor, candidate_id, body)


@router.post("/candidates/{candidate_id}/hold-repair", summary="Restore a missing open hold record")
def recruitment_repair_hold(actor: CurrentUserDep, service: Service, candidate_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.repair_hold(actor, candidate_id, body)


@router.get("/candidates/{candidate_id}", summary="Candidate profile")
def recruitment_candidate(actor: CurrentUserDep, service: Service, candidate_id: int) -> dict[str, Any]:
    return service.candidate(actor, candidate_id)


@router.post("/applications", summary="Link a candidate to a requisition", status_code=201)
def recruitment_apply(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.apply(actor, body)


@router.post("/candidates/{candidate_id}/documents", summary="Upload a candidate document", status_code=201)
async def recruitment_upload_document(
    actor: CurrentUserDep,
    service: Service,
    candidate_id: int,
    file: Annotated[UploadFile, File()],
    document_type_id: Annotated[int | None, Form(alias="documentTypeId")] = None,
) -> dict[str, Any]:
    raw = await file.read()
    return service.save_document(actor, candidate_id, document_type_id, file.filename or "document", file.content_type or "", raw)


@router.get("/documents/{document_id}", summary="Download a candidate document")
def recruitment_document(actor: CurrentUserDep, service: Service, document_id: int) -> FileResponse:
    path, name, content_type = service.document_file(actor, document_id)
    return FileResponse(path, media_type=content_type, filename=name)


@router.post("/documents/{document_id}/verify", summary="Verify or reject a document")
def recruitment_verify_document(actor: CurrentUserDep, service: Service, document_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.verify_document(actor, document_id, body)


@router.post("/parse-resume", summary="Read a resume into candidate fields")
async def recruitment_parse_resume(
    actor: CurrentUserDep,
    service: Service,
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    raw = await file.read()
    return service.parse_resume(actor, file.filename or "resume", raw)


@router.get("/screening", summary="Applications in screening")
def recruitment_screening(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.screenings(actor, filters)


@router.post("/applications/{application_id}/screening", summary="Move a new application into screening")
def recruitment_start_screening(actor: CurrentUserDep, service: Service, application_id: int) -> dict[str, Any]:
    return service.start_screening(actor, application_id)


@router.post("/screening", summary="Record a screening decision", status_code=201)
def recruitment_screen(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.screen(actor, body)


@router.get("/interviews", summary="Interviews")
def recruitment_interviews(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.interviews(actor, filters)


@router.post("/interviews", summary="Schedule an interview", status_code=201)
def recruitment_create_interview(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_interview(actor, body, None)


@router.put("/interviews/{interview_id}", summary="Reschedule an interview")
def recruitment_update_interview(actor: CurrentUserDep, service: Service, interview_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_interview(actor, body, interview_id)


@router.post("/interviews/{interview_id}/status", summary="Advance, complete or cancel an interview")
def recruitment_interview_status(actor: CurrentUserDep, service: Service, interview_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.interview_status(actor, interview_id, str(body.get("status") or ""), body)


@router.post("/interviews/{interview_id}/decision", summary="Record the round decision")
def recruitment_interview_decision(actor: CurrentUserDep, service: Service, interview_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.record_round_decision(actor, interview_id, body)


@router.get("/interviews/{interview_id}/feedback", summary="Interview feedback")
def recruitment_feedback(actor: CurrentUserDep, service: Service, interview_id: int) -> list[dict[str, Any]]:
    return service.feedback(actor, interview_id)


@router.post("/feedback", summary="Submit interviewer feedback", status_code=201)
def recruitment_save_feedback(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_feedback(actor, body)


@router.post("/selection", summary="Record a selection decision", status_code=201)
def recruitment_select(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.select(actor, body)


@router.post("/selection/{selection_id}/decision", summary="Head of department decides the active selection cycle")
def recruitment_selection_decision(actor: CurrentUserDep, service: Service, selection_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.decide_selection(actor, selection_id, body)


@router.post("/applications/{application_id}/offer", summary="Move an approved selection to the offer stage")
def recruitment_begin_offer(actor: CurrentUserDep, service: Service, application_id: int) -> dict[str, Any]:
    return service.begin_offer(actor, application_id)


@router.get("/offers/approvals", summary="Offer approval queue")
def recruitment_offer_approvals(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.offer_approvals(actor, filters)


@router.get("/offers/{offer_id}/approval", summary="Offer approval detail")
def recruitment_offer_approval(actor: CurrentUserDep, service: Service, offer_id: int) -> dict[str, Any]:
    return service.offer_approval(actor, offer_id)


@router.get("/offers", summary="Offers")
def recruitment_offers(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.offers(actor, filters)


@router.post("/offers", summary="Create an offer", status_code=201)
def recruitment_create_offer(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_offer(actor, body, None)


@router.put("/offers/{offer_id}", summary="Revise an offer")
def recruitment_update_offer(actor: CurrentUserDep, service: Service, offer_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_offer(actor, body, offer_id)


@router.post("/offers/{offer_id}/submit", summary="Submit an offer for approval")
def recruitment_submit_offer(actor: CurrentUserDep, service: Service, offer_id: int) -> dict[str, Any]:
    return service.submit_offer(actor, offer_id)


@router.post("/offers/{offer_id}/decide", summary="Decide an offer approval step")
def recruitment_decide_offer(actor: CurrentUserDep, service: Service, offer_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.decide(actor, "offer", offer_id, body)


@router.post("/offers/{offer_id}/release", summary="Release an approved offer")
def recruitment_release_offer(actor: CurrentUserDep, service: Service, offer_id: int) -> dict[str, Any]:
    return service.release_offer(actor, offer_id)


@router.post("/offers/{offer_id}/response", summary="Record acceptance, decline, negotiation or withdrawal")
def recruitment_offer_response(actor: CurrentUserDep, service: Service, offer_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.offer_response(actor, offer_id, body)


@router.get("/offers/{offer_id}/letter", summary="Offer letter PDF")
def recruitment_offer_letter(actor: CurrentUserDep, service: Service, offer_id: int) -> Response:
    return Response(service.offer_letter(actor, offer_id), media_type="application/pdf")


@router.get("/background", summary="Background verification cases")
def recruitment_background(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.background(actor, filters)


@router.get("/background/{prejoining_id}", summary="Background verification case")
def recruitment_background_case(actor: CurrentUserDep, service: Service, prejoining_id: int) -> dict[str, Any]:
    return service.background_case(actor, prejoining_id)


@router.post("/background/{prejoining_id}/checklist", summary="Create the background verification checklist")
def recruitment_background_checklist(actor: CurrentUserDep, service: Service, prejoining_id: int) -> dict[str, Any]:
    return service.background_case(actor, prejoining_id)


@router.post("/background/{prejoining_id}/status", summary="Update background verification status")
def recruitment_background_status(actor: CurrentUserDep, service: Service, prejoining_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.update_background(actor, prejoining_id, body)


@router.get("/prejoining", summary="Pre-joining")
def recruitment_prejoining(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.prejoining(actor, filters)


@router.get("/prejoining/starters", summary="Accepted offers that can start pre-joining")
def recruitment_prejoining_starters(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.prejoining_starters(actor)


@router.post("/prejoining/start", summary="Start pre-joining for an accepted offer", status_code=201)
def recruitment_begin_prejoining(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.begin_prejoining(actor, body)


@router.get("/prejoining/{prejoining_id}", summary="Pre-joining case")
def recruitment_prejoining_case(actor: CurrentUserDep, service: Service, prejoining_id: int) -> dict[str, Any]:
    return service.prejoining_case(actor, prejoining_id)


@router.post("/prejoining/{prejoining_id}", summary="Update pre-joining")
def recruitment_update_prejoining(actor: CurrentUserDep, service: Service, prejoining_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.update_prejoining(actor, prejoining_id, body)


@router.get("/induction", summary="Induction records")
def recruitment_induction(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.induction_list(actor, filters)


@router.post("/induction/sessions/{task_id}", summary="Update an induction session")
def recruitment_induction_session(actor: CurrentUserDep, service: Service, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.update_induction_session(actor, task_id, body)


@router.post("/induction/{onboarding_id}/complete", summary="Complete induction")
def recruitment_complete_induction(actor: CurrentUserDep, service: Service, onboarding_id: int) -> dict[str, Any]:
    return service.complete_induction(actor, onboarding_id)


@router.post("/induction/{onboarding_id}/activate", summary="Activate the employee after induction")
def recruitment_activate_employee(actor: CurrentUserDep, service: Service, onboarding_id: int) -> dict[str, Any]:
    return service.convert(actor, {"onboardingId": onboarding_id})


@router.post("/onboarding/{onboarding_id}/induction", summary="Start induction")
def recruitment_start_induction(actor: CurrentUserDep, service: Service, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.start_induction(actor, onboarding_id, body)


@router.get("/onboarding", summary="Onboarding")
def recruitment_onboarding(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.onboarding(actor, filters)


@router.post("/onboarding", summary="Start onboarding", status_code=201)
def recruitment_start_onboarding(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.start_onboarding(actor, body)


@router.post("/onboarding/{onboarding_id}/setup", summary="Save department and reporting setup")
def recruitment_onboarding_setup(actor: CurrentUserDep, service: Service, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_onboarding_setup(actor, onboarding_id, body)


@router.post("/onboarding/{onboarding_id}/action", summary="Record an onboarding next action")
def recruitment_onboarding_action(actor: CurrentUserDep, service: Service, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.onboarding_action(actor, onboarding_id, body)


@router.post("/onboarding/{onboarding_id}/status", summary="Update onboarding status")
def recruitment_onboarding_status(actor: CurrentUserDep, service: Service, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.update_onboarding_status(actor, onboarding_id, body)


@router.get("/onboarding/{onboarding_id}", summary="Onboarding detail")
def recruitment_onboarding_detail(
    actor: CurrentUserDep,
    service: Service,
    onboarding_id: int,
    scope: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    return service.onboarding_detail(actor, onboarding_id, scope or "onboarding")


@router.get("/onboarding/{onboarding_id}/tasks", summary="Onboarding tasks")
def recruitment_tasks(actor: CurrentUserDep, service: Service, onboarding_id: int) -> list[dict[str, Any]]:
    return service.tasks(actor, onboarding_id)


@router.post("/tasks/{task_id}", summary="Update an onboarding task")
def recruitment_update_task(actor: CurrentUserDep, service: Service, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.update_task(actor, task_id, body)


@router.post("/convert", summary="Create the employee from a confirmed joiner", status_code=201)
def recruitment_convert(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.convert(actor, body)


@router.get("/reports/{code}", summary="Recruitment report")
def recruitment_report(actor: CurrentUserDep, service: Service, code: str, filters: Filters) -> dict[str, Any]:
    return service.report(actor, code, filters)


@router.get("/reports/{code}/export", summary="Recruitment report as Excel")
def recruitment_export(actor: CurrentUserDep, service: Service, code: str, filters: Filters) -> Response:
    return Response(
        service.export_report(actor, code, filters),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{code}.xlsx"'},
    )


@router.post("/configuration/{kind}", summary="Add recruitment configuration", status_code=201)
def recruitment_create_config(actor: CurrentUserDep, service: Service, kind: str, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_config(actor, kind, body, None)


@router.put("/configuration/{kind}/{row_id}", summary="Update recruitment configuration")
def recruitment_update_config(actor: CurrentUserDep, service: Service, kind: str, row_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_config(actor, kind, body, row_id)
