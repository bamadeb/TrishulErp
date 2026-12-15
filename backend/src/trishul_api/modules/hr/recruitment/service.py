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
_BGV_CHECKS = (
    ("BGV-IDENTITY", "Identity Verification (Aadhaar/PAN)"),
    ("BGV-ADDRESS", "Address Verification"),
    ("BGV-EDUCATION", "Education Verification"),
    ("BGV-EMPLOYMENT", "Previous Employment Verification"),
    ("BGV-REFERENCE", "Reference Check"),
)
_BGV_STATUSES = {"Pending", "In Progress", "On Hold", "Verified", "Failed"}
# Onboarding stops at joining formalities. Induction tasks stay for the Induction screen.
_ONBOARDING_CHECKLIST = (
    ("Employee Profile Creation", "Create the employee profile from the candidate record.", ("Personal information verification",)),
    ("Employee ID Generation", "Generate the employee ID from the employee master.", ()),
    ("Department & Reporting Setup", "Set the department and reporting manager.", ()),
    ("IT & System Access", "Request IT and system access. A sign-in account is still created in Administration.", ("System access request",)),
    ("Asset Allocation (Laptop, ID Card, etc.)", "Allocate the laptop, ID card and other joining assets.", ("IT asset allocation",)),
    ("Policy Acknowledgement", "Record acknowledgement of company policies.", ("Policy acknowledgement",)),
)
_INDUCTION_CHECKLIST = (
    ("Department induction", "Complete the department induction.", ()),
    ("HR induction", "Complete the HR induction.", ()),
    ("Manager induction", "Complete the manager induction.", ()),
    ("Training assignment", "Assign the joining training.", ()),
)
_INDUCTION_SESSIONS = (
    ("Company Introduction & Overview", "Introduce the company, its business and how teams work together.", 60),
    ("HR Policies & Code of Conduct", "Walk through HR policies and the code of conduct.", 60),
    ("IT Systems & Tools Orientation", "Show the systems and tools the employee will use.", 45),
    ("Role, Team & Project Overview", "Explain the role, team and current work.", 60),
    ("Department Orientation", "Orient the employee inside the department.", 60),
)
_INDUCTION_PLAN = "Induction plan"


def _sql_names(items: tuple[tuple[str, str, tuple[str, ...]], ...]) -> str:
    return ", ".join("N'" + name.replace("'", "''") + "'" for name, _description, _aliases in items)

# Codes that may open a recruitment API. Screen methods still check their own code.
RECRUITMENT_PERMISSIONS = (
    "hr.recruitment.dashboard.view",
    "hr.manpower.view",
    "hr.manpower.manage",
    "hr.manpower.request.view",
    "hr.manpower.request.manage",
    "hr.job_requisition.view",
    "hr.job_requisition.manage",
    "hr.job_posting.view",
    "hr.job_posting.manage",
    "hr.candidate.view",
    "hr.candidate.manage",
    "hr.candidate.screen.view",
    "hr.candidate.screen.manage",
    "hr.interview.view",
    "hr.interview.manage",
    "hr.interview.feedback",
    "hr.selection.view",
    "hr.selection.manage",
    "hr.offer.view",
    "hr.offer.manage",
    "hr.background.view",
    "hr.background.manage",
    "hr.prejoining.view",
    "hr.prejoining.manage",
    "hr.onboarding.view",
    "hr.onboarding.manage",
    "hr.induction.view",
    "hr.induction.manage",
    "hr.recruitment.view",
    "hr.recruitment.create",
    "hr.recruitment.edit",
    "hr.recruitment.cancel",
    "hr.recruitment.submit",
    "hr.recruitment.approve",
    "hr.recruitment.reject",
    "hr.recruitment.assign",
    "hr.recruitment.export",
    "hr.recruitment.configure",
    "hr.recruitment.salary",
    "hr.recruitment.report.view",
    "hr.team.recruitment.view",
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
        self._need(actor, *RECRUITMENT_PERMISSIONS)
        return {
            "openRequisitions": self._posting_requisitions(actor),
            "approvedRequests": self._rows(
                """
                SELECT r.id,
                       r.request_no + N' · ' + ISNULL(g.name, d.name) AS name,
                       r.department_id, r.designation_id, r.branch_id, r.manager_employee_id,
                       r.employment_type, r.positions, ISNULL(g.name, r.request_no) AS job_title
                FROM hr.recruitment_request r
                JOIN hr.department d ON d.id = r.department_id
                LEFT JOIN hr.designation g ON g.id = r.designation_id
                WHERE r.is_active = 1 AND r.status = N'Approved'
                ORDER BY r.id DESC
                """
            ),
            "departments": self._rows("SELECT id, code, name FROM hr.department WHERE is_active = 1 ORDER BY name"),
            "requestDepartments": self._request_departments(actor),
            "requestManagers": self._request_managers(actor),
            "requestAccess": {"managerLocked": not self._company_request_access(actor)},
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
            "rounds": self._ordered_rounds(),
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

    def _posting_requisitions(self, actor: CurrentUser) -> list[dict[str, Any]]:
        rows = self._rows(
            """
            SELECT q.id, q.requisition_no + N' · ' + q.job_title AS name, q.job_title, q.job_description,
                   d.name AS department_name, g.name AS designation_name, b.name AS branch_name,
                   q.vacancies, q.employment_type, q.experience, q.salary_min, q.salary_max,
                   q.hiring_manager_employee_id,
                   LTRIM(RTRIM(h.first_name + N' ' + ISNULL(h.last_name, N''))) AS hiring_manager_name,
                   q.recruiter_employee_id
            FROM hr.recruitment_requisition q
            JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN hr.designation g ON g.id = q.designation_id
            JOIN core.branch b ON b.id = q.branch_id
            JOIN core.employee h ON h.id = q.hiring_manager_employee_id
            WHERE q.is_active = 1 AND q.status = N'Open'
            ORDER BY q.id DESC
            """
        )
        return self._hide(actor, rows)

    def dashboard(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.dashboard.view", "hr.team.recruitment.view")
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
        self._need(actor, *RECRUITMENT_PERMISSIONS)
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
        self._need(actor, "hr.manpower.view", "hr.manpower.manage")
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
            SELECT a.id, a.entity_id, a.created_at, a.message, p.financial_year, d.name AS department_name,
                   e.employee_code,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name,
                   g.name AS designation_name,
                   CASE
                     WHEN a.message LIKE N'Approved%' THEN N'Approved'
                     WHEN a.message LIKE N'Rejected%' THEN N'Rejected'
                     WHEN a.message LIKE N'Sent Back%' THEN N'Returned'
                     WHEN a.message LIKE N'On Hold%' THEN N'On Hold'
                     WHEN a.message LIKE N'%submitted%' AND EXISTS (
                       SELECT 1 FROM hr.recruitment_activity older
                       WHERE older.entity_type = N'plan' AND older.entity_id = a.entity_id
                         AND older.id < a.id AND older.message LIKE N'%submitted%'
                     ) THEN N'Resubmitted'
                     WHEN a.message LIKE N'%submitted%' THEN N'Submitted'
                     WHEN a.message LIKE N'%saved%' THEN N'Saved'
                     ELSE N'Not Available'
                   END AS action_label,
                   NULLIF(LTRIM(RTRIM(CASE
                     WHEN a.message LIKE N'Approved. %' THEN SUBSTRING(a.message, 11, 500)
                     WHEN a.message LIKE N'Rejected. %' THEN SUBSTRING(a.message, 11, 500)
                     WHEN a.message LIKE N'Sent Back. %' THEN SUBSTRING(a.message, 12, 500)
                     WHEN a.message LIKE N'On Hold. %' THEN SUBSTRING(a.message, 10, 500)
                     ELSE N''
                   END)), N'') AS remarks
            FROM hr.recruitment_activity a
            JOIN hr.recruitment_plan p ON p.id = a.entity_id
            LEFT JOIN hr.department d ON d.id = p.department_id
            LEFT JOIN core.app_user u ON u.id = a.created_by_user_id
            LEFT JOIN core.employee e ON e.id = u.employee_id
            LEFT JOIN hr.designation g ON g.id = e.designation_id
            WHERE a.entity_type = N'plan'
              AND (:scope = 1 OR p.created_by_user_id = :uid)
            ORDER BY a.created_at DESC, a.id DESC
            """,
            {"scope": scope, "uid": actor.id},
        )
        years = [row["financialYear"] for row in self._rows(
            "SELECT DISTINCT financial_year FROM hr.recruitment_plan WHERE is_active = 1 ORDER BY financial_year DESC"
        )]
        return {"items": rows, "total": int((summary or {}).get("totalPlans") or len(rows)), "summary": summary or {}, "history": history, "financialYears": years}

    def save_plan(self, actor: CurrentUser, body: dict[str, Any], plan_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.manpower.manage")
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

    def decide(self, actor: CurrentUser, kind: str, entity_id: int, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "")
        if action not in {"Approved", "Rejected", "Sent Back", "On Hold"}:
            raise ApiError("Choose Approve, Reject, Send Back or Hold.")
        if kind == "offer" and action in {"Approved", "Rejected"} and not str(body.get("comments") or "").strip():
            raise ApiError("Enter a comment for this offer decision.")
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

    def requests(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.manpower.request.view", "hr.manpower.request.manage")
        period = filters.get("period") if filters.get("period") in {"month", "quarter", "year"} else None
        mine = 1 if int(filters.get("mine") or 0) == 1 else 0
        params = {**self._page(filters), "period": period, "mine": mine, "uid": actor.id}
        where = """
            WHERE r.is_active = 1
              AND (:status IS NULL OR r.status = :status)
              AND (:search IS NULL OR r.request_no LIKE :search OR d.name LIKE :search OR g.name LIKE :search)
              AND (:mine = 0 OR r.created_by_user_id = :uid)
              AND (
                :period IS NULL
                OR (:period = N'month' AND r.request_date >= DATEFROMPARTS(YEAR(CAST(SYSUTCDATETIME() AS DATE)), MONTH(CAST(SYSUTCDATETIME() AS DATE)), 1))
                OR (:period = N'quarter' AND r.request_date >= DATEADD(month, -3, CAST(SYSUTCDATETIME() AS DATE)))
                OR (:period = N'year' AND r.request_date >= DATEFROMPARTS(YEAR(CAST(SYSUTCDATETIME() AS DATE)), 1, 1))
              )
        """
        rows = self._rows(
            f"""
            SELECT r.id, r.request_no, r.positions, r.request_type, r.priority, r.status, r.created_by_user_id,
                   r.employment_type, r.joining_date, r.justification,
                   d.name AS department_name, g.name AS designation_name, b.name AS branch_name,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS manager_name,
                   LTRIM(RTRIM(rep.first_name + N' ' + ISNULL(rep.last_name, N''))) AS replacement_name,
                   (
                     SELECT TOP 1 LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N'')))
                     FROM hr.recruitment_decision dec
                     JOIN core.employee e ON e.id = dec.approver_employee_id
                     WHERE dec.entity_type = N'request' AND dec.entity_id = r.id AND dec.action = N'Pending'
                     ORDER BY dec.id DESC
                   ) AS pending_with,
                   (
                     SELECT TOP 1 dec.approver_employee_id
                     FROM hr.recruitment_decision dec
                     WHERE dec.entity_type = N'request' AND dec.entity_id = r.id AND dec.action = N'Pending'
                     ORDER BY dec.id DESC
                   ) AS pending_approver_id,
                   (
                     SELECT TOP 1 LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N'')))
                     FROM hr.recruitment_decision dec
                     JOIN core.employee e ON e.id = dec.approver_employee_id
                     WHERE dec.entity_type = N'request' AND dec.entity_id = r.id AND dec.action = N'Approved'
                     ORDER BY dec.id DESC
                   ) AS approved_by,
                   (
                     SELECT dec.level_no AS levelNo, dec.action AS action, dec.comments AS comments,
                            CONVERT(varchar(16), dec.decided_at, 120) AS decidedAt,
                            LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS approverName,
                            ad.name AS departmentName, ag.name AS designationName
                     FROM hr.recruitment_decision dec
                     JOIN core.employee e ON e.id = dec.approver_employee_id
                     LEFT JOIN hr.department ad ON ad.id = e.department_id
                     LEFT JOIN hr.designation ag ON ag.id = e.designation_id
                     WHERE dec.entity_type = N'request' AND dec.entity_id = r.id
                     ORDER BY dec.id
                     FOR JSON PATH
                   ) AS approvers
            FROM hr.recruitment_request r
            JOIN hr.department d ON d.id = r.department_id
            LEFT JOIN hr.designation g ON g.id = r.designation_id
            LEFT JOIN core.branch b ON b.id = r.branch_id
            LEFT JOIN core.employee m ON m.id = r.manager_employee_id
            LEFT JOIN core.employee rep ON rep.id = r.replacement_employee_id
            {where}
            ORDER BY r.id DESC
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            params,
        )
        total = self._one(
            f"""
            SELECT COUNT(*) AS total
            FROM hr.recruitment_request r
            JOIN hr.department d ON d.id = r.department_id
            LEFT JOIN hr.designation g ON g.id = r.designation_id
            {where}
            """,
            params,
        )
        return {"items": rows, "total": int((total or {}).get("total") or 0)}

    def save_request(self, actor: CurrentUser, body: dict[str, Any], request_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.manpower.request.manage")
        request_type = _text(body, "requestType", 30)
        if request_type not in {"New Position", "Replacement", "Additional Manpower", "Temporary Manpower", "Seasonal Hiring"}:
            raise ApiError("Choose a request type.")
        employment = _text(body, "employmentType", 30)
        if employment not in {"Permanent", "Contract", "Trainee", "Consultant"}:
            raise ApiError("Choose an employment type.")
        priority = _text(body, "priority", 20)
        if priority not in {"High", "Medium", "Low"}:
            raise ApiError("Choose a priority.")
        positions = _int(body, "positions")
        if positions < 1:
            raise ApiError("Positions must be a positive whole number.")
        replacement = body.get("replacementEmployeeId")
        if request_type == "Replacement" and not replacement:
            raise ApiError("Select the employee being replaced.")
        if request_type != "Replacement":
            replacement = None
        justification = _text(body, "justification", 1000)
        joining = body.get("joiningDate") or body.get("requiredJoining")
        if not joining:
            raise ApiError("Select the required joining date.")
        values = {
            "department_id": _int(body, "departmentId"),
            "manager_employee_id": _int(body, "managerEmployeeId"),
            "branch_id": _int(body, "branchId"),
            "designation_id": _int(body, "designationId"),
            "positions": positions,
            "employment_type": employment,
            "request_type": request_type,
            "replacement_employee_id": replacement,
            "joining_date": joining,
            "justification": justification,
            "priority": priority,
            "user_id": actor.id,
        }
        self._assert_request_department(actor, values["department_id"])
        self._assert_request_manager(actor, int(values["manager_employee_id"]))
        if request_id:
            current = self._require("hr.recruitment_request", request_id)
            if current["status"] not in {"Draft", "Sent Back"}:
                raise ApiError("Only a draft or a request sent back can be edited.")
            if current.get("created_by_user_id") != actor.id:
                raise Forbidden("Only the person who created this request can edit it.")
            values["id"] = request_id
            self._exec(
                """
                UPDATE hr.recruitment_request
                SET department_id=:department_id, manager_employee_id=:manager_employee_id, branch_id=:branch_id,
                    designation_id=:designation_id, positions=:positions, employment_type=:employment_type,
                    request_type=:request_type, replacement_employee_id=:replacement_employee_id,
                    joining_date=:joining_date, justification=:justification, priority=:priority,
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        else:
            values["request_no"] = self._next("hr.recruitment_request", "request_no", f"MPR-{date.today().year}-")
            values["request_date"] = date.today().isoformat()
            request_id = self._insert(
                """
                INSERT INTO hr.recruitment_request (
                    request_no, request_date, department_id, manager_employee_id, branch_id, designation_id,
                    positions, employment_type, request_type, replacement_employee_id, joining_date,
                    justification, priority, status, created_by_user_id
                )
                OUTPUT INSERTED.id VALUES (
                    :request_no, :request_date, :department_id, :manager_employee_id, :branch_id, :designation_id,
                    :positions, :employment_type, :request_type, :replacement_employee_id, :joining_date,
                    :justification, :priority, N'Draft', :user_id
                )
                """,
                values,
            )
        self._activity("request", int(request_id), "Manpower request saved.", actor)
        self._db.commit()
        return {"id": request_id, "status": "Draft"}

    def submit_request(self, actor: CurrentUser, request_id: int) -> dict[str, Any]:
        self._need(actor, "hr.manpower.request.manage", "hr.recruitment.submit")
        row = self._require("hr.recruitment_request", request_id)
        if row.get("created_by_user_id") != actor.id:
            raise Forbidden("Only the person who created this request can submit it.")
        if row["status"] not in {"Draft", "Sent Back"}:
            raise ApiError("Only a draft or a request sent back can be submitted.")
        rule = self._first_rule("manpower", int(row["department_id"]), _money(row.get("salary_max")))
        self._exec(
            """
            UPDATE hr.recruitment_request
            SET status=N'Pending Approval', approval_level=:level, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {"id": request_id, "level": int(rule["level_no"]), "user_id": actor.id},
        )
        pending = self._one(
            "SELECT TOP 1 id FROM hr.recruitment_decision WHERE entity_type=N'request' AND entity_id=:id AND action=N'Pending'",
            {"id": request_id},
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
            self._pending("request", request_id, int(rule["level_no"]), int(rule["approver_employee_id"]), actor)
            self._notify(
                "approval_pending",
                "request",
                request_id,
                "A manpower request is waiting for your decision.",
                [int(rule["approver_employee_id"])],
            )
        self._activity("request", request_id, "Manpower request submitted for approval.", actor)
        self._db.commit()
        return {"id": request_id, "status": "Pending Approval"}

    def requisitions(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.job_requisition.view", "hr.job_requisition.manage")
        scope, me = self._scope(actor)
        return {"items": self._hide(actor, self._rows(
            f"""
            SELECT q.requisition_no, req.request_no AS manpower_request, q.job_title,
                   d.name AS department, g.name AS designation, b.name AS branch,
                   LTRIM(RTRIM(h.first_name + N' ' + ISNULL(h.last_name, N''))) AS hiring_manager,
                   q.status, q.vacancies,
                   LTRIM(RTRIM(r.first_name + N' ' + ISNULL(r.last_name, N''))) AS recruiter,
                   q.id
            FROM hr.recruitment_requisition q
            JOIN hr.recruitment_request req ON req.id = q.request_id
            JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN hr.designation g ON g.id = q.designation_id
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
        self._need(actor, "hr.job_requisition.manage")
        self._salary_write(actor, body)
        request = self._require("hr.recruitment_request", _int(body, "requestId"))
        if request["status"] != "Approved":
            raise ApiError("Create a requisition only from an approved manpower request, or record an authorized exception first.")
        vacancies = _int(body, "vacancies")
        if vacancies < 1 or vacancies > int(request["positions"]):
            raise ApiError("Vacancies cannot exceed the approved manpower request. Ask a configurator to expand the request first.")
        status = str(body.get("status") or "Open")
        if status not in {"Open", "On Hold", "Closed", "Cancelled"}:
            raise ApiError("Choose a status.")
        reason = str(body.get("reason") or "").strip()
        if status in {"On Hold", "Closed", "Cancelled"} and not reason:
            raise ApiError("Record a reason.")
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
            "status": status,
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
                    :joining_date, :open_date, :target_close_date, :hiring_reason, :status, :user_id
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
            self._need(actor, "hr.job_requisition.manage", "hr.recruitment.cancel")
        else:
            self._need(actor, "hr.job_requisition.manage")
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
        self._need(actor, "hr.job_posting.view", "hr.job_posting.manage")
        self._exec(
            """
            UPDATE hr.recruitment_posting
            SET status=N'Closed', updated_at=SYSUTCDATETIME()
            WHERE status=N'Published' AND close_date IS NOT NULL AND close_date < CAST(SYSUTCDATETIME() AS DATE)
            """,
            {},
        )
        self._db.commit()
        scope, me = self._scope(actor)
        return {"items": self._rows(
            f"""
            SELECT p.posting_no, q.requisition_no AS requisition, p.title, p.audience,
                   p.start_date AS application_start, p.close_date AS application_close, p.status,
                   (SELECT COUNT(*) FROM hr.recruitment_application a WHERE a.posting_id = p.id) AS applications,
                   p.id, p.requisition_id, p.description, q.recruiter_employee_id
            FROM hr.recruitment_posting p
            JOIN hr.recruitment_requisition q ON q.id = p.requisition_id
            WHERE p.is_active = 1
              AND (:status IS NULL OR p.status = :status)
              AND (:search IS NULL OR p.posting_no LIKE :search OR p.title LIKE :search)
              {self._req_scope('q')}
            ORDER BY p.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**self._page(filters), "scope": scope, "me": me or 0},
        )}

    def save_posting(self, actor: CurrentUser, body: dict[str, Any], posting_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.job_posting.manage")
        requisition = self._require("hr.recruitment_requisition", _int(body, "requisitionId"))
        if requisition["status"] != "Open" and posting_id is None:
            raise ApiError("Publish from an open requisition.")
        audience = _text(body, "audience", 20) or "Internal"
        if audience not in {"Internal", "External"}:
            raise ApiError("Choose Internal or External.")
        posting_status = _text(body, "status", 20) or ("Published" if body.get("publish", True) else "Draft")
        if posting_status not in {"Draft", "Published"}:
            raise ApiError("Choose Draft or Published.")
        recruiter = body.get("recruiterEmployeeId")
        if recruiter:
            self._exec(
                """
                UPDATE hr.recruitment_requisition
                SET recruiter_employee_id=:recruiter, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                {"recruiter": int(recruiter), "user_id": actor.id, "id": int(requisition["id"])},
            )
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
            "start_date": body.get("startDate") or body.get("openDate") or date.today().isoformat(),
            "close_date": body.get("closeDate"),
            "status": posting_status,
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
        self._need(actor, "hr.candidate.view", "hr.candidate.manage")
        scope, me = self._scope(actor)
        stages = {
            "new": ("Applied", "New", "New Application"),
            "screening": ("Under Screening", "Screening"),
            "shortlisted": ("Shortlisted",),
            "interview": ("Moved to Interview", "Interview", "Interview Scheduled"),
            "selected": ("Selected",),
            "offer": ("Offer", "Pre-Joining"),
            "hired": ("Joined", "Hired", "Onboarding"),
            "rejected": ("Rejected",),
        }
        stage = filters.get("status") if filters.get("status") in stages else None
        stage_sql = ""
        if stage:
            quoted = ", ".join(f"N'{item}'" for item in stages[stage])
            stage_sql = f" AND COALESCE(app.status, c.status) IN ({quoted})"
        params = {
            **self._page(filters),
            "scope": scope,
            "me": me or 0,
            "uid": actor.id,
            "requisition_id": filters.get("requisitionId"),
        }
        from_sql = """
            FROM hr.recruitment_candidate c
            OUTER APPLY (
                SELECT TOP 1 a.status, a.applied_on, q.job_title, q.id AS requisition_id, q.department_id
                FROM hr.recruitment_application a
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE a.candidate_id = c.id AND a.is_active = 1
                ORDER BY a.id DESC
            ) app
        """
        where = f"""
            WHERE c.is_active = 1
              AND (:search IS NULL OR c.full_name LIKE :search OR c.email LIKE :search OR c.mobile LIKE :search OR c.candidate_no LIKE :search)
              AND (:department_id IS NULL OR app.department_id = :department_id)
              AND (:requisition_id IS NULL OR app.requisition_id = :requisition_id)
              AND (:scope = 1 OR c.recruiter_employee_id = :me OR c.referral_employee_id = :me OR c.created_by_user_id = :uid
                   OR EXISTS (
                       SELECT 1 FROM hr.recruitment_application a
                       JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                       WHERE a.candidate_id = c.id AND (q.hiring_manager_employee_id = :me OR q.recruiter_employee_id = :me)
                   ))
              {stage_sql}
        """
        rows = self._hide(actor, self._rows(
            f"""
            SELECT c.id, c.candidate_no, c.full_name, c.email, c.total_experience, c.current_location,
                   COALESCE(app.status, c.status) AS status, COALESCE(app.applied_on, CAST(c.created_at AS DATE)) AS applied_on,
                   app.job_title
            {from_sql}
            {where}
            ORDER BY c.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            params,
        ))
        total = self._one(f"SELECT COUNT(*) AS total {from_sql} {where}", params)
        counts = self._one(
            f"""
            SELECT COUNT(*) AS all_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) IN (N'Applied', N'New', N'New Application') THEN 1 ELSE 0 END) AS new_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) IN (N'Under Screening', N'Screening') THEN 1 ELSE 0 END) AS screening_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) = N'Shortlisted' THEN 1 ELSE 0 END) AS shortlisted_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) IN (N'Moved to Interview', N'Interview', N'Interview Scheduled') THEN 1 ELSE 0 END) AS interview_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) = N'Selected' THEN 1 ELSE 0 END) AS selected_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) IN (N'Offer', N'Pre-Joining') THEN 1 ELSE 0 END) AS offer_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) IN (N'Joined', N'Hired', N'Onboarding') THEN 1 ELSE 0 END) AS hired_count,
              SUM(CASE WHEN COALESCE(app.status, c.status) = N'Rejected' THEN 1 ELSE 0 END) AS rejected_count
            {from_sql}
            {where.replace(stage_sql, "")}
            """,
            params,
        ) or {}
        return {"items": rows, "total": int((total or {}).get("total") or 0), "counts": counts}

    def save_candidate(self, actor: CurrentUser, body: dict[str, Any], candidate_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.candidate.manage")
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
        note = "Candidate saved."
        details = []
        if body.get("gender"):
            details.append(f"Gender: {body.get('gender')}")
        if body.get("maritalStatus"):
            details.append(f"Marital status: {body.get('maritalStatus')}")
        if str(body.get("remarks") or "").strip():
            details.append(str(body.get("remarks")).strip()[:500])
        if details:
            note = f"{note} {' '.join(details)}"
        self._activity("candidate", int(candidate_id), note[:500], actor)
        self._db.commit()
        return {"id": candidate_id}

    def candidate(self, actor: CurrentUser, candidate_id: int) -> dict[str, Any]:
        self._need(actor, "hr.candidate.view", "hr.candidate.manage")
        person = self._hide_one(actor, {_camel(key): _value(value) for key, value in self._require("hr.recruitment_candidate", candidate_id).items()})
        return {
            "candidate": person,
            "applications": self._rows(
                """
                SELECT a.*, q.job_title, q.requisition_no, q.department_id, q.branch_id, q.designation_id,
                       q.employment_type, q.hiring_manager_employee_id,
                       d.name AS department_name, b.name AS branch_name,
                       g.name AS designation_name,
                       LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS hiring_manager_name,
                       LTRIM(RTRIM(h.first_name + N' ' + ISNULL(h.last_name, N''))) AS hod_name,
                       hg.name AS hod_designation
                FROM hr.recruitment_application a
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                LEFT JOIN hr.department d ON d.id = q.department_id
                LEFT JOIN core.branch b ON b.id = q.branch_id
                LEFT JOIN hr.designation g ON g.id = q.designation_id
                LEFT JOIN core.employee m ON m.id = q.hiring_manager_employee_id
                LEFT JOIN core.employee h ON h.id = d.head_employee_id
                LEFT JOIN hr.designation hg ON hg.id = h.designation_id
                WHERE a.candidate_id=:id ORDER BY a.id DESC
                """,
                {"id": candidate_id},
            ),
            "documents": self._rows(
                """
                SELECT d.id, d.file_name, d.content_type, d.verification_status, d.remarks, d.created_at, t.name AS document_type
                FROM hr.recruitment_document d
                LEFT JOIN hr.recruitment_document_type t ON t.id = d.document_type_id
                WHERE d.candidate_id=:id AND ISNULL(d.storage_key, N'') <> N'checklist' ORDER BY d.id DESC
                """,
                {"id": candidate_id},
            ),
            "interviews": self._rows(
                """
                SELECT i.id, i.interview_no, i.application_id, i.round_id, i.interview_date, i.start_time, i.end_time,
                       i.mode, i.place_or_link, i.instructions, i.status, rd.name AS round_name, rd.sequence_no,
                       (
                         SELECT p.employee_id AS id,
                                LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS name,
                                g.name AS designation
                         FROM hr.recruitment_panel p
                         JOIN core.employee e ON e.id = p.employee_id
                         LEFT JOIN hr.designation g ON g.id = e.designation_id
                         WHERE p.interview_id = i.id
                         FOR JSON PATH
                       ) AS panel,
                       (
                         SELECT f.recommendation, f.strengths, f.improvements, f.comments, f.scores, f.submitted, f.submitted_at,
                                LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS interviewer_name
                         FROM hr.recruitment_feedback f
                         JOIN core.employee e ON e.id = f.interviewer_employee_id
                         WHERE f.interview_id = i.id AND f.submitted = 1
                         FOR JSON PATH
                       ) AS feedback
                FROM hr.recruitment_interview i
                JOIN hr.recruitment_application a ON a.id = i.application_id
                LEFT JOIN hr.recruitment_round rd ON rd.id = i.round_id
                WHERE a.candidate_id=:id
                ORDER BY ISNULL(rd.sequence_no, 99), i.interview_date
                """,
                {"id": candidate_id},
            ),
            "roundCards": self._round_cards(candidate_id),
            "selections": self._rows(
                """
                SELECT s.id, s.application_id, s.decision, s.remarks, s.created_at,
                       LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS decided_by,
                       g.name AS decided_by_designation,
                       hod.action AS hod_action, hod.decided_at AS hod_decided_at, hod.comments AS hod_comments,
                       LTRIM(RTRIM(he.first_name + N' ' + ISNULL(he.last_name, N''))) AS hod_decided_by
                FROM hr.recruitment_selection s
                JOIN hr.recruitment_application a ON a.id = s.application_id
                LEFT JOIN core.app_user u ON u.id = s.created_by_user_id
                LEFT JOIN core.employee e ON e.id = u.employee_id
                LEFT JOIN hr.designation g ON g.id = e.designation_id
                OUTER APPLY (
                    SELECT TOP 1 action, decided_at, comments, approver_employee_id
                    FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = s.id
                    ORDER BY id DESC
                ) hod
                LEFT JOIN core.employee he ON he.id = hod.approver_employee_id
                WHERE a.candidate_id = :id
                ORDER BY s.id DESC
                """,
                {"id": candidate_id},
            ),
            "offers": self._hide(actor, self._rows(
                """
                SELECT o.id, o.offer_no, o.status, o.approval_level, o.annual_ctc, o.joining_date, o.valid_until, o.version_no,
                       o.designation_id, o.employment_type, o.notice_days, o.reporting_manager_employee_id, o.terms, o.job_title,
                       (
                         SELECT TOP 1 LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N'')))
                         FROM hr.recruitment_decision d
                         JOIN core.employee e ON e.id = d.approver_employee_id
                         WHERE d.entity_type = N'offer' AND d.entity_id = o.id AND d.action = N'Pending'
                         ORDER BY d.id DESC
                       ) AS pending_approver,
                       (
                         SELECT TOP 1 d.level_no
                         FROM hr.recruitment_decision d
                         WHERE d.entity_type = N'offer' AND d.entity_id = o.id AND d.action = N'Pending'
                         ORDER BY d.id DESC
                       ) AS pending_level,
                       (
                         SELECT TOP 1 d.comments
                         FROM hr.recruitment_decision d
                         WHERE d.entity_type = N'offer' AND d.entity_id = o.id AND d.action IN (N'Rejected', N'Sent Back')
                         ORDER BY d.id DESC
                       ) AS rejection_reason
                FROM hr.recruitment_offer o
                JOIN hr.recruitment_application a ON a.id = o.application_id
                WHERE a.candidate_id=:id ORDER BY o.id DESC
                """,
                {"id": candidate_id},
            )),
            "screening": self._one(
                """
                SELECT TOP 1 s.qualification_match, s.experience_match, s.technical_match, s.location_fit, s.notice_fit,
                       s.notes, s.decision, s.rejection_reason, s.created_at,
                       COALESCE(
                         NULLIF(LTRIM(RTRIM(owner.first_name + N' ' + ISNULL(owner.last_name, N''))), N''),
                         NULLIF(LTRIM(RTRIM(author.first_name + N' ' + ISNULL(author.last_name, N''))), N'')
                       ) AS screened_by
                FROM hr.recruitment_screening s
                JOIN hr.recruitment_application a ON a.id = s.application_id
                LEFT JOIN core.employee owner ON owner.id = s.owner_employee_id
                LEFT JOIN core.app_user u ON u.id = s.created_by_user_id
                LEFT JOIN core.employee author ON author.id = u.employee_id
                WHERE a.candidate_id = :id
                ORDER BY s.id DESC
                """,
                {"id": candidate_id},
            ),
            "activity": self._rows(
                """
                SELECT message, created_at FROM hr.recruitment_activity
                WHERE (entity_type = N'candidate' AND entity_id = :id)
                   OR (entity_type = N'application' AND entity_id IN (SELECT id FROM hr.recruitment_application WHERE candidate_id = :id))
                ORDER BY id DESC
                """,
                {"id": candidate_id},
            ),
        }

    def apply(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.candidate.manage", "hr.candidate.screen.manage")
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
        self._need(actor, "hr.candidate.manage", "hr.background.manage")
        self._require("hr.recruitment_candidate", candidate_id)
        if not raw or len(raw) > _MAX_FILE:
            raise ApiError("The file must be 8 MB or smaller.")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[:80] or "document"
        key = f"{candidate_id}/{uuid.uuid4().hex}_{safe}"
        path = _ROOT / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        existing = self._one(
            """
            SELECT d.id
            FROM hr.recruitment_document d
            JOIN hr.recruitment_document_type t ON t.id = d.document_type_id
            WHERE d.candidate_id=:candidate_id AND d.document_type_id=:document_type_id AND t.code LIKE N'BGV-%'
            """,
            {"candidate_id": candidate_id, "document_type_id": document_type_id or 0},
        ) if document_type_id else None
        if existing:
            self._exec(
                """
                UPDATE hr.recruitment_document
                SET file_name=:file_name, content_type=:content_type, storage_key=:storage_key,
                    verification_status=N'Pending', remarks=NULL, verified_by_user_id=NULL, verified_at=NULL
                WHERE id=:id
                """,
                {
                    "id": existing["id"],
                    "file_name": safe,
                    "content_type": content_type or "application/octet-stream",
                    "storage_key": key,
                },
            )
            self._activity("candidate", candidate_id, f"Document uploaded: {safe}. Verification is still pending.", actor)
            self._db.commit()
            return {"id": existing["id"], "verificationStatus": "Pending"}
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
        self._need(actor, "hr.candidate.view", "hr.candidate.manage", "hr.background.view", "hr.background.manage")
        row = self._one("SELECT * FROM hr.recruitment_document WHERE id=:id", {"id": document_id})
        if row is None:
            raise NotFound("Document not found.")
        if row.get("storageKey") == "checklist":
            raise NotFound("No document has been uploaded for this check.")
        path = _ROOT / row["storageKey"]
        if not path.is_file():
            raise NotFound("The file is no longer on this server.")
        return path, row["fileName"], row["contentType"]

    def verify_document(self, actor: CurrentUser, document_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.background.manage")
        status = body.get("verificationStatus")
        if status == "Failed":
            status = "Rejected"
        if status not in {"Verified", "Rejected", "Pending"}:
            raise ApiError("Verification status must be Pending, Verified or Failed.")
        if status == "Rejected" and not str(body.get("remarks") or "").strip():
            raise ApiError("Record why the document was rejected.")
        verified_on = str(body.get("verifiedOn") or "").strip()[:10]
        if verified_on and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", verified_on):
            raise ApiError("Enter a valid verification date.")
        self._exec(
            """
            UPDATE hr.recruitment_document
            SET verification_status=:status, remarks=:remarks,
                verified_by_user_id=CASE WHEN :status = N'Pending' THEN NULL ELSE :user_id END,
                verified_at=CASE
                  WHEN :status = N'Pending' THEN NULL
                  WHEN :verified_on IS NULL THEN SYSUTCDATETIME()
                  ELSE CONVERT(datetime2, :verified_on)
                END
            WHERE id=:id
            """,
            {
                "id": document_id,
                "status": status,
                "remarks": body.get("remarks"),
                "user_id": actor.id,
                "verified_on": verified_on or None,
            },
        )
        document = self._one("SELECT candidate_id, file_name FROM hr.recruitment_document WHERE id=:id", {"id": document_id})
        if document:
            self._activity("candidate", int(document["candidateId"]), f"{document['fileName']} marked {status}.", actor)
        self._db.commit()
        return {"id": document_id, "verificationStatus": status}

    def screen(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.candidate.screen.manage")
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
        stage = str(application.get("status") or "")
        if stage not in {"Applied", "New", "New Application", "Under Screening", "Screening"}:
            raise ApiError("Screening can be changed only while the candidate is still in screening.")
        if self._one("SELECT TOP 1 id FROM hr.recruitment_screening WHERE application_id = :id", {"id": application["id"]}):
            raise ApiError("Screening is already recorded and cannot be changed.")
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
        self._need(actor, "hr.candidate.screen.view", "hr.candidate.screen.manage")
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
        self._need(actor, "hr.interview.view", "hr.interview.manage", "hr.interview.feedback")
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

    def _ordered_rounds(self) -> list[dict[str, Any]]:
        self._exec(
            """
            UPDATE hr.recruitment_round
            SET sequence_no = CASE code
                    WHEN N'TECH' THEN 1 WHEN N'HR' THEN 2 WHEN N'FUNC' THEN 3
                    WHEN N'MGR' THEN 4 WHEN N'FINAL' THEN 5 ELSE sequence_no END,
                name = CASE code WHEN N'TECH' THEN N'Technical Interview' WHEN N'HR' THEN N'HR Interview' ELSE name END
            WHERE code IN (N'TECH', N'HR', N'FUNC', N'MGR', N'FINAL')
            """,
            {},
        )
        self._db.commit()
        return self._rows("SELECT id, code, name, sequence_no FROM hr.recruitment_round WHERE is_active = 1 ORDER BY sequence_no, id")

    def _round_cards(self, candidate_id: int) -> list[dict[str, Any]]:
        rounds = [row for row in self._ordered_rounds() if row.get("code") in {"TECH", "HR"}]
        interviews = self._rows(
            """
            SELECT i.id, i.interview_no, i.application_id, i.round_id, i.interview_date, i.start_time, i.end_time,
                   i.mode, i.place_or_link, i.instructions, i.status, rd.code AS round_code,
                   (
                     SELECT p.employee_id AS id,
                            LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS name,
                            g.name AS designation
                     FROM hr.recruitment_panel p
                     JOIN core.employee e ON e.id = p.employee_id
                     LEFT JOIN hr.designation g ON g.id = e.designation_id
                     WHERE p.interview_id = i.id
                     FOR JSON PATH
                   ) AS panel
            FROM hr.recruitment_interview i
            JOIN hr.recruitment_application a ON a.id = i.application_id
            LEFT JOIN hr.recruitment_round rd ON rd.id = i.round_id
            WHERE a.candidate_id = :id
            ORDER BY i.id
            """,
            {"id": candidate_id},
        )
        feedback_rows = self._rows(
            """
            SELECT i.id AS interview_id, i.round_id, f.recommendation, f.submitted
            FROM hr.recruitment_feedback f
            JOIN hr.recruitment_interview i ON i.id = f.interview_id
            JOIN hr.recruitment_application a ON a.id = i.application_id
            WHERE a.candidate_id = :id AND f.submitted = 1
            ORDER BY f.id
            """,
            {"id": candidate_id},
        )
        cards = []
        previous_advanced = True
        for index, round_row in enumerate(rounds):
            own = [item for item in interviews if item.get("roundId") == round_row["id"]]
            active = next((item for item in reversed(own) if item.get("status") != "Cancelled"), None)
            if active is None and round_row.get("code") == "TECH":
                orphan = next((item for item in reversed(interviews) if not item.get("roundId") and item.get("status") != "Cancelled"), None)
                if orphan:
                    self._exec(
                        "UPDATE hr.recruitment_interview SET round_id=:round_id, updated_at=SYSUTCDATETIME() WHERE id=:id AND round_id IS NULL",
                        {"round_id": round_row["id"], "id": orphan["id"]},
                    )
                    self._db.commit()
                    orphan["roundId"] = round_row["id"]
                    active = orphan
            notes = [item for item in feedback_rows if active and item.get("interviewId") == active["id"]]
            decision = str(notes[-1]["recommendation"]) if notes else ""
            has_feedback = bool(notes)
            raw = str(active["status"]) if active else ""
            if active is None:
                label = "Not Scheduled" if previous_advanced else "Pending"
            elif raw in {"Scheduled", "Rescheduled"}:
                label = "Scheduled"
            elif raw == "In Progress":
                label = "In Progress"
            elif raw == "Completed" and not has_feedback:
                label = "Completed – Feedback Pending"
            elif raw == "Completed" and decision in {"", "Pending"}:
                label = "Feedback Submitted"
            elif decision == "Next Round":
                label = "Selected for HR Round"
            elif decision == "Selected":
                label = "Selected"
            elif decision == "Rejected":
                label = "Rejected"
            elif decision == "Hold":
                label = "On Hold"
            else:
                label = raw or "Pending"
            cards.append({
                "roundId": round_row["id"],
                "code": round_row["code"],
                "roundNo": index + 1,
                "title": f"{round_row['name']} – Round {index + 1}",
                "workflowStatus": label,
                "canSchedule": active is None and previous_advanced,
                "interviewId": active["id"] if active else None,
                "interviewNo": active["interviewNo"] if active else None,
                "interviewDate": active["interviewDate"] if active else None,
                "startTime": active["startTime"] if active else None,
                "endTime": active["endTime"] if active else None,
                "mode": active["mode"] if active else None,
                "placeOrLink": active["placeOrLink"] if active else None,
                "instructions": active["instructions"] if active else None,
                "panel": active.get("panel") if active else None,
                "rawStatus": raw or None,
            })
            previous_advanced = decision == "Next Round"
        return cards

    def _guard_round(self, application_id: int, round_id: int, interview_id: int | None) -> None:
        current = self._one(
            "SELECT id, code, name, sequence_no FROM hr.recruitment_round WHERE id = :id",
            {"id": round_id},
        )
        if current is None:
            raise ApiError("Choose an interview round.")
        duplicate = self._one(
            """
            SELECT id FROM hr.recruitment_interview
            WHERE application_id = :application_id AND round_id = :round_id AND status <> N'Cancelled'
              AND (:interview_id IS NULL OR id <> :interview_id)
            """,
            {"application_id": application_id, "round_id": round_id, "interview_id": interview_id},
        )
        if duplicate:
            raise ApiError("This round is already scheduled for the application.")
        previous = self._one(
            """
            SELECT TOP 1 f.recommendation
            FROM hr.recruitment_round r
            LEFT JOIN hr.recruitment_interview i ON i.round_id = r.id AND i.application_id = :application_id AND i.status <> N'Cancelled'
            LEFT JOIN hr.recruitment_feedback f ON f.interview_id = i.id AND f.submitted = 1
            WHERE r.sequence_no < :sequence_no AND r.code IN (N'TECH', N'HR') AND r.is_active = 1
            ORDER BY r.sequence_no DESC, f.id DESC
            """,
            {"application_id": application_id, "sequence_no": current["sequenceNo"]},
        )
        if previous is None:
            return
        recommendation = str(previous.get("recommendation") or "")
        if recommendation == "Rejected":
            raise ApiError("The workflow stopped because the previous round was rejected.")
        if recommendation == "Hold":
            raise ApiError("The previous round is on hold.")
        if recommendation != "Next Round":
            raise ApiError("HR Interview can be scheduled only after Technical Interview is selected for the HR round.")

    def save_interview(self, actor: CurrentUser, body: dict[str, Any], interview_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.interview.manage")
        application = self._require("hr.recruitment_application", _int(body, "applicationId"))
        interviewers = [int(item) for item in body.get("interviewerIds") or []]
        if not interviewers:
            raise ApiError("Assign at least one interviewer.")
        round_id = body.get("roundId")
        if not round_id:
            raise ApiError("Choose an interview round.")
        self._guard_round(int(application["id"]), int(round_id), interview_id)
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
        self._need(actor, "hr.interview.manage", "hr.recruitment.cancel" if status == "Cancelled" else "hr.interview.manage")
        if status not in {"In Progress", "Completed", "Cancelled"}:
            raise ApiError("Mark the interview in progress, completed or cancelled.")
        interview = self._require("hr.recruitment_interview", interview_id)
        current = str(interview.get("status") or interview.get("Status") or "").strip()
        if status == "In Progress" and current not in {"Scheduled", "Rescheduled"}:
            raise ApiError("Only a scheduled interview can be marked in progress.")
        if status == "Completed" and current != "In Progress":
            raise ApiError("Mark the interview in progress before completing it.")
        if status == "Cancelled" and current not in {"Scheduled", "Rescheduled", "In Progress"}:
            raise ApiError("This interview can no longer be cancelled.")
        if status == "Cancelled" and not str(body.get("comments") or "").strip():
            raise ApiError("Record why the interview was cancelled.")
        if status == "In Progress":
            other = self._one(
                """
                SELECT id FROM hr.recruitment_interview
                WHERE application_id = :application_id AND id <> :id AND status = N'In Progress'
                """,
                {"application_id": interview["application_id"], "id": interview_id},
            )
            if other:
                raise ApiError("Only one interview round can be in progress.")
        self._exec(
            "UPDATE hr.recruitment_interview SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": interview_id, "status": status, "user_id": actor.id},
        )
        self._activity("interview", interview_id, f"Interview {status}. {body.get('comments') or ''}".strip(), actor)
        self._db.commit()
        return {"id": interview_id, "status": status}

    def record_round_decision(self, actor: CurrentUser, interview_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.interview.manage")
        interview = self._require("hr.recruitment_interview", interview_id)
        if interview["status"] != "Completed":
            raise ApiError("Complete the interview and submit feedback before recording a decision.")
        feedback = self._one(
            """
            SELECT TOP 1 id, recommendation FROM hr.recruitment_feedback
            WHERE interview_id = :id AND submitted = 1 ORDER BY id DESC
            """,
            {"id": interview_id},
        )
        if feedback is None or str(feedback.get("recommendation") or "") != "Pending":
            raise ApiError("Submit feedback before recording the round decision.")
        round_row = self._one("SELECT code FROM hr.recruitment_round WHERE id = :id", {"id": interview["round_id"]})
        code = str((round_row or {}).get("code") or "")
        decision = _text(body, "decision", 20)
        allowed = {"Next Round", "Rejected", "Hold"} if code == "TECH" else {"Selected", "Rejected", "Hold"}
        if decision not in allowed:
            raise ApiError("Choose a decision allowed for this round.")
        self._exec(
            "UPDATE hr.recruitment_feedback SET recommendation = :decision WHERE id = :id",
            {"decision": decision, "id": feedback["id"]},
        )
        if decision == "Rejected":
            application_status = "Rejected"
        elif decision == "Hold":
            application_status = "On Hold"
        else:
            application_status = None
        if application_status:
            self._exec(
                "UPDATE hr.recruitment_application SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"status": application_status, "user_id": actor.id, "id": interview["application_id"]},
            )
        self._activity("interview", interview_id, f"Round decision: {decision}.", actor)
        self._db.commit()
        return {"id": interview_id, "decision": decision}

    def save_feedback(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.interview.feedback", "hr.interview.manage")
        if actor.employee_id is None:
            raise Forbidden("Link this login to an employee before submitting feedback.")
        interview_id = _int(body, "interviewId")
        panel = self._one(
            "SELECT id FROM hr.recruitment_panel WHERE interview_id=:interview_id AND employee_id=:employee_id",
            {"interview_id": interview_id, "employee_id": actor.employee_id},
        )
        hr_admin = actor.can("hr.interview.manage")
        if panel is None and not hr_admin:
            raise Forbidden("Only an assigned interviewer or HR Admin can submit this feedback.")
        existing = self._one(
            "SELECT id, submitted FROM hr.recruitment_feedback WHERE interview_id=:interview_id AND interviewer_employee_id=:employee_id",
            {"interview_id": interview_id, "employee_id": actor.employee_id},
        )
        if existing and existing["submitted"]:
            raise ApiError("Submitted feedback cannot be edited.")
        interview = self._require("hr.recruitment_interview", interview_id)
        if interview["status"] != "Completed":
            raise ApiError("Complete the interview before submitting feedback.")
        recommendation = _text(body, "recommendation", 20) or "Pending"
        if recommendation not in {"Selected", "Rejected", "Hold", "Next Round", "Pending"}:
            raise ApiError("Recommendation must be Selected, Rejected, Hold, Next Round or Pending.")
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
        self._need(actor, "hr.interview.view", "hr.interview.manage", "hr.interview.feedback")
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
        self._need(actor, "hr.selection.manage")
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
        status = {"Selected": "Pending Selection", "Rejected": "Rejected", "Hold": "On Hold"}[decision]
        self._exec("UPDATE hr.recruitment_application SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id", {"id": application["id"], "status": status, "user_id": actor.id})
        if decision == "Selected":
            self._notify("approval_pending", "application", int(application["id"]), "A selection is waiting for the head of department.", [])
        self._activity("application", int(application["id"]), f"Selection submitted: {decision}.", actor)
        self._db.commit()
        return {"id": selection_id, "status": status}

    def begin_offer(self, actor: CurrentUser, application_id: int) -> dict[str, Any]:
        self._need(actor, "hr.offer.manage")
        application = self._require("hr.recruitment_application", application_id)
        approved = self._one(
            """
            SELECT TOP 1 s.id AS selection_id
            FROM hr.recruitment_decision d
            JOIN hr.recruitment_selection s ON s.id = d.entity_id
            WHERE d.entity_type = N'selection' AND d.action = N'Approved' AND s.application_id = :id
            ORDER BY d.id DESC
            """,
            {"id": application_id},
        )
        if approved is None:
            raise ApiError("The head of department must approve the selection before an offer.")
        existing = self._one(
            "SELECT TOP 1 id FROM hr.recruitment_offer WHERE application_id = :id AND is_active = 1 ORDER BY id DESC",
            {"id": application_id},
        )
        if str(application.get("status") or "") != "Offer":
            self._exec(
                "UPDATE hr.recruitment_application SET status=N'Offer', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": application_id, "user_id": actor.id},
            )
            self._activity("application", application_id, "Moved to offer after head of department approval.", actor)
            self._db.commit()
        return {
            "applicationId": application_id,
            "candidateId": int(application["candidate_id"]),
            "requisitionId": int(application["requisition_id"]),
            "selectionId": int(approved["selectionId"]),
            "offerId": int(existing["id"]) if existing else None,
        }

    def offer_approvals(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.offer.view", "hr.offer.manage", "hr.recruitment.approve", "hr.recruitment.reject")
        scope, me = self._scope(actor)
        me = me or 0
        queue = filters.get("status") if filters.get("status") in {"pending", "approved", "rejected", "all"} else "pending"
        mine = 1 if int(filters.get("mine") or 0) == 1 else 0
        page = self._page(filters)
        query = {
            "scope": scope,
            "me": me,
            "queue": queue,
            "mine": mine,
            "department_id": page["department_id"],
            "branch_id": page["branch_id"],
            "designation_id": filters.get("designationId") or None,
            "search": page["search"],
            "offset": page["offset"],
            "limit": page["limit"],
        }
        visible = """
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = o.department_id
            LEFT JOIN core.branch b ON b.id = o.branch_id
            LEFT JOIN hr.designation g ON g.id = o.designation_id
            WHERE o.is_active = 1
              AND (
                :scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me
                OR EXISTS (
                  SELECT 1 FROM hr.recruitment_decision dec
                  WHERE dec.entity_type = N'offer' AND dec.entity_id = o.id AND dec.approver_employee_id = :me
                )
              )
        """
        params = {"scope": scope, "me": me}
        counts = self._one(
            f"""
            SELECT
              SUM(CASE WHEN o.status = N'Pending Approval' THEN 1 ELSE 0 END) AS pending,
              SUM(CASE WHEN o.status = N'Pending Approval' AND mine_step.id IS NOT NULL THEN 1 ELSE 0 END) AS mine,
              SUM(CASE WHEN o.status IN (N'Approved', N'Sent', N'Released', N'Accepted') THEN 1 ELSE 0 END) AS approved,
              SUM(CASE WHEN o.status IN (N'Rejected', N'Sent Back') THEN 1 ELSE 0 END) AS rejected,
              SUM(CASE WHEN o.status = N'On Hold' THEN 1 ELSE 0 END) AS hold
            {visible.replace("WHERE o.is_active = 1", """OUTER APPLY (
                SELECT TOP 1 dec.id
                FROM hr.recruitment_decision dec
                WHERE dec.entity_type = N'offer' AND dec.entity_id = o.id AND dec.action = N'Pending' AND dec.approver_employee_id = :me
              ) mine_step
              WHERE o.is_active = 1""")}
            """,
            params,
        ) or {}
        listed = self._hide(actor, self._rows(
            f"""
            SELECT o.id, o.offer_no, o.status, o.approval_level, o.annual_ctc, o.joining_date, o.updated_at,
                   c.full_name, c.email, q.job_title, d.name AS department_name, b.name AS branch_name, g.name AS designation_name,
                   (
                     SELECT COUNT(DISTINCT r.level_no)
                     FROM hr.recruitment_approval_rule r
                     WHERE r.kind = N'offer' AND r.is_active = 1
                       AND (r.department_id IS NULL OR r.department_id = o.department_id)
                       AND (r.salary_min IS NULL OR o.annual_ctc IS NULL OR o.annual_ctc >= r.salary_min)
                       AND (r.salary_max IS NULL OR o.annual_ctc IS NULL OR o.annual_ctc <= r.salary_max)
                   ) AS level_count,
                   (
                     SELECT TOP 1 act.created_at FROM hr.recruitment_activity act
                     WHERE act.entity_type = N'offer' AND act.entity_id = o.id AND act.message LIKE N'Submitted for approval%'
                     ORDER BY act.id DESC
                   ) AS submitted_at
            {visible}
              AND (
                (:queue = N'pending' AND o.status = N'Pending Approval')
                OR (:queue = N'approved' AND o.status IN (N'Approved', N'Sent', N'Released', N'Accepted'))
                OR (:queue = N'rejected' AND o.status IN (N'Rejected', N'Sent Back'))
                OR (:queue = N'all' AND o.status IN (N'Pending Approval', N'On Hold', N'Approved', N'Sent', N'Released', N'Accepted', N'Rejected', N'Sent Back'))
              )
              AND (:mine = 0 OR EXISTS (
                    SELECT 1 FROM hr.recruitment_decision dec
                    WHERE dec.entity_type = N'offer' AND dec.entity_id = o.id AND dec.action = N'Pending' AND dec.approver_employee_id = :me
                  ))
              AND (:department_id IS NULL OR o.department_id = :department_id)
              AND (:branch_id IS NULL OR o.branch_id = :branch_id)
              AND (:designation_id IS NULL OR o.designation_id = :designation_id)
              AND (:search IS NULL OR o.offer_no LIKE :search OR c.full_name LIKE :search)
            ORDER BY o.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            query,
        ))
        total = self._one(
            f"""
            SELECT COUNT(*) AS total
            {visible}
              AND (
                (:queue = N'pending' AND o.status = N'Pending Approval')
                OR (:queue = N'approved' AND o.status IN (N'Approved', N'Sent', N'Released', N'Accepted'))
                OR (:queue = N'rejected' AND o.status IN (N'Rejected', N'Sent Back'))
                OR (:queue = N'all' AND o.status IN (N'Pending Approval', N'On Hold', N'Approved', N'Sent', N'Released', N'Accepted', N'Rejected', N'Sent Back'))
              )
              AND (:mine = 0 OR EXISTS (
                    SELECT 1 FROM hr.recruitment_decision dec
                    WHERE dec.entity_type = N'offer' AND dec.entity_id = o.id AND dec.action = N'Pending' AND dec.approver_employee_id = :me
                  ))
              AND (:department_id IS NULL OR o.department_id = :department_id)
              AND (:branch_id IS NULL OR o.branch_id = :branch_id)
              AND (:designation_id IS NULL OR o.designation_id = :designation_id)
              AND (:search IS NULL OR o.offer_no LIKE :search OR c.full_name LIKE :search)
            """,
            query,
        ) or {}
        pending = int(counts.get("pending") or 0)
        approved = int(counts.get("approved") or 0)
        rejected = int(counts.get("rejected") or 0)
        return {
            "items": listed,
            "total": int(total.get("total") or 0),
            "counts": {
                "pending": pending,
                "mine": int(counts.get("mine") or 0),
                "approved": approved,
                "rejected": rejected,
                "all": pending + approved + rejected + int(counts.get("hold") or 0),
            },
        }

    def offer_approval(self, actor: CurrentUser, offer_id: int) -> dict[str, Any]:
        self._need(actor, "hr.offer.view", "hr.offer.manage", "hr.recruitment.approve", "hr.recruitment.reject")
        scope, me = self._scope(actor)
        row = self._one(
            """
            SELECT o.id, o.offer_no, o.status, o.approval_level, o.annual_ctc, o.joining_date, o.valid_until,
                   o.employment_type, o.notice_days, o.terms, o.job_title, o.department_id, o.branch_id,
                   c.full_name, c.email, c.mobile, c.total_experience, c.qualification,
                   d.name AS department_name, b.name AS branch_name, g.name AS designation_name,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS reporting_to,
                   (
                     SELECT COUNT(DISTINCT r.level_no)
                     FROM hr.recruitment_approval_rule r
                     WHERE r.kind = N'offer' AND r.is_active = 1
                       AND (r.department_id IS NULL OR r.department_id = o.department_id)
                       AND (r.salary_min IS NULL OR o.annual_ctc IS NULL OR o.annual_ctc >= r.salary_min)
                       AND (r.salary_max IS NULL OR o.annual_ctc IS NULL OR o.annual_ctc <= r.salary_max)
                   ) AS level_count,
                   (
                     SELECT TOP 1 act.created_at FROM hr.recruitment_activity act
                     WHERE act.entity_type = N'offer' AND act.entity_id = o.id AND act.message LIKE N'Submitted for approval%'
                     ORDER BY act.id DESC
                   ) AS submitted_at,
                   pend.approver_employee_id AS pending_approver_id
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = o.department_id
            LEFT JOIN core.branch b ON b.id = o.branch_id
            LEFT JOIN hr.designation g ON g.id = o.designation_id
            LEFT JOIN core.employee m ON m.id = o.reporting_manager_employee_id
            OUTER APPLY (
              SELECT TOP 1 approver_employee_id FROM hr.recruitment_decision
              WHERE entity_type = N'offer' AND entity_id = o.id AND action = N'Pending'
              ORDER BY id DESC
            ) pend
            WHERE o.id = :id AND o.is_active = 1
              AND (
                :scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me
                OR EXISTS (
                  SELECT 1 FROM hr.recruitment_decision dec
                  WHERE dec.entity_type = N'offer' AND dec.entity_id = o.id AND dec.approver_employee_id = :me
                )
              )
            """,
            {"id": offer_id, "scope": scope, "me": me or 0},
        )
        if row is None:
            raise NotFound("Offer not found.")
        history = self._rows(
            """
            SELECT d.level_no, d.action, d.comments, d.decided_at,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS approver_name
            FROM hr.recruitment_decision d
            LEFT JOIN core.employee e ON e.id = d.approver_employee_id
            WHERE d.entity_type = N'offer' AND d.entity_id = :id
            ORDER BY d.id
            """,
            {"id": offer_id},
        )
        pending_id = row.get("pendingApproverId")
        is_approver = (
            row.get("status") == "Pending Approval"
            and pending_id is not None
            and actor.employee_id is not None
            and int(pending_id) == int(actor.employee_id)
        )
        offer = self._hide_one(actor, row)
        offer.pop("pendingApproverId", None)
        return {
            "offer": offer,
            "history": history,
            "canApprove": is_approver and actor.can("hr.recruitment.approve"),
            "canReject": is_approver and actor.can("hr.recruitment.reject"),
        }

    def offers(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.offer.view", "hr.offer.manage", "hr.recruitment.approve")
        scope, me = self._scope(actor)
        groups = {
            "sent": "o.status IN (N'Sent', N'Released')",
            "accepted": "o.status = N'Accepted'",
            "declined": "o.status = N'Declined'",
            "awaiting": "o.status IN (N'Sent', N'Released') AND (o.valid_until IS NULL OR o.valid_until >= CAST(SYSUTCDATETIME() AS DATE))",
            "expired": "o.status = N'Expired' OR (o.status IN (N'Sent', N'Released') AND o.valid_until < CAST(SYSUTCDATETIME() AS DATE))",
            "expiring": "o.status IN (N'Sent', N'Released') AND o.valid_until >= CAST(SYSUTCDATETIME() AS DATE) AND o.valid_until < DATEADD(day, 7, CAST(SYSUTCDATETIME() AS DATE))",
        }
        chosen = groups.get(str(filters.get("status") or ""))
        stage_sql = f" AND ({chosen})" if chosen else ""
        params = {
            "search": f"%{filters['search'].strip()}%" if filters.get("search") else None,
            "department_id": filters.get("departmentId") or None,
            "requisition_id": filters.get("requisitionId") or None,
            "scope": scope,
            "me": me or 0,
        }
        page = self._page(filters)
        from_sql = """
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = o.department_id
        """
        where = f"""
            WHERE o.is_active = 1
              AND (:search IS NULL OR o.offer_no LIKE :search OR c.full_name LIKE :search OR q.job_title LIKE :search)
              AND (:department_id IS NULL OR o.department_id = :department_id)
              AND (:requisition_id IS NULL OR q.id = :requisition_id)
              AND (
                :scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me
                OR EXISTS (SELECT 1 FROM hr.recruitment_decision dcs WHERE dcs.entity_type=N'offer' AND dcs.entity_id=o.id AND dcs.approver_employee_id=:me AND dcs.action=N'Pending')
              )
              {stage_sql}
        """
        rows = self._rows(
            f"""
            SELECT o.id, o.offer_no, o.status, o.joining_date, o.valid_until, o.notice_days, o.employment_type,
                   o.created_at, o.updated_at,
                   CASE WHEN o.status IN (N'Sent', N'Released', N'Accepted', N'Declined', N'Negotiation', N'Expired', N'Withdrawn')
                        THEN COALESCE(o.updated_at, o.created_at) END AS sent_on,
                   CASE WHEN o.status IN (N'Accepted', N'Declined', N'Negotiation', N'Expired', N'Withdrawn')
                        THEN o.updated_at END AS response_on,
                   c.id AS candidate_id, c.full_name, c.email,
                   q.id AS requisition_id, q.job_title, d.name AS department_name
            {from_sql}
            {where}
            ORDER BY o.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**params, "offset": page["offset"], "limit": page["limit"]},
        )
        total = self._one(f"SELECT COUNT(*) AS total {from_sql} {where}", params)
        counts = self._one(
            f"""
            SELECT
              COUNT(*) AS all_count,
              SUM(CASE WHEN o.status IN (N'Sent', N'Released', N'Accepted', N'Declined', N'Negotiation', N'Expired', N'Withdrawn') THEN 1 ELSE 0 END) AS issued_count,
              SUM(CASE WHEN o.status IN (N'Sent', N'Released') THEN 1 ELSE 0 END) AS sent_count,
              SUM(CASE WHEN o.status = N'Accepted' THEN 1 ELSE 0 END) AS accepted_count,
              SUM(CASE WHEN o.status = N'Declined' THEN 1 ELSE 0 END) AS declined_count,
              SUM(CASE WHEN o.status IN (N'Sent', N'Released') AND (o.valid_until IS NULL OR o.valid_until >= CAST(SYSUTCDATETIME() AS DATE)) THEN 1 ELSE 0 END) AS awaiting_count,
              SUM(CASE WHEN o.status = N'Expired' OR (o.status IN (N'Sent', N'Released') AND o.valid_until < CAST(SYSUTCDATETIME() AS DATE)) THEN 1 ELSE 0 END) AS expired_count,
              SUM(CASE WHEN o.status IN (N'Sent', N'Released') AND o.valid_until >= CAST(SYSUTCDATETIME() AS DATE) AND o.valid_until < DATEADD(day, 7, CAST(SYSUTCDATETIME() AS DATE)) THEN 1 ELSE 0 END) AS expiring_count
            {from_sql}
            {where.replace(stage_sql, "")}
            """,
            params,
        ) or {}
        openings = self._rows(
            f"""
            SELECT DISTINCT q.id, q.job_title AS name
            {from_sql}
            {where.replace(stage_sql, "")}
            ORDER BY name
            """,
            params,
        )
        return {"items": rows, "total": int((total or {}).get("total") or 0), "counts": counts, "openings": openings}

    def save_offer(self, actor: CurrentUser, body: dict[str, Any], offer_id: int | None) -> dict[str, Any]:
        self._need(actor, "hr.offer.manage")
        self._salary_write(actor, body)
        application = self._require("hr.recruitment_application", _int(body, "applicationId"))
        if offer_id is None:
            approved = self._one(
                """
                SELECT d.id
                FROM hr.recruitment_decision d
                JOIN hr.recruitment_selection s ON s.id = d.entity_id
                WHERE d.entity_type = N'selection' AND d.action = N'Approved' AND s.application_id = :application_id
                """,
                {"application_id": application["id"]},
            )
            if approved is None:
                raise ApiError("Create an offer only after the head of department approves the selection.")
            existing = self._one(
                "SELECT id FROM hr.recruitment_offer WHERE application_id = :id AND is_active = 1",
                {"id": application["id"]},
            )
            if existing:
                raise ApiError("An offer already exists for this application.")
        requisition = self._require("hr.recruitment_requisition", int(application["requisition_id"]))
        values = self._offer_values(body, application, requisition, actor)
        if offer_id:
            current = self._require("hr.recruitment_offer", offer_id)
            if current["status"] not in {"Draft", "Sent Back", "Rejected", "Negotiation"}:
                raise ApiError("This offer is with an approver, or has already been approved, and can no longer be edited.")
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
        self._need(actor, "hr.offer.manage", "hr.recruitment.submit")
        row = self._require("hr.recruitment_offer", offer_id)
        if row["status"] not in {"Draft", "Sent Back", "Rejected", "Negotiation"}:
            raise ApiError("Submit an offer only while it is a draft, sent back, or rejected.")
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
        self._need(actor, "hr.offer.manage")
        row = self._require("hr.recruitment_offer", offer_id)
        if row["status"] != "Approved":
            raise ApiError("Send the offer only after every approval level has approved it.")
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
        self._need(actor, "hr.offer.manage")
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
            existing = self._one(
                "SELECT TOP 1 id FROM hr.recruitment_prejoining WHERE offer_id=:offer_id",
                {"offer_id": offer_id},
            )
            if existing is None:
                prejoining_id = self._insert(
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
                self._activity("prejoining", prejoining_id, "Background verification started.", actor)
                self._activity("prejoining", prejoining_id, "BGV|Pending||", actor)
            self._exec(
                "UPDATE hr.recruitment_application SET status=N'Pre-Joining', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": row["application_id"], "user_id": actor.id},
            )
        self._notify("offer_decided", "offer", offer_id, f"Offer {row['offer_no']} is {status}.", [])
        self._activity("offer", offer_id, f"Offer {status}. {body.get('comments') or ''}".strip(), actor)
        if status == "Accepted":
            self._ensure_bgv_checks(actor)
        self._db.commit()
        return {"id": offer_id, "status": status}

    def offer_letter(self, actor: CurrentUser, offer_id: int) -> bytes:
        self._need(actor, "hr.offer.view", "hr.offer.manage")
        if not actor.can("hr.recruitment.salary"):
            raise Forbidden("The offer letter includes salary. You do not have permission to view salary.")
        row = self._require("hr.recruitment_offer", offer_id)
        if row["status"] not in {"Draft", "Sent Back", "Rejected", "Pending Approval", "On Hold", "Approved", "Released", "Sent", "Accepted", "Negotiation"}:
            raise ApiError("Save the offer before previewing the letter.")
        candidate = self._one(
            """
            SELECT c.full_name, d.name AS department_name, b.name AS branch_name, b.address AS branch_address,
                   g.name AS designation_name,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS reporting_to,
                   COALESCE(NULLIF(co.trade_name, N''), co.legal_name) AS company_name,
                   co.address AS company_address
            FROM hr.recruitment_application a
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.department d ON d.id = :department_id
            JOIN core.branch b ON b.id = :branch_id
            LEFT JOIN hr.designation g ON g.id = :designation_id
            LEFT JOIN core.employee m ON m.id = :manager_id
            LEFT JOIN core.company co ON co.id = b.company_id
            WHERE a.id = :application_id
            """,
            {
                "application_id": row["application_id"],
                "department_id": row["department_id"],
                "branch_id": row["branch_id"],
                "designation_id": row.get("designation_id"),
                "manager_id": row.get("reporting_manager_employee_id"),
            },
        ) or {}
        template = self._one("SELECT body FROM hr.recruitment_offer_template WHERE id=:id", {"id": row["template_id"]}) if row.get("template_id") else None
        extra = str((template or {}).get("body") or "")
        for key, value in {
            "{{jobTitle}}": row.get("job_title"),
            "{{department}}": candidate.get("departmentName"),
            "{{branch}}": candidate.get("branchName"),
            "{{annualCtc}}": row.get("annual_ctc"),
            "{{joiningDate}}": row.get("joining_date"),
            "{{validUntil}}": row.get("valid_until"),
            "{{terms}}": row.get("terms"),
        }.items():
            extra = extra.replace(key, str(value or ""))
        return offer_pdf({
            "company": candidate.get("companyName") or "Trishul",
            "address": candidate.get("companyAddress") or candidate.get("branchAddress") or "",
            "offerNo": row.get("offer_no"),
            "candidate": candidate.get("fullName") or "",
            "jobTitle": row.get("job_title"),
            "designation": candidate.get("designationName"),
            "department": candidate.get("departmentName"),
            "branch": candidate.get("branchName"),
            "employmentType": row.get("employment_type"),
            "reportingTo": candidate.get("reportingTo"),
            "annualCtc": row.get("annual_ctc"),
            "joiningDate": row.get("joining_date"),
            "noticeDays": row.get("notice_days"),
            "validUntil": row.get("valid_until"),
            "remarks": row.get("terms"),
            "extraTerms": extra,
            "issuedOn": date.today(),
        })

    def background(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.background.view", "hr.background.manage")
        self._ensure_background_cases(actor)
        scope, me = self._scope(actor)
        case_status = """
            CASE
              WHEN ISNULL(docs.rejected_docs, 0) > 0 OR bgv.bgv_status = N'Failed' THEN N'Failed'
              WHEN bgv.bgv_status = N'On Hold' THEN N'On Hold'
              WHEN bgv.bgv_status = N'Verified'
                   AND ISNULL(docs.total_docs, 0) > 0
                   AND ISNULL(docs.verified_docs, 0) = ISNULL(docs.total_docs, 0) THEN N'Verified'
              WHEN bgv.bgv_status = N'In Progress' OR ISNULL(docs.verified_docs, 0) > 0 THEN N'In Progress'
              ELSE N'Pending'
            END
        """
        status = str(filters.get("status") or "")
        if status not in {"In Progress", "Verified", "Failed", "On Hold", "Pending"}:
            status = None
        params = {
            "search": f"%{filters['search'].strip()}%" if filters.get("search") else None,
            "department_id": filters.get("departmentId") or None,
            "joining_month": filters.get("joiningMonth") or None,
            "verifier_id": filters.get("recruiterId") or None,
            "case_status": status,
            "scope": scope,
            "me": me or 0,
        }
        page = self._page(filters)
        from_sql = """
            FROM hr.recruitment_prejoining p
            JOIN hr.recruitment_offer o ON o.id = p.offer_id
            JOIN hr.recruitment_application a ON a.id = p.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = o.department_id
            OUTER APPLY (
              SELECT COUNT(*) AS total_docs,
                     SUM(CASE WHEN doc.verification_status = N'Verified' THEN 1 ELSE 0 END) AS verified_docs,
                     SUM(CASE WHEN doc.verification_status = N'Rejected' THEN 1 ELSE 0 END) AS rejected_docs
              FROM hr.recruitment_document doc
              JOIN hr.recruitment_document_type dt ON dt.id = doc.document_type_id AND dt.code LIKE N'BGV-%'
              WHERE doc.candidate_id = c.id
            ) docs
            OUTER APPLY (
              SELECT TOP 1
                CASE WHEN CHARINDEX(N'|', act.message, 5) > 5
                  THEN SUBSTRING(act.message, 5, CHARINDEX(N'|', act.message, 5) - 5)
                  ELSE NULL END AS bgv_status
              FROM hr.recruitment_activity act
              WHERE act.entity_type = N'prejoining' AND act.entity_id = p.id AND act.message LIKE N'BGV|%'
              ORDER BY act.id DESC
            ) bgv
        """
        shared = """
            WHERE (:search IS NULL OR c.full_name LIKE :search OR o.offer_no LIKE :search OR q.job_title LIKE :search)
              AND (:department_id IS NULL OR o.department_id = :department_id)
              AND (:joining_month IS NULL OR CONVERT(char(7), p.expected_joining, 126) = :joining_month)
              AND (:verifier_id IS NULL OR EXISTS (
                    SELECT 1 FROM hr.recruitment_document df
                    JOIN hr.recruitment_document_type dft ON dft.id = df.document_type_id AND dft.code LIKE N'BGV-%'
                    WHERE df.candidate_id = c.id AND df.verified_by_user_id = :verifier_id))
              AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
        """
        where = shared + f" AND (:case_status IS NULL OR ({case_status}) = :case_status)"
        rows = self._rows(
            f"""
            SELECT p.id, p.status AS prejoining_status, p.expected_joining, p.confirmed_on, p.remarks,
                   o.id AS offer_id, o.offer_no, o.status AS offer_status,
                   c.id AS candidate_id, c.full_name, c.email, c.mobile,
                   q.job_title, d.name AS department_name,
                   ISNULL(docs.total_docs, 0) AS documents_total,
                   ISNULL(docs.verified_docs, 0) AS documents_verified,
                   {case_status} AS case_status
            {from_sql}
            {where}
            ORDER BY p.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**params, "offset": page["offset"], "limit": page["limit"]},
        )
        total = self._one(f"SELECT COUNT(*) AS total {from_sql} {where}", params)
        counts = self._one(
            f"""
            SELECT COUNT(*) AS all_count,
              SUM(CASE WHEN ({case_status}) = N'In Progress' THEN 1 ELSE 0 END) AS progress_count,
              SUM(CASE WHEN ({case_status}) = N'Verified' THEN 1 ELSE 0 END) AS verified_count,
              SUM(CASE WHEN ({case_status}) = N'Pending' THEN 1 ELSE 0 END) AS pending_count,
              SUM(CASE WHEN ({case_status}) = N'Failed' THEN 1 ELSE 0 END) AS failed_count,
              SUM(CASE WHEN ({case_status}) = N'On Hold' THEN 1 ELSE 0 END) AS hold_count
            {from_sql}
            {shared}
            """,
            {key: value for key, value in params.items() if key != "case_status"},
        ) or {}
        verifiers = self._rows(
            """
            SELECT DISTINCT u.id, COALESCE(NULLIF(LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))), N''), u.username) AS name
            FROM hr.recruitment_document d
            JOIN core.app_user u ON u.id = d.verified_by_user_id
            LEFT JOIN core.employee e ON e.id = u.employee_id
            WHERE d.verified_by_user_id IS NOT NULL
            ORDER BY name
            """
        )
        return {"items": rows, "total": int((total or {}).get("total") or 0), "counts": counts, "verifiers": verifiers}

    def _ensure_background_cases(self, actor: CurrentUser) -> None:
        missing = self._rows(
            """
            SELECT o.id AS offer_id, o.application_id, o.joining_date
            FROM hr.recruitment_offer o
            WHERE o.status = N'Accepted'
              AND NOT EXISTS (SELECT 1 FROM hr.recruitment_prejoining p WHERE p.offer_id = o.id)
            """
        )
        for row in missing:
            prejoining_id = self._insert(
                """
                INSERT INTO hr.recruitment_prejoining (offer_id, application_id, expected_joining, status, created_by_user_id)
                OUTPUT INSERTED.id VALUES (:offer_id, :application_id, :expected_joining, N'Pending', :user_id)
                """,
                {
                    "offer_id": row["offerId"],
                    "application_id": row["applicationId"],
                    "expected_joining": row["joiningDate"],
                    "user_id": actor.id,
                },
            )
            self._activity("prejoining", prejoining_id, "Background verification started.", actor)
            self._activity("prejoining", prejoining_id, "BGV|Pending||", actor)
        if missing:
            self._db.commit()
        self._ensure_bgv_checks(actor)

    def _ensure_bgv_checks(self, actor: CurrentUser) -> None:
        for code, name in _BGV_CHECKS:
            if self._one("SELECT id FROM hr.recruitment_document_type WHERE code=:code", {"code": code}):
                continue
            self._insert(
                """
                INSERT INTO hr.recruitment_document_type (code, name, is_active, created_by_user_id)
                OUTPUT INSERTED.id VALUES (:code, :name, 1, :user_id)
                """,
                {"code": code, "name": name, "user_id": actor.id},
            )
        result = self._db.execute(
            text(
                """
                INSERT INTO hr.recruitment_document
                    (candidate_id, document_type_id, file_name, content_type, storage_key, verification_status, created_by_user_id)
                SELECT c.id, t.id, t.name, N'', N'checklist', N'Pending', :user_id
                FROM hr.recruitment_prejoining p
                JOIN hr.recruitment_application a ON a.id = p.application_id
                JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
                JOIN hr.recruitment_document_type t ON t.is_active = 1 AND t.code LIKE N'BGV-%'
                WHERE NOT EXISTS (
                    SELECT 1 FROM hr.recruitment_document d
                    WHERE d.candidate_id = c.id AND d.document_type_id = t.id
                )
                """
            ),
            {"user_id": actor.id},
        )
        if result.rowcount:
            self._db.commit()

    def update_background(self, actor: CurrentUser, prejoining_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.background.manage")
        status = _text(body, "status", 30)
        if status not in _BGV_STATUSES:
            raise ApiError("Choose Pending, In Progress, On Hold, Verified or Failed.")
        remarks = str(body.get("remarks") or "").strip().replace("|", "/")
        if status in {"Failed", "On Hold"} and not remarks:
            raise ApiError("Record the reason.")
        verified_on = str(body.get("verifiedOn") or "").strip()[:10]
        if verified_on and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", verified_on):
            raise ApiError("Enter a valid verification date.")
        detail = self.background_case(actor, prejoining_id)
        checks = detail["documents"]
        passed = sum(1 for item in checks if item.get("verificationStatus") == "Verified")
        if status == "Verified" and (not checks or passed != len(checks)):
            raise ApiError("Complete every verification check before marking the case verified.")
        self._activity("prejoining", prejoining_id, f"BGV|{status}|{verified_on}|{remarks}", actor)
        note = f"Background verification set to {status}."
        if verified_on:
            note += f" Verification date {verified_on}."
        if remarks:
            note += f" {remarks}"
        self._activity("prejoining", prejoining_id, note, actor)
        self._db.commit()
        return {"id": prejoining_id, "status": status}

    def background_case(self, actor: CurrentUser, prejoining_id: int) -> dict[str, Any]:
        self._need(actor, "hr.background.view", "hr.background.manage")
        self._ensure_bgv_checks(actor)
        scope, me = self._scope(actor)
        row = self._one(
            """
            SELECT p.id, p.status AS prejoining_status, p.expected_joining, p.confirmed_on, p.remarks,
                   o.id AS offer_id, o.offer_no, o.status AS offer_status,
                   c.id AS candidate_id, c.full_name, c.email, c.mobile, c.current_location,
                   q.job_title, d.name AS department_name,
                   ISNULL(docs.total_docs, 0) AS documents_total,
                   ISNULL(docs.verified_docs, 0) AS documents_verified,
                   ISNULL(docs.rejected_docs, 0) AS documents_rejected,
                   bgv.bgv_status, bgv.bgv_message, bgv.verified_at AS bgv_verified_at,
                   COALESCE(NULLIF(LTRIM(RTRIM(ve.first_name + N' ' + ISNULL(ve.last_name, N''))), N''), vu.username) AS verified_by
            FROM hr.recruitment_prejoining p
            JOIN hr.recruitment_offer o ON o.id = p.offer_id
            JOIN hr.recruitment_application a ON a.id = p.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = o.department_id
            OUTER APPLY (
              SELECT COUNT(*) AS total_docs,
                     SUM(CASE WHEN doc.verification_status = N'Verified' THEN 1 ELSE 0 END) AS verified_docs,
                     SUM(CASE WHEN doc.verification_status = N'Rejected' THEN 1 ELSE 0 END) AS rejected_docs
              FROM hr.recruitment_document doc
              JOIN hr.recruitment_document_type dt ON dt.id = doc.document_type_id AND dt.code LIKE N'BGV-%'
              WHERE doc.candidate_id = c.id
            ) docs
            OUTER APPLY (
              SELECT TOP 1 act.message AS bgv_message, act.created_at AS verified_at, act.created_by_user_id,
                CASE WHEN CHARINDEX(N'|', act.message, 5) > 5
                  THEN SUBSTRING(act.message, 5, CHARINDEX(N'|', act.message, 5) - 5)
                  ELSE NULL END AS bgv_status
              FROM hr.recruitment_activity act
              WHERE act.entity_type = N'prejoining' AND act.entity_id = p.id AND act.message LIKE N'BGV|%'
              ORDER BY act.id DESC
            ) bgv
            LEFT JOIN core.app_user vu ON vu.id = bgv.created_by_user_id
            LEFT JOIN core.employee ve ON ve.id = vu.employee_id
            WHERE p.id = :id AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
            """,
            {"id": prejoining_id, "scope": scope, "me": me or 0},
        )
        if row is None:
            raise NotFound("Verification case not found.")
        total = int(row.get("documentsTotal") or 0)
        verified = int(row.get("documentsVerified") or 0)
        rejected = int(row.get("documentsRejected") or 0)
        recorded = row.get("bgvStatus")
        if rejected or recorded == "Failed":
            row["caseStatus"] = "Failed"
        elif recorded == "On Hold":
            row["caseStatus"] = "On Hold"
        elif recorded == "Verified" and total > 0 and verified == total:
            row["caseStatus"] = "Verified"
        elif recorded == "In Progress" or verified > 0:
            row["caseStatus"] = "In Progress"
        else:
            row["caseStatus"] = "Pending"
        parts = str(row.get("bgvMessage") or "").split("|", 3)
        row["verifiedOn"] = parts[2] if len(parts) > 2 and parts[2] else None
        row["statusRemarks"] = parts[3] if len(parts) > 3 else ""
        if row["caseStatus"] != "Verified":
            row["verifiedBy"] = None
            row["verifiedOn"] = None
        documents = self._rows(
            """
            SELECT d.id, d.document_type_id, d.file_name, d.verification_status, d.remarks, d.created_at, d.verified_at,
                   t.name AS document_type, t.code AS document_code,
                   CASE WHEN d.storage_key = N'checklist' THEN 0 ELSE 1 END AS has_file,
                   COALESCE(NULLIF(LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))), N''), u.username) AS verifier_name
            FROM hr.recruitment_document d
            JOIN hr.recruitment_document_type t ON t.id = d.document_type_id AND t.code LIKE N'BGV-%'
            LEFT JOIN core.app_user u ON u.id = d.verified_by_user_id
            LEFT JOIN core.employee e ON e.id = u.employee_id
            WHERE d.candidate_id = :candidate_id
            ORDER BY CASE t.code
              WHEN N'BGV-IDENTITY' THEN 1
              WHEN N'BGV-ADDRESS' THEN 2
              WHEN N'BGV-EDUCATION' THEN 3
              WHEN N'BGV-EMPLOYMENT' THEN 4
              WHEN N'BGV-REFERENCE' THEN 5
              ELSE 9 END, t.name
            """,
            {"candidate_id": row["candidateId"]},
        )
        activity = self._rows(
            """
            SELECT message, created_at FROM hr.recruitment_activity
            WHERE (
                (entity_type = N'prejoining' AND entity_id = :prejoining_id)
                OR (entity_type = N'candidate' AND entity_id = :candidate_id)
            ) AND message NOT LIKE N'BGV|%'
            ORDER BY id DESC
            """,
            {"prejoining_id": prejoining_id, "candidate_id": row["candidateId"]},
        )
        onboarding = self._one(
            "SELECT TOP 1 id, status FROM hr.recruitment_onboarding WHERE offer_id = :offer_id ORDER BY id DESC",
            {"offer_id": row["offerId"]},
        )
        return {"case": row, "documents": documents, "activity": activity, "onboarding": onboarding}

    def prejoining(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.prejoining.view", "hr.prejoining.manage", "hr.background.view", "hr.background.manage")
        scope, me = self._scope(actor)
        stage = self._prejoining_stage_sql()
        queue = str(filters.get("status") or "")
        if queue not in {"Not Started", "In Progress", "Completed", "Overdue"}:
            queue = None
        params = {
            "search": f"%{filters['search'].strip()}%" if filters.get("search") else None,
            "department_id": filters.get("departmentId") or None,
            "joining_month": filters.get("joiningMonth") or None,
            "queue": queue,
            "scope": scope,
            "me": me or 0,
        }
        page = self._page(filters)
        from_sql = self._prejoining_from_sql()
        shared = """
            WHERE (:search IS NULL OR c.full_name LIKE :search OR o.offer_no LIKE :search OR q.job_title LIKE :search)
              AND (:department_id IS NULL OR o.department_id = :department_id)
              AND (:joining_month IS NULL OR CONVERT(char(7), p.expected_joining, 126) = :joining_month)
              AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
        """
        where = shared + f" AND (:queue IS NULL OR ({stage}) = :queue)"
        rows = self._rows(
            f"""
            SELECT p.id, p.status AS prejoining_status, p.expected_joining, p.confirmed_on, p.remarks,
                   o.offer_no, c.full_name, c.email, q.job_title, d.name AS department_name,
                   {self._prejoining_steps_sql()} AS steps_done, 5 AS steps_total,
                   {stage} AS stage
            {from_sql}
            {where}
            ORDER BY p.expected_joining, p.id DESC
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**params, "offset": page["offset"], "limit": page["limit"]},
        )
        total = self._one(f"SELECT COUNT(*) AS total {from_sql} {where}", params)
        counts = self._one(
            f"""
            SELECT COUNT(*) AS all_count,
              SUM(CASE WHEN ({stage}) = N'Not Started' THEN 1 ELSE 0 END) AS not_started_count,
              SUM(CASE WHEN ({stage}) = N'In Progress' THEN 1 ELSE 0 END) AS progress_count,
              SUM(CASE WHEN ({stage}) = N'Completed' THEN 1 ELSE 0 END) AS completed_count,
              SUM(CASE WHEN ({stage}) = N'Overdue' THEN 1 ELSE 0 END) AS overdue_count,
              SUM(CASE WHEN p.status <> N'Withdrawn' AND p.expected_joining >= CAST(SYSUTCDATETIME() AS DATE)
                        AND p.expected_joining < DATEADD(day, 7, CAST(SYSUTCDATETIME() AS DATE)) THEN 1 ELSE 0 END) AS week_count
            {from_sql}
            {shared}
            """,
            {key: value for key, value in params.items() if key != "queue"},
        ) or {}
        return {"items": rows, "total": int((total or {}).get("total") or 0), "counts": counts}

    def prejoining_starters(self, actor: CurrentUser) -> dict[str, Any]:
        self._need(actor, "hr.prejoining.view", "hr.prejoining.manage", "hr.background.view", "hr.background.manage")
        scope, me = self._scope(actor)
        return {"items": self._rows(
            """
            SELECT o.id AS offer_id, o.offer_no, o.joining_date, c.full_name, q.job_title, p.id AS prejoining_id
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.recruitment_prejoining p ON p.offer_id = o.id
            WHERE o.status = N'Accepted'
              AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
            ORDER BY o.id DESC
            """,
            {"scope": scope, "me": me or 0},
        )}

    def begin_prejoining(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.prejoining.manage", "hr.background.manage")
        offer = self._require("hr.recruitment_offer", _int(body, "offerId"))
        if offer["status"] != "Accepted":
            raise ApiError("Start pre-joining after the offer is accepted.")
        existing = self._one(
            "SELECT TOP 1 id FROM hr.recruitment_prejoining WHERE offer_id=:offer_id",
            {"offer_id": offer["id"]},
        )
        if existing:
            return {"id": existing["id"]}
        prejoining_id = self._insert(
            """
            INSERT INTO hr.recruitment_prejoining (offer_id, application_id, expected_joining, status, created_by_user_id)
            OUTPUT INSERTED.id VALUES (:offer_id, :application_id, :expected_joining, N'Pending', :user_id)
            """,
            {
                "offer_id": offer["id"],
                "application_id": offer["application_id"],
                "expected_joining": offer["joining_date"],
                "user_id": actor.id,
            },
        )
        self._activity("prejoining", prejoining_id, "Background verification started.", actor)
        self._activity("prejoining", prejoining_id, "BGV|Pending||", actor)
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Pre-Joining', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": offer["application_id"], "user_id": actor.id},
        )
        self._ensure_bgv_checks(actor)
        self._db.commit()
        return {"id": prejoining_id}

    def prejoining_case(self, actor: CurrentUser, prejoining_id: int) -> dict[str, Any]:
        self._need(actor, "hr.prejoining.view", "hr.prejoining.manage", "hr.background.view", "hr.background.manage")
        scope, me = self._scope(actor)
        row = self._one(
            f"""
            SELECT p.id, p.status AS prejoining_status, p.expected_joining, p.confirmed_on, p.remarks,
                   o.id AS offer_id, o.offer_no, c.id AS candidate_id, c.full_name, c.email, c.mobile,
                   c.date_of_birth, c.current_location, q.job_title, d.name AS department_name,
                   CASE WHEN NULLIF(LTRIM(RTRIM(c.email)), N'') IS NOT NULL AND NULLIF(LTRIM(RTRIM(c.mobile)), N'') IS NOT NULL THEN 1 ELSE 0 END AS personal_done,
                   ISNULL(req.required_docs, 0) AS required_docs, ISNULL(up.uploaded_docs, 0) AS uploaded_docs,
                   ISNULL(bank.bank_docs, 0) AS bank_docs,
                   ISNULL(bgvdocs.total_docs, 0) AS bgv_total, ISNULL(bgvdocs.verified_docs, 0) AS bgv_verified,
                   ISNULL(bgvdocs.rejected_docs, 0) AS bgv_rejected, bgv.bgv_status
            {self._prejoining_from_sql()}
            WHERE p.id = :id AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
            """,
            {"id": prejoining_id, "scope": scope, "me": me or 0},
        )
        if row is None:
            raise NotFound("Pre-joining record not found.")
        required = int(row.get("requiredDocs") or 0)
        uploaded = int(row.get("uploadedDocs") or 0)
        if required > 0 and uploaded >= required:
            documents = "Completed"
        elif uploaded > 0:
            documents = "In Progress"
        else:
            documents = "Pending"
        rejected = int(row.get("bgvRejected") or 0)
        bgv_total = int(row.get("bgvTotal") or 0)
        bgv_verified = int(row.get("bgvVerified") or 0)
        recorded = row.get("bgvStatus")
        if rejected or recorded == "Failed":
            background = "Failed"
        elif recorded == "On Hold":
            background = "On Hold"
        elif recorded == "Verified" and bgv_total > 0 and bgv_verified == bgv_total:
            background = "Completed"
        elif recorded == "In Progress" or bgv_verified > 0:
            background = "In Progress"
        else:
            background = "Pending"
        checklist = [
            {"name": "Personal Information", "status": "Completed" if row.get("personalDone") else "Pending"},
            {"name": "Document Collection", "status": documents},
            {"name": "Background Details", "status": background},
            {"name": "Bank & Payroll Details", "status": "Completed" if int(row.get("bankDocs") or 0) > 0 else "Pending"},
            {"name": "Joining Confirmation", "status": "Completed" if row.get("prejoiningStatus") == "Confirmed" else "Pending"},
        ]
        done = sum(1 for item in checklist if item["status"] == "Completed")
        joining_text = str(row.get("expectedJoining") or "")[:10]
        joining = date.fromisoformat(joining_text) if joining_text else None
        today = date.today()
        if row.get("prejoiningStatus") == "Confirmed":
            stage = "Completed"
        elif row.get("prejoiningStatus") != "Withdrawn" and joining is not None and joining < today:
            stage = "Overdue"
        elif (
            row.get("prejoiningStatus") == "Pending"
            and uploaded == 0
            and int(row.get("bankDocs") or 0) == 0
            and bgv_verified == 0
            and recorded in {None, "Pending"}
        ):
            stage = "Not Started"
        elif row.get("prejoiningStatus") == "Withdrawn":
            stage = "Withdrawn"
        else:
            stage = "In Progress"
        if stage == "Completed":
            readiness = "Ready"
        elif stage == "Overdue" or row.get("prejoiningStatus") == "Postponed":
            readiness = "Delayed" if stage == "Overdue" else "At Risk"
        else:
            readiness = "On Track"
        row["stage"] = stage
        row["readiness"] = readiness
        row["stepsDone"] = done
        row["stepsTotal"] = len(checklist)
        documents_rows = self._rows(
            """
            SELECT t.id AS document_type_id, t.code, t.name AS document_type,
                   d.id, d.file_name, d.verification_status,
                   CASE WHEN d.id IS NULL OR d.storage_key = N'checklist' THEN 0 ELSE 1 END AS has_file
            FROM hr.recruitment_document_type t
            OUTER APPLY (
              SELECT TOP 1 id, file_name, verification_status, storage_key
              FROM hr.recruitment_document
              WHERE candidate_id = :candidate_id AND document_type_id = t.id AND storage_key <> N'checklist'
              ORDER BY id DESC
            ) d
            WHERE t.is_active = 1 AND t.code NOT LIKE N'BGV-%'
            ORDER BY t.name
            """,
            {"candidate_id": row["candidateId"]},
        )
        activity = self._rows(
            """
            SELECT message, created_at FROM hr.recruitment_activity
            WHERE (
                (entity_type = N'prejoining' AND entity_id = :prejoining_id)
                OR (entity_type = N'candidate' AND entity_id = :candidate_id)
            ) AND message NOT LIKE N'BGV|%'
            ORDER BY id DESC
            """,
            {"prejoining_id": prejoining_id, "candidate_id": row["candidateId"]},
        )
        return {"case": row, "checklist": checklist, "documents": documents_rows, "activity": activity}

    def _prejoining_from_sql(self) -> str:
        return """
            FROM hr.recruitment_prejoining p
            JOIN hr.recruitment_offer o ON o.id = p.offer_id
            JOIN hr.recruitment_application a ON a.id = p.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = o.department_id
            OUTER APPLY (
              SELECT COUNT(*) AS required_docs
              FROM hr.recruitment_document_type t
              WHERE t.is_active = 1 AND t.code NOT LIKE N'BGV-%' AND t.code NOT IN (N'BANK', N'OTHER')
            ) req
            OUTER APPLY (
              SELECT COUNT(DISTINCT doc.document_type_id) AS uploaded_docs
              FROM hr.recruitment_document doc
              JOIN hr.recruitment_document_type t ON t.id = doc.document_type_id
              WHERE doc.candidate_id = c.id AND doc.storage_key <> N'checklist'
                AND t.is_active = 1 AND t.code NOT LIKE N'BGV-%' AND t.code NOT IN (N'BANK', N'OTHER')
            ) up
            OUTER APPLY (
              SELECT COUNT(*) AS bank_docs
              FROM hr.recruitment_document doc
              JOIN hr.recruitment_document_type t ON t.id = doc.document_type_id AND t.code = N'BANK'
              WHERE doc.candidate_id = c.id AND doc.storage_key <> N'checklist'
            ) bank
            OUTER APPLY (
              SELECT COUNT(*) AS total_docs,
                     SUM(CASE WHEN doc.verification_status = N'Verified' THEN 1 ELSE 0 END) AS verified_docs,
                     SUM(CASE WHEN doc.verification_status = N'Rejected' THEN 1 ELSE 0 END) AS rejected_docs
              FROM hr.recruitment_document doc
              JOIN hr.recruitment_document_type dt ON dt.id = doc.document_type_id AND dt.code LIKE N'BGV-%'
              WHERE doc.candidate_id = c.id
            ) bgvdocs
            OUTER APPLY (
              SELECT TOP 1
                CASE WHEN CHARINDEX(N'|', act.message, 5) > 5
                  THEN SUBSTRING(act.message, 5, CHARINDEX(N'|', act.message, 5) - 5)
                  ELSE NULL END AS bgv_status
              FROM hr.recruitment_activity act
              WHERE act.entity_type = N'prejoining' AND act.entity_id = p.id AND act.message LIKE N'BGV|%'
              ORDER BY act.id DESC
            ) bgv
        """

    def _prejoining_steps_sql(self) -> str:
        return """
            (
              CASE WHEN NULLIF(LTRIM(RTRIM(c.email)), N'') IS NOT NULL AND NULLIF(LTRIM(RTRIM(c.mobile)), N'') IS NOT NULL THEN 1 ELSE 0 END
              + CASE WHEN ISNULL(req.required_docs, 0) > 0 AND ISNULL(up.uploaded_docs, 0) >= ISNULL(req.required_docs, 0) THEN 1 ELSE 0 END
              + CASE WHEN ISNULL(bgvdocs.rejected_docs, 0) = 0 AND bgv.bgv_status = N'Verified'
                      AND ISNULL(bgvdocs.total_docs, 0) > 0
                      AND ISNULL(bgvdocs.verified_docs, 0) = ISNULL(bgvdocs.total_docs, 0) THEN 1 ELSE 0 END
              + CASE WHEN ISNULL(bank.bank_docs, 0) > 0 THEN 1 ELSE 0 END
              + CASE WHEN p.status = N'Confirmed' THEN 1 ELSE 0 END
            )
        """

    def _prejoining_stage_sql(self) -> str:
        return """
            CASE
              WHEN p.status = N'Confirmed' THEN N'Completed'
              WHEN p.status <> N'Withdrawn' AND p.expected_joining < CAST(SYSUTCDATETIME() AS DATE) THEN N'Overdue'
              WHEN p.status = N'Pending' AND ISNULL(up.uploaded_docs, 0) = 0 AND ISNULL(bank.bank_docs, 0) = 0
                   AND ISNULL(bgvdocs.verified_docs, 0) = 0
                   AND (bgv.bgv_status IS NULL OR bgv.bgv_status = N'Pending') THEN N'Not Started'
              WHEN p.status = N'Withdrawn' THEN N'Withdrawn'
              ELSE N'In Progress'
            END
        """

    def update_prejoining(self, actor: CurrentUser, prejoining_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.prejoining.manage", "hr.background.manage")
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
        self._need(actor, "hr.onboarding.view", "hr.onboarding.manage", "hr.induction.view", "hr.induction.manage")
        params = self._page(filters)
        stage = """
            CASE
              WHEN o.status IN (N'Completed', N'Joined') OR o.employee_id IS NOT NULL THEN N'Completed'
              WHEN o.joining_date < CAST(SYSUTCDATETIME() AS DATE) AND o.status NOT IN (N'Completed', N'Joined', N'Cancelled') THEN N'Overdue'
              WHEN ISNULL(tasks.task_done, 0) = 0 THEN N'Not Started'
              ELSE N'In Progress'
            END
        """
        from_sql = f"""
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            LEFT JOIN core.employee e ON e.id = o.employee_id
            OUTER APPLY (
              SELECT COUNT(*) AS task_total,
                     SUM(CASE WHEN t.status = N'Completed' THEN 1 ELSE 0 END) AS task_done
              FROM hr.recruitment_task t
              WHERE t.onboarding_id = o.id
                AND t.name IN ({_sql_names(_ONBOARDING_CHECKLIST)})
                AND t.status <> N'Cancelled'
            ) tasks
        """
        shared = """
            WHERE (:search IS NULL OR c.full_name LIKE :search OR o.onboarding_no LIKE :search OR f.offer_no LIKE :search OR c.candidate_no LIKE :search OR e.employee_code LIKE :search)
              AND (:department_id IS NULL OR q.department_id = :department_id)
              AND (:branch_id IS NULL OR q.branch_id = :branch_id)
              AND (:joining_month IS NULL OR CONVERT(char(7), o.joining_date, 126) = :joining_month)
        """
        where = shared + f"""
              AND (
                :status IS NULL
                OR (:status = N'This Week' AND o.joining_date >= CAST(SYSUTCDATETIME() AS DATE) AND o.joining_date < DATEADD(day, 7, CAST(SYSUTCDATETIME() AS DATE)) AND o.status <> N'Cancelled')
                OR (:status <> N'This Week' AND ({stage}) = :status)
              )
        """
        list_params = {
            "search": params["search"],
            "department_id": params["department_id"],
            "branch_id": params["branch_id"],
            "joining_month": params["joining_month"],
            "status": params["status"],
            "offset": params["offset"],
            "limit": params["limit"],
        }
        items = self._hide(actor, self._rows(
            f"""
            SELECT o.id, o.status, o.joining_date, o.employee_id, o.onboarding_no,
                   c.id AS candidate_id, c.full_name, c.email, f.offer_no,
                   g.name AS designation_name, d.name AS department_name, e.employee_code,
                   ISNULL(tasks.task_total, 0) AS task_total, ISNULL(tasks.task_done, 0) AS task_done,
                   {stage} AS stage
            {from_sql}
            {where}
            ORDER BY o.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            list_params,
        ))
        count_params = {key: list_params[key] for key in ("search", "department_id", "branch_id", "joining_month")}
        total = self._one(
            f"SELECT COUNT(*) AS total {from_sql} {where}",
            {key: list_params[key] for key in ("search", "department_id", "branch_id", "joining_month", "status")},
        )
        counts = self._one(
            f"""
            SELECT COUNT(*) AS all_count,
              SUM(CASE WHEN ({stage}) = N'Not Started' THEN 1 ELSE 0 END) AS not_started_count,
              SUM(CASE WHEN ({stage}) = N'In Progress' THEN 1 ELSE 0 END) AS progress_count,
              SUM(CASE WHEN ({stage}) = N'Completed' THEN 1 ELSE 0 END) AS completed_count,
              SUM(CASE WHEN ({stage}) = N'Overdue' THEN 1 ELSE 0 END) AS overdue_count,
              SUM(CASE WHEN o.status <> N'Cancelled' AND o.joining_date >= CAST(SYSUTCDATETIME() AS DATE)
                        AND o.joining_date < DATEADD(day, 7, CAST(SYSUTCDATETIME() AS DATE)) THEN 1 ELSE 0 END) AS week_count
            {from_sql}
            {shared}
            """,
            count_params,
        ) or {}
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
        return {"items": items, "total": int((total or {}).get("total") or 0), "counts": counts, "ready": ready, "summary": self._one(
            """
            SELECT
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE joining_date >= DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1) AND joining_date < DATEADD(month, 1, DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1))) AS joining_this_month,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status NOT IN (N'Completed', N'Joined', N'Cancelled')) AS in_onboarding,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status IN (N'Completed', N'Joined')) AS completed,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE employee_id IS NOT NULL) AS converted,
              (SELECT COUNT(*) FROM hr.recruitment_task WHERE status NOT IN (N'Completed', N'Cancelled')) AS pending_actions,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining WHERE status=N'Confirmed' AND expected_joining >= CAST(SYSUTCDATETIME() AS DATE)) AS upcoming_joiners,
              (SELECT COUNT(*) FROM hr.recruitment_prejoining WHERE status=N'Confirmed' AND expected_joining = CAST(SYSUTCDATETIME() AS DATE)) AS joining_today,
              (SELECT COUNT(*) FROM hr.recruitment_document d WHERE d.verification_status=N'Pending' AND NOT EXISTS (SELECT 1 FROM hr.recruitment_document_type t WHERE t.id = d.document_type_id AND t.code LIKE N'BGV-%')) AS documents_pending,
              (SELECT COUNT(*) FROM hr.recruitment_document d WHERE d.verification_status=N'Pending' AND NOT EXISTS (SELECT 1 FROM hr.recruitment_document_type t WHERE t.id = d.document_type_id AND t.code LIKE N'BGV-%')) AS verification_pending,
              (SELECT COUNT(*) FROM hr.recruitment_task WHERE status<>N'Completed' AND due_on < CAST(SYSUTCDATETIME() AS DATE)) AS overdue_tasks,
              (SELECT COUNT(*) FROM hr.recruitment_onboarding WHERE status=N'Completed') AS onboarding_completed
            """
        )}

    def start_onboarding(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage")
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
        self._ensure_checklist(int(onboarding_id), actor, _ONBOARDING_CHECKLIST)
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Onboarding', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": offer["application_id"], "user_id": actor.id},
        )
        self._activity("onboarding", int(onboarding_id), "Onboarding started from the active checklist.", actor)
        self._notify("onboarding_started", "onboarding", int(onboarding_id), "Onboarding started.", [])
        self._db.commit()
        return {"id": onboarding_id}

    def update_onboarding_status(self, actor: CurrentUser, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage", "hr.induction.manage")
        status = _text(body, "status", 30)
        if status not in {"Initiated", "In Progress", "Completed"}:
            raise ApiError("Choose Not Started, In Progress or Completed.")
        if status == "Completed":
            open_tasks = self._one(
                f"SELECT COUNT(*) AS open_tasks FROM hr.recruitment_task WHERE onboarding_id=:id AND name IN ({_sql_names(_ONBOARDING_CHECKLIST)}) AND status NOT IN (N'Completed', N'Cancelled')",
                {"id": onboarding_id},
            )
            if int((open_tasks or {}).get("openTasks") or 0) > 0:
                raise ApiError("Complete the checklist before marking onboarding completed.")
        self._exec(
            "UPDATE hr.recruitment_onboarding SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": onboarding_id, "status": status, "user_id": actor.id},
        )
        self._activity("onboarding", onboarding_id, f"Onboarding set to {status}.", actor)
        self._db.commit()
        return {"id": onboarding_id, "status": status}

    def onboarding_action(self, actor: CurrentUser, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage", "hr.induction.manage")
        self._require("hr.recruitment_onboarding", onboarding_id)
        action = _text(body, "action", 20)
        if action == "welcome":
            message = "Welcome and induction kit sent."
        elif action == "assign":
            self._ensure_checklist(onboarding_id, actor, _INDUCTION_CHECKLIST)
            message = "Induction and training assigned."
        else:
            raise ApiError("Choose Send or Assign.")
        self._activity("onboarding", onboarding_id, message, actor)
        self._db.commit()
        return {"id": onboarding_id, "action": action}

    def save_onboarding_setup(self, actor: CurrentUser, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage", "hr.induction.manage")
        link = self._one(
            """
            SELECT a.requisition_id, o.offer_id
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            WHERE o.id=:id
            """,
            {"id": onboarding_id},
        )
        if link is None:
            raise NotFound("Onboarding not found.")
        department_id = body.get("departmentId")
        designation_id = body.get("designationId")
        manager_id = body.get("reportingManagerEmployeeId")
        if department_id:
            self._exec(
                "UPDATE hr.recruitment_requisition SET department_id=:department_id, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": link["requisitionId"], "department_id": int(department_id), "user_id": actor.id},
            )
        if designation_id:
            self._exec(
                "UPDATE hr.recruitment_offer SET designation_id=:designation_id, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": link["offerId"], "designation_id": int(designation_id), "user_id": actor.id},
            )
            self._exec(
                "UPDATE hr.recruitment_requisition SET designation_id=:designation_id, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": link["requisitionId"], "designation_id": int(designation_id), "user_id": actor.id},
            )
        if manager_id:
            self._exec(
                "UPDATE hr.recruitment_requisition SET hiring_manager_employee_id=:manager_id, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": link["requisitionId"], "manager_id": int(manager_id), "user_id": actor.id},
            )
        self._activity("onboarding", onboarding_id, "Department and reporting setup saved.", actor)
        self._db.commit()
        return {"id": onboarding_id}

    def onboarding_detail(self, actor: CurrentUser, onboarding_id: int, scope: str = "onboarding") -> dict[str, Any]:
        self._need(actor, "hr.onboarding.view", "hr.onboarding.manage", "hr.induction.view", "hr.induction.manage")
        row = self._one(
            """
            SELECT o.*, c.id AS candidate_id, c.full_name, c.candidate_no, c.email, c.mobile, c.date_of_birth, c.current_location,
                   f.offer_no, f.annual_ctc, f.designation_id, g.name AS designation_name,
                   q.department_id, d.name AS department_name, b.name AS branch_name,
                   q.hiring_manager_employee_id,
                   LTRIM(RTRIM(mgr.first_name + N' ' + ISNULL(mgr.last_name, N''))) AS hiring_manager_name,
                   e.employee_code, pj.status AS prejoining_status,
                   COALESCE(NULLIF(LTRIM(RTRIM(owner_emp.first_name + N' ' + ISNULL(owner_emp.last_name, N''))), N''), owner_user.username) AS owner_name
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            LEFT JOIN core.employee e ON e.id = o.employee_id
            LEFT JOIN core.employee mgr ON mgr.id = q.hiring_manager_employee_id
            LEFT JOIN core.app_user owner_user ON owner_user.id = o.created_by_user_id
            LEFT JOIN core.employee owner_emp ON owner_emp.id = owner_user.employee_id
            OUTER APPLY (
              SELECT TOP 1 status FROM hr.recruitment_prejoining WHERE offer_id = f.id ORDER BY id DESC
            ) pj
            WHERE o.id=:id
            """,
            {"id": onboarding_id},
        )
        if row is None:
            raise NotFound("Onboarding not found.")
        changed = self._ensure_checklist(onboarding_id, actor, _ONBOARDING_CHECKLIST)
        if scope == "induction":
            changed = self._ensure_checklist(onboarding_id, actor, _INDUCTION_CHECKLIST) or changed
        changed = self._mark_onboarding_completed(onboarding_id, actor) or changed
        if self._retire_other_tasks(onboarding_id, actor) or changed:
            self._db.commit()
        tasks = self._checklist_rows(onboarding_id, _ONBOARDING_CHECKLIST)
        done = sum(1 for task in tasks if task.get("status") == "Completed")
        return {
            "onboarding": self._hide_one(actor, row),
            "tasks": tasks,
            "inductionTasks": self._checklist_rows(onboarding_id, _INDUCTION_CHECKLIST),
            "induction": self._induction_state(onboarding_id),
            "inductionTemplates": self._induction_templates(),
            "backgroundStatus": self._background_status(int(row["offerId"])),
            "progress": 0 if not tasks else round(done * 100 / len(tasks), 2),
            "documents": self._rows(
                """
                SELECT d.id, d.file_name, d.verification_status, d.remarks, d.created_at, d.verified_at, t.name AS document_type
                FROM hr.recruitment_document d
                LEFT JOIN hr.recruitment_document_type t ON t.id = d.document_type_id
                WHERE d.candidate_id=:id AND ISNULL(d.storage_key, N'') <> N'checklist' ORDER BY d.id DESC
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

    def _ensure_checklist(
        self,
        onboarding_id: int,
        actor: CurrentUser,
        items: tuple[tuple[str, str, tuple[str, ...]], ...],
    ) -> bool:
        changed = False
        due = (date.today() + timedelta(days=7)).isoformat()
        for name, description, aliases in items:
            if self._one(
                "SELECT id FROM hr.recruitment_task WHERE onboarding_id=:id AND name=:name",
                {"id": onboarding_id, "name": name},
            ):
                continue
            renamed = False
            for alias in aliases:
                row = self._one(
                    "SELECT TOP 1 id FROM hr.recruitment_task WHERE onboarding_id=:id AND name=:name",
                    {"id": onboarding_id, "name": alias},
                )
                if row is None:
                    continue
                self._exec(
                    """
                    UPDATE hr.recruitment_task
                    SET name=:name, description=:description, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                    WHERE id=:id
                    """,
                    {"id": row["id"], "name": name, "description": description, "user_id": actor.id},
                )
                renamed = True
                changed = True
                break
            if renamed:
                continue
            self._exec(
                """
                INSERT INTO hr.recruitment_task (onboarding_id, name, description, due_on, priority, status, created_by_user_id)
                VALUES (:onboarding_id, :name, :description, :due_on, N'Medium', N'Open', :user_id)
                """,
                {
                    "onboarding_id": onboarding_id,
                    "name": name,
                    "description": description,
                    "due_on": due,
                    "user_id": actor.id,
                },
            )
            changed = True
        return changed

    def _retire_other_tasks(self, onboarding_id: int, actor: CurrentUser) -> bool:
        keep = _sql_names(_ONBOARDING_CHECKLIST + _INDUCTION_CHECKLIST)
        before = self._one(
            f"""
            SELECT COUNT(*) AS total FROM hr.recruitment_task
            WHERE onboarding_id=:id AND priority <> N'Induction' AND name NOT IN ({keep}) AND status NOT IN (N'Completed', N'Cancelled')
            """,
            {"id": onboarding_id},
        )
        if int((before or {}).get("total") or 0) == 0:
            return False
        self._exec(
            f"""
            UPDATE hr.recruitment_task
            SET status=N'Cancelled', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE onboarding_id=:id AND priority <> N'Induction' AND name NOT IN ({keep}) AND status NOT IN (N'Completed', N'Cancelled')
            """,
            {"id": onboarding_id, "user_id": actor.id},
        )
        return True

    def _checklist_rows(
        self,
        onboarding_id: int,
        items: tuple[tuple[str, str, tuple[str, ...]], ...],
    ) -> list[dict[str, Any]]:
        order = " ".join(f"WHEN N'{name.replace(chr(39), chr(39) * 2)}' THEN {index}" for index, (name, _description, _aliases) in enumerate(items, start=1))
        return self._rows(
            f"""
            SELECT * FROM hr.recruitment_task
            WHERE onboarding_id=:id AND name IN ({_sql_names(items)}) AND status <> N'Cancelled'
            ORDER BY CASE name {order} ELSE 99 END, id
            """,
            {"id": onboarding_id},
        )

    def tasks(self, actor: CurrentUser, onboarding_id: int) -> list[dict[str, Any]]:
        self._need(actor, "hr.onboarding.view", "hr.onboarding.manage", "hr.induction.view", "hr.induction.manage")
        if self._ensure_checklist(onboarding_id, actor, _ONBOARDING_CHECKLIST):
            self._db.commit()
        return self._checklist_rows(onboarding_id, _ONBOARDING_CHECKLIST)

    def update_task(self, actor: CurrentUser, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage", "hr.induction.manage")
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
        onboarding_id = int(self._require("hr.recruitment_task", task_id)["onboarding_id"])
        self._activity("onboarding", onboarding_id, f"Checklist updated: {status}.", actor)
        self._mark_onboarding_completed(onboarding_id, actor)
        self._db.commit()
        return {"id": task_id, "status": status}

    def _mark_onboarding_completed(self, onboarding_id: int, actor: CurrentUser) -> bool:
        names = _sql_names(_ONBOARDING_CHECKLIST)
        row = self._one(
            f"""
            SELECT o.status,
              (SELECT COUNT(*) FROM hr.recruitment_task t WHERE t.onboarding_id=o.id AND t.name IN ({names}) AND t.status <> N'Cancelled') AS total_tasks,
              (SELECT COUNT(*) FROM hr.recruitment_task t WHERE t.onboarding_id=o.id AND t.name IN ({names}) AND t.status = N'Completed') AS done_tasks
            FROM hr.recruitment_onboarding o WHERE o.id=:id
            """,
            {"id": onboarding_id},
        )
        if row is None or row["status"] in {"Completed", "Joined"}:
            return False
        total = int(row.get("totalTasks") or 0)
        done = int(row.get("doneTasks") or 0)
        if total < len(_ONBOARDING_CHECKLIST) or done < total:
            return False
        self._exec(
            "UPDATE hr.recruitment_onboarding SET status=N'Completed', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": onboarding_id, "user_id": actor.id},
        )
        self._activity("onboarding", onboarding_id, f"ONB|Completed|{datetime.now(UTC).replace(microsecond=0).isoformat()}", actor)
        self._activity("onboarding", onboarding_id, "Onboarding completed successfully.", actor)
        return True

    def _induction_templates(self) -> list[dict[str, Any]]:
        configured = self._rows(
            "SELECT name, description FROM hr.recruitment_task_template WHERE is_active = 1 AND code LIKE N'IND-%' ORDER BY id"
        )
        sessions = [
            {"name": name, "description": description, "duration": duration}
            for name, description, duration in _INDUCTION_SESSIONS
        ]
        templates = [{"code": "STANDARD", "name": "Standard induction", "sessions": sessions}]
        if configured:
            templates.append({
                "code": "CONFIGURED",
                "name": "Configured induction",
                "sessions": [{"name": row["name"], "description": row["description"], "duration": 60} for row in configured],
            })
        return templates

    def _background_status(self, offer_id: int) -> str | None:
        row = self._one(
            """
            SELECT TOP 1 a.message
            FROM hr.recruitment_activity a
            JOIN hr.recruitment_prejoining p ON p.id = a.entity_id
            WHERE a.entity_type = N'prejoining' AND p.offer_id = :offer AND a.message LIKE N'BGV|%'
            ORDER BY a.id DESC
            """,
            {"offer": offer_id},
        )
        if row is None:
            return None
        parts = str(row["message"]).split("|")
        return parts[1] if len(parts) > 1 else None

    def _induction_state(self, onboarding_id: int) -> dict[str, Any] | None:
        header = self._one(
            """
            SELECT t.*, LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS owner_name
            FROM hr.recruitment_task t
            LEFT JOIN core.employee e ON e.id = t.assigned_employee_id
            WHERE t.onboarding_id=:id AND t.priority=N'Induction' AND t.name=:name
            """,
            {"id": onboarding_id, "name": _INDUCTION_PLAN},
        )
        if header is None:
            return None
        try:
            meta = json.loads(header.get("remarks") or "{}")
        except json.JSONDecodeError:
            meta = {}
        sessions = self._rows(
            """
            SELECT t.id, t.name, t.description, t.status, t.due_on, t.remarks, t.assigned_employee_id, t.completed_on,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS trainer_name
            FROM hr.recruitment_task t
            LEFT JOIN core.employee e ON e.id = t.assigned_employee_id
            WHERE t.onboarding_id=:id AND t.priority=N'Induction' AND t.name<>:name
            ORDER BY t.id
            """,
            {"id": onboarding_id, "name": _INDUCTION_PLAN},
        )
        parsed = []
        for session in sessions:
            try:
                extra = json.loads(session.get("remarks") or "{}")
            except json.JSONDecodeError:
                extra = {}
            parsed.append({
                **session,
                "sessionStatus": "Pending" if session["status"] == "Open" else session["status"],
                "startsAt": extra.get("time"),
                "duration": extra.get("duration"),
                "attendance": extra.get("attendance") or "",
                "feedback": extra.get("feedback") or "",
            })
        done = sum(1 for item in parsed if item["status"] == "Completed")
        mandatory = [item for item in parsed if item["status"] != "Cancelled"]
        status = header["status"]
        end = meta.get("endDate")
        if status not in {"Completed", "Cancelled"} and end and str(end) < date.today().isoformat():
            status = "Overdue"
        return {
            "status": status,
            "startDate": meta.get("startDate"),
            "endDate": end,
            "ownerEmployeeId": header.get("assignedEmployeeId"),
            "ownerName": header.get("ownerName"),
            "template": meta.get("template") or "STANDARD",
            "trainerIds": meta.get("trainers") or [],
            "sessions": parsed,
            "progress": 0 if not mandatory else round(done * 100 / len(mandatory)),
            "completedOn": header.get("completedOn"),
            "createdAt": header.get("createdAt"),
        }

    def start_induction(self, actor: CurrentUser, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.induction.manage", "hr.onboarding.manage")
        onboarding = self._require("hr.recruitment_onboarding", onboarding_id)
        existing = self._one(
            """
            SELECT id FROM hr.recruitment_task WITH (UPDLOCK, HOLDLOCK)
            WHERE onboarding_id=:id AND priority=N'Induction' AND name=:name
            """,
            {"id": onboarding_id, "name": _INDUCTION_PLAN},
        )
        if existing is not None:
            raise ApiError("Induction is already scheduled for this employee.")
        pre = self._one("SELECT TOP 1 * FROM hr.recruitment_prejoining WHERE offer_id=:id ORDER BY id DESC", {"id": onboarding["offer_id"]})
        if pre is None or pre["status"] != "Confirmed" or not pre.get("confirmedOn"):
            raise ApiError("Confirm joining before starting induction.")
        self._mark_onboarding_completed(onboarding_id, actor)
        current = self._require("hr.recruitment_onboarding", onboarding_id)
        if current["status"] not in {"Completed", "Joined"}:
            raise ApiError("Complete all six onboarding steps before starting induction.")
        start = _text(body, "startDate", 10)
        end = _text(body, "endDate", 10)
        owner_id = body.get("ownerEmployeeId")
        trainers = [int(item) for item in body.get("trainerIds") or [] if str(item).strip()]
        template = _text(body, "template", 30) or "STANDARD"
        try:
            start_on = date.fromisoformat(start)
            end_on = date.fromisoformat(end)
        except ValueError as exc:
            raise ApiError("Enter the induction start and end dates.") from exc
        joining = str(onboarding.get("joining_date") or pre.get("expectedJoining") or pre.get("confirmedOn"))[:10]
        if start_on < date.fromisoformat(joining):
            raise ApiError("Induction cannot start before the joining date.")
        if end_on < start_on:
            raise ApiError("The induction end date must be on or after the start date.")
        if not owner_id:
            raise ApiError("Choose the induction owner.")
        if not trainers:
            raise ApiError("Choose at least one trainer.")
        chosen = next((item for item in self._induction_templates() if item["code"] == template), None)
        if chosen is None:
            raise ApiError("Choose a training template.")
        status = "In Progress" if start_on <= date.today() else "Scheduled"
        remarks = json.dumps({
            "startDate": start_on.isoformat(),
            "endDate": end_on.isoformat(),
            "template": template,
            "trainers": trainers,
        })
        self._exec(
            """
            INSERT INTO hr.recruitment_task (onboarding_id, name, description, assigned_employee_id, due_on, priority, status, remarks, created_by_user_id)
            VALUES (:onboarding_id, :name, :description, :owner_id, :due_on, N'Induction', :status, :remarks, :user_id)
            """,
            {
                "onboarding_id": onboarding_id,
                "name": _INDUCTION_PLAN,
                "description": "Induction schedule for this employee.",
                "owner_id": int(owner_id),
                "due_on": end_on.isoformat(),
                "status": status,
                "remarks": remarks,
                "user_id": actor.id,
            },
        )
        for name, description, duration in ((item["name"], item["description"], item["duration"]) for item in chosen["sessions"]):
            self._exec(
                """
                INSERT INTO hr.recruitment_task (onboarding_id, name, description, assigned_employee_id, due_on, priority, status, remarks, created_by_user_id)
                VALUES (:onboarding_id, :name, :description, :trainer_id, :due_on, N'Induction', N'Open', :remarks, :user_id)
                """,
                {
                    "onboarding_id": onboarding_id,
                    "name": name,
                    "description": description,
                    "trainer_id": trainers[0],
                    "due_on": start_on.isoformat(),
                    "remarks": json.dumps({"time": "09:00", "duration": duration, "attendance": "", "feedback": "", "trainers": trainers}),
                    "user_id": actor.id,
                },
            )
        self._activity("onboarding", onboarding_id, f"Induction {status.lower()} from {start_on.isoformat()} to {end_on.isoformat()}.", actor)
        people = [int(owner_id), *trainers]
        if onboarding.get("employee_id"):
            people.append(int(onboarding["employee_id"]))
        self._notify("induction_scheduled", "onboarding", onboarding_id, "Induction has been scheduled.", people)
        self._db.commit()
        return self._induction_state(onboarding_id) or {"id": onboarding_id, "status": status}

    def induction_list(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.induction.view", "hr.induction.manage", "hr.onboarding.view", "hr.onboarding.manage")
        params = self._page(filters)
        stage = """
            CASE
              WHEN t.status = N'Completed' THEN N'Completed'
              WHEN t.status <> N'Cancelled' AND t.due_on < CAST(SYSUTCDATETIME() AS DATE) THEN N'Overdue'
              ELSE t.status
            END
        """
        shared = """
            FROM hr.recruitment_task t
            JOIN hr.recruitment_onboarding o ON o.id = t.onboarding_id
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN core.employee e ON e.id = o.employee_id
            LEFT JOIN core.employee owner ON owner.id = t.assigned_employee_id
            OUTER APPLY (
              SELECT COUNT(*) AS session_total,
                     SUM(CASE WHEN s.status = N'Completed' THEN 1 ELSE 0 END) AS session_done
              FROM hr.recruitment_task s
              WHERE s.onboarding_id = o.id AND s.priority = N'Induction' AND s.name <> t.name AND s.status <> N'Cancelled'
            ) sessions
            OUTER APPLY (
              SELECT TOP 1 LTRIM(RTRIM(te.first_name + N' ' + ISNULL(te.last_name, N''))) AS trainer_name
              FROM hr.recruitment_task s
              JOIN core.employee te ON te.id = s.assigned_employee_id
              WHERE s.onboarding_id = o.id AND s.priority = N'Induction' AND s.name <> t.name
              ORDER BY s.id
            ) trainer
            WHERE t.priority = N'Induction' AND t.name = :plan
              AND (:search IS NULL OR c.full_name LIKE :search OR e.employee_code LIKE :search OR f.offer_no LIKE :search)
              AND (:department_id IS NULL OR q.department_id = :department_id)
        """
        where = shared + f" AND (:status IS NULL OR ({stage}) = :status)"
        list_params = {
            "plan": _INDUCTION_PLAN,
            "search": params["search"],
            "department_id": params["department_id"],
            "status": params["status"],
            "offset": params["offset"],
            "limit": params["limit"],
        }
        items = self._rows(
            f"""
            SELECT o.id, o.joining_date, o.employee_id, c.full_name, e.employee_code, d.name AS department_name,
                   g.name AS designation_name, t.status, t.due_on AS end_date, t.created_at,
                   t.remarks, LTRIM(RTRIM(owner.first_name + N' ' + ISNULL(owner.last_name, N''))) AS owner_name,
                   trainer.trainer_name, ISNULL(sessions.session_total, 0) AS session_total,
                   ISNULL(sessions.session_done, 0) AS session_done, {stage} AS stage
            {where}
            ORDER BY t.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            list_params,
        )
        counts = self._one(
            f"""
            SELECT COUNT(*) AS all_count,
              SUM(CASE WHEN ({stage}) = N'Scheduled' THEN 1 ELSE 0 END) AS scheduled_count,
              SUM(CASE WHEN ({stage}) = N'In Progress' THEN 1 ELSE 0 END) AS progress_count,
              SUM(CASE WHEN ({stage}) = N'Completed' THEN 1 ELSE 0 END) AS completed_count,
              SUM(CASE WHEN ({stage}) = N'Overdue' THEN 1 ELSE 0 END) AS overdue_count
            {shared}
            """,
            {"plan": _INDUCTION_PLAN, "search": params["search"], "department_id": params["department_id"]},
        ) or {}
        total = self._one(f"SELECT COUNT(*) AS total {where}", {key: list_params[key] for key in ("plan", "search", "department_id", "status")})
        return {"items": items, "total": int((total or {}).get("total") or 0), "counts": counts}

    def update_induction_session(self, actor: CurrentUser, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        task = self._one(
            "SELECT * FROM hr.recruitment_task WHERE id=:id AND priority=N'Induction' AND name<>:name",
            {"id": task_id, "name": _INDUCTION_PLAN},
        )
        if task is None:
            raise NotFound("Induction session not found.")
        manages = actor.can("hr.induction.manage", "hr.onboarding.manage")
        try:
            extra = json.loads(task.get("remarks") or "{}")
        except json.JSONDecodeError:
            extra = {}
        trainers = [int(item) for item in extra.get("trainers") or []]
        assigned = task.get("assignedEmployeeId")
        is_trainer = actor.employee_id is not None and (actor.employee_id == assigned or actor.employee_id in trainers)
        if not manages and not (is_trainer and actor.can("hr.induction.view")):
            raise Forbidden("You can update only the induction sessions assigned to you.")
        status = _text(body, "status", 30) or ("Pending" if task["status"] == "Open" else task["status"])
        mapped = {"Pending": "Open", "In Progress": "In Progress", "Completed": "Completed", "Cancelled": "Cancelled"}.get(status)
        if mapped is None:
            raise ApiError("Session status must be Pending, In Progress, Completed or Cancelled.")
        if mapped == "Completed" and not manages and not is_trainer:
            raise Forbidden("Confirm the session before marking it completed.")
        extra.update({
            "time": str(body.get("startsAt") or extra.get("time") or "09:00")[:8],
            "duration": int(body.get("duration") or extra.get("duration") or 60),
            "attendance": str(body.get("attendance") if "attendance" in body else extra.get("attendance") or "")[:200],
            "feedback": str(body.get("feedback") if "feedback" in body else extra.get("feedback") or "")[:300],
            "trainers": trainers,
        })
        trainer_id = body.get("trainerId") or assigned
        due = str(body.get("sessionDate") or task.get("dueOn") or "")[:10] or None
        self._exec(
            """
            UPDATE hr.recruitment_task
            SET status=:status, assigned_employee_id=:trainer_id, due_on=:due_on, remarks=:remarks,
                completed_on=CASE WHEN :status=N'Completed' THEN CAST(SYSUTCDATETIME() AS DATE) ELSE NULL END,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {"id": task_id, "status": mapped, "trainer_id": trainer_id, "due_on": due, "remarks": json.dumps(extra), "user_id": actor.id},
        )
        self._activity("onboarding", int(task["onboardingId"]), f"Induction session {task['name']} set to {status}.", actor)
        self._db.commit()
        return {"id": task_id, "status": status}

    def complete_induction(self, actor: CurrentUser, onboarding_id: int) -> dict[str, Any]:
        self._need(actor, "hr.induction.manage", "hr.onboarding.manage")
        state = self._induction_state(onboarding_id)
        if state is None:
            raise ApiError("Start induction before completing it.")
        open_sessions = [item for item in state["sessions"] if item["status"] not in {"Completed", "Cancelled"}]
        if open_sessions or not state["sessions"]:
            raise ApiError("Complete every induction session before closing induction.")
        self._exec(
            """
            UPDATE hr.recruitment_task
            SET status=N'Completed', completed_on=CAST(SYSUTCDATETIME() AS DATE), updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE onboarding_id=:id AND priority=N'Induction' AND name=:name
            """,
            {"id": onboarding_id, "name": _INDUCTION_PLAN, "user_id": actor.id},
        )
        self._activity("onboarding", onboarding_id, f"IND|Completed|{datetime.now(UTC).replace(microsecond=0).isoformat()}", actor)
        self._activity("onboarding", onboarding_id, "Induction completed.", actor)
        self._db.commit()
        return self._induction_state(onboarding_id) or {"id": onboarding_id, "status": "Completed"}

    def convert(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage")
        onboarding = self._require("hr.recruitment_onboarding", _int(body, "onboardingId"))
        if onboarding["employee_id"]:
            raise ApiError("This candidate is already an employee.")
        induction = self._induction_state(int(onboarding["id"]))
        if induction is None or induction.get("status") != "Completed":
            raise ApiError("Complete induction before activating the employee.")
        open_tasks = self._one(
            f"SELECT COUNT(*) AS open_tasks FROM hr.recruitment_task WHERE onboarding_id=:id AND name IN ({_sql_names(_ONBOARDING_CHECKLIST)}) AND status NOT IN (N'Completed', N'Cancelled')",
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
        mobile_owner = self._employee_mobile_owner(candidate)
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
                mobile=None if mobile_owner else _mobile(candidate["mobile"]),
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
        joined = f"Joined as employee {detail.employee_code}. HR contact {hr_employee_id or 'not set'} is separate from the reporting manager."
        if mobile_owner:
            joined += f" The mobile was not copied because {mobile_owner} already uses it."
        self._activity("candidate", int(candidate["id"]), joined, actor)
        self._db.commit()
        return {"employeeId": detail.id, "employeeCode": detail.employee_code, "accountNote": _ACCOUNT_NOTE}

    def report(self, actor: CurrentUser, code: str, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.recruitment.report.view")
        builders = {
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
        self._need(actor, "hr.candidate.manage")
        raise ApiError("Resume parsing is not configured. Upload the resume and enter the candidate details.")

    # ------------------------------------------------------------------ helpers

    def _need(self, actor: CurrentUser, *codes: str) -> None:
        if not actor.can(*codes):
            raise Forbidden("You do not have permission for this action.")

    def _company_request_access(self, actor: CurrentUser) -> bool:
        """Company-wide department choice follows recruitment authority, not a role name."""
        return actor.can("hr.manpower.manage", "hr.recruitment.assign", "hr.recruitment.configure")

    def _branch_clause(self, actor: CurrentUser, column: str) -> str:
        if actor.branch_ids is None:
            return ""
        if not actor.branch_ids:
            return " AND 1 = 0"
        ids = ", ".join(str(int(branch_id)) for branch_id in actor.branch_ids)
        return f" AND {column} IN ({ids})"

    def _request_departments(self, actor: CurrentUser) -> list[dict[str, Any]]:
        """Assigned departments, or every active department inside the caller's branch scope."""
        if self._company_request_access(actor):
            return self._rows(
                f"""
                SELECT d.id, d.code, d.name
                FROM hr.department d
                WHERE d.is_active = 1
                  AND (
                    NOT EXISTS (
                      SELECT 1 FROM core.employee e
                      WHERE e.department_id = d.id AND e.is_active = 1 AND e.branch_id IS NOT NULL
                    )
                    OR EXISTS (
                      SELECT 1 FROM core.employee e
                      WHERE e.department_id = d.id AND e.is_active = 1
                        {self._branch_clause(actor, "e.branch_id")}
                    )
                  )
                ORDER BY d.name
                """
            )
        if actor.employee_id is None:
            return []
        return self._rows(
            """
            SELECT DISTINCT d.id, d.code, d.name
            FROM hr.department d
            WHERE d.is_active = 1
              AND (
                d.head_employee_id = :employee_id
                OR d.id = (SELECT department_id FROM core.employee WHERE id = :employee_id)
                OR d.id IN (
                    SELECT t.department_id FROM core.team t
                    WHERE t.is_active = 1 AND t.department_id IS NOT NULL AND t.team_lead_employee_id = :employee_id
                )
                OR d.id IN (
                    SELECT t.department_id
                    FROM core.team_member m
                    JOIN core.team t ON t.id = m.team_id
                    WHERE m.employee_id = :employee_id AND m.is_active = 1 AND t.is_active = 1
                      AND t.department_id IS NOT NULL
                      AND (m.to_date IS NULL OR m.to_date >= CAST(SYSUTCDATETIME() AS DATE))
                )
                OR d.id IN (
                    SELECT e.department_id FROM core.employee e
                    WHERE e.reporting_manager_id = :employee_id AND e.is_active = 1 AND e.department_id IS NOT NULL
                )
              )
            ORDER BY d.name
            """,
            {"employee_id": actor.employee_id},
        )

    def _request_managers(self, actor: CurrentUser) -> list[dict[str, Any]]:
        if not self._company_request_access(actor):
            if actor.employee_id is None:
                return []
            return self._rows(
                """
                SELECT id, LTRIM(RTRIM(first_name + N' ' + ISNULL(last_name, N''))) AS name
                FROM core.employee WHERE id = :employee_id
                """,
                {"employee_id": actor.employee_id},
            )
        return self._rows(
            f"""
            SELECT id, LTRIM(RTRIM(first_name + N' ' + ISNULL(last_name, N''))) AS name
            FROM core.employee e
            WHERE e.is_active = 1
              {self._branch_clause(actor, "e.branch_id")}
            ORDER BY e.first_name, e.last_name
            """
        )

    def _assert_request_department(self, actor: CurrentUser, department_id: int) -> None:
        allowed = {int(row["id"]) for row in self._request_departments(actor)}
        if department_id in allowed:
            return
        if not allowed and not self._company_request_access(actor):
            raise Forbidden(
                "No department is assigned to you. Ask an administrator to assign a department before creating a manpower request."
            )
        raise Forbidden("You can create a manpower request only for a department you are authorized to request for.")

    def _assert_request_manager(self, actor: CurrentUser, manager_id: int) -> None:
        allowed = {int(row["id"]) for row in self._request_managers(actor)}
        if manager_id not in allowed:
            raise Forbidden("Choose a requesting manager you are authorized to record.")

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
        if not re.fullmatch(r"hr\.recruitment_[a-z_]+", table) or not re.fullmatch(r"[a-z_]+", column):
            raise ApiError("Unknown record.")
        current = self._db.execute(
            text(
                f"SELECT MAX(TRY_CAST(SUBSTRING({column}, :start, 8) AS INT)) "
                f"FROM {table} WHERE {column} LIKE :prefix + '%'"
            ),
            {"prefix": prefix, "start": len(prefix) + 1},
        ).scalar()
        return f"{prefix}{int(current or 0) + 1:04d}"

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
        if kind == "request":
            salary = _money(row.get("salary_max"))
            rule_kind = "manpower"
        elif kind == "offer":
            salary = _money(row.get("annual_ctc"))
            rule_kind = kind
        else:
            salary = _money(row.get("salary_budget"))
            rule_kind = kind
        nxt = self._next_rule(rule_kind, int(row["department_id"]), salary, level)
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

    def _employee_mobile_owner(self, candidate: dict[str, Any]) -> str | None:
        email = candidate.get("email")
        if email:
            by_email = self._one(
                "SELECT TOP 1 employee_code FROM core.employee WHERE is_active=1 AND email=:email",
                {"email": email},
            )
            if by_email:
                raise ApiError(f"An employee already uses this email ({by_email['employeeCode']}). A new employee was not created.")
        mobile = _mobile(candidate.get("mobile"))
        if not mobile:
            return None
        by_mobile = self._one(
            "SELECT TOP 1 employee_code FROM core.employee WHERE is_active=1 AND mobile=:mobile",
            {"mobile": mobile},
        )
        return str(by_mobile["employeeCode"]) if by_mobile else None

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
