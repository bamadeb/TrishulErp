"""Recruitment lifecycle stored in hr.recruitment_* tables.

Approvers come from hr.recruitment_approval_rule. A reporting manager is not treated as an approver.
Salary fields are omitted unless the caller has hr.recruitment.salary.
External job portals and resume parsing are not connected.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.db.models import AppUser, Notification, Team, TeamMember
from trishul_api.modules.core.employees.schemas import EmployeeCreate
from trishul_api.modules.core.employees.service import EmployeeService
from trishul_api.modules.hr.recruitment.pdf import offer_pdf
from trishul_api.modules.hr.reporting.schemas import ReportingAssignmentCreate
from trishul_api.modules.hr.reporting.service import ReportingService

_ROOT = Path(__file__).resolve().parents[5] / "var" / "recruitment"
_MAX_FILE = 8 * 1024 * 1024
_SALARY = (
    "salaryMin", "salaryMax", "salaryBudget", "hiringBudget", "budget", "hiringCost",
    "currentCtc", "expectedCtc", "annualCtc", "basicSalary", "allowances", "variablePay",
    "joiningBonus", "proposedSalary", "salaryMinRule", "salaryMaxRule", "approvedBudget",
)
_ACCOUNT_NOTE = (
    "The employee record was created. A sign-in account is not created here. "
    "Create it in Administration > Users when account provisioning is required."
)


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def _value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return None
    return value


def _row(row: Any) -> dict[str, Any]:
    return {_camel(key): _value(value) for key, value in row._mapping.items()}


def _money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


class RecruitmentService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def lookups(self, actor: CurrentUser) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view", "hr.recruitment.create", "hr.recruitment.approve")
        return {
            "departments": self._rows("SELECT id, code, name FROM hr.department WHERE is_active = 1 ORDER BY name"),
            "designations": self._rows("SELECT id, code, name, department_id FROM hr.designation WHERE is_active = 1 ORDER BY name"),
            "branches": self._rows("SELECT id, code, name FROM core.branch WHERE is_active = 1 ORDER BY name"),
            "teams": self._rows("SELECT id, name, department_id, branch_id FROM core.team WHERE is_active = 1 ORDER BY name"),
            "employees": self._rows(
                """
                SELECT id, employee_code, LTRIM(RTRIM(first_name + N' ' + ISNULL(last_name, N''))) AS name
                FROM core.employee WHERE is_active = 1 ORDER BY first_name, last_name
                """
            ),
            "stages": self._rows("SELECT id, code, name, sequence_no FROM hr.recruitment_stage WHERE is_active = 1 ORDER BY sequence_no"),
            "sources": self._rows("SELECT id, code, name FROM hr.recruitment_source WHERE is_active = 1 ORDER BY name"),
            "rounds": self._rows("SELECT id, code, name, sequence_no FROM hr.recruitment_round WHERE is_active = 1 ORDER BY sequence_no"),
            "criteria": self._rows("SELECT id, code, name FROM hr.recruitment_criterion WHERE is_active = 1 ORDER BY name"),
            "documentTypes": self._rows("SELECT id, code, name FROM hr.recruitment_document_type WHERE is_active = 1 ORDER BY name"),
            "offerTemplates": self._rows("SELECT id, code, name, validity_days FROM hr.recruitment_offer_template WHERE is_active = 1 ORDER BY name"),
            "taskTemplates": self._rows("SELECT id, code, name, description, due_days, priority FROM hr.recruitment_task_template WHERE is_active = 1 ORDER BY name"),
            "approvalRules": self._hide(actor, self._rows(
                """
                SELECT r.id, r.kind, r.level_no, r.department_id, d.name AS department_name,
                       r.approver_employee_id, LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS approver_name,
                       r.salary_min, r.salary_max, r.is_active
                FROM hr.recruitment_approval_rule r
                LEFT JOIN hr.department d ON d.id = r.department_id
                JOIN core.employee e ON e.id = r.approver_employee_id
                ORDER BY r.kind, r.level_no, r.id
                """
            )),
            "notifyRules": self._rows("SELECT id, event_code, in_app, email, is_active FROM hr.recruitment_notify_rule ORDER BY event_code"),
            "limits": {
                "externalPosting": "Recorded in Trishul. No job-portal integration is configured.",
                "resumeParsing": "Resume parsing is not configured. The file is stored for review.",
                "offerViewed": "Opening the offer email is not tracked.",
                "interviewerAvailability": "A free/busy calendar is not connected. The schedule is stored here.",
                "accountProvisioning": _ACCOUNT_NOTE,
            },
        }

    def dashboard(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        scope, me = self._scope(actor)
        params = {**self._filters(filters), "scope": scope, "me": me or 0}
        where_req = self._req_scope("q")
        kpis = self._one(
            f"""
            SELECT
              (SELECT COUNT(*) FROM hr.recruitment_plan p WHERE p.is_active = 1 AND (:scope = 1 OR p.created_by_user_id = :uid)) AS total_plans,
              (SELECT COUNT(*) FROM hr.recruitment_requisition q WHERE q.is_active = 1 {where_req}) AS total_requisitions,
              (SELECT COUNT(*) FROM hr.recruitment_requisition q WHERE q.status = N'Open' AND q.is_active = 1 {where_req}) AS open_requisitions,
              (SELECT ISNULL(SUM(q.vacancies), 0) FROM hr.recruitment_requisition q WHERE q.status = N'Open' AND q.is_active = 1 {where_req}) AS approved_vacancies,
              (SELECT COUNT(*) FROM hr.recruitment_candidate c WHERE c.is_active = 1 AND (:scope = 1 OR c.recruiter_employee_id = :me OR c.created_by_user_id = :uid)) AS candidates,
              (SELECT COUNT(*) FROM hr.recruitment_application a JOIN hr.recruitment_requisition q ON q.id = a.requisition_id WHERE a.status = N'Under Screening' {where_req}) AS screening,
              (SELECT COUNT(*) FROM hr.recruitment_interview i JOIN hr.recruitment_application a ON a.id = i.application_id JOIN hr.recruitment_requisition q ON q.id = a.requisition_id WHERE i.status IN (N'Scheduled', N'Rescheduled') AND i.interview_date >= CAST(SYSUTCDATETIME() AS DATE) {where_req}) AS interviews,
              (SELECT COUNT(*) FROM hr.recruitment_offer o JOIN hr.recruitment_application a ON a.id = o.application_id JOIN hr.recruitment_requisition q ON q.id = a.requisition_id WHERE o.status IN (N'Draft', N'Pending Approval', N'Approved', N'Released', N'Sent', N'Negotiation') {where_req}) AS offers_pending,
              (SELECT COUNT(*) FROM hr.recruitment_offer o JOIN hr.recruitment_application a ON a.id = o.application_id JOIN hr.recruitment_requisition q ON q.id = a.requisition_id WHERE o.status IN (N'Released', N'Sent', N'Accepted') {where_req}) AS offers_released,
              (SELECT COUNT(*) FROM hr.recruitment_offer o JOIN hr.recruitment_application a ON a.id = o.application_id JOIN hr.recruitment_requisition q ON q.id = a.requisition_id WHERE o.status = N'Accepted' {where_req}) AS offers_accepted,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining p JOIN hr.recruitment_application a ON a.id = p.application_id JOIN hr.recruitment_requisition q ON q.id = a.requisition_id WHERE p.expected_joining >= DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1) AND p.expected_joining < DATEADD(month, 1, DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1)) AND p.status NOT IN (N'Withdrawn') {where_req}) AS joining_this_month,
              (SELECT ISNULL(SUM(q.filled_count), 0) FROM hr.recruitment_requisition q WHERE q.is_active = 1 {where_req}) AS positions_filled,
              (SELECT COUNT(*) FROM hr.recruitment_requisition q WHERE q.status = N'On Hold' AND q.is_active = 1 {where_req}) AS positions_on_hold
            """,
            {**params, "uid": actor.id},
        )
        funnel = self._rows(
            f"""
            SELECT a.status AS label, COUNT(*) AS value
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE 1 = 1 {where_req}
            GROUP BY a.status ORDER BY COUNT(*) DESC
            """,
            params,
        )
        by_department = self._rows(
            f"""
            SELECT d.name AS label, ISNULL(SUM(q.vacancies - q.filled_count), 0) AS value
            FROM hr.recruitment_requisition q
            JOIN hr.department d ON d.id = q.department_id
            WHERE q.status = N'Open' {where_req}
            GROUP BY d.name ORDER BY value DESC
            """,
            params,
        )
        by_source = self._rows(
            f"""
            SELECT ISNULL(s.name, N'Not set') AS label, COUNT(*) AS value
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.recruitment_source s ON s.id = a.source_id
            WHERE 1 = 1 {where_req}
            GROUP BY s.name ORDER BY COUNT(*) DESC
            """,
            params,
        )
        monthly = self._rows(
            f"""
            SELECT FORMAT(c.joining_date, 'yyyy-MM') AS label, COUNT(*) AS value
            FROM hr.recruitment_conversion c
            JOIN hr.recruitment_requisition q ON q.id = c.requisition_id
            WHERE 1 = 1 {where_req}
            GROUP BY FORMAT(c.joining_date, 'yyyy-MM')
            ORDER BY label
            """,
            params,
        )
        requisition_status = self._rows(
            f"SELECT q.status AS label, COUNT(*) AS value FROM hr.recruitment_requisition q WHERE q.is_active = 1 {where_req} GROUP BY q.status",
            params,
        )
        interview_status = self._rows(
            f"""
            SELECT i.status AS label, COUNT(*) AS value
            FROM hr.recruitment_interview i
            JOIN hr.recruitment_application a ON a.id = i.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE 1 = 1 {where_req}
            GROUP BY i.status
            """,
            params,
        )
        offer_outcome = self._rows(
            f"""
            SELECT o.status AS label, COUNT(*) AS value
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE o.status IN (N'Accepted', N'Declined', N'Expired', N'Withdrawn') {where_req}
            GROUP BY o.status
            """,
            params,
        )
        time_to_hire = self._one(
            f"""
            SELECT AVG(CAST(DATEDIFF(day, q.open_date, c.joining_date) AS DECIMAL(10, 1))) AS days
            FROM hr.recruitment_conversion c
            JOIN hr.recruitment_requisition q ON q.id = c.requisition_id
            WHERE 1 = 1 {where_req}
            """,
            params,
        )
        recruiters = self._rows(
            f"""
            SELECT LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS label,
                   SUM(CASE WHEN c.id IS NULL THEN 0 ELSE 1 END) AS value
            FROM hr.recruitment_requisition q
            JOIN core.employee e ON e.id = q.recruiter_employee_id
            LEFT JOIN hr.recruitment_conversion c ON c.requisition_id = q.id
            WHERE q.recruiter_employee_id IS NOT NULL {where_req}
            GROUP BY e.first_name, e.last_name
            ORDER BY value DESC
            """,
            params,
        )
        pending = self._rows(
            """
            SELECT TOP 8 entity_type, entity_id, level_no, approver_employee_id, action
            FROM hr.recruitment_decision
            WHERE action = N'Pending' AND (:scope = 1 OR approver_employee_id = :me)
            ORDER BY id DESC
            """,
            params,
        )
        return {
            "kpis": kpis or {},
            "funnel": funnel,
            "vacanciesByDepartment": by_department,
            "vacanciesByBranch": self._rows(
                f"""
                SELECT b.name AS label, ISNULL(SUM(q.vacancies - q.filled_count), 0) AS value
                FROM hr.recruitment_requisition q
                JOIN core.branch b ON b.id = q.branch_id
                WHERE q.status = N'Open' {where_req}
                GROUP BY b.name ORDER BY value DESC
                """,
                params,
            ),
            "candidatesBySource": by_source,
            "monthlyHiring": monthly,
            "requisitionStatus": requisition_status,
            "interviewStatus": interview_status,
            "offerOutcome": offer_outcome,
            "averageTimeToHireDays": None if not time_to_hire else time_to_hire.get("days"),
            "recruiterPerformance": recruiters,
            "pendingApprovals": pending,
            "recentApplications": self._rows(
                f"""
                SELECT TOP 8 a.id, c.full_name, a.status, a.applied_on, q.job_title
                FROM hr.recruitment_application a
                JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE 1 = 1 {where_req}
                ORDER BY a.id DESC
                """,
                params,
            ),
            "upcomingInterviews": self._rows(
                f"""
                SELECT TOP 8 i.id, i.interview_no, i.interview_date, i.start_time, i.status, c.full_name, q.job_title
                FROM hr.recruitment_interview i
                JOIN hr.recruitment_application a ON a.id = i.application_id
                JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE i.status IN (N'Scheduled', N'Rescheduled') {where_req}
                ORDER BY i.interview_date, i.start_time
                """,
                params,
            ),
            "pendingFeedback": self._rows(
                f"""
                SELECT TOP 8 i.id, i.interview_no, c.full_name
                FROM hr.recruitment_interview i
                JOIN hr.recruitment_application a ON a.id = i.application_id
                JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE i.status = N'Completed'
                  AND EXISTS (
                    SELECT 1 FROM hr.recruitment_panel p
                    WHERE p.interview_id = i.id
                      AND NOT EXISTS (
                        SELECT 1 FROM hr.recruitment_feedback f
                        WHERE f.interview_id = i.id AND f.interviewer_employee_id = p.employee_id AND f.submitted = 1
                      )
                  ) {where_req}
                ORDER BY i.interview_date
                """,
                params,
            ),
            "upcomingJoining": self._rows(
                f"""
                SELECT TOP 8 p.id, c.full_name, p.expected_joining, p.status
                FROM hr.recruitment_prejoining p
                JOIN hr.recruitment_application a ON a.id = p.application_id
                JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE p.status NOT IN (N'Withdrawn') {where_req}
                ORDER BY p.expected_joining
                """,
                params,
            ),
            "activity": self._rows(
                "SELECT TOP 12 id, entity_type, entity_id, message, created_at FROM hr.recruitment_activity ORDER BY id DESC"
            ),
        }

    def summaries(self, actor: CurrentUser) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        row = self._one(
            """
            SELECT
              (SELECT COUNT(*) FROM hr.recruitment_request WHERE is_active = 1) AS requests_total,
              (SELECT COUNT(*) FROM hr.recruitment_request WHERE is_active = 1 AND status = N'Pending Approval') AS requests_pending,
              (SELECT COUNT(*) FROM hr.recruitment_request WHERE is_active = 1 AND status = N'Approved') AS requests_approved,
              (SELECT COUNT(*) FROM hr.recruitment_request WHERE is_active = 1 AND status = N'Rejected') AS requests_rejected,
              (SELECT COUNT(*) FROM hr.recruitment_requisition WHERE is_active = 1) AS requisitions_total,
              (SELECT COUNT(*) FROM hr.recruitment_requisition WHERE is_active = 1 AND status = N'Open') AS requisitions_open,
              (SELECT COUNT(*) FROM hr.recruitment_requisition WHERE is_active = 1 AND status = N'On Hold') AS requisitions_hold,
              (SELECT COUNT(*) FROM hr.recruitment_requisition WHERE is_active = 1 AND status = N'Closed') AS requisitions_closed,
              (SELECT COUNT(*) FROM hr.recruitment_posting WHERE is_active = 1) AS postings_total,
              (SELECT COUNT(*) FROM hr.recruitment_posting WHERE is_active = 1 AND status = N'Published') AS postings_published,
              (SELECT COUNT(*) FROM hr.recruitment_posting WHERE is_active = 1 AND status = N'Draft') AS postings_draft,
              (SELECT COUNT(*) FROM hr.recruitment_posting WHERE is_active = 1 AND status = N'Closed') AS postings_closed,
              (SELECT COUNT(*) FROM hr.recruitment_candidate WHERE is_active = 1) AS candidates_total,
              (SELECT COUNT(*) FROM hr.recruitment_application WHERE status = N'Under Screening') AS screening,
              (SELECT COUNT(*) FROM hr.recruitment_application WHERE status = N'Shortlisted') AS shortlisted,
              (SELECT COUNT(*) FROM hr.recruitment_application WHERE status = N'Rejected') AS rejected,
              (SELECT COUNT(*) FROM hr.recruitment_application WHERE status = N'On Hold') AS on_hold,
              (SELECT COUNT(*) FROM hr.recruitment_interview WHERE status IN (N'Scheduled', N'Rescheduled')) AS interviews_scheduled,
              (SELECT COUNT(*) FROM hr.recruitment_interview WHERE status = N'Completed') AS interviews_completed,
              (SELECT COUNT(*) FROM hr.recruitment_interview WHERE status = N'Cancelled') AS interviews_cancelled,
              (SELECT COUNT(*) FROM hr.recruitment_offer WHERE status = N'Pending Approval') AS offers_pending,
              (SELECT COUNT(*) FROM hr.recruitment_offer WHERE status IN (N'Released', N'Sent')) AS offers_released,
              (SELECT COUNT(*) FROM hr.recruitment_offer WHERE status = N'Accepted') AS offers_accepted,
              (SELECT COUNT(*) FROM hr.recruitment_offer WHERE status = N'Declined') AS offers_declined,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining WHERE status = N'Pending') AS prejoining_pending,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining WHERE status = N'Documents Pending') AS prejoining_documents,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining WHERE status = N'Confirmed') AS prejoining_confirmed,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status NOT IN (N'Completed', N'Cancelled', N'Joined')) AS onboarding_open,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status = N'Joined') AS onboarding_joined,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status = N'Completed') AS onboarding_completed
            """
        )
        return row or {}

    def plans(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        scope, me = self._scope(actor)
        rows = self._hide(actor, self._rows(
            """
            SELECT p.*, d.name AS department_name, g.name AS designation_name, b.name AS branch_name,
                   (
                     SELECT TOP 1 LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N'')))
                     FROM hr.recruitment_decision dec
                     JOIN core.employee e ON e.id = dec.approver_employee_id
                     WHERE dec.entity_type = N'plan' AND dec.entity_id = p.id AND dec.action = N'Pending'
                     ORDER BY dec.id DESC
                   ) AS pending_with,
                   (
                     SELECT TOP 1 dec.approver_employee_id
                     FROM hr.recruitment_decision dec
                     WHERE dec.entity_type = N'plan' AND dec.entity_id = p.id AND dec.action = N'Pending'
                     ORDER BY dec.id DESC
                   ) AS pending_approver_id,
                   (p.planned_headcount - p.existing_headcount) AS available_vacancies,
                   (
                     SELECT COUNT(*) FROM hr.recruitment_conversion c
                     JOIN hr.recruitment_requisition q ON q.id = c.requisition_id
                     JOIN hr.recruitment_request r ON r.id = q.request_id
                     WHERE r.department_id = p.department_id
                       AND (p.designation_id IS NULL OR r.designation_id = p.designation_id)
                       AND (p.branch_id IS NULL OR r.branch_id = p.branch_id)
                   ) AS actual_hired
            FROM hr.recruitment_plan p
            JOIN hr.department d ON d.id = p.department_id
            LEFT JOIN hr.designation g ON g.id = p.designation_id
            LEFT JOIN core.branch b ON b.id = p.branch_id
            WHERE p.is_active = 1
              AND (:fy IS NULL OR p.financial_year = :fy)
              AND (:department_id IS NULL OR p.department_id = :department_id)
              AND (:branch_id IS NULL OR p.branch_id = :branch_id)
              AND (:status IS NULL OR p.status = :status)
              AND (:search IS NULL OR d.name LIKE :search OR g.name LIKE :search)
              AND (:scope = 1 OR p.created_by_user_id = :uid)
            ORDER BY p.id DESC
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "uid": actor.id, "me": me or 0},
        ))
        params = {**self._filters(filters), "scope": scope, "uid": actor.id}
        summary = self._hide_one(actor, self._one(
            """
            SELECT COUNT(*) AS total_plans,
                   ISNULL(SUM(p.planned_headcount), 0) AS planned_headcount,
                   ISNULL(SUM(p.existing_headcount), 0) AS existing_headcount,
                   ISNULL(SUM(CASE WHEN p.planned_headcount > p.existing_headcount THEN p.planned_headcount - p.existing_headcount ELSE 0 END), 0) AS open_vacancies,
                   ISNULL(SUM(CASE WHEN p.status = N'Approved' THEN p.salary_budget ELSE 0 END), 0) AS approved_budget,
                   SUM(CASE WHEN p.status = N'Pending Approval' THEN 1 ELSE 0 END) AS pending_approval
            FROM hr.recruitment_plan p
            JOIN hr.department d ON d.id = p.department_id
            LEFT JOIN hr.designation g ON g.id = p.designation_id
            WHERE p.is_active = 1
              AND (:fy IS NULL OR p.financial_year = :fy)
              AND (:department_id IS NULL OR p.department_id = :department_id)
              AND (:branch_id IS NULL OR p.branch_id = :branch_id)
              AND (:status IS NULL OR p.status = :status)
              AND (:search IS NULL OR d.name LIKE :search OR g.name LIKE :search)
              AND (:scope = 1 OR p.created_by_user_id = :uid)
            """,
            params,
        ) or {})
        history = self._rows(
            """
            SELECT TOP 50 a.id, a.entity_id, a.message, a.created_at, p.financial_year, d.name AS department_name
            FROM hr.recruitment_activity a
            JOIN hr.recruitment_plan p ON p.id = a.entity_id
            LEFT JOIN hr.department d ON d.id = p.department_id
            WHERE a.entity_type = N'plan'
              AND (:scope = 1 OR p.created_by_user_id = :uid)
            ORDER BY a.id DESC
            """,
            {"scope": scope, "uid": actor.id},
        )
        years = [row["financialYear"] for row in self._rows(
            "SELECT DISTINCT financial_year FROM hr.recruitment_plan WHERE is_active = 1 ORDER BY financial_year DESC"
        )]
        return {"items": rows, "total": int((summary or {}).get("totalPlans") or len(rows)), "summary": summary or {}, "history": history, "financialYears": years}

    def save_plan(self, actor: CurrentUser, body: dict[str, Any], plan_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit" if plan_id else "hr.recruitment.create")
        self._salary_write(actor, body)
        values = {
            "financial_year": _text(body, "financialYear", 20),
            "department_id": _int(body, "departmentId"),
            "designation_id": body.get("designationId"),
            "branch_id": body.get("branchId"),
            "planned_headcount": _int(body, "plannedHeadcount"),
            "existing_headcount": _int(body, "existingHeadcount"),
            "required_headcount": 0,
            "salary_budget": _money(body.get("salaryBudget")),
            "hiring_budget": _money(body.get("hiringBudget")),
            "priority": _text(body, "priority", 20) or "Medium",
            "timeline": body.get("hiringTimeline") or body.get("timeline"),
            "justification": body.get("justification"),
            "remarks": body.get("remarks"),
            "expected_hiring_date": body.get("expectedHiringDate") or None,
            "status": body.get("status") if body.get("status") in {"Draft", "Pending Approval"} else "Draft",
            "approval_level": 0,
            "user_id": actor.id,
        }
        if values["existing_headcount"] > values["planned_headcount"]:
            raise ApiError("Existing headcount cannot exceed planned headcount.")
        values["required_headcount"] = values["planned_headcount"] - values["existing_headcount"]
        rule = None
        if values["status"] == "Pending Approval":
            self._need(actor, "hr.recruitment.submit")
            rule = self._first_rule("manpower", int(values["department_id"]), values["salary_budget"])
            values["approval_level"] = int(rule["level_no"])
        if plan_id:
            current = self._require("hr.recruitment_plan", plan_id)
            if current["status"] not in {"Draft", "Sent Back", "Pending Approval"}:
                raise ApiError("Only a draft or a plan waiting for approval can be edited.")
            if current.get("created_by_user_id") != actor.id:
                raise Forbidden("Only the person who created this plan can edit it.")
            values["id"] = plan_id
            self._exec(
                """
                UPDATE hr.recruitment_plan
                SET financial_year=:financial_year, department_id=:department_id, designation_id=:designation_id,
                    branch_id=:branch_id, planned_headcount=:planned_headcount, existing_headcount=:existing_headcount,
                    required_headcount=:required_headcount, salary_budget=:salary_budget, hiring_budget=:hiring_budget,
                    priority=:priority, timeline=:timeline, justification=:justification, remarks=:remarks,
                    expected_hiring_date=:expected_hiring_date, approval_level=:approval_level, status=:status,
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        else:
            plan_id = self._insert(
                """
                INSERT INTO hr.recruitment_plan (
                    financial_year, department_id, designation_id, branch_id, planned_headcount, existing_headcount,
                    required_headcount, salary_budget, hiring_budget, priority, timeline, justification, remarks,
                    expected_hiring_date, approval_level, status, created_by_user_id
                )
                OUTPUT INSERTED.id
                VALUES (
                    :financial_year, :department_id, :designation_id, :branch_id, :planned_headcount, :existing_headcount,
                    :required_headcount, :salary_budget, :hiring_budget, :priority, :timeline, :justification, :remarks,
                    :expected_hiring_date, :approval_level, :status, :user_id
                )
                """,
                values,
            )
        message = "Manpower plan submitted for approval." if rule else "Manpower plan saved."
        self._activity("plan", int(plan_id), message, actor)
        if rule is not None:
            pending = self._one(
                "SELECT TOP 1 id FROM hr.recruitment_decision WHERE entity_type=N'plan' AND entity_id=:id AND action=N'Pending'",
                {"id": plan_id},
            )
            if pending:
                self._exec(
                    """
                    UPDATE hr.recruitment_decision
                    SET level_no=:level, approver_employee_id=:approver, decided_at=SYSUTCDATETIME(), decided_by_user_id=:user_id
                    WHERE id=:id
                    """,
                    {"id": pending["id"], "level": int(rule["level_no"]), "approver": int(rule["approver_employee_id"]), "user_id": actor.id},
                )
            else:
                self._pending("plan", int(plan_id), int(rule["level_no"]), int(rule["approver_employee_id"]), actor)
                self._notify("approval_pending", "plan", int(plan_id), "A manpower plan is waiting for your decision.", [int(rule["approver_employee_id"])])
        self._db.commit()
        return {"id": plan_id, "status": values["status"]}

    def requests(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view", "hr.recruitment.approve")
        scope, me = self._scope(actor)
        rows = self._hide(actor, self._rows(
            """
            SELECT r.*, d.name AS department_name, b.name AS branch_name, g.name AS designation_name,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS manager_name
            FROM hr.recruitment_request r
            JOIN hr.department d ON d.id = r.department_id
            JOIN core.branch b ON b.id = r.branch_id
            LEFT JOIN hr.designation g ON g.id = r.designation_id
            JOIN core.employee m ON m.id = r.manager_employee_id
            WHERE r.is_active = 1
              AND (:status IS NULL OR r.status = :status)
              AND (:department_id IS NULL OR r.department_id = :department_id)
              AND (:branch_id IS NULL OR r.branch_id = :branch_id)
              AND (:search IS NULL OR r.request_no LIKE :search OR d.name LIKE :search)
              AND (
                :scope = 1 OR r.manager_employee_id = :me OR r.created_by_user_id = :uid
                OR EXISTS (
                    SELECT 1 FROM hr.recruitment_decision x
                    WHERE x.entity_type = N'request' AND x.entity_id = r.id AND x.approver_employee_id = :me AND x.action = N'Pending'
                )
              )
            ORDER BY r.id DESC
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0, "uid": actor.id},
        ))
        return {"items": rows, "total": len(rows)}

    def save_request(self, actor: CurrentUser, body: dict[str, Any], request_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit" if request_id else "hr.recruitment.create")
        self._salary_write(actor, body)
        manager = body.get("managerEmployeeId") or actor.employee_id
        if manager is None:
            raise ApiError("Choose the requesting manager. This sign-in is not linked to an employee.")
        values = {
            "request_date": body.get("requestDate") or date.today().isoformat(),
            "department_id": _int(body, "departmentId"),
            "manager_employee_id": int(manager),
            "branch_id": _int(body, "branchId"),
            "designation_id": body.get("designationId"),
            "positions": _int(body, "positions"),
            "employment_type": _text(body, "employmentType", 30) or "Permanent",
            "request_type": _text(body, "requestType", 30) or "New Position",
            "replacement_employee_id": body.get("replacementEmployeeId"),
            "experience": body.get("experience"),
            "skills": body.get("skills"),
            "qualification": body.get("qualification"),
            "job_description": body.get("jobDescription"),
            "salary_min": _money(body.get("salaryMin")),
            "salary_max": _money(body.get("salaryMax")),
            "budget_available": 1 if body.get("budgetAvailable") else 0,
            "joining_date": body.get("joiningDate"),
            "justification": body.get("justification"),
            "priority": _text(body, "priority", 20) or "Medium",
            "remarks": body.get("remarks"),
            "user_id": actor.id,
        }
        if values["request_type"] == "Replacement" and not values["replacement_employee_id"]:
            raise ApiError("Choose the employee this request replaces.")
        if values["positions"] < 1:
            raise ApiError("Enter at least one position.")
        if request_id:
            current = self._require("hr.recruitment_request", request_id)
            if current["status"] not in {"Draft", "Sent Back"}:
                raise ApiError("Only a draft or a sent-back request can be edited.")
            values["id"] = request_id
            self._exec(
                """
                UPDATE hr.recruitment_request SET
                    request_date=:request_date, department_id=:department_id, manager_employee_id=:manager_employee_id,
                    branch_id=:branch_id, designation_id=:designation_id, positions=:positions, employment_type=:employment_type,
                    request_type=:request_type, replacement_employee_id=:replacement_employee_id, experience=:experience,
                    skills=:skills, qualification=:qualification, job_description=:job_description, salary_min=:salary_min,
                    salary_max=:salary_max, budget_available=:budget_available, joining_date=:joining_date,
                    justification=:justification, priority=:priority, remarks=:remarks,
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        else:
            values["request_no"] = self._next("hr.recruitment_request", "request_no", f"MR-{date.today().year}-")
            request_id = self._insert(
                """
                INSERT INTO hr.recruitment_request (
                    request_no, request_date, department_id, manager_employee_id, branch_id, designation_id, positions,
                    employment_type, request_type, replacement_employee_id, experience, skills, qualification, job_description,
                    salary_min, salary_max, budget_available, joining_date, justification, priority, remarks, status, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :request_no, :request_date, :department_id, :manager_employee_id, :branch_id, :designation_id, :positions,
                    :employment_type, :request_type, :replacement_employee_id, :experience, :skills, :qualification, :job_description,
                    :salary_min, :salary_max, :budget_available, :joining_date, :justification, :priority, :remarks, N'Draft', :user_id
                )
                """,
                values,
            )
        self._activity("request", int(request_id), "Manpower request saved.", actor)
        self._db.commit()
        return {"id": request_id}

    def submit_request(self, actor: CurrentUser, request_id: int) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.submit")
        row = self._require("hr.recruitment_request", request_id)
        if row["status"] not in {"Draft", "Sent Back"}:
            raise ApiError("This request is not waiting to be submitted.")
        rule = self._first_rule("manpower", int(row["department_id"]), None)
        self._exec(
            "UPDATE hr.recruitment_request SET status=N'Pending Approval', approval_level=:level, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": request_id, "level": rule["level_no"], "user_id": actor.id},
        )
        self._pending("request", request_id, int(rule["level_no"]), int(rule["approver_employee_id"]), actor)
        self._notify("request_submitted", "request", request_id, f"Manpower request {row['request_no']} was submitted.", [int(rule["approver_employee_id"])])
        self._notify("approval_pending", "request", request_id, f"Manpower request {row['request_no']} is waiting for your decision.", [int(rule["approver_employee_id"])])
        self._activity("request", request_id, f"Submitted for approval at level {rule['level_no']}.", actor)
        self._db.commit()
        return {"id": request_id, "status": "Pending Approval"}

    def decide(self, actor: CurrentUser, kind: str, entity_id: int, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "")
        if action not in {"Approved", "Rejected", "Sent Back", "On Hold"}:
            raise ApiError("Choose Approve, Reject, Send Back or Hold.")
        if action in {"Rejected", "Sent Back"} and not str(body.get("comments") or "").strip():
            raise ApiError("A comment is required to reject or send back.")
        if action in {"Rejected", "Sent Back"}:
            self._need(actor, "hr.recruitment.reject")
        else:
            self._need(actor, "hr.recruitment.approve")
        if actor.employee_id is None:
            raise Forbidden("This sign-in is not linked to an employee, so it cannot approve.")
        table = {"request": "hr.recruitment_request", "offer": "hr.recruitment_offer", "plan": "hr.recruitment_plan"}.get(kind)
        if table is None:
            raise ApiError("This record cannot be approved here.")
        row = self._require(table, entity_id)
        if row["status"] != "Pending Approval":
            raise ApiError("This record is not pending approval.")
        pending = self._one(
            """
            SELECT TOP 1 id, level_no, approver_employee_id FROM hr.recruitment_decision
            WHERE entity_type=:kind AND entity_id=:id AND action=N'Pending'
            ORDER BY id DESC
            """,
            {"kind": kind, "id": entity_id},
        )
        if pending is None or int(pending["approverEmployeeId"]) != int(actor.employee_id):
            raise Forbidden("You are not the approver for this step.")
        if kind == "plan" and row.get("created_by_user_id") == actor.id:
            raise Forbidden("You cannot approve a plan you submitted.")
        self._exec(
            "UPDATE hr.recruitment_decision SET action=:action, comments=:comments, decided_at=SYSUTCDATETIME(), decided_by_user_id=:user_id WHERE id=:id",
            {"id": pending["id"], "action": action, "comments": body.get("comments"), "user_id": actor.id},
        )
        if action == "Approved":
            self._advance(kind, row, int(pending["levelNo"]), actor)
        else:
            status = {"Rejected": "Rejected", "Sent Back": "Sent Back", "On Hold": "On Hold"}[action]
            self._exec(
                f"UPDATE {table} SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": entity_id, "status": status, "user_id": actor.id},
            )
        self._notify("request_decided" if kind == "request" else "offer_decided", kind, entity_id, f"{kind.title()} {action.lower()}.", self._users_for_creator(row))
        self._activity(kind, entity_id, f"{action}. {body.get('comments') or ''}".strip(), actor)
        self._db.commit()
        return {"id": entity_id, "action": action}

    def authorize_exception(self, actor: CurrentUser, request_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.configure")
        reason = str(body.get("comments") or "").strip()
        if not reason:
            raise ApiError("Record why this request may skip the approval matrix.")
        row = self._require("hr.recruitment_request", request_id)
        self._exec(
            "UPDATE hr.recruitment_request SET status=N'Approved', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": request_id, "user_id": actor.id},
        )
        self._activity("request", request_id, f"Authorized exception: {reason}", actor)
        self._db.commit()
        return {"id": request_id, "status": "Approved", "requestNo": row["request_no"]}

    def requisitions(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        scope, me = self._scope(actor)
        return {"items": self._hide(actor, self._rows(
            f"""
            SELECT q.*, d.name AS department_name, b.name AS branch_name,
                   (q.vacancies - q.filled_count) AS remaining,
                   LTRIM(RTRIM(h.first_name + N' ' + ISNULL(h.last_name, N''))) AS hiring_manager_name,
                   LTRIM(RTRIM(r.first_name + N' ' + ISNULL(r.last_name, N''))) AS recruiter_name
            FROM hr.recruitment_requisition q
            JOIN hr.department d ON d.id = q.department_id
            JOIN core.branch b ON b.id = q.branch_id
            JOIN core.employee h ON h.id = q.hiring_manager_employee_id
            LEFT JOIN core.employee r ON r.id = q.recruiter_employee_id
            WHERE q.is_active = 1
              AND (:status IS NULL OR q.status = :status)
              AND (:department_id IS NULL OR q.department_id = :department_id)
              AND (:branch_id IS NULL OR q.branch_id = :branch_id)
              AND (:recruiter_id IS NULL OR q.recruiter_employee_id = :recruiter_id)
              AND (:search IS NULL OR q.requisition_no LIKE :search OR q.job_title LIKE :search)
              {self._req_scope('q')}
            ORDER BY q.id DESC
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0},
        ))}

    def save_requisition(self, actor: CurrentUser, body: dict[str, Any], requisition_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit" if requisition_id else "hr.recruitment.create")
        self._salary_write(actor, body)
        request = self._require("hr.recruitment_request", _int(body, "requestId"))
        if request["status"] != "Approved":
            raise ApiError("Create a requisition only from an approved manpower request, or record an authorized exception first.")
        vacancies = _int(body, "vacancies")
        if vacancies < 1 or vacancies > int(request["positions"]):
            raise ApiError("Vacancies cannot exceed the approved manpower request. Ask a configurator to expand the request first.")
        values = {
            "request_id": int(request["id"]),
            "job_title": _text(body, "jobTitle", 120),
            "department_id": int(request["department_id"]),
            "designation_id": body.get("designationId") or request["designation_id"],
            "branch_id": int(request["branch_id"]),
            "hiring_manager_employee_id": body.get("hiringManagerEmployeeId") or request["manager_employee_id"],
            "recruiter_employee_id": body.get("recruiterEmployeeId"),
            "vacancies": vacancies,
            "employment_type": body.get("employmentType") or request["employment_type"],
            "experience": body.get("experience") or request["experience"],
            "qualification": body.get("qualification") or request["qualification"],
            "skills": body.get("skills") or request["skills"],
            "job_description": body.get("jobDescription") or request["job_description"],
            "salary_min": _money(body.get("salaryMin") if "salaryMin" in body else request["salary_min"]),
            "salary_max": _money(body.get("salaryMax") if "salaryMax" in body else request["salary_max"]),
            "budget": _money(body.get("budget")),
            "hiring_cost": _money(body.get("hiringCost")),
            "priority": body.get("priority") or request["priority"],
            "joining_date": body.get("joiningDate") or request["joining_date"],
            "open_date": body.get("openDate") or date.today().isoformat(),
            "target_close_date": body.get("targetCloseDate"),
            "hiring_reason": body.get("hiringReason") or request["request_type"],
            "user_id": actor.id,
        }
        if requisition_id:
            current = self._require("hr.recruitment_requisition", requisition_id)
            if vacancies < int(current["filled_count"]):
                raise ApiError("Vacancies cannot be lower than the positions already filled.")
            values["id"] = requisition_id
            self._exec(
                """
                UPDATE hr.recruitment_requisition SET job_title=:job_title, designation_id=:designation_id,
                    hiring_manager_employee_id=:hiring_manager_employee_id, recruiter_employee_id=:recruiter_employee_id,
                    vacancies=:vacancies, employment_type=:employment_type, experience=:experience, qualification=:qualification,
                    skills=:skills, job_description=:job_description, salary_min=:salary_min, salary_max=:salary_max,
                    budget=:budget, hiring_cost=:hiring_cost, priority=:priority, joining_date=:joining_date,
                    target_close_date=:target_close_date, hiring_reason=:hiring_reason,
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        else:
            values["requisition_no"] = self._next("hr.recruitment_requisition", "requisition_no", f"REQ-{date.today().year}-")
            requisition_id = self._insert(
                """
                INSERT INTO hr.recruitment_requisition (
                    requisition_no, request_id, job_title, department_id, designation_id, branch_id,
                    hiring_manager_employee_id, recruiter_employee_id, vacancies, employment_type, experience,
                    qualification, skills, job_description, salary_min, salary_max, budget, hiring_cost, priority,
                    joining_date, open_date, target_close_date, hiring_reason, status, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :requisition_no, :request_id, :job_title, :department_id, :designation_id, :branch_id,
                    :hiring_manager_employee_id, :recruiter_employee_id, :vacancies, :employment_type, :experience,
                    :qualification, :skills, :job_description, :salary_min, :salary_max, :budget, :hiring_cost, :priority,
                    :joining_date, :open_date, :target_close_date, :hiring_reason, N'Open', :user_id
                )
                """,
                values,
            )
            self._notify("requisition_opened", "requisition", int(requisition_id), f"Requisition {values['requisition_no']} is open.", self._employee_users([values["hiring_manager_employee_id"], values["recruiter_employee_id"]]))
        self._activity("requisition", int(requisition_id), "Requisition saved.", actor)
        self._db.commit()
        return {"id": requisition_id}

    def requisition_status(self, actor: CurrentUser, requisition_id: int, status: str, body: dict[str, Any]) -> dict[str, Any]:
        if status in {"Cancelled", "Closed"}:
            self._need(actor, "hr.recruitment.cancel")
        else:
            self._need(actor, "hr.recruitment.edit")
        row = self._require("hr.recruitment_requisition", requisition_id)
        reason = str(body.get("comments") or "").strip()
        if status in {"Cancelled", "Closed", "On Hold"} and not reason:
            raise ApiError("Record a reason.")
        if status == "Open" and row["status"] not in {"On Hold", "Closed"}:
            raise ApiError("Only a held or closed requisition can be reopened.")
        if status == "Open" and not actor.can("hr.recruitment.configure") and row["status"] == "Closed":
            raise Forbidden("Reopening a closed requisition needs recruitment configuration permission.")
        self._exec(
            "UPDATE hr.recruitment_requisition SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": requisition_id, "status": status, "user_id": actor.id},
        )
        self._activity("requisition", requisition_id, f"Status {status}. {reason}".strip(), actor)
        self._db.commit()
        return {"id": requisition_id, "status": status}

    def postings(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        self._exec(
            """
            UPDATE hr.recruitment_posting
            SET status=N'Closed', updated_at=SYSUTCDATETIME()
            WHERE status=N'Published' AND close_date IS NOT NULL AND close_date < CAST(SYSUTCDATETIME() AS DATE)
            """
        )
        self._db.commit()
        scope, me = self._scope(actor)
        return {"items": self._rows(
            f"""
            SELECT p.*, q.job_title AS requisition_title, q.requisition_no, s.name AS source_name,
                   (SELECT COUNT(*) FROM hr.recruitment_application a WHERE a.posting_id = p.id) AS applications
            FROM hr.recruitment_posting p
            JOIN hr.recruitment_requisition q ON q.id = p.requisition_id
            LEFT JOIN hr.recruitment_source s ON s.id = p.source_id
            WHERE p.is_active = 1
              AND (:status IS NULL OR p.status = :status)
              AND (:search IS NULL OR p.posting_no LIKE :search OR p.title LIKE :search)
              {self._req_scope('q')}
            ORDER BY p.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0},
        )}

    def save_posting(self, actor: CurrentUser, body: dict[str, Any], posting_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit" if posting_id else "hr.recruitment.create")
        requisition = self._require("hr.recruitment_requisition", _int(body, "requisitionId"))
        if requisition["status"] != "Open" and posting_id is None:
            raise ApiError("Publish from an open requisition.")
        audience = _text(body, "audience", 20) or "Internal"
        note = None
        if audience == "External":
            note = "Recorded in Trishul. No external job-portal integration is configured, so this was not published outside the application."
        values = {
            "requisition_id": int(requisition["id"]),
            "source_id": body.get("sourceId"),
            "audience": audience,
            "title": _text(body, "title", 120) or requisition["job_title"],
            "description": body.get("description") or requisition["job_description"],
            "eligibility": body.get("eligibility"),
            "start_date": body.get("startDate") or date.today().isoformat(),
            "close_date": body.get("closeDate"),
            "status": "Published" if body.get("publish", True) else "Draft",
            "integration_note": note,
            "user_id": actor.id,
        }
        if posting_id:
            if body.get("reopen") and not actor.can("hr.recruitment.configure"):
                raise Forbidden("Reopening a posting needs recruitment configuration permission.")
            values["id"] = posting_id
            self._exec(
                """
                UPDATE hr.recruitment_posting SET source_id=:source_id, audience=:audience, title=:title,
                    description=:description, eligibility=:eligibility, start_date=:start_date, close_date=:close_date,
                    status=:status, integration_note=:integration_note, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        else:
            values["posting_no"] = self._next("hr.recruitment_posting", "posting_no", f"POST-{date.today().year}-")
            posting_id = self._insert(
                """
                INSERT INTO hr.recruitment_posting (
                    posting_no, requisition_id, source_id, audience, title, description, eligibility,
                    start_date, close_date, status, integration_note, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :posting_no, :requisition_id, :source_id, :audience, :title, :description, :eligibility,
                    :start_date, :close_date, :status, :integration_note, :user_id
                )
                """,
                values,
            )
        self._activity("posting", int(posting_id), values["integration_note"] or "Posting saved.", actor)
        self._db.commit()
        return {"id": posting_id, "integrationNote": note}

    def candidates(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        scope, me = self._scope(actor)
        rows = self._hide(actor, self._rows(
            """
            SELECT c.*, s.name AS source_name
            FROM hr.recruitment_candidate c
            LEFT JOIN hr.recruitment_source s ON s.id = c.source_id
            WHERE c.is_active = 1
              AND (:status IS NULL OR c.status = :status)
              AND (:search IS NULL OR c.full_name LIKE :search OR c.email LIKE :search OR c.mobile LIKE :search OR c.candidate_no LIKE :search)
              AND (:scope = 1 OR c.recruiter_employee_id = :me OR c.referral_employee_id = :me OR c.created_by_user_id = :uid
                   OR EXISTS (
                       SELECT 1 FROM hr.recruitment_application a
                       JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                       WHERE a.candidate_id = c.id AND (q.hiring_manager_employee_id = :me OR q.recruiter_employee_id = :me)
                   ))
            ORDER BY c.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0, "uid": actor.id},
        ))
        return {"items": rows}

    def save_candidate(self, actor: CurrentUser, body: dict[str, Any], candidate_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit" if candidate_id else "hr.recruitment.create")
        self._salary_write(actor, body)
        email = (body.get("email") or None)
        mobile = (body.get("mobile") or None)
        email = str(email).strip().lower() if email else None
        mobile = str(mobile).strip() if mobile else None
        if not candidate_id:
            matches = self._duplicates(email, mobile, None)
            if matches and not body.get("confirmDuplicate"):
                raise ApiError("A candidate with this email or mobile already exists. Review the match before creating another.", {"matches": [str(item["id"]) for item in matches]})
        values = {
            "full_name": _text(body, "fullName", 120),
            "email": email,
            "mobile": mobile,
            "alternate_contact": body.get("alternateContact"),
            "date_of_birth": body.get("dateOfBirth"),
            "current_location": body.get("currentLocation"),
            "preferred_location": body.get("preferredLocation"),
            "qualification": body.get("qualification"),
            "institution": body.get("institution"),
            "total_experience": body.get("totalExperience"),
            "relevant_experience": body.get("relevantExperience"),
            "current_employer": body.get("currentEmployer"),
            "current_designation": body.get("currentDesignation"),
            "current_ctc": _money(body.get("currentCtc")),
            "expected_ctc": _money(body.get("expectedCtc")),
            "notice_period": body.get("noticePeriod"),
            "availability_date": body.get("availabilityDate"),
            "skills": body.get("skills"),
            "source_id": body.get("sourceId"),
            "referral_employee_id": body.get("referralEmployeeId"),
            "recruiter_employee_id": body.get("recruiterEmployeeId"),
            "status": body.get("status") or "Applied",
            "user_id": actor.id,
        }
        if candidate_id:
            values["id"] = candidate_id
            self._exec(
                """
                UPDATE hr.recruitment_candidate SET full_name=:full_name, email=:email, mobile=:mobile,
                    alternate_contact=:alternate_contact, date_of_birth=:date_of_birth, current_location=:current_location,
                    preferred_location=:preferred_location, qualification=:qualification, institution=:institution,
                    total_experience=:total_experience, relevant_experience=:relevant_experience, current_employer=:current_employer,
                    current_designation=:current_designation, current_ctc=:current_ctc, expected_ctc=:expected_ctc,
                    notice_period=:notice_period, availability_date=:availability_date, skills=:skills, source_id=:source_id,
                    referral_employee_id=:referral_employee_id, recruiter_employee_id=:recruiter_employee_id, status=:status,
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        else:
            values["candidate_no"] = self._next("hr.recruitment_candidate", "candidate_no", f"CAND-{date.today().year}-")
            candidate_id = self._insert(
                """
                INSERT INTO hr.recruitment_candidate (
                    candidate_no, full_name, email, mobile, alternate_contact, date_of_birth, current_location,
                    preferred_location, qualification, institution, total_experience, relevant_experience, current_employer,
                    current_designation, current_ctc, expected_ctc, notice_period, availability_date, skills, source_id,
                    referral_employee_id, recruiter_employee_id, status, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :candidate_no, :full_name, :email, :mobile, :alternate_contact, :date_of_birth, :current_location,
                    :preferred_location, :qualification, :institution, :total_experience, :relevant_experience, :current_employer,
                    :current_designation, :current_ctc, :expected_ctc, :notice_period, :availability_date, :skills, :source_id,
                    :referral_employee_id, :recruiter_employee_id, :status, :user_id
                )
                """,
                values,
            )
        self._activity("candidate", int(candidate_id), "Candidate saved.", actor)
        self._db.commit()
        return {"id": candidate_id}

    def candidate(self, actor: CurrentUser, candidate_id: int) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        person = self._hide_one(actor, {_camel(key): _value(value) for key, value in self._require("hr.recruitment_candidate", candidate_id).items()})
        return {
            "candidate": person,
            "applications": self._rows(
                """
                SELECT a.*, q.job_title, q.requisition_no FROM hr.recruitment_application a
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE a.candidate_id=:id ORDER BY a.id DESC
                """,
                {"id": candidate_id},
            ),
            "documents": self._rows(
                """
                SELECT d.id, d.file_name, d.content_type, d.verification_status, d.remarks, d.created_at, t.name AS document_type
                FROM hr.recruitment_document d
                LEFT JOIN hr.recruitment_document_type t ON t.id = d.document_type_id
                WHERE d.candidate_id=:id ORDER BY d.id DESC
                """,
                {"id": candidate_id},
            ),
            "interviews": self._rows(
                """
                SELECT i.* FROM hr.recruitment_interview i
                JOIN hr.recruitment_application a ON a.id = i.application_id
                WHERE a.candidate_id=:id ORDER BY i.interview_date DESC
                """,
                {"id": candidate_id},
            ),
            "offers": self._hide(actor, self._rows(
                """
                SELECT o.id, o.offer_no, o.status, o.annual_ctc, o.joining_date, o.version_no
                FROM hr.recruitment_offer o
                JOIN hr.recruitment_application a ON a.id = o.application_id
                WHERE a.candidate_id=:id ORDER BY o.id DESC
                """,
                {"id": candidate_id},
            )),
            "activity": self._rows(
                "SELECT message, created_at FROM hr.recruitment_activity WHERE entity_type=N'candidate' AND entity_id=:id ORDER BY id DESC",
                {"id": candidate_id},
            ),
        }

    def apply(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.create")
        candidate = self._require("hr.recruitment_candidate", _int(body, "candidateId"))
        requisition = self._require("hr.recruitment_requisition", _int(body, "requisitionId"))
        if requisition["status"] != "Open":
            raise ApiError("Applications are accepted only for an open requisition.")
        try:
            application_id = self._insert(
                """
                INSERT INTO hr.recruitment_application (candidate_id, requisition_id, posting_id, source_id, applied_on, status, created_by_user_id)
                OUTPUT INSERTED.id VALUES (:candidate_id, :requisition_id, :posting_id, :source_id, :applied_on, N'Applied', :user_id)
                """,
                {
                    "candidate_id": candidate["id"],
                    "requisition_id": requisition["id"],
                    "posting_id": body.get("postingId"),
                    "source_id": body.get("sourceId") or candidate["source_id"],
                    "applied_on": body.get("appliedOn") or date.today().isoformat(),
                    "user_id": actor.id,
                },
            )
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError("This candidate already has an open application for that requisition.") from error
        self._notify("application_received", "application", int(application_id), f"{candidate['full_name']} applied for {requisition['job_title']}.", self._employee_users([requisition["recruiter_employee_id"], requisition["hiring_manager_employee_id"]]))
        self._activity("candidate", int(candidate["id"]), f"Applied to {requisition['requisition_no']}.", actor)
        self._db.commit()
        return {"id": application_id}

    def save_document(self, actor: CurrentUser, candidate_id: int, document_type_id: int | None, filename: str, content_type: str, raw: bytes) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.create", "hr.recruitment.edit")
        self._require("hr.recruitment_candidate", candidate_id)
        if not raw or len(raw) > _MAX_FILE:
            raise ApiError("The file must be 8 MB or smaller.")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[:80] or "document"
        key = f"{candidate_id}/{uuid.uuid4().hex}_{safe}"
        path = _ROOT / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        document_id = self._insert(
            """
            INSERT INTO hr.recruitment_document (candidate_id, document_type_id, file_name, content_type, storage_key, verification_status, created_by_user_id)
            OUTPUT INSERTED.id VALUES (:candidate_id, :document_type_id, :file_name, :content_type, :storage_key, N'Pending', :user_id)
            """,
            {
                "candidate_id": candidate_id,
                "document_type_id": document_type_id,
                "file_name": safe,
                "content_type": content_type or "application/octet-stream",
                "storage_key": key,
                "user_id": actor.id,
            },
        )
        self._activity("candidate", candidate_id, f"Document uploaded: {safe}. Verification is still pending.", actor)
        self._db.commit()
        return {"id": document_id, "verificationStatus": "Pending"}

    def document_file(self, actor: CurrentUser, document_id: int) -> tuple[Path, str, str]:
        self._need(actor, "hr.recruitment.view")
        row = self._one("SELECT * FROM hr.recruitment_document WHERE id=:id", {"id": document_id})
        if row is None:
            raise NotFound("Document not found.")
        path = _ROOT / row["storageKey"]
        if not path.is_file():
            raise NotFound("The file is no longer on this server.")
        return path, row["fileName"], row["contentType"]

    def verify_document(self, actor: CurrentUser, document_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        status = body.get("verificationStatus")
        if status not in {"Verified", "Rejected", "Pending"}:
            raise ApiError("Verification status must be Pending, Verified or Rejected.")
        if status == "Rejected" and not str(body.get("remarks") or "").strip():
            raise ApiError("Record why the document was rejected.")
        self._exec(
            """
            UPDATE hr.recruitment_document
            SET verification_status=:status, remarks=:remarks, verified_by_user_id=:user_id,
                verified_at=CASE WHEN :status = N'Verified' THEN SYSUTCDATETIME() ELSE NULL END
            WHERE id=:id
            """,
            {"id": document_id, "status": status, "remarks": body.get("remarks"), "user_id": actor.id},
        )
        self._db.commit()
        return {"id": document_id, "verificationStatus": status}

    def screen(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        application = self._require("hr.recruitment_application", _int(body, "applicationId"))
        decision = _text(body, "decision", 30)
        if decision == "Rejected" and not str(body.get("rejectionReason") or "").strip():
            raise ApiError("Record the rejection reason.")
        status = {
            "Shortlisted": "Shortlisted",
            "Rejected": "Rejected",
            "On Hold": "On Hold",
            "Moved to Interview": "Moved to Interview",
        }.get(decision)
        if status is None:
            raise ApiError("Decision must be Shortlisted, Rejected, On Hold or Moved to Interview.")
        screening_id = self._insert(
            """
            INSERT INTO hr.recruitment_screening (
                application_id, owner_employee_id, notes, qualification_match, experience_match, technical_match,
                industry_match, salary_fit, notice_fit, location_fit, other_notes, decision, rejection_reason, created_by_user_id
            )
            OUTPUT INSERTED.id VALUES (
                :application_id, :owner_employee_id, :notes, :qualification_match, :experience_match, :technical_match,
                :industry_match, :salary_fit, :notice_fit, :location_fit, :other_notes, :decision, :rejection_reason, :user_id
            )
            """,
            {
                "application_id": application["id"],
                "owner_employee_id": body.get("ownerEmployeeId") or actor.employee_id,
                "notes": body.get("notes"),
                "qualification_match": 1 if body.get("qualificationMatch") else 0,
                "experience_match": 1 if body.get("experienceMatch") else 0,
                "technical_match": 1 if body.get("technicalMatch") else 0,
                "industry_match": 1 if body.get("industryMatch") else 0,
                "salary_fit": 1 if body.get("salaryFit") else 0,
                "notice_fit": 1 if body.get("noticeFit") else 0,
                "location_fit": 1 if body.get("locationFit") else 0,
                "other_notes": body.get("otherNotes"),
                "decision": decision,
                "rejection_reason": body.get("rejectionReason"),
                "user_id": actor.id,
            },
        )
        self._exec("UPDATE hr.recruitment_application SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id", {"id": application["id"], "status": status, "user_id": actor.id})
        if decision == "Shortlisted":
            self._notify("candidate_shortlisted", "application", int(application["id"]), "A candidate was shortlisted.", [])
        self._activity("application", int(application["id"]), f"Screening decision: {decision}.", actor)
        self._db.commit()
        return {"id": screening_id, "status": status}

    def screenings(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        scope, me = self._scope(actor)
        return {"items": self._rows(
            f"""
            SELECT a.id AS application_id, c.full_name, c.candidate_no, q.job_title, q.requisition_no, a.status, a.applied_on,
                   s.decision, s.rejection_reason, s.created_at AS screened_at
            FROM hr.recruitment_application a
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            OUTER APPLY (
                SELECT TOP 1 decision, rejection_reason, created_at FROM hr.recruitment_screening
                WHERE application_id = a.id ORDER BY id DESC
            ) s
            WHERE a.status IN (N'Applied', N'Under Screening', N'Shortlisted', N'Rejected', N'On Hold', N'Withdrawn', N'Moved to Interview')
              AND (:status IS NULL OR a.status = :status)
              AND (:search IS NULL OR c.full_name LIKE :search OR q.job_title LIKE :search)
              {self._req_scope('q')}
            ORDER BY a.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0},
        )}

    def interviews(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        scope, me = self._scope(actor)
        return {"items": self._rows(
            f"""
            SELECT i.*, c.full_name, q.job_title, rd.name AS round_name
            FROM hr.recruitment_interview i
            JOIN hr.recruitment_application a ON a.id = i.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.recruitment_round rd ON rd.id = i.round_id
            WHERE (:status IS NULL OR i.status = :status)
              AND (:search IS NULL OR c.full_name LIKE :search OR i.interview_no LIKE :search)
              AND (
                :scope = 1 OR q.hiring_manager_employee_id = :me OR q.recruiter_employee_id = :me
                OR EXISTS (SELECT 1 FROM hr.recruitment_panel p WHERE p.interview_id = i.id AND p.employee_id = :me)
              )
            ORDER BY i.interview_date DESC, i.start_time OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0},
        )}

    def save_interview(self, actor: CurrentUser, body: dict[str, Any], interview_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit" if interview_id else "hr.recruitment.create")
        application = self._require("hr.recruitment_application", _int(body, "applicationId"))
        interviewers = [int(item) for item in body.get("interviewerIds") or []]
        if not interviewers:
            raise ApiError("Assign at least one interviewer.")
        values = {
            "application_id": int(application["id"]),
            "round_id": body.get("roundId"),
            "interview_date": _text(body, "interviewDate", 10),
            "start_time": _text(body, "startTime", 8),
            "end_time": _text(body, "endTime", 8),
            "mode": _text(body, "mode", 20) or "In person",
            "place_or_link": body.get("placeOrLink"),
            "coordinator_employee_id": body.get("coordinatorEmployeeId") or actor.employee_id,
            "instructions": body.get("instructions"),
            "status": "Rescheduled" if interview_id else "Scheduled",
            "user_id": actor.id,
        }
        if interview_id:
            values["id"] = interview_id
            self._exec(
                """
                UPDATE hr.recruitment_interview SET round_id=:round_id, interview_date=:interview_date, start_time=:start_time,
                    end_time=:end_time, mode=:mode, place_or_link=:place_or_link, coordinator_employee_id=:coordinator_employee_id,
                    instructions=:instructions, status=N'Rescheduled', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
            self._exec("DELETE FROM hr.recruitment_panel WHERE interview_id=:id", {"id": interview_id})
            event = "interview_rescheduled"
        else:
            values["interview_no"] = self._next("hr.recruitment_interview", "interview_no", f"INT-{date.today().year}-")
            interview_id = self._insert(
                """
                INSERT INTO hr.recruitment_interview (
                    interview_no, application_id, round_id, interview_date, start_time, end_time, mode,
                    place_or_link, coordinator_employee_id, instructions, status, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :interview_no, :application_id, :round_id, :interview_date, :start_time, :end_time, :mode,
                    :place_or_link, :coordinator_employee_id, :instructions, N'Scheduled', :user_id
                )
                """,
                values,
            )
            event = "interview_scheduled"
            self._exec(
                "UPDATE hr.recruitment_application SET status=N'Moved to Interview', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": application["id"], "user_id": actor.id},
            )
        for employee_id in interviewers:
            self._exec(
                "INSERT INTO hr.recruitment_panel (interview_id, employee_id) VALUES (:interview_id, :employee_id)",
                {"interview_id": interview_id, "employee_id": employee_id},
            )
        self._notify(event, "interview", int(interview_id), f"Interview on {values['interview_date']} at {values['start_time']}.", self._employee_users(interviewers))
        self._notify("feedback_pending", "interview", int(interview_id), "Interview feedback will be due after the interview is marked completed.", self._employee_users(interviewers))
        self._activity("interview", int(interview_id), "Interview saved. Availability is the time stored here; a calendar free/busy feed is not connected.", actor)
        self._db.commit()
        return {"id": interview_id}

    def interview_status(self, actor: CurrentUser, interview_id: int, status: str, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.cancel" if status == "Cancelled" else "hr.recruitment.edit")
        if status not in {"Completed", "Cancelled"}:
            raise ApiError("Mark the interview completed or cancelled.")
        if status == "Cancelled" and not str(body.get("comments") or "").strip():
            raise ApiError("Record why the interview was cancelled.")
        self._exec(
            "UPDATE hr.recruitment_interview SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": interview_id, "status": status, "user_id": actor.id},
        )
        self._activity("interview", interview_id, f"Interview {status}. {body.get('comments') or ''}".strip(), actor)
        self._db.commit()
        return {"id": interview_id, "status": status}

    def save_feedback(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        if actor.employee_id is None:
            raise Forbidden("Feedback is submitted by the assigned interviewer.")
        interview_id = _int(body, "interviewId")
        panel = self._one(
            "SELECT id FROM hr.recruitment_panel WHERE interview_id=:interview_id AND employee_id=:employee_id",
            {"interview_id": interview_id, "employee_id": actor.employee_id},
        )
        if panel is None:
            raise Forbidden("Only an assigned interviewer can submit this feedback.")
        existing = self._one(
            "SELECT id, submitted FROM hr.recruitment_feedback WHERE interview_id=:interview_id AND interviewer_employee_id=:employee_id",
            {"interview_id": interview_id, "employee_id": actor.employee_id},
        )
        if existing and existing["submitted"]:
            raise ApiError("Submitted feedback cannot be edited.")
        recommendation = _text(body, "recommendation", 20)
        if recommendation not in {"Selected", "Rejected", "Hold", "Next Round"}:
            raise ApiError("Recommendation must be Selected, Rejected, Hold or Next Round.")
        scores = json.dumps(body.get("scores") or {})
        values = {
            "interview_id": interview_id,
            "employee_id": actor.employee_id,
            "scores": scores,
            "recommendation": recommendation,
            "strengths": body.get("strengths"),
            "improvements": body.get("improvements"),
            "comments": body.get("comments"),
            "submitted": 1 if body.get("submit", True) else 0,
            "user_id": actor.id,
        }
        if existing:
            values["id"] = existing["id"]
            self._exec(
                """
                UPDATE hr.recruitment_feedback SET scores=:scores, recommendation=:recommendation, strengths=:strengths,
                    improvements=:improvements, comments=:comments, submitted=:submitted,
                    submitted_at=CASE WHEN :submitted = 1 THEN SYSUTCDATETIME() ELSE NULL END
                WHERE id=:id AND submitted=0
                """,
                values,
            )
            feedback_id = int(existing["id"])
        else:
            feedback_id = self._insert(
                """
                INSERT INTO hr.recruitment_feedback (
                    interview_id, interviewer_employee_id, scores, recommendation, strengths, improvements, comments, submitted, submitted_at, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :interview_id, :employee_id, :scores, :recommendation, :strengths, :improvements, :comments, :submitted,
                    CASE WHEN :submitted = 1 THEN SYSUTCDATETIME() ELSE NULL END, :user_id
                )
                """,
                values,
            )
        self._activity("interview", interview_id, f"Feedback {recommendation}.", actor)
        self._db.commit()
        return {"id": feedback_id}

    def feedback(self, actor: CurrentUser, interview_id: int) -> list[dict[str, Any]]:
        self._need(actor, "hr.recruitment.view")
        rows = self._rows(
            """
            SELECT f.*, LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS interviewer_name
            FROM hr.recruitment_feedback f
            JOIN core.employee e ON e.id = f.interviewer_employee_id
            WHERE f.interview_id=:id
            """,
            {"id": interview_id},
        )
        if not self._sees_all(actor):
            rows = [row for row in rows if row.get("interviewerEmployeeId") == actor.employee_id or row.get("submitted")]
        return rows

    def select(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        self._salary_write(actor, body)
        application = self._require("hr.recruitment_application", _int(body, "applicationId"))
        decision = _text(body, "decision", 20)
        if decision not in {"Selected", "Rejected", "Hold"}:
            raise ApiError("Decision must be Selected, Rejected or Hold.")
        selection_id = self._insert(
            """
            INSERT INTO hr.recruitment_selection (application_id, decision, designation_id, proposed_salary, proposed_joining, remarks, created_by_user_id)
            OUTPUT INSERTED.id VALUES (:application_id, :decision, :designation_id, :proposed_salary, :proposed_joining, :remarks, :user_id)
            """,
            {
                "application_id": application["id"],
                "decision": decision,
                "designation_id": body.get("designationId"),
                "proposed_salary": _money(body.get("proposedSalary")),
                "proposed_joining": body.get("proposedJoining"),
                "remarks": body.get("remarks"),
                "user_id": actor.id,
            },
        )
        status = {"Selected": "Selected", "Rejected": "Rejected", "Hold": "On Hold"}[decision]
        self._exec("UPDATE hr.recruitment_application SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id", {"id": application["id"], "status": status, "user_id": actor.id})
        if decision == "Selected":
            self._notify("candidate_selected", "application", int(application["id"]), "A candidate was selected.", [])
        self._activity("application", int(application["id"]), f"Selection: {decision}.", actor)
        self._db.commit()
        return {"id": selection_id, "status": status}

    def offers(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view", "hr.recruitment.approve")
        scope, me = self._scope(actor)
        return {"items": self._hide(actor, self._rows(
            f"""
            SELECT o.*, c.full_name, q.job_title
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE o.is_active = 1
              AND (:status IS NULL OR o.status = :status)
              AND (:search IS NULL OR o.offer_no LIKE :search OR c.full_name LIKE :search)
              AND (
                :scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me
                OR EXISTS (SELECT 1 FROM hr.recruitment_decision d WHERE d.entity_type=N'offer' AND d.entity_id=o.id AND d.approver_employee_id=:me AND d.action=N'Pending')
              )
            ORDER BY o.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0},
        ))}

    def save_offer(self, actor: CurrentUser, body: dict[str, Any], offer_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit" if offer_id else "hr.recruitment.create")
        self._salary_write(actor, body)
        application = self._require("hr.recruitment_application", _int(body, "applicationId"))
        if application["status"] != "Selected" and offer_id is None:
            raise ApiError("Create an offer only after the candidate is selected.")
        requisition = self._require("hr.recruitment_requisition", int(application["requisition_id"]))
        values = self._offer_values(body, application, requisition, actor)
        if offer_id:
            current = self._require("hr.recruitment_offer", offer_id)
            if current["status"] not in {"Draft", "Sent Back", "Negotiation", "Approved"}:
                raise ApiError("This offer can no longer be revised in place. Record a new version while it is draft, sent back, negotiation or approved.")
            values["id"] = offer_id
            values["version_no"] = int(current["version_no"]) + 1
            self._snapshot_offer(current, actor)
            self._exec(
                """
                UPDATE hr.recruitment_offer SET job_title=:job_title, designation_id=:designation_id, employment_type=:employment_type,
                    annual_ctc=:annual_ctc, basic_salary=:basic_salary, allowances=:allowances, variable_pay=:variable_pay, benefits=:benefits,
                    joining_bonus=:joining_bonus, probation_days=:probation_days, notice_days=:notice_days,
                    reporting_manager_employee_id=:reporting_manager_employee_id, joining_date=:joining_date, valid_until=:valid_until,
                    terms=:terms, template_id=:template_id, version_no=:version_no, status=N'Draft',
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        else:
            values["offer_no"] = self._next("hr.recruitment_offer", "offer_no", f"OFF-{date.today().year}-")
            offer_id = self._insert(
                """
                INSERT INTO hr.recruitment_offer (
                    offer_no, application_id, selection_id, template_id, job_title, department_id, designation_id, branch_id,
                    employment_type, annual_ctc, basic_salary, allowances, variable_pay, benefits, joining_bonus, probation_days,
                    notice_days, reporting_manager_employee_id, joining_date, valid_until, terms, status, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :offer_no, :application_id, :selection_id, :template_id, :job_title, :department_id, :designation_id, :branch_id,
                    :employment_type, :annual_ctc, :basic_salary, :allowances, :variable_pay, :benefits, :joining_bonus, :probation_days,
                    :notice_days, :reporting_manager_employee_id, :joining_date, :valid_until, :terms, N'Draft', :user_id
                )
                """,
                values,
            )
            self._snapshot_offer({**values, "id": offer_id, "version_no": 1, "status": "Draft"}, actor)
        self._activity("offer", int(offer_id), "Offer saved. Reporting manager on the offer is not applied until employee creation, and only if confirmed then.", actor)
        self._db.commit()
        return {"id": offer_id}

    def submit_offer(self, actor: CurrentUser, offer_id: int) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.submit")
        row = self._require("hr.recruitment_offer", offer_id)
        if row["status"] not in {"Draft", "Sent Back", "Negotiation"}:
            raise ApiError("This offer is not ready to submit.")
        rule = self._first_rule("offer", int(row["department_id"]), _money(row["annual_ctc"]))
        self._exec(
            "UPDATE hr.recruitment_offer SET status=N'Pending Approval', approval_level=:level, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": offer_id, "level": rule["level_no"], "user_id": actor.id},
        )
        self._pending("offer", offer_id, int(rule["level_no"]), int(rule["approver_employee_id"]), actor)
        self._notify("offer_pending", "offer", offer_id, f"Offer {row['offer_no']} is waiting for approval.", [int(rule["approver_employee_id"])])
        self._activity("offer", offer_id, f"Submitted for approval at level {rule['level_no']}.", actor)
        self._db.commit()
        return {"id": offer_id, "status": "Pending Approval"}

    def release_offer(self, actor: CurrentUser, offer_id: int) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        row = self._require("hr.recruitment_offer", offer_id)
        if row["status"] not in {"Approved", "Released", "Sent"}:
            raise ApiError("Release an offer only after it is approved.")
        self._exec(
            "UPDATE hr.recruitment_offer SET status=N'Sent', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": offer_id, "user_id": actor.id},
        )
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Offer', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": row["application_id"], "user_id": actor.id},
        )
        candidate = self._one(
            "SELECT c.email, c.full_name FROM hr.recruitment_candidate c JOIN hr.recruitment_application a ON a.candidate_id=c.id WHERE a.id=:id",
            {"id": row["application_id"]},
        )
        if candidate and candidate.get("email"):
            self._queue_address("offer_released", "offer", offer_id, f"Offer {row['offer_no']} for {candidate['fullName']}.", str(candidate["email"]))
        self._activity("offer", offer_id, "Offer released. Email open/view is not tracked.", actor)
        self._db.commit()
        return {"id": offer_id, "status": "Sent"}

    def offer_response(self, actor: CurrentUser, offer_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        status = _text(body, "status", 30)
        if status not in {"Accepted", "Declined", "Negotiation", "Withdrawn", "Expired"}:
            raise ApiError("Status must be Accepted, Declined, Negotiation, Withdrawn or Expired.")
        if status in {"Declined", "Withdrawn"} and not str(body.get("comments") or "").strip():
            raise ApiError("Record the reason.")
        row = self._require("hr.recruitment_offer", offer_id)
        if status == "Withdrawn":
            self._need(actor, "hr.recruitment.cancel")
        self._exec(
            "UPDATE hr.recruitment_offer SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": offer_id, "status": status, "user_id": actor.id},
        )
        if status == "Accepted":
            self._insert(
                """
                INSERT INTO hr.recruitment_prejoining (offer_id, application_id, expected_joining, status, created_by_user_id)
                OUTPUT INSERTED.id VALUES (:offer_id, :application_id, :expected_joining, N'Pending', :user_id)
                """,
                {
                    "offer_id": offer_id,
                    "application_id": row["application_id"],
                    "expected_joining": row["joining_date"],
                    "user_id": actor.id,
                },
            )
            self._exec(
                "UPDATE hr.recruitment_application SET status=N'Pre-Joining', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": row["application_id"], "user_id": actor.id},
            )
        self._notify("offer_decided", "offer", offer_id, f"Offer {row['offer_no']} is {status}.", [])
        self._activity("offer", offer_id, f"Offer {status}. {body.get('comments') or ''}".strip(), actor)
        self._db.commit()
        return {"id": offer_id, "status": status}

    def offer_letter(self, actor: CurrentUser, offer_id: int) -> bytes:
        self._need(actor, "hr.recruitment.view")
        if not actor.can("hr.recruitment.salary"):
            raise Forbidden("The offer letter includes salary. You do not have permission to view salary.")
        row = self._require("hr.recruitment_offer", offer_id)
        if row["status"] not in {"Approved", "Released", "Sent", "Accepted", "Negotiation"}:
            raise ApiError("Generate the letter after the offer is approved.")
        candidate = self._one(
            """
            SELECT c.full_name, d.name AS department_name, b.name AS branch_name
            FROM hr.recruitment_application a
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.department d ON d.id = :department_id
            JOIN core.branch b ON b.id = :branch_id
            WHERE a.id = :application_id
            """,
            {"application_id": row["application_id"], "department_id": row["department_id"], "branch_id": row["branch_id"]},
        )
        template = self._one("SELECT body FROM hr.recruitment_offer_template WHERE id=:id", {"id": row["template_id"]}) if row["template_id"] else None
        body = (template or {}).get("body") or row["terms"] or ""
        rendered = (
            str(body)
            .replace("{{jobTitle}}", str(row["job_title"]))
            .replace("{{department}}", str((candidate or {}).get("departmentName") or ""))
            .replace("{{branch}}", str((candidate or {}).get("branchName") or ""))
            .replace("{{annualCtc}}", str(row["annual_ctc"] or ""))
            .replace("{{joiningDate}}", str(row["joining_date"] or ""))
            .replace("{{validUntil}}", str(row["valid_until"] or ""))
            .replace("{{terms}}", str(row["terms"] or ""))
        )
        return offer_pdf(offer_no=str(row["offer_no"]), candidate=str((candidate or {}).get("fullName") or ""), body=rendered)

    def prejoining(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        scope, me = self._scope(actor)
        return {"items": self._rows(
            f"""
            SELECT p.*, c.full_name, o.offer_no,
                   (SELECT COUNT(*) FROM hr.recruitment_document d WHERE d.candidate_id=c.id AND d.verification_status=N'Pending') AS documents_pending,
                   (SELECT COUNT(*) FROM hr.recruitment_document d WHERE d.candidate_id=c.id AND d.verification_status=N'Verified') AS documents_verified
            FROM hr.recruitment_prejoining p
            JOIN hr.recruitment_offer o ON o.id = p.offer_id
            JOIN hr.recruitment_application a ON a.id = p.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE (:status IS NULL OR p.status = :status)
              AND (:search IS NULL OR c.full_name LIKE :search OR o.offer_no LIKE :search)
              {self._req_scope('q')}
            ORDER BY p.expected_joining OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0},
        )}

    def update_prejoining(self, actor: CurrentUser, prejoining_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        status = _text(body, "status", 30)
        if status not in {"Pending", "Documents Pending", "Verified", "Postponed", "Withdrawn", "Confirmed"}:
            raise ApiError("Choose a pre-joining status.")
        if status in {"Postponed", "Withdrawn"} and not str(body.get("remarks") or "").strip():
            raise ApiError("Record the reason.")
        confirmed = body.get("confirmedOn") if status == "Confirmed" else None
        if status == "Confirmed" and not confirmed:
            raise ApiError("Record the date the candidate confirmed joining.")
        self._exec(
            """
            UPDATE hr.recruitment_prejoining
            SET status=:status, expected_joining=:expected_joining, confirmed_on=:confirmed_on, remarks=:remarks,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {
                "id": prejoining_id,
                "status": status,
                "expected_joining": body.get("expectedJoining"),
                "confirmed_on": confirmed,
                "remarks": body.get("remarks"),
                "user_id": actor.id,
            },
        )
        if status == "Confirmed":
            self._notify("joining_confirmed", "prejoining", prejoining_id, "Joining was confirmed.", [])
        if status == "Documents Pending":
            self._notify("documents_pending", "prejoining", prejoining_id, "Joining documents are still pending.", [])
        self._activity("prejoining", prejoining_id, f"Pre-joining {status}.", actor)
        self._db.commit()
        return {"id": prejoining_id, "status": status}

    def onboarding(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        params = self._page(filters)
        where = """
            WHERE (
                :status IS NULL
                OR (:status = N'Open' AND o.status NOT IN (N'Completed', N'Joined', N'Cancelled'))
                OR (:status = N'Done' AND o.status IN (N'Completed', N'Joined'))
                OR (:status = N'Converted' AND o.employee_id IS NOT NULL)
                OR o.status = :status
            )
              AND (:search IS NULL OR c.full_name LIKE :search OR o.onboarding_no LIKE :search OR f.offer_no LIKE :search OR c.candidate_no LIKE :search)
              AND (:department_id IS NULL OR q.department_id = :department_id)
              AND (:branch_id IS NULL OR q.branch_id = :branch_id)
              AND (:joining_month IS NULL OR FORMAT(o.joining_date, 'yyyy-MM') = :joining_month)
        """
        items = self._hide(actor, self._rows(
            f"""
            SELECT o.*, c.id AS candidate_id, c.full_name, c.candidate_no, c.email, c.mobile, f.offer_no,
                   g.name AS designation_name, d.name AS department_name, b.name AS branch_name, f.annual_ctc,
                   (SELECT COUNT(*) FROM hr.recruitment_task t WHERE t.onboarding_id=o.id) AS task_total,
                   (SELECT COUNT(*) FROM hr.recruitment_task t WHERE t.onboarding_id=o.id AND t.status=N'Completed') AS task_done,
                   (SELECT COUNT(*) FROM hr.recruitment_task t WHERE t.onboarding_id=o.id AND t.status NOT IN (N'Completed', N'Cancelled')) AS open_tasks
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            {where}
            ORDER BY o.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            params,
        ))
        total = self._one(
            f"""
            SELECT COUNT(*) AS total
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            {where}
            """,
            {key: value for key, value in params.items() if key not in {"offset", "limit"}},
        )
        ready = self._hide(actor, self._rows(
            """
            SELECT TOP 50 f.id AS offer_id, f.offer_no, c.id AS candidate_id, c.full_name, c.candidate_no,
                   g.name AS designation_name, d.name AS department_name, b.name AS branch_name,
                   p.expected_joining, f.annual_ctc
            FROM hr.recruitment_offer f
            JOIN hr.recruitment_application a ON a.id = f.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            JOIN hr.recruitment_prejoining p ON p.offer_id = f.id AND p.status = N'Confirmed'
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            WHERE f.status = N'Accepted'
              AND NOT EXISTS (SELECT 1 FROM hr.recruitment_onboarding o WHERE o.offer_id = f.id)
            ORDER BY p.expected_joining
            """
        ))
        return {"items": items, "total": int((total or {}).get("total") or 0), "ready": ready, "summary": self._one(
            """
            SELECT
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE joining_date >= DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1) AND joining_date < DATEADD(month, 1, DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1))) AS joining_this_month,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status NOT IN (N'Completed', N'Joined', N'Cancelled')) AS in_onboarding,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status IN (N'Completed', N'Joined')) AS completed,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE employee_id IS NOT NULL) AS converted,
              (SELECT COUNT(*) FROM hr.recruitment_task WHERE status NOT IN (N'Completed', N'Cancelled')) AS pending_actions,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining WHERE status=N'Confirmed' AND expected_joining >= CAST(SYSUTCDATETIME() AS DATE)) AS upcoming_joiners,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining WHERE status=N'Confirmed' AND expected_joining = CAST(SYSUTCDATETIME() AS DATE)) AS joining_today,
              (SELECT COUNT(*) FROM hr.recruitment_document WHERE verification_status=N'Pending') AS documents_pending,
              (SELECT COUNT(*) FROM hr.recruitment_document WHERE verification_status=N'Pending') AS verification_pending,
              (SELECT COUNT(*) FROM hr.recruitment_task WHERE status<>N'Completed' AND due_on < CAST(SYSUTCDATETIME() AS DATE)) AS overdue_tasks,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status=N'Completed') AS onboarding_completed
            """
        )}

    def start_onboarding(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.create")
        offer = self._require("hr.recruitment_offer", _int(body, "offerId"))
        if offer["status"] != "Accepted":
            raise ApiError("Start onboarding after the offer is accepted.")
        pre = self._one(
            "SELECT TOP 1 * FROM hr.recruitment_prejoining WHERE offer_id=:id ORDER BY id DESC",
            {"id": offer["id"]},
        )
        if pre is None or pre["status"] != "Confirmed":
            raise ApiError("Confirm joining on the pre-joining record before onboarding.")
        existing = self._one("SELECT id FROM hr.recruitment_onboarding WHERE offer_id=:id", {"id": offer["id"]})
        if existing:
            raise ApiError("Onboarding already exists for this accepted offer.")
        expected = pre.get("expectedJoining") or offer["joining_date"]
        onboarding_id = self._insert(
            """
            INSERT INTO hr.recruitment_onboarding (onboarding_no, application_id, offer_id, joining_date, status, created_by_user_id)
            OUTPUT INSERTED.id VALUES (:onboarding_no, :application_id, :offer_id, :joining_date, N'Initiated', :user_id)
            """,
            {
                "onboarding_no": self._next("hr.recruitment_onboarding", "onboarding_no", f"ONB-{date.today().year}-"),
                "application_id": offer["application_id"],
                "offer_id": offer["id"],
                "joining_date": expected,
                "user_id": actor.id,
            },
        )
        templates = self._rows("SELECT name, description, due_days, priority FROM hr.recruitment_task_template WHERE is_active = 1")
        for template in templates:
            due = date.today() + timedelta(days=int(template["dueDays"] or 7))
            self._exec(
                """
                INSERT INTO hr.recruitment_task (onboarding_id, name, description, due_on, priority, status, created_by_user_id)
                VALUES (:onboarding_id, :name, :description, :due_on, :priority, N'Open', :user_id)
                """,
                {
                    "onboarding_id": onboarding_id,
                    "name": template["name"],
                    "description": template["description"],
                    "due_on": due.isoformat(),
                    "priority": template["priority"],
                    "user_id": actor.id,
                },
            )
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Onboarding', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": offer["application_id"], "user_id": actor.id},
        )
        self._activity("onboarding", int(onboarding_id), "Onboarding started from the active checklist.", actor)
        self._notify("onboarding_started", "onboarding", int(onboarding_id), "Onboarding started.", [])
        self._db.commit()
        return {"id": onboarding_id}

    def onboarding_detail(self, actor: CurrentUser, onboarding_id: int) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        row = self._one(
            """
            SELECT o.*, c.id AS candidate_id, c.full_name, c.candidate_no, c.email, c.mobile, c.date_of_birth, c.current_location,
                   f.offer_no, f.annual_ctc, g.name AS designation_name, d.name AS department_name, b.name AS branch_name
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            WHERE o.id=:id
            """,
            {"id": onboarding_id},
        )
        if row is None:
            raise NotFound("Onboarding not found.")
        tasks = self.tasks(actor, onboarding_id)
        done = sum(1 for task in tasks if task.get("status") == "Completed")
        return {
            "onboarding": self._hide_one(actor, row),
            "tasks": tasks,
            "progress": 0 if not tasks else round(done * 100 / len(tasks), 2),
            "documents": self._rows(
                """
                SELECT d.id, d.file_name, d.verification_status, d.remarks, d.created_at, d.verified_at, t.name AS document_type
                FROM hr.recruitment_document d
                LEFT JOIN hr.recruitment_document_type t ON t.id = d.document_type_id
                WHERE d.candidate_id=:id ORDER BY d.id DESC
                """,
                {"id": row["candidateId"]},
            ),
            "history": self._rows(
                """
                SELECT message, created_at FROM hr.recruitment_activity
                WHERE (entity_type=N'onboarding' AND entity_id=:id) OR (entity_type=N'candidate' AND entity_id=:candidate_id)
                ORDER BY id DESC
                """,
                {"id": onboarding_id, "candidate_id": row["candidateId"]},
            ),
        }

    def tasks(self, actor: CurrentUser, onboarding_id: int) -> list[dict[str, Any]]:
        self._need(actor, "hr.recruitment.view")
        return self._rows("SELECT * FROM hr.recruitment_task WHERE onboarding_id=:id ORDER BY due_on, id", {"id": onboarding_id})

    def update_task(self, actor: CurrentUser, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.edit")
        status = _text(body, "status", 30)
        if status not in {"Open", "In Progress", "Completed", "Cancelled"}:
            raise ApiError("Task status must be Open, In Progress, Completed or Cancelled.")
        self._exec(
            """
            UPDATE hr.recruitment_task
            SET status=:status, assigned_employee_id=:assigned_employee_id, due_on=:due_on, remarks=:remarks,
                completed_on=CASE WHEN :status=N'Completed' THEN CAST(SYSUTCDATETIME() AS DATE) ELSE NULL END,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {
                "id": task_id,
                "status": status,
                "assigned_employee_id": body.get("assignedEmployeeId"),
                "due_on": body.get("dueOn"),
                "remarks": body.get("remarks"),
                "user_id": actor.id,
            },
        )
        if body.get("assignedEmployeeId"):
            self._notify("task_assigned", "task", task_id, "An onboarding task was assigned to you.", [int(body["assignedEmployeeId"])])
        self._activity("onboarding", int(self._require("hr.recruitment_task", task_id)["onboarding_id"]), f"Checklist updated: {status}.", actor)
        self._db.commit()
        return {"id": task_id, "status": status}

    def convert(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.create", "hr.recruitment.edit")
        onboarding = self._require("hr.recruitment_onboarding", _int(body, "onboardingId"))
        if onboarding["employee_id"]:
            raise ApiError("This candidate is already an employee.")
        open_tasks = self._one(
            "SELECT COUNT(*) AS open_tasks FROM hr.recruitment_task WHERE onboarding_id=:id AND status NOT IN (N'Completed', N'Cancelled')",
            {"id": onboarding["id"]},
        )
        if open_tasks and int(open_tasks.get("openTasks") or 0) > 0:
            raise ApiError("Complete the checklist before creating the employee.")
        offer = self._require("hr.recruitment_offer", int(onboarding["offer_id"]))
        if offer["status"] != "Accepted":
            raise ApiError("The offer must be accepted.")
        pre = self._one("SELECT TOP 1 * FROM hr.recruitment_prejoining WHERE offer_id=:id ORDER BY id DESC", {"id": offer["id"]})
        if pre is None or pre["status"] != "Confirmed" or not pre.get("confirmedOn"):
            raise ApiError("Joining must be confirmed before the employee is created.")
        application = self._require("hr.recruitment_application", int(offer["application_id"]))
        candidate = self._require("hr.recruitment_candidate", int(application["candidate_id"]))
        if candidate["employee_id"]:
            raise ApiError("This candidate is already linked to an employee.")
        requisition = self._require("hr.recruitment_requisition", int(application["requisition_id"]))
        open_vacancy = self._one(
            "SELECT id FROM hr.recruitment_requisition WHERE id=:id AND filled_count < vacancies AND status=N'Open'",
            {"id": requisition["id"]},
        )
        if open_vacancy is None:
            raise ApiError("This requisition has no remaining open vacancy. Expand it with configuration permission before converting.")
        self._employee_duplicates(candidate)
        branch = self._one("SELECT id, company_id FROM core.branch WHERE id=:id", {"id": requisition["branch_id"]})
        if branch is None:
            raise ApiError("The requisition branch no longer exists.")
        names = str(candidate["full_name"]).split(" ", 1)
        first, last = names[0], names[1] if len(names) > 1 else None
        code = self._next_employee_code()
        joining = body.get("joiningDate") or onboarding["joining_date"] or pre.get("expectedJoining") or date.today().isoformat()
        manager_id = body.get("reportingManagerEmployeeId")
        team_id = body.get("teamId")
        hr_employee_id = body.get("hrEmployeeId")
        if manager_id and int(manager_id) == int(requisition["hiring_manager_employee_id"]) and not body.get("confirmHiringManager"):
            raise ApiError(
                "The hiring manager is not assigned as reporting manager unless you confirm that choice.",
                {"reportingManagerEmployeeId": ["Confirm the reporting manager."]},
            )
        detail = EmployeeService(self._db).create(
            actor,
            EmployeeCreate(
                employee_code=code,
                first_name=first[:60],
                last_name=last[:60] if last else None,
                mobile=_mobile(candidate["mobile"]),
                email=candidate["email"],
                company_id=int(branch["companyId"]),
                branch_id=int(branch["id"]),
                department_id=int(requisition["department_id"]),
                designation_id=int(offer["designation_id"]) if offer["designation_id"] else None,
                reporting_manager_id=None,
                employee_type=_employment(str(offer["employment_type"])),
                status="Active",
                date_of_joining=date.fromisoformat(str(joining)[:10]),
                personal_email=candidate["email"],
            ),
        )
        if manager_id:
            ReportingService(self._db).assign(
                actor,
                ReportingAssignmentCreate(
                    employee_id=detail.id,
                    reporting_manager_id=int(manager_id),
                    effective_from=date.fromisoformat(str(joining)[:10]),
                    remarks="Set when the candidate joined. Not copied from the hiring manager unless confirmed.",
                    hr_override=bool(body.get("hrOverride")),
                ),
            )
        if team_id:
            team = self._db.get(Team, int(team_id))
            if team is None or not team.is_active:
                raise NotFound("Team not found.")
            self._db.add(
                TeamMember(
                    team_id=int(team_id),
                    employee_id=detail.id,
                    from_date=date.fromisoformat(str(joining)[:10]),
                    created_by_user_id=actor.id,
                    is_active=True,
                )
            )
            self._db.commit()
        filled = self._db.execute(
            text(
                """
                UPDATE hr.recruitment_requisition
                SET filled_count = filled_count + 1, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id,
                    status = CASE WHEN filled_count + 1 >= vacancies THEN N'Closed' ELSE status END
                WHERE id=:id AND filled_count < vacancies AND status=N'Open'
                """
            ),
            {"id": requisition["id"], "user_id": actor.id},
        )
        if filled.rowcount != 1:
            raise ApiError("This requisition has no remaining vacancy. Expand it with configuration permission before converting.")
        self._exec(
            "UPDATE hr.recruitment_candidate SET employee_id=:employee_id, status=N'Joined', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": candidate["id"], "employee_id": detail.id, "user_id": actor.id},
        )
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Joined', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": application["id"], "user_id": actor.id},
        )
        self._exec(
            "UPDATE hr.recruitment_onboarding SET employee_id=:employee_id, status=N'Joined', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": onboarding["id"], "employee_id": detail.id, "user_id": actor.id},
        )
        self._insert(
            """
            INSERT INTO hr.recruitment_conversion (
                candidate_id, application_id, requisition_id, offer_id, employee_id,
                reporting_manager_employee_id, team_id, hr_employee_id, joining_date, account_note, created_by_user_id
            )
            OUTPUT INSERTED.id VALUES (
                :candidate_id, :application_id, :requisition_id, :offer_id, :employee_id,
                :reporting_manager_employee_id, :team_id, :hr_employee_id, :joining_date, :account_note, :user_id
            )
            """,
            {
                "candidate_id": candidate["id"],
                "application_id": application["id"],
                "requisition_id": requisition["id"],
                "offer_id": offer["id"],
                "employee_id": detail.id,
                "reporting_manager_employee_id": manager_id,
                "team_id": team_id,
                "hr_employee_id": hr_employee_id,
                "joining_date": joining,
                "account_note": _ACCOUNT_NOTE,
                "user_id": actor.id,
            },
        )
        self._activity("candidate", int(candidate["id"]), f"Joined as employee {detail.employee_code}. HR contact {hr_employee_id or 'not set'} is separate from the reporting manager.", actor)
        self._db.commit()
        return {"employeeId": detail.id, "employeeCode": detail.employee_code, "accountNote": _ACCOUNT_NOTE}

    def report(self, actor: CurrentUser, code: str, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.view")
        builders = {
            "manpower-requests": ("Manpower requests", "SELECT request_no, request_date, status, positions, request_type FROM hr.recruitment_request WHERE is_active=1"),
            "requisitions": ("Requisition status", "SELECT requisition_no, job_title, status, vacancies, filled_count, open_date FROM hr.recruitment_requisition WHERE is_active=1"),
            "vacancies": ("Vacancies", "SELECT requisition_no, job_title, vacancies, filled_count, vacancies - filled_count AS remaining, status FROM hr.recruitment_requisition WHERE is_active=1"),
            "applications": ("Applications", "SELECT a.id, c.full_name, a.status, a.applied_on FROM hr.recruitment_application a JOIN hr.recruitment_candidate c ON c.id=a.candidate_id"),
            "sources": ("Sources", "SELECT ISNULL(s.name, N'Not set') AS source, COUNT(*) AS applications FROM hr.recruitment_application a LEFT JOIN hr.recruitment_source s ON s.id=a.source_id GROUP BY s.name"),
            "screening": ("Screening", "SELECT a.id, decision, rejection_reason, created_at FROM hr.recruitment_screening s JOIN hr.recruitment_application a ON a.id=s.application_id"),
            "interviews": ("Interviews", "SELECT interview_no, interview_date, start_time, end_time, status, mode FROM hr.recruitment_interview"),
            "feedback": ("Interview feedback", "SELECT interview_id, recommendation, submitted, submitted_at FROM hr.recruitment_feedback"),
            "selection": ("Selection", "SELECT application_id, decision, proposed_joining, created_at FROM hr.recruitment_selection"),
            "offers": ("Offers", "SELECT offer_no, status, joining_date, version_no FROM hr.recruitment_offer WHERE is_active=1"),
            "offer-acceptance": ("Offer acceptance", "SELECT offer_no, status FROM hr.recruitment_offer WHERE status IN (N'Accepted', N'Declined', N'Expired', N'Withdrawn')"),
            "prejoining": ("Pre-joining", "SELECT id, offer_id, expected_joining, confirmed_on, status FROM hr.recruitment_prejoining"),
            "onboarding": ("Onboarding", "SELECT onboarding_no, status, joining_date, employee_id FROM hr.recruitment_onboarding"),
            "joiners": ("New joiners", "SELECT employee_id, joining_date, candidate_id, requisition_id FROM hr.recruitment_conversion"),
            "recruiters": ("Recruiter performance", "SELECT recruiter_employee_id, COUNT(*) AS requisitions, SUM(filled_count) AS filled FROM hr.recruitment_requisition GROUP BY recruiter_employee_id"),
            "time-to-hire": ("Time to hire", "SELECT c.employee_id, DATEDIFF(day, q.open_date, c.joining_date) AS days FROM hr.recruitment_conversion c JOIN hr.recruitment_requisition q ON q.id=c.requisition_id"),
            "cost": ("Cost per hire", "SELECT requisition_no, hiring_cost, filled_count, CASE WHEN filled_count > 0 AND hiring_cost IS NOT NULL THEN hiring_cost / filled_count ELSE NULL END AS cost_per_hire FROM hr.recruitment_requisition"),
            "department": ("Department hiring", "SELECT d.name, COUNT(c.id) AS hired FROM hr.department d LEFT JOIN hr.recruitment_requisition q ON q.department_id=d.id LEFT JOIN hr.recruitment_conversion c ON c.requisition_id=q.id GROUP BY d.name"),
            "monthly": ("Monthly hiring", "SELECT FORMAT(joining_date, 'yyyy-MM') AS month, COUNT(*) AS hired FROM hr.recruitment_conversion GROUP BY FORMAT(joining_date, 'yyyy-MM')"),
            "funnel": ("Funnel", "SELECT status, COUNT(*) AS candidates FROM hr.recruitment_application GROUP BY status"),
        }
        if code not in builders:
            raise NotFound("Report not found.")
        title, sql = builders[code]
        rows = self._rows(sql + " ORDER BY 1")
        if code in {"offers", "selection", "cost"}:
            rows = self._hide(actor, rows)
        note = None
        if code == "cost":
            note = "Cost per hire is blank when the requisition has no hiring cost or no filled position."
        if code == "time-to-hire":
            note = "Days from the requisition open date to the joining date recorded at employee creation."
        return {"title": title, "rows": rows, "note": note, "filters": filters}

    def export_report(self, actor: CurrentUser, code: str, filters: dict[str, Any]) -> bytes:
        self._need(actor, "hr.recruitment.export")
        from io import BytesIO

        from openpyxl import Workbook

        report = self.report(actor, code, filters)
        book = Workbook()
        sheet = book.active
        sheet.title = "Report"
        rows = report["rows"]
        headers = list(rows[0].keys()) if rows else ["message"]
        sheet.append(headers)
        for row in rows:
            sheet.append([row.get(header) for header in headers])
        if not rows:
            sheet.append(["No rows for this report."])
        buffer = BytesIO()
        book.save(buffer)
        return buffer.getvalue()

    def save_config(self, actor: CurrentUser, kind: str, body: dict[str, Any], row_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.configure")
        tables = {
            "stages": ("hr.recruitment_stage", "code, name, sequence_no, is_active, created_by_user_id", ":code, :name, :sequence_no, :is_active, :user_id"),
            "sources": ("hr.recruitment_source", "code, name, is_active, created_by_user_id", ":code, :name, :is_active, :user_id"),
            "rounds": ("hr.recruitment_round", "code, name, sequence_no, is_active, created_by_user_id", ":code, :name, :sequence_no, :is_active, :user_id"),
            "criteria": ("hr.recruitment_criterion", "code, name, is_active, created_by_user_id", ":code, :name, :is_active, :user_id"),
            "documents": ("hr.recruitment_document_type", "code, name, is_active, created_by_user_id", ":code, :name, :is_active, :user_id"),
            "tasks": ("hr.recruitment_task_template", "code, name, description, due_days, priority, is_active, created_by_user_id", ":code, :name, :description, :due_days, :priority, :is_active, :user_id"),
            "templates": ("hr.recruitment_offer_template", "code, name, body, validity_days, is_active, created_by_user_id", ":code, :name, :body, :validity_days, :is_active, :user_id"),
        }
        if kind == "approvals":
            if not body.get("approverEmployeeId"):
                raise ApiError("Choose the approver. A reporting manager is not assumed.")
            values = {
                "kind": _text(body, "kind", 20),
                "level_no": _int(body, "levelNo"),
                "department_id": body.get("departmentId"),
                "approver_employee_id": int(body["approverEmployeeId"]),
                "salary_min": _money(body.get("salaryMin")),
                "salary_max": _money(body.get("salaryMax")),
                "is_active": 1 if body.get("isActive", True) else 0,
                "user_id": actor.id,
            }
            if values["kind"] not in {"manpower", "offer"}:
                raise ApiError("Approval kind must be manpower or offer.")
            if row_id:
                values["id"] = row_id
                self._exec(
                    """
                    UPDATE hr.recruitment_approval_rule SET kind=:kind, level_no=:level_no, department_id=:department_id,
                        approver_employee_id=:approver_employee_id, salary_min=:salary_min, salary_max=:salary_max, is_active=:is_active,
                        updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                    WHERE id=:id
                    """,
                    values,
                )
            else:
                row_id = self._insert(
                    """
                    INSERT INTO hr.recruitment_approval_rule (kind, level_no, department_id, approver_employee_id, salary_min, salary_max, is_active, created_by_user_id)
                    OUTPUT INSERTED.id VALUES (:kind, :level_no, :department_id, :approver_employee_id, :salary_min, :salary_max, :is_active, :user_id)
                    """,
                    values,
                )
        elif kind == "notifications":
            self._exec(
                "UPDATE hr.recruitment_notify_rule SET in_app=:in_app, email=:email, is_active=:is_active WHERE id=:id",
                {"id": _int(body, "id"), "in_app": 1 if body.get("inApp") else 0, "email": 1 if body.get("email") else 0, "is_active": 1 if body.get("isActive", True) else 0},
            )
            row_id = int(body["id"])
        elif kind in tables:
            table, columns, places = tables[kind]
            values = {
                "code": _text(body, "code", 40),
                "name": _text(body, "name", 120),
                "sequence_no": int(body.get("sequenceNo") or 0),
                "description": body.get("description") or body.get("name"),
                "due_days": int(body.get("dueDays") or 7),
                "priority": body.get("priority") or "Medium",
                "body": body.get("body") or "",
                "validity_days": int(body.get("validityDays") or 7),
                "is_active": 1 if body.get("isActive", True) else 0,
                "user_id": actor.id,
            }
            if row_id:
                self._exec(f"UPDATE {table} SET is_active=:is_active, name=:name, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id", {**values, "id": row_id})
            else:
                row_id = self._insert(f"INSERT INTO {table} ({columns}) OUTPUT INSERTED.id VALUES ({places})", values)
        else:
            raise NotFound("Configuration section not found.")
        self._db.commit()
        return {"id": row_id}

    def parse_resume(self, actor: CurrentUser) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.create")
        raise ApiError("Resume parsing is not configured. Upload the resume and enter the candidate details.")

    # ------------------------------------------------------------------ helpers

    def _need(self, actor: CurrentUser, *codes: str) -> None:
        if not actor.can("hr.management.view") or not actor.can(*codes):
            raise Forbidden("You do not have permission for this action.")

    def _sees_all(self, actor: CurrentUser) -> bool:
        return actor.can("hr.recruitment.assign", "hr.recruitment.configure")

    def _scope(self, actor: CurrentUser) -> tuple[int, int | None]:
        return (1, actor.employee_id) if self._sees_all(actor) else (0, actor.employee_id)

    def _salary_write(self, actor: CurrentUser, body: dict[str, Any]) -> None:
        if any(body.get(key) not in (None, "") for key in _SALARY) and not actor.can("hr.recruitment.salary"):
            raise Forbidden("You do not have permission to enter salary.")

    def _hide(self, actor: CurrentUser, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if actor.can("hr.recruitment.salary"):
            return rows
        return [{key: value for key, value in row.items() if key not in _SALARY} for row in rows]

    def _hide_one(self, actor: CurrentUser, row: dict[str, Any]) -> dict[str, Any]:
        return self._hide(actor, [row])[0]

    def _req_scope(self, alias: str) -> str:
        return (
            f" AND (:scope = 1 OR {alias}.hiring_manager_employee_id = :me "
            f"OR {alias}.recruiter_employee_id = :me)"
        )

    def _filters(self, filters: dict[str, Any]) -> dict[str, Any]:
        return {
            "fy": filters.get("financialYear"),
            "department_id": filters.get("departmentId"),
            "branch_id": filters.get("branchId"),
            "status": filters.get("status") or None,
            "search": f"%{filters['search'].strip()}%" if filters.get("search") else None,
            "recruiter_id": filters.get("recruiterId"),
            "joining_month": filters.get("joiningMonth") or None,
        }

    def _page(self, filters: dict[str, Any]) -> dict[str, Any]:
        page = max(int(filters.get("page") or 1), 1)
        limit = min(max(int(filters.get("pageSize") or 25), 1), 100)
        return {**self._filters(filters), "offset": (page - 1) * limit, "limit": limit}

    def _rows(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        result = self._db.execute(text(sql), params or {})
        return [_row(row) for row in result]

    def _one(self, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        rows = self._rows(sql, params)
        return rows[0] if rows else None

    def _exec(self, sql: str, params: dict[str, Any]) -> None:
        self._db.execute(text(sql), params)

    def _insert(self, sql: str, params: dict[str, Any]) -> int:
        value = self._db.execute(text(sql), params).scalar()
        if value is None:
            raise ApiError("The record was not saved.")
        return int(value)

    def _require(self, table: str, row_id: int) -> dict[str, Any]:
        if not re.fullmatch(r"hr\.recruitment_[a-z_]+", table):
            raise ApiError("Unknown record.")
        row = self._one(f"SELECT * FROM {table} WHERE id=:id", {"id": row_id})
        if row is None:
            raise NotFound("Record not found.")
        raw = self._db.execute(text(f"SELECT * FROM {table} WHERE id=:id"), {"id": row_id}).mappings().first()
        return dict(raw) if raw else row

    def _next(self, table: str, column: str, prefix: str) -> str:
        current = self._db.execute(
            text(f"SELECT MAX({column}) FROM {table} WHERE {column} LIKE :prefix"),
            {"prefix": prefix + "%"},
        ).scalar()
        number = 0
        if isinstance(current, str) and current.startswith(prefix) and current[len(prefix):].isdigit():
            number = int(current[len(prefix):])
        return f"{prefix}{number + 1:04d}"

    def _activity(self, entity_type: str, entity_id: int, message: str, actor: CurrentUser) -> None:
        self._exec(
            "INSERT INTO hr.recruitment_activity (entity_type, entity_id, message, created_by_user_id) VALUES (:entity_type, :entity_id, :message, :user_id)",
            {"entity_type": entity_type, "entity_id": entity_id, "message": message[:500], "user_id": actor.id},
        )

    def _first_rule(self, kind: str, department_id: int, salary: Decimal | None) -> dict[str, Any]:
        row = self._db.execute(
            text(
                """
                SELECT TOP 1 id, level_no, approver_employee_id
                FROM hr.recruitment_approval_rule
                WHERE kind=:kind AND is_active=1
                  AND (department_id IS NULL OR department_id=:department_id)
                  AND (:salary IS NULL OR salary_min IS NULL OR :salary >= salary_min)
                  AND (:salary IS NULL OR salary_max IS NULL OR :salary <= salary_max)
                ORDER BY CASE WHEN department_id IS NULL THEN 1 ELSE 0 END, level_no, id
                """
            ),
            {"kind": kind, "department_id": department_id, "salary": salary},
        ).mappings().first()
        if row is None:
            raise ApiError(
                "No approval rule matches this department"
                + (" and salary." if kind == "offer" else ".")
                + " Add one in Recruitment Configuration. A reporting manager is not used as a fallback approver."
            )
        return dict(row)

    def _next_rule(self, kind: str, department_id: int, salary: Decimal | None, after_level: int) -> dict[str, Any] | None:
        row = self._db.execute(
            text(
                """
                SELECT TOP 1 id, level_no, approver_employee_id
                FROM hr.recruitment_approval_rule
                WHERE kind=:kind AND is_active=1 AND level_no > :after_level
                  AND (department_id IS NULL OR department_id=:department_id)
                  AND (:salary IS NULL OR salary_min IS NULL OR :salary >= salary_min)
                  AND (:salary IS NULL OR salary_max IS NULL OR :salary <= salary_max)
                ORDER BY level_no, id
                """
            ),
            {"kind": kind, "department_id": department_id, "salary": salary, "after_level": after_level},
        ).mappings().first()
        return dict(row) if row else None

    def _pending(self, kind: str, entity_id: int, level: int, approver: int, actor: CurrentUser) -> None:
        self._exec(
            """
            INSERT INTO hr.recruitment_decision (entity_type, entity_id, level_no, approver_employee_id, action, decided_by_user_id)
            VALUES (:kind, :entity_id, :level, :approver, N'Pending', :user_id)
            """,
            {"kind": kind, "entity_id": entity_id, "level": level, "approver": approver, "user_id": actor.id},
        )

    def _advance(self, kind: str, row: dict[str, Any], level: int, actor: CurrentUser) -> None:
        table = {"request": "hr.recruitment_request", "offer": "hr.recruitment_offer", "plan": "hr.recruitment_plan"}[kind]
        salary = _money(row.get("annual_ctc") if kind == "offer" else row.get("salary_budget"))
        nxt = self._next_rule(kind, int(row["department_id"]), salary, level)
        if nxt is None:
            self._exec(
                f"UPDATE {table} SET status=N'Approved', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": row["id"], "user_id": actor.id},
            )
            return
        self._exec(
            f"UPDATE {table} SET approval_level=:level, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": row["id"], "level": nxt["level_no"], "user_id": actor.id},
        )
        self._pending(kind, int(row["id"]), int(nxt["level_no"]), int(nxt["approver_employee_id"]), actor)
        self._notify("approval_pending", kind, int(row["id"]), "A recruitment approval is waiting for you.", [int(nxt["approver_employee_id"])])

    def _notify(self, event: str, entity_type: str, entity_id: int, message: str, employee_ids: list[int]) -> None:
        rule = self._one("SELECT in_app, email, is_active FROM hr.recruitment_notify_rule WHERE event_code=:event", {"event": event})
        if rule and not rule["isActive"]:
            return
        send_email = True if rule is None else bool(rule["email"])
        for employee_id in {item for item in employee_ids if item}:
            user = self._db.scalar(text("SELECT id FROM core.app_user WHERE employee_id=:id AND is_active=1"), {"id": employee_id})
            if user is None:
                continue
            account = self._db.get(AppUser, int(user))
            if account is None:
                continue
            exists = self._db.scalar(
                text(
                    """
                    SELECT id FROM core.notification
                    WHERE entity_type=:entity_type AND entity_id=:entity_id AND recipient_user_id=:user_id AND payload=:payload
                    """
                ),
                {"entity_type": f"recruitment.{entity_type}", "entity_id": entity_id, "user_id": account.id, "payload": message},
            )
            if exists is not None:
                continue
            if send_email:
                self._db.add(Notification(
                    channel="Email",
                    recipient_user_id=int(account.id),
                    recipient_address=account.email or account.username,
                    entity_type=f"recruitment.{entity_type}",
                    entity_id=entity_id,
                    payload=message,
                    status="Queued",
                ))

    def _queue_address(self, event: str, entity_type: str, entity_id: int, message: str, address: str) -> None:
        rule = self._one("SELECT email, is_active FROM hr.recruitment_notify_rule WHERE event_code=:event", {"event": event})
        if rule and (not rule["isActive"] or not rule["email"]):
            return
        self._db.add(Notification(
            channel="Email",
            recipient_address=address,
            entity_type=f"recruitment.{entity_type}",
            entity_id=entity_id,
            payload=message,
            status="Queued",
        ))

    def _employee_users(self, employee_ids: list[Any]) -> list[int]:
        return [int(item) for item in employee_ids if item]

    def _users_for_creator(self, row: dict[str, Any]) -> list[int]:
        user_id = row.get("created_by_user_id")
        if not user_id:
            return []
        employee_id = self._db.scalar(text("SELECT employee_id FROM core.app_user WHERE id=:id"), {"id": user_id})
        return [int(employee_id)] if employee_id else []

    def _duplicates(self, email: str | None, mobile: str | None, candidate_id: int | None) -> list[dict[str, Any]]:
        if not email and not mobile:
            return []
        return self._rows(
            """
            SELECT id, candidate_no, full_name, email, mobile FROM hr.recruitment_candidate
            WHERE is_active=1 AND (:id IS NULL OR id<>:id)
              AND ((email IS NOT NULL AND email=:email) OR (mobile IS NOT NULL AND mobile=:mobile))
            """,
            {"email": email, "mobile": mobile, "id": candidate_id},
        )

    def _employee_duplicates(self, candidate: dict[str, Any]) -> None:
        row = self._one(
            """
            SELECT TOP 1 id, employee_code FROM core.employee
            WHERE is_active=1 AND ((email IS NOT NULL AND email=:email) OR (mobile IS NOT NULL AND mobile=:mobile))
            """,
            {"email": candidate.get("email"), "mobile": _mobile(candidate.get("mobile"))},
        )
        if row:
            raise ApiError(f"An employee already uses this email or mobile ({row['employeeCode']}). Link was not created.")

    def _next_employee_code(self) -> str:
        current = self._db.execute(text("SELECT employee_code FROM core.employee WHERE employee_code LIKE N'EMP[0-9]%'")).scalars().all()
        number = 0
        for code in current:
            tail = str(code)[3:]
            if tail.isdigit():
                number = max(number, int(tail))
        return f"EMP{number + 1:04d}"

    def _offer_values(self, body: dict[str, Any], application: dict[str, Any], requisition: dict[str, Any], actor: CurrentUser) -> dict[str, Any]:
        template_id = body.get("templateId")
        validity = body.get("validUntil")
        if template_id and not validity:
            days = self._db.scalar(text("SELECT validity_days FROM hr.recruitment_offer_template WHERE id=:id"), {"id": template_id})
            if days:
                validity = (date.today() + timedelta(days=int(days))).isoformat()
        return {
            "application_id": int(application["id"]),
            "selection_id": body.get("selectionId"),
            "template_id": template_id,
            "job_title": body.get("jobTitle") or requisition["job_title"],
            "department_id": int(requisition["department_id"]),
            "designation_id": body.get("designationId") or requisition["designation_id"],
            "branch_id": int(requisition["branch_id"]),
            "employment_type": body.get("employmentType") or requisition["employment_type"],
            "annual_ctc": _money(body.get("annualCtc")),
            "basic_salary": _money(body.get("basicSalary")),
            "allowances": _money(body.get("allowances")),
            "variable_pay": _money(body.get("variablePay")),
            "benefits": body.get("benefits"),
            "joining_bonus": _money(body.get("joiningBonus")),
            "probation_days": body.get("probationDays"),
            "notice_days": body.get("noticeDays"),
            "reporting_manager_employee_id": body.get("reportingManagerEmployeeId"),
            "joining_date": body.get("joiningDate"),
            "valid_until": validity,
            "terms": body.get("terms"),
            "user_id": actor.id,
        }

    def _snapshot_offer(self, row: dict[str, Any], actor: CurrentUser) -> None:
        self._exec(
            """
            INSERT INTO hr.recruitment_offer_version (
                offer_id, version_no, annual_ctc, basic_salary, allowances, variable_pay, joining_bonus,
                joining_date, valid_until, terms, status, created_by_user_id
            ) VALUES (
                :offer_id, :version_no, :annual_ctc, :basic_salary, :allowances, :variable_pay, :joining_bonus,
                :joining_date, :valid_until, :terms, :status, :user_id
            )
            """,
            {
                "offer_id": row.get("id") or row.get("offer_id"),
                "version_no": row.get("version_no") or 1,
                "annual_ctc": row.get("annual_ctc"),
                "basic_salary": row.get("basic_salary"),
                "allowances": row.get("allowances"),
                "variable_pay": row.get("variable_pay"),
                "joining_bonus": row.get("joining_bonus"),
                "joining_date": row.get("joining_date"),
                "valid_until": row.get("valid_until"),
                "terms": row.get("terms"),
                "status": row.get("status") or "Draft",
                "user_id": actor.id,
            },
        )


def _text(body: dict[str, Any], key: str, limit: int) -> str:
    value = str(body.get(key) or "").strip()
    if not value:
        raise ApiError(f"Enter {key}.")
    return value[:limit]


def _int(body: dict[str, Any], key: str) -> int:
    value = body.get(key)
    if value in (None, ""):
        raise ApiError(f"Enter {key}.")
    return int(value)


def _mobile(value: Any) -> str | None:
    if not value:
        return None
    text_value = str(value).strip()
    if re.fullmatch(r"(\+91)?[6-9]\d{9}", text_value):
        return text_value
    return None


def _employment(value: str) -> str:
    if value in {"Permanent", "Contract", "Trainee", "Consultant"}:
        return value
    if value in {"Internship", "Temporary Hiring"}:
        return "Trainee" if value == "Internship" else "Contract"
    return "Permanent"
