"""Recruitment lifecycle stored in hr.recruitment_* tables.

Approvers come from hr.recruitment_approval_rule. A reporting manager is not treated as an approver.
Salary fields are omitted unless the caller has hr.recruitment.salary.
External job portals are not connected. Resume text is read from an uploaded PDF, DOC, or DOCX.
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
# Previous names kept so an existing task is reused instead of copied again.
# Induction sessions live on the same task table and stay off the joining checklist.
_LEGACY_TASK_NAMES = {
    "PERSONAL": ("Personal information verification", "Employee ID creation", "Employee Profile Creation", "Employee ID Generation"),
    "DEPTSET": ("Department & Reporting Setup",),
    "ACCESS": ("System access request", "IT & System Access"),
    "ASSET": ("IT asset allocation", "Asset Allocation (Laptop, ID Card, etc.)"),
    "POLICY": ("Policy acknowledgement", "Policy Acknowledgement"),
}
_JOINING_TEMPLATE_SEEDS = (
    ("PERSONAL", "Employee ID Creation", "Create the employee profile and employee ID from the candidate record.", "Personal information verification"),
    ("ACCESS", "IT & System Access", "Request IT and system access. A sign-in account is still created in Administration.", "System access request"),
    ("ASSET", "Asset Allocation (Laptop, ID Card, etc.)", "Allocate the laptop, ID card and other joining assets.", "IT asset allocation"),
    ("POLICY", "Policy Acknowledgement", "Record acknowledgement of company policies.", "Policy acknowledgement"),
)
_DEPARTMENT_TEMPLATE = ("DEPTSET", "Department & Reporting Setup", "Set the department and reporting manager.", 7, "Medium")
_RETIRED_TEMPLATE_SEEDS = (
    ("DOCS", "Employee documentation"),
    ("EDU", "Educational verification"),
    ("EMP", "Employment verification"),
    ("BANK", "Bank details"),
    ("STAT", "Statutory information"),
    ("COC", "Code of Conduct acknowledgement"),
    ("DEPT", "Department induction"),
    ("HRIND", "HR induction"),
    ("MGRIND", "Manager induction"),
    ("TRAIN", "Training assignment"),
)
_INDUCTION_CODES = {"DEPT", "HRIND", "MGRIND", "TRAIN"}
_INDUCTION_SESSIONS = (
    "Induction plan",
    "Company Introduction & Overview",
    "HR Policies & Code of Conduct",
    "IT Systems & Tools Orientation",
    "Role, Team & Project Overview",
    "Department Orientation",
)
_TEMPLATE_ORDER = "CASE code WHEN N'PERSONAL' THEN 1 WHEN N'DEPTSET' THEN 2 WHEN N'ACCESS' THEN 3 WHEN N'ASSET' THEN 4 WHEN N'POLICY' THEN 5 ELSE 100 END"


def _task_key(name: object) -> str:
    return " ".join(str(name or "").casefold().split())


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _change(current: int, previous: int) -> int | None:
    if not previous:
        return None if current else 0
    return round((current - previous) * 100 / previous)


def _fit_remarks(extra: dict[str, Any]) -> str:
    payload = dict(extra)
    history = payload.get("history") if isinstance(payload.get("history"), list) else []
    payload["history"] = history[-4:]
    encoded = json.dumps(payload)
    while len(encoded) > 500 and payload["history"]:
        payload["history"] = payload["history"][1:]
        encoded = json.dumps(payload)
    for key, limit in (("feedback", 80), ("attendance", 80), ("note", 80)):
        if len(encoded) <= 500:
            break
        payload[key] = str(payload.get(key) or "")[:limit]
        encoded = json.dumps(payload)
    return encoded if len(encoded) <= 500 else json.dumps({"history": payload.get("history") or [], "progress": payload.get("progress") or 0})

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
        if self._sync_all_checklists(actor):
            self._db.commit()
        return {
            "openRequisitions": self._posting_requisitions(actor),
            "approvedRequests": self._rows(
                """
                SELECT r.id,
                       r.request_no + N' · ' + ISNULL(g.name, d.name) AS name,
                       r.department_id, r.designation_id, r.branch_id, r.manager_employee_id,
                       r.employment_type, r.positions, ISNULL(g.name, r.request_no) AS job_title,
                       r.status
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
            "companies": self._rows(
                """
                SELECT id, code, legal_name AS name, employee_code_prefix
                FROM core.company
                WHERE is_active = 1
                ORDER BY CASE WHEN legal_name = N'Trishul' OR code = N'TRISHUL' THEN 0 ELSE 1 END, legal_name
                """
            ),
            "teams": self._rows("SELECT id, name, department_id, branch_id FROM core.team WHERE is_active = 1 ORDER BY name"),
            "employees": self._rows(
                """
                SELECT e.id, e.employee_code,
                       LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS name,
                       d.name AS department_name, g.name AS designation_name
                FROM core.employee e
                LEFT JOIN hr.department d ON d.id = e.department_id
                LEFT JOIN hr.designation g ON g.id = e.designation_id
                WHERE e.is_active = 1
                ORDER BY e.first_name, e.last_name
                """
            ),
            "stages": self._rows("SELECT id, code, name, sequence_no FROM hr.recruitment_stage WHERE is_active = 1 ORDER BY sequence_no"),
            "sources": self._rows("SELECT id, code, name FROM hr.recruitment_source WHERE is_active = 1 ORDER BY name"),
            "institutions": self._rows("SELECT id, code, name FROM hr.recruitment_institution WHERE is_active = 1 ORDER BY name"),
            "rounds": self._ordered_rounds(),
            "criteria": self._rows("SELECT id, code, name FROM hr.recruitment_criterion WHERE is_active = 1 ORDER BY name"),
            "documentTypes": self._document_types(active_only=False),
            "offerTemplates": self._rows("SELECT id, code, name, validity_days FROM hr.recruitment_offer_template WHERE is_active = 1 ORDER BY name"),
            "taskTemplates": self._rows(
                f"""
                SELECT id, code, name, description, due_days, priority, is_active
                FROM hr.recruitment_task_template
                ORDER BY is_active DESC, {_TEMPLATE_ORDER}, id
                """
            ),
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
            **self._dashboard_screen(actor, filters, where_req, params),
        }

    def _dashboard_screen(self, actor: CurrentUser, filters: dict[str, Any], where_req: str, params: dict[str, Any]) -> dict[str, Any]:
        start, end = _day(filters.get("dateFrom")), _day(filters.get("dateTo"))
        if start and end and start > end:
            start, end = end, start
        span = (end - start).days if start and end else 29
        previous_end = start - timedelta(days=1) if start else None
        previous_start = previous_end - timedelta(days=span) if previous_end else None
        period = {
            "date_from": start,
            "date_to": end,
            "prev_from": previous_start,
            "prev_to": previous_end,
            **params,
        }
        dated = " AND (:date_from IS NULL OR {column} >= :date_from) AND (:date_to IS NULL OR {column} <= :date_to) "
        applicants = self._count(
            f"""
            SELECT COUNT(DISTINCT a.id) AS value
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE 1 = 1 {where_req} {dated.format(column='COALESCE(a.applied_on, CAST(a.created_at AS DATE))')}
            """,
            period,
        )
        applicants_previous = self._count(
            f"""
            SELECT COUNT(DISTINCT a.id) AS value
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE 1 = 1 {where_req}
              AND (:prev_from IS NULL OR COALESCE(a.applied_on, CAST(a.created_at AS DATE)) >= :prev_from)
              AND (:prev_to IS NULL OR COALESCE(a.applied_on, CAST(a.created_at AS DATE)) <= :prev_to)
            """,
            period,
        )
        interviews = self._count(
            f"""
            SELECT COUNT(DISTINCT i.id) AS value
            FROM hr.recruitment_interview i
            JOIN hr.recruitment_application a ON a.id = i.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE i.status <> N'Cancelled' {where_req} {dated.format(column='i.interview_date')}
            """,
            period,
        )
        interviews_previous = self._count(
            f"""
            SELECT COUNT(DISTINCT i.id) AS value
            FROM hr.recruitment_interview i
            JOIN hr.recruitment_application a ON a.id = i.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE i.status <> N'Cancelled' {where_req}
              AND (:prev_from IS NULL OR i.interview_date >= :prev_from)
              AND (:prev_to IS NULL OR i.interview_date <= :prev_to)
            """,
            period,
        )
        accepted = self._count(
            f"""
            SELECT COUNT(DISTINCT o.application_id) AS value
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE o.is_active = 1 AND o.status = N'Accepted' {where_req} {dated.format(column='CAST(o.created_at AS DATE)')}
            """,
            period,
        )
        accepted_previous = self._count(
            f"""
            SELECT COUNT(DISTINCT o.application_id) AS value
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE o.is_active = 1 AND o.status = N'Accepted' {where_req}
              AND (:prev_from IS NULL OR CAST(o.created_at AS DATE) >= :prev_from)
              AND (:prev_to IS NULL OR CAST(o.created_at AS DATE) <= :prev_to)
            """,
            period,
        )
        joined = self._count(
            f"""
            SELECT COUNT(DISTINCT n.id) AS value
            FROM hr.recruitment_onboarding n
            JOIN hr.recruitment_application a ON a.id = n.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE n.status IN (N'Joined', N'Completed') {where_req} {dated.format(column='CAST(n.created_at AS DATE)')}
            """,
            period,
        )
        joined_previous = self._count(
            f"""
            SELECT COUNT(DISTINCT n.id) AS value
            FROM hr.recruitment_onboarding n
            JOIN hr.recruitment_application a ON a.id = n.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE n.status IN (N'Joined', N'Completed') {where_req}
              AND (:prev_from IS NULL OR CAST(n.created_at AS DATE) >= :prev_from)
              AND (:prev_to IS NULL OR CAST(n.created_at AS DATE) <= :prev_to)
            """,
            period,
        )
        open_positions = self._count(
            f"""
            SELECT ISNULL(SUM(CASE WHEN q.vacancies > q.filled_count THEN q.vacancies - q.filled_count ELSE 0 END), 0) AS value
            FROM hr.recruitment_requisition q
            WHERE q.is_active = 1 AND q.status = N'Open' {where_req}
            """,
            params,
        )
        pipeline_rows = self._rows(
            f"""
            SELECT CASE
                     WHEN a.status IN (N'Applied', N'New', N'New Application') THEN N'Applied'
                     WHEN a.status IN (N'Under Screening', N'Screening') THEN N'Screening'
                     WHEN a.status IN (N'Shortlisted', N'Moved to Interview', N'Interview', N'Interview Scheduled') THEN N'Interview'
                     WHEN a.status IN (N'Pending Selection', N'Selected') THEN N'Selection'
                     WHEN a.status = N'Offer' THEN N'Offer'
                     WHEN a.status = N'Pre-Joining' THEN N'Pre-Joining'
                     WHEN a.status IN (N'Onboarding', N'Joined', N'Hired') THEN N'Hired'
                     ELSE a.status
                   END AS label,
                   COUNT(DISTINCT a.id) AS value
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE 1 = 1 {where_req} {dated.format(column='COALESCE(a.applied_on, CAST(a.created_at AS DATE))')}
            GROUP BY CASE
                     WHEN a.status IN (N'Applied', N'New', N'New Application') THEN N'Applied'
                     WHEN a.status IN (N'Under Screening', N'Screening') THEN N'Screening'
                     WHEN a.status IN (N'Shortlisted', N'Moved to Interview', N'Interview', N'Interview Scheduled') THEN N'Interview'
                     WHEN a.status IN (N'Pending Selection', N'Selected') THEN N'Selection'
                     WHEN a.status = N'Offer' THEN N'Offer'
                     WHEN a.status = N'Pre-Joining' THEN N'Pre-Joining'
                     WHEN a.status IN (N'Onboarding', N'Joined', N'Hired') THEN N'Hired'
                     ELSE a.status
                   END
            """,
            period,
        )
        pipeline_total = sum(int(row.get("value") or 0) for row in pipeline_rows) or 1
        order = {name: index for index, name in enumerate(("Applied", "Screening", "Interview", "Selection", "Offer", "Pre-Joining", "Hired", "On Hold", "Rejected"))}
        pipeline = sorted(pipeline_rows, key=lambda row: order.get(str(row.get("label")), 50))
        for row in pipeline:
            row["conversion"] = round(int(row.get("value") or 0) * 100 / pipeline_total)
        trend_end = end or date.today()
        trend_start = date(trend_end.year, trend_end.month, 1)
        for _ in range(5):
            trend_start = date(trend_start.year - 1, 12, 1) if trend_start.month == 1 else date(trend_start.year, trend_start.month - 1, 1)
        applications = {
            row["label"]: int(row["value"] or 0)
            for row in self._rows(
                f"""
                SELECT FORMAT(COALESCE(a.applied_on, CAST(a.created_at AS DATE)), 'yyyy-MM') AS label, COUNT(DISTINCT a.id) AS value
                FROM hr.recruitment_application a
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE COALESCE(a.applied_on, CAST(a.created_at AS DATE)) >= :trend_from
                  AND COALESCE(a.applied_on, CAST(a.created_at AS DATE)) <= :trend_to {where_req}
                GROUP BY FORMAT(COALESCE(a.applied_on, CAST(a.created_at AS DATE)), 'yyyy-MM')
                """,
                {**params, "trend_from": trend_start, "trend_to": trend_end},
            )
        }
        hires = {
            row["label"]: int(row["value"] or 0)
            for row in self._rows(
                f"""
                SELECT FORMAT(n.created_at, 'yyyy-MM') AS label, COUNT(DISTINCT n.id) AS value
                FROM hr.recruitment_onboarding n
                JOIN hr.recruitment_application a ON a.id = n.application_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE n.status IN (N'Joined', N'Completed')
                  AND CAST(n.created_at AS DATE) >= :trend_from
                  AND CAST(n.created_at AS DATE) <= :trend_to {where_req}
                GROUP BY FORMAT(n.created_at, 'yyyy-MM')
                """,
                {**params, "trend_from": trend_start, "trend_to": trend_end},
            )
        }
        trend = []
        cursor = trend_start
        while cursor <= trend_end:
            key = f"{cursor.year:04d}-{cursor.month:02d}"
            trend.append({"label": cursor.strftime("%b"), "applications": applications.get(key, 0), "hires": hires.get(key, 0)})
            cursor = date(cursor.year + 1, 1, 1) if cursor.month == 12 else date(cursor.year, cursor.month + 1, 1)
        hire_days = self._one(
            f"""
            SELECT AVG(CAST(DATEDIFF(day, a.applied_on, CAST(c.created_at AS DATE)) AS DECIMAL(10, 1))) AS days
            FROM hr.recruitment_conversion c
            JOIN hr.recruitment_application a ON a.id = c.application_id
            JOIN hr.recruitment_requisition q ON q.id = c.requisition_id
            WHERE a.applied_on IS NOT NULL {where_req} {dated.format(column='CAST(c.created_at AS DATE)')}
            """,
            period,
        )
        shortlist_days = self._one(
            f"""
            SELECT AVG(CAST(DATEDIFF(day, a.applied_on, CAST(s.created_at AS DATE)) AS DECIMAL(10, 1))) AS days
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            CROSS APPLY (
                SELECT MIN(created_at) AS created_at FROM hr.recruitment_screening WHERE application_id = a.id
            ) s
            WHERE a.applied_on IS NOT NULL AND s.created_at IS NOT NULL {where_req}
              {dated.format(column='COALESCE(a.applied_on, CAST(a.created_at AS DATE))')}
            """,
            period,
        )
        outcomes = self._one(
            f"""
            SELECT
              COUNT(DISTINCT CASE WHEN o.status = N'Accepted' THEN o.application_id END) AS accepted,
              COUNT(DISTINCT CASE WHEN o.status IN (N'Accepted', N'Declined', N'Expired', N'Withdrawn') THEN o.application_id END) AS decided
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            WHERE o.is_active = 1 {where_req} {dated.format(column='CAST(o.created_at AS DATE)')}
            """,
            period,
        ) or {}
        decided = int(outcomes.get("decided") or 0)
        acceptance = None if not decided else round(int(outcomes.get("accepted") or 0) * 100 / decided)
        job_status = str(filters.get("jobStatus") or "Open")
        job_department = int(filters["jobDepartment"]) if str(filters.get("jobDepartment") or "").isdigit() else None
        job_search = str(filters.get("jobSearch") or "").strip()
        job_page = max(int(filters.get("jobPage") or 1), 1)
        job_params = {
            **params,
            "job_status": None if job_status in {"", "All"} else job_status,
            "job_department": job_department,
            "job_search": f"%{job_search}%" if job_search else None,
            "offset": (job_page - 1) * 5,
        }
        job_where = f"""
            FROM hr.recruitment_requisition q
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            LEFT JOIN core.employee m ON m.id = q.hiring_manager_employee_id
            WHERE q.is_active = 1 {where_req}
              AND (:job_status IS NULL OR q.status = :job_status)
              AND (:job_department IS NULL OR q.department_id = :job_department)
              AND (:job_search IS NULL OR q.job_title LIKE :job_search OR q.requisition_no LIKE :job_search)
        """
        jobs = self._rows(
            f"""
            SELECT q.id, q.job_title, q.status, d.name AS department_name, b.name AS location,
                   NULLIF(LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))), N'') AS hiring_manager,
                   (SELECT COUNT(DISTINCT a.id) FROM hr.recruitment_application a WHERE a.requisition_id = q.id) AS applicants,
                   DATEDIFF(day, COALESCE(q.open_date, CAST(q.created_at AS DATE)), CAST(SYSUTCDATETIME() AS DATE)) AS ageing_days
            {job_where}
            ORDER BY q.id DESC OFFSET :offset ROWS FETCH NEXT 5 ROWS ONLY
            """,
            job_params,
        )
        job_total = self._count(f"SELECT COUNT(DISTINCT q.id) AS value {job_where}", job_params)
        sources = self._rows(
            f"""
            SELECT ISNULL(s.name, N'Not set') AS label, COUNT(DISTINCT a.id) AS value
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.recruitment_source s ON s.id = a.source_id
            WHERE 1 = 1 {where_req} {dated.format(column='COALESCE(a.applied_on, CAST(a.created_at AS DATE))')}
            GROUP BY s.name
            ORDER BY COUNT(DISTINCT a.id) DESC
            """,
            period,
        )
        timeline = self._rows(
            """
            SELECT TOP 12 a.id, a.message, a.created_at, a.entity_type AS stage,
                   COALESCE(
                     NULLIF(LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))), N''),
                     u.username,
                     N'Recruitment'
                   ) AS actor_line
            FROM hr.recruitment_activity a
            LEFT JOIN core.app_user u ON u.id = a.created_by_user_id
            LEFT JOIN core.employee e ON e.id = u.employee_id
            WHERE (:date_from IS NULL OR CAST(a.created_at AS DATE) >= :date_from)
              AND (:date_to IS NULL OR CAST(a.created_at AS DATE) <= :date_to)
            ORDER BY a.id DESC
            """,
            period,
        )
        return {
            "period": {"from": start.isoformat() if start else None, "to": end.isoformat() if end else None},
            "comparisons": {
                "openPositions": {"value": open_positions, "previous": open_positions, "changePercent": None},
                "applicants": {"value": applicants, "previous": applicants_previous, "changePercent": _change(applicants, applicants_previous)},
                "interviews": {"value": interviews, "previous": interviews_previous, "changePercent": _change(interviews, interviews_previous)},
                "offersAccepted": {"value": accepted, "previous": accepted_previous, "changePercent": _change(accepted, accepted_previous)},
                "joined": {"value": joined, "previous": joined_previous, "changePercent": _change(joined, joined_previous)},
            },
            "pipeline": pipeline,
            "trend": trend,
            "performance": {
                "timeToHireDays": None if not hire_days or hire_days.get("days") is None else round(float(hire_days["days"]), 1),
                "offerAcceptanceRate": acceptance,
                "timeToShortlistDays": None if not shortlist_days or shortlist_days.get("days") is None else round(float(shortlist_days["days"]), 1),
            },
            "openJobs": {"items": jobs, "total": job_total},
            "departments": self._rows("SELECT id, name FROM hr.department WHERE is_active = 1 ORDER BY name"),
            "sources": sources,
            "timeline": timeline,
        }

    def _count(self, sql: str, params: dict[str, Any]) -> int:
        row = self._one(sql, params) or {}
        return int(row.get("value") or 0)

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
        if request["status"] not in {"Open", "Approved"}:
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
        if actor.can("hr.candidate.view", "hr.candidate.manage"):
            scope, me = self._scope(actor)
        elif actor.can("hr.team.recruitment.view", "hr.recruitment.approve", "hr.selection.view", "hr.selection.manage"):
            scope, me = 0, actor.employee_id or 0
        else:
            self._need(actor, "hr.candidate.view", "hr.candidate.manage")
            scope, me = self._scope(actor)
        stages = {
            "new": ("Applied", "New", "New Application"),
            "screening": ("Under Screening", "Screening"),
            "shortlisted": ("Shortlisted",),
            "interview": ("Moved to Interview", "Interview", "Interview Scheduled"),
            "selected": ("Selected", "Pending Selection"),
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
                SELECT TOP 1 a.status, a.applied_on, q.job_title, q.id AS requisition_id, q.department_id, d.name AS department_name
                FROM hr.recruitment_application a
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                LEFT JOIN hr.department d ON d.id = q.department_id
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
                   app.job_title, app.department_name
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
              SUM(CASE WHEN COALESCE(app.status, c.status) IN (N'Selected', N'Pending Selection') THEN 1 ELSE 0 END) AS selected_count,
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
        requisition_id = int(body["requisitionId"]) if str(body.get("requisitionId") or "").isdigit() else None
        if requisition_id and not self._one(
            "SELECT id FROM hr.recruitment_application WHERE candidate_id=:candidate_id AND requisition_id=:requisition_id",
            {"candidate_id": candidate_id, "requisition_id": requisition_id},
        ):
            requisition = self._require("hr.recruitment_requisition", requisition_id)
            if requisition["status"] != "Open":
                raise ApiError("Applications are accepted only for an open requisition.")
            self._exec(
                """
                INSERT INTO hr.recruitment_application (candidate_id, requisition_id, source_id, applied_on, status, created_by_user_id)
                VALUES (:candidate_id, :requisition_id, :source_id, CAST(SYSUTCDATETIME() AS DATE), N'Applied', :user_id)
                """,
                {
                    "candidate_id": candidate_id,
                    "requisition_id": requisition_id,
                    "source_id": values.get("source_id"),
                    "user_id": actor.id,
                },
            )
            self._activity("candidate", int(candidate_id), f"Applied to {requisition['requisition_no']}.", actor)
        self._db.commit()
        return {"id": candidate_id}

    def candidate(self, actor: CurrentUser, candidate_id: int) -> dict[str, Any]:
        if not actor.can("hr.candidate.view", "hr.candidate.manage", "hr.selection.view", "hr.selection.manage"):
            if not self._assigned_selection_reader(actor, candidate_id):
                self._need(actor, "hr.candidate.view", "hr.candidate.manage")
        moved = False
        for application in self._rows(
            "SELECT id FROM hr.recruitment_application WHERE candidate_id=:id AND is_active=1",
            {"id": candidate_id},
        ):
            moved = self._promote_final_selection(actor, int(application["id"])) or moved
        if moved:
            self._db.commit()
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
                WHERE d.candidate_id=:id ORDER BY d.id DESC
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
            "selections": self._selection_rows(actor, candidate_id),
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
        path = _ROOT / row["storageKey"]
        if not path.is_file():
            raise NotFound("The file is no longer on this server.")
        return path, row["fileName"], row["contentType"]

    def verify_document(self, actor: CurrentUser, document_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.background.manage")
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
        document = self._one("SELECT candidate_id, file_name FROM hr.recruitment_document WHERE id=:id", {"id": document_id})
        if document:
            self._activity("candidate", int(document["candidateId"]), f"{document['fileName']} marked {status}.", actor)
        self._db.commit()
        return {"id": document_id, "verificationStatus": status}

    def _require_screening_vacancy(self, requisition_id: int) -> None:
        """Block a new screening when approved headcount is already taken by hires or active candidates."""
        row = self._one(
            """
            SELECT q.id, q.status, q.vacancies, q.filled_count,
                   (
                     SELECT COUNT(*)
                     FROM hr.recruitment_application hired
                     WHERE hired.requisition_id = q.id AND hired.is_active = 1
                       AND hired.status IN (N'Hired', N'Joined')
                   ) AS hired_count,
                   (
                     SELECT COUNT(*)
                     FROM hr.recruitment_application active
                     WHERE active.requisition_id = q.id AND active.is_active = 1
                       AND active.status NOT IN (
                         N'Applied', N'New', N'New Application',
                         N'Rejected', N'Withdrawn', N'Hired', N'Joined'
                       )
                   ) AS committed_count
            FROM hr.recruitment_requisition q WITH (UPDLOCK, HOLDLOCK)
            WHERE q.id = :id AND q.is_active = 1
            """,
            {"id": requisition_id},
        )
        if row is None or str(row.get("status") or "") != "Open":
            raise ApiError("This requisition has no remaining open vacancy. Expand it with configuration permission before converting.")
        hired = max(int(row.get("filledCount") or 0), int(row.get("hiredCount") or 0))
        if hired + int(row.get("committedCount") or 0) >= int(row.get("vacancies") or 0):
            raise ApiError("This requisition has no remaining open vacancy. Expand it with configuration permission before converting.")

    def start_screening(self, actor: CurrentUser, application_id: int) -> dict[str, Any]:
        self._need(actor, "hr.candidate.screen.manage")
        application = self._require("hr.recruitment_application", application_id)
        stage = str(application.get("status") or "")
        if stage in {"Under Screening", "Screening"}:
            return {"id": application_id, "status": "Under Screening"}
        if stage not in {"Applied", "New", "New Application"}:
            raise ApiError("Only a new application can be moved into screening.")
        self._require_screening_vacancy(int(application["requisition_id"]))
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Under Screening', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": application_id, "user_id": actor.id},
        )
        self._exec(
            "UPDATE hr.recruitment_candidate SET status=N'Under Screening', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": application["candidate_id"], "user_id": actor.id},
        )
        self._activity("application", application_id, "Moved to screening.", actor)
        self._db.commit()
        return {"id": application_id, "status": "Under Screening"}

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
        if stage in {"Applied", "New", "New Application"}:
            self._require_screening_vacancy(int(application["requisition_id"]))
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
        return self._rows("SELECT id, code, name, sequence_no FROM hr.recruitment_round WHERE is_active = 1 ORDER BY sequence_no, id")

    def _round_cards(self, candidate_id: int) -> list[dict[str, Any]]:
        configured = self._rows(
            "SELECT id, code, name, sequence_no, is_active FROM hr.recruitment_round ORDER BY sequence_no, id"
        )
        interviews = self._rows(
            """
            SELECT i.id, i.interview_no, i.application_id, i.round_id, i.interview_date, i.start_time, i.end_time,
                   i.mode, i.place_or_link, i.instructions, i.status,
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
                     SELECT TOP 1 f.recommendation, f.strengths, f.improvements, f.comments, f.scores,
                            LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS interviewer_name
                     FROM hr.recruitment_feedback f
                     JOIN core.employee e ON e.id = f.interviewer_employee_id
                     WHERE f.interview_id = i.id AND f.submitted = 1
                     ORDER BY f.id DESC
                     FOR JSON PATH, WITHOUT_ARRAY_WRAPPER
                   ) AS feedback
            FROM hr.recruitment_interview i
            JOIN hr.recruitment_application a ON a.id = i.application_id
            WHERE a.candidate_id = :id
            ORDER BY i.id
            """,
            {"id": candidate_id},
        )

        def parsed(value: Any) -> Any:
            if isinstance(value, (dict, list)):
                return value
            if not isinstance(value, str) or not value.strip():
                return None
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return None

        def panel_names(value: Any) -> str:
            rows = parsed(value)
            if not isinstance(rows, list):
                return ""
            return ", ".join(str(item.get("name") or "").strip() for item in rows if str(item.get("name") or "").strip())

        def rating(value: Any) -> str | None:
            scores = parsed(value)
            if not isinstance(scores, dict):
                return None
            numbers = []
            for item in scores.values():
                try:
                    number = float(item)
                except (TypeError, ValueError):
                    continue
                if number > 0:
                    numbers.append(number)
            if not numbers:
                return None
            return f"{sum(numbers) / len(numbers):.1f}/5"

        used = {item.get("roundId") for item in interviews if item.get("roundId")}
        active_rounds = [row for row in configured if row.get("isActive")]
        final_id = active_rounds[-1]["id"] if active_rounds else None
        visible = [row for row in configured if row.get("isActive") or row.get("id") in used]
        latest: dict[Any, dict[str, Any]] = {}
        for item in interviews:
            if item.get("status") == "Cancelled" or not item.get("roundId"):
                continue
            latest[item["roundId"]] = item

        def decision_of(round_id: Any) -> str:
            interview = latest.get(round_id)
            note = parsed(interview.get("feedback")) if interview else None
            return str((note or {}).get("recommendation") or "")

        cards = []
        for round_row in visible:
            active = latest.get(round_row["id"])
            note = parsed(active.get("feedback")) if active else None
            decision = str((note or {}).get("recommendation") or "")
            raw = str(active["status"]) if active else ""
            if active is None:
                label = "Not Scheduled"
            elif raw in {"Scheduled", "Rescheduled", "In Progress"}:
                label = "Scheduled"
            elif raw == "Completed" and not note:
                label = "Pending Feedback"
            elif decision in {"Selected", "Next Round"}:
                label = "Selected"
            elif decision == "Rejected":
                label = "Rejected"
            elif decision == "Hold":
                label = "On Hold"
            elif raw == "Completed":
                label = "Completed"
            else:
                label = raw or "Not Scheduled"
            earlier = [
                row for row in configured
                if (row["sequenceNo"], row["id"]) < (round_row["sequenceNo"], round_row["id"])
                and (row.get("isActive") or row["id"] in used)
            ]
            previous_ready = not earlier or decision_of(earlier[-1]["id"]) == "Next Round"
            interviewer = str((note or {}).get("interviewer_name") or "").strip() or panel_names(active.get("panel") if active else None)
            feedback = str((note or {}).get("strengths") or (note or {}).get("comments") or "").strip()
            cards.append({
                "roundId": round_row["id"],
                "code": round_row["code"],
                "name": round_row["name"],
                "sequenceNo": round_row["sequenceNo"],
                "roundNo": round_row["sequenceNo"],
                "title": round_row["name"],
                "isActive": bool(round_row.get("isActive")),
                "finalRound": round_row["id"] == final_id,
                "workflowStatus": label,
                "canSchedule": active is None and bool(round_row.get("isActive")) and previous_ready,
                "awaitingDecision": bool(note) and decision in {"", "Pending"},
                "interviewId": active["id"] if active else None,
                "interviewNo": active["interviewNo"] if active else None,
                "interviewDate": active["interviewDate"] if active else None,
                "startTime": active["startTime"] if active else None,
                "endTime": active["endTime"] if active else None,
                "mode": active["mode"] if active else None,
                "placeOrLink": active["placeOrLink"] if active else None,
                "instructions": active["instructions"] if active else None,
                "panel": active.get("panel") if active else None,
                "interviewerName": interviewer or None,
                "rating": rating((note or {}).get("scores")) if note else None,
                "recommendation": decision or None,
                "feedback": feedback or None,
                "rawStatus": raw or None,
            })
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
            WHERE r.sequence_no < :sequence_no
              AND (
                r.is_active = 1
                OR EXISTS (
                  SELECT 1 FROM hr.recruitment_interview prev
                  WHERE prev.round_id = r.id AND prev.application_id = :application_id AND prev.status <> N'Cancelled'
                )
              )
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
            raise ApiError("The previous round must be selected for the next round before this round can be scheduled.")

    def _create_interview(self, application: dict[str, Any], round_id: Any, values: dict[str, Any]) -> tuple[int, bool]:
        """Insert one interview. A repeated click returns the interview already stored for that round."""
        for _attempt in range(3):
            self._guard_round(int(application["id"]), int(round_id), None)
            values["interview_no"] = self._next("hr.recruitment_interview", "interview_no", f"INT-{date.today().year}-")
            try:
                created_id = self._insert(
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
                return created_id, True
            except IntegrityError:
                self._db.rollback()
                existing = self._one(
                    """
                    SELECT id FROM hr.recruitment_interview
                    WHERE application_id = :application_id AND round_id = :round_id AND status <> N'Cancelled'
                    """,
                    {"application_id": int(application["id"]), "round_id": int(round_id)},
                )
                if existing:
                    return int(existing["id"]), False
        raise ApiError("The interview could not be scheduled. Try again.")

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
            interview_id, created = self._create_interview(application, round_id, values)
            if not created:
                return {"id": interview_id}
            event = "interview_scheduled"
            self._exec(
                """
                UPDATE hr.recruitment_application
                SET status=N'Moved to Interview', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                  AND status IN (N'Applied', N'New', N'New Application', N'Under Screening', N'Screening', N'Shortlisted')
                """,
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
        final = self._one(
            "SELECT TOP 1 id FROM hr.recruitment_round WHERE is_active = 1 ORDER BY sequence_no DESC, id DESC"
        )
        is_final = final is not None and int(final["id"]) == int(interview["round_id"])
        decision = _text(body, "decision", 20)
        allowed = {"Selected", "Rejected", "Hold"} if is_final else {"Next Round", "Rejected", "Hold"}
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
        elif decision == "Selected" and is_final:
            self._promote_final_selection(actor, int(interview["application_id"]))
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

    def _assigned_selection_reader(self, actor: CurrentUser, candidate_id: int) -> bool:
        if actor.employee_id is None:
            return False
        return self._one(
            """
            SELECT TOP 1 a.id
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            WHERE a.candidate_id = :id
              AND (
                q.hiring_manager_employee_id = :me
                OR d.head_employee_id = :me
                OR EXISTS (
                  SELECT 1
                  FROM hr.recruitment_selection s
                  JOIN hr.recruitment_decision dec ON dec.entity_type = N'selection' AND dec.entity_id = s.id
                  WHERE s.application_id = a.id
                    AND dec.approver_employee_id = :me
                    AND dec.action IN (N'Pending', N'Hold')
                )
              )
            """,
            {"id": candidate_id, "me": actor.employee_id},
        ) is not None

    def _selection_job(self, application_id: int) -> dict[str, Any]:
        return self._one(
            """
            SELECT q.hiring_manager_employee_id, d.head_employee_id,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS hiring_manager_name
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.employee m ON m.id = q.hiring_manager_employee_id
            WHERE a.id = :id
            """,
            {"id": application_id},
        ) or {}

    def _level_decision(self, selection_id: int, level: int) -> dict[str, Any] | None:
        return self._one(
            """
            SELECT TOP 1 id, action, approver_employee_id, decided_by_user_id
            FROM hr.recruitment_decision WITH (UPDLOCK, HOLDLOCK)
            WHERE entity_type = N'selection' AND entity_id = :id AND level_no = :level
            ORDER BY id DESC
            """,
            {"id": selection_id, "level": level},
        )

    def _active_approver(self, employee_id: int, role: str) -> int:
        if not employee_id:
            raise ApiError(f"This requisition has no {role}. Assign one before continuing this approval.")
        row = self._one(
            "SELECT id, status, is_active FROM core.employee WHERE id=:id",
            {"id": employee_id},
        )
        if row is None or not row.get("isActive") or str(row.get("status") or "") != "Active":
            raise ApiError(f"The {role} is missing or inactive. Assign an active employee before continuing this approval.")
        return int(row["id"])

    def _store_selection(self, actor: CurrentUser, application: dict[str, Any], latest: dict[str, Any] | None, decision: str, remarks: str | None, body: dict[str, Any]) -> int:
        if latest:
            self._exec(
                "UPDATE hr.recruitment_selection SET decision=:decision, remarks=:remarks WHERE id=:id",
                {"id": latest["id"], "decision": decision, "remarks": remarks},
            )
            return int(latest["id"])
        return self._insert(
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
                "remarks": remarks,
                "user_id": actor.id,
            },
        )

    def _set_selection_status(self, actor: CurrentUser, application: dict[str, Any], status: str) -> None:
        self._exec(
            "UPDATE hr.recruitment_application SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": application["id"], "status": status, "user_id": actor.id},
        )
        self._exec(
            """
            UPDATE hr.recruitment_candidate
            SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id AND status NOT IN (N'Joined', N'Hired')
            """,
            {"id": application["candidate_id"], "status": status, "user_id": actor.id},
        )

    def _promote_final_selection(self, actor: CurrentUser, application_id: int) -> bool:
        """Move every candidate whose final configured round is completed as Selected into Selection."""
        application = self._require("hr.recruitment_application", application_id)
        if not application.get("is_active", True):
            return False
        stage = str(application.get("status") or "")
        if stage not in {"Shortlisted", "Moved to Interview", "Interview", "Interview Scheduled"}:
            return False
        final = self._one("SELECT TOP 1 id FROM hr.recruitment_round WHERE is_active = 1 ORDER BY sequence_no DESC, id DESC")
        if final is None:
            return False
        interview = self._one(
            """
            SELECT TOP 1 i.status, f.recommendation
            FROM hr.recruitment_interview i
            OUTER APPLY (
                SELECT TOP 1 recommendation
                FROM hr.recruitment_feedback
                WHERE interview_id = i.id AND submitted = 1
                ORDER BY id DESC
            ) f
            WHERE i.application_id = :application_id AND i.round_id = :round_id AND i.status <> N'Cancelled'
            ORDER BY i.id DESC
            """,
            {"application_id": application_id, "round_id": final["id"]},
        )
        if interview is None or str(interview.get("status") or "") != "Completed":
            return False
        if str(interview.get("recommendation") or "") != "Selected":
            return False
        latest = self._one(
            "SELECT TOP 1 id FROM hr.recruitment_selection WHERE application_id = :id ORDER BY id DESC",
            {"id": application_id},
        )
        if latest is None:
            self._store_selection(actor, application, None, "Pending", None, {})
        self._set_selection_status(actor, application, "Pending Selection")
        self._activity("application", int(application["id"]), "Moved to selection after the final interview.", actor)
        return True

    def _advance_to_selection(self, actor: CurrentUser, application: dict[str, Any]) -> None:
        stage = str(application.get("status") or "")
        if stage not in {"Moved to Interview", "Interview", "Interview Scheduled"}:
            return
        self._set_selection_status(actor, application, "Pending Selection")

    def _complete_manager_selection(self, actor: CurrentUser, application: dict[str, Any], selection_id: int, pending_id: int, decision: str, remarks: str, job: dict[str, Any]) -> dict[str, Any]:
        manager_id = self._active_approver(int(job.get("hiringManagerEmployeeId") or 0), "hiring manager")
        action = {"Selected": "Approved", "Rejected": "Rejected", "Hold": "Hold"}[decision]
        if decision == "Selected":
            head_id = self._active_approver(int(job.get("headEmployeeId") or 0), "head of department")
        else:
            head_id = 0
        saved = self._db.execute(
            text(
                """
                UPDATE hr.recruitment_decision
                SET action=:action, comments=:comments, approver_employee_id=:approver,
                    decided_at=SYSUTCDATETIME(), decided_by_user_id=:user_id
                OUTPUT INSERTED.id
                WHERE id=:id AND action IN (N'Pending', N'Hold')
                """
            ),
            {"id": pending_id, "action": action, "comments": remarks[:1000], "approver": manager_id, "user_id": actor.id},
        ).scalar()
        if saved is None:
            raise ApiError("This selection has already been submitted.")
        self._exec(
            "UPDATE hr.recruitment_selection SET decision=:decision, remarks=:remarks WHERE id=:id",
            {"id": selection_id, "decision": decision, "remarks": remarks},
        )
        if decision == "Selected":
            existing = self._one(
                """
                SELECT TOP 1 id FROM hr.recruitment_decision
                WHERE entity_type = N'selection' AND entity_id = :id AND level_no = 2 AND action = N'Pending'
                """,
                {"id": selection_id},
            )
            if existing is None:
                self._exec(
                    """
                    INSERT INTO hr.recruitment_decision (
                        entity_type, entity_id, level_no, approver_employee_id, action, decided_by_user_id
                    ) VALUES (N'selection', :id, 2, :approver, N'Pending', :user_id)
                    """,
                    {"id": selection_id, "approver": head_id, "user_id": actor.id},
                )
            status = "Pending Selection"
            stage = "HOD Approval"
            self._notify("approval_pending", "application", int(application["id"]), "A selection is waiting for the head of department.", [head_id])
        else:
            status = "Rejected" if decision == "Rejected" else "On Hold"
            stage = "Hiring Manager"
        self._set_selection_status(actor, application, status)
        self._activity("application", int(application["id"]), f"Hiring manager submitted: {decision}.", actor)
        self._db.commit()
        return {"id": selection_id, "status": status, "approvalStage": stage}

    def _queue_manager_task(self, actor: CurrentUser, candidate_id: int) -> None:
        """A submit that stored a selection without an approval row still belongs to the hiring manager."""
        rows = self._rows(
            """
            SELECT a.id AS application_id, s.id AS selection_id, s.decision, q.hiring_manager_employee_id
            FROM hr.recruitment_application a
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            OUTER APPLY (
                SELECT TOP 1 id, decision FROM hr.recruitment_selection
                WHERE application_id = a.id ORDER BY id DESC
            ) s
            WHERE a.candidate_id = :id
              AND a.status = N'Pending Selection'
              AND s.id IS NOT NULL
              AND NOT EXISTS (
                SELECT 1 FROM hr.recruitment_decision d
                WHERE d.entity_type = N'selection' AND d.entity_id = s.id
              )
            """,
            {"id": candidate_id},
        )
        changed = False
        for row in rows:
            manager_id = int(row.get("hiringManagerEmployeeId") or 0)
            if not manager_id or str(row.get("decision") or "") != "Selected":
                continue
            locked = self._one(
                """
                SELECT s.id
                FROM hr.recruitment_selection s WITH (UPDLOCK, HOLDLOCK)
                WHERE s.id = :id
                  AND NOT EXISTS (
                    SELECT 1 FROM hr.recruitment_decision d
                    WHERE d.entity_type = N'selection' AND d.entity_id = s.id
                  )
                """,
                {"id": row["selectionId"]},
            )
            if locked is None:
                continue
            self._exec(
                """
                INSERT INTO hr.recruitment_decision (
                    entity_type, entity_id, level_no, approver_employee_id, action, decided_by_user_id
                ) VALUES (N'selection', :id, 1, :approver, N'Pending', :user_id)
                """,
                {"id": row["selectionId"], "approver": manager_id, "user_id": actor.id},
            )
            self._exec(
                "UPDATE hr.recruitment_selection SET decision = N'Pending' WHERE id = :id AND decision = N'Selected'",
                {"id": row["selectionId"]},
            )
            changed = True
        if changed:
            self._db.commit()

    def _selection_rows(self, actor: CurrentUser, candidate_id: int) -> list[dict[str, Any]]:
        self._queue_manager_task(actor, candidate_id)
        rows = self._rows(
            """
            SELECT s.id, s.application_id, s.decision, s.remarks, s.created_at,
                   a.status AS application_status,
                   q.hiring_manager_employee_id, d.head_employee_id,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS hiring_manager_name,
                   LTRIM(RTRIM(h.first_name + N' ' + ISNULL(h.last_name, N''))) AS hod_name,
                   mgr.action AS manager_action, mgr.comments AS manager_comments,
                   mgr.decided_at AS manager_decided_at, mgr.decided_by_user_id AS manager_decided_by_user_id,
                   hod.action AS hod_action, hod.decided_at AS hod_decided_at, hod.comments AS hod_comments,
                   LTRIM(RTRIM(he.first_name + N' ' + ISNULL(he.last_name, N''))) AS hod_decided_by
            FROM hr.recruitment_selection s
            JOIN hr.recruitment_application a ON a.id = s.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.employee m ON m.id = q.hiring_manager_employee_id
            LEFT JOIN core.employee h ON h.id = d.head_employee_id
            OUTER APPLY (
                SELECT TOP 1 action, comments, decided_at, decided_by_user_id
                FROM hr.recruitment_decision
                WHERE entity_type = N'selection' AND entity_id = s.id AND level_no = 1
                ORDER BY id DESC
            ) mgr
            OUTER APPLY (
                SELECT TOP 1 action, decided_at, comments, approver_employee_id
                FROM hr.recruitment_decision
                WHERE entity_type = N'selection' AND entity_id = s.id AND level_no = 2
                ORDER BY id DESC
            ) hod
            LEFT JOIN core.employee he ON he.id = hod.approver_employee_id
            WHERE a.candidate_id = :id
            ORDER BY s.id DESC
            """,
            {"id": candidate_id},
        )
        return self._present_selections(actor, rows)

    def _present_selections(self, actor: CurrentUser, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: set[int] = set()
        for row in rows:
            application_id = int(row.get("applicationId") or 0)
            decision = str(row.get("decision") or "")
            manager_action = str(row.get("managerAction") or "")
            hod_action = str(row.get("hodAction") or "")
            manager_id = int(row.get("hiringManagerEmployeeId") or 0)
            head_id = int(row.get("headEmployeeId") or 0)
            past = str(row.get("applicationStatus") or "") in {"Offer", "Pre-Joining", "Onboarding", "Joined", "Hired"}
            is_manager = actor.employee_id is not None and bool(manager_id) and int(actor.employee_id) == manager_id
            is_head = actor.employee_id is not None and bool(head_id) and int(actor.employee_id) == head_id
            manager_name = str(row.get("hiringManagerName") or "").strip()
            row["canSubmit"] = False
            row["canDecide"] = False
            row["canDecideManager"] = False
            row["cycleOpen"] = False
            row["managerMissing"] = not manager_name
            row["approverName"] = str(row.get("hodName") or "").strip() or None
            row["finalStatus"] = "Waiting"
            if application_id in seen:
                continue
            seen.add(application_id)
            if past:
                if hod_action == "Rejected" or manager_action == "Rejected":
                    row["approvalStage"] = "HOD Approval" if hod_action == "Rejected" else "Hiring Manager"
                elif decision == "Selected" or hod_action == "Approved":
                    row["approvalStage"] = "Final Selection"
                    row["hodAction"] = hod_action or "Approved"
                    row["finalStatus"] = "Selected"
                continue
            if hod_action == "Approved":
                row["approvalStage"] = "Final Selection"
                row["hodAction"] = "Approved"
                row["finalStatus"] = "Selected"
                continue
            if hod_action == "Rejected" or manager_action in {"Rejected", "Hold"}:
                row["approvalStage"] = "HOD Approval" if hod_action == "Rejected" else "Hiring Manager"
                continue
            if manager_action == "Pending":
                row["cycleOpen"] = True
                row["approvalStage"] = "Hiring Manager"
                row["hodAction"] = ""
                row["stageApproverName"] = manager_name or None
                row["canDecideManager"] = bool(is_manager and manager_name)
                continue
            if manager_action == "Approved" or hod_action in {"Pending", "Hold"}:
                row["cycleOpen"] = True
                row["approvalStage"] = "HOD Approval"
                if hod_action in {"", "Pending"}:
                    row["hodAction"] = "Pending"
                row["stageApproverName"] = row.get("approverName")
                row["canDecide"] = bool(is_head and str(row.get("hodAction") or hod_action) in {"Pending", "Hold", ""})
                continue
            if not past and decision in {"", "Pending"}:
                row["cycleOpen"] = True
                row["approvalStage"] = "HR Recommendation"
                row["canSubmit"] = bool(actor.can("hr.selection.manage") or is_manager)
        return rows

    def pending_reopen_requests(self, actor: CurrentUser) -> list[dict[str, Any]]:
        if not actor.can("hr.candidate.manage", "hr.recruitment.approve"):
            return []
        return self._rows(
            """
            SELECT a.id AS application_id, c.id AS candidate_id, c.candidate_no, c.full_name,
                   q.job_title, d.name AS department_name, b.name AS branch_name,
                   req.comments AS reason, req.decided_at AS requested_at,
                   NULLIF(LTRIM(RTRIM(asker.first_name + N' ' + ISNULL(asker.last_name, N''))), N'') AS requested_by,
                   NULLIF(LTRIM(RTRIM(asker_role.name)), N'') AS requested_by_role,
                   rej.decided_at AS rejected_at,
                   NULLIF(LTRIM(RTRIM(hod.first_name + N' ' + ISNULL(hod.last_name, N''))), N'') AS rejected_by,
                   NULLIF(LTRIM(RTRIM(hod_role.name)), N'') AS rejected_by_role
            FROM hr.recruitment_decision req
            JOIN hr.recruitment_application a ON a.id = req.entity_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            LEFT JOIN core.app_user u ON u.id = req.decided_by_user_id
            LEFT JOIN core.employee asker ON asker.id = u.employee_id
            LEFT JOIN hr.designation asker_role ON asker_role.id = asker.designation_id
            OUTER APPLY (
                SELECT TOP 1 d2.decided_at, d2.approver_employee_id
                FROM hr.recruitment_decision d2
                JOIN hr.recruitment_selection s ON s.id = d2.entity_id
                WHERE d2.entity_type = N'selection' AND s.application_id = a.id AND d2.action = N'Rejected'
                ORDER BY d2.id DESC
            ) rej
            LEFT JOIN core.employee hod ON hod.id = rej.approver_employee_id
            LEFT JOIN hr.designation hod_role ON hod_role.id = hod.designation_id
            WHERE req.entity_type = N'reopen' AND req.action = N'Pending'
              AND req.id = (
                SELECT MAX(later.id) FROM hr.recruitment_decision later
                WHERE later.entity_type = N'reopen' AND later.entity_id = req.entity_id
              )
            ORDER BY req.id DESC
            """
        )

    def select(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._salary_write(actor, body)
        application = self._require("hr.recruitment_application", _int(body, "applicationId"))
        if str(application.get("status") or "") in {"Offer", "Pre-Joining", "Onboarding", "Joined", "Hired"}:
            raise ApiError("This candidate has already left selection.")
        self._one(
            "SELECT id FROM hr.recruitment_application WITH (UPDLOCK, HOLDLOCK) WHERE id=:id",
            {"id": application["id"]},
        )
        job = self._selection_job(int(application["id"]))
        manager_id = int(job.get("hiringManagerEmployeeId") or 0)
        is_manager = actor.employee_id is not None and manager_id and int(actor.employee_id) == manager_id
        if not is_manager and not actor.can("hr.selection.manage"):
            raise Forbidden("Only the assigned hiring manager or HR can submit this selection.")
        draft = bool(body.get("draft"))
        remarks = str(body.get("remarks") or "").strip()
        decision = "Pending" if draft else _text(body, "decision", 20)
        if not draft and decision not in {"Selected", "Rejected", "Hold"}:
            raise ApiError("Decision must be Selected, Rejected or Hold.")
        if not draft and not remarks:
            raise ApiError("Enter the remarks.")
        latest = self._one(
            """
            SELECT TOP 1 s.id, s.decision
            FROM hr.recruitment_selection s WITH (UPDLOCK, HOLDLOCK)
            WHERE s.application_id = :id
            ORDER BY s.id DESC
            """,
            {"id": application["id"]},
        )
        level1 = self._level_decision(int(latest["id"]), 1) if latest else None
        level2 = self._level_decision(int(latest["id"]), 2) if latest else None
        if level2 and str(level2.get("action") or "") in {"Approved", "Rejected", "Returned"}:
            raise ApiError("This selection has already been submitted.")
        if level1 and str(level1.get("action") or "") in {"Approved", "Rejected", "Hold", "Returned"}:
            raise ApiError("This selection has already been submitted.")
        if draft:
            selection_id = self._store_selection(actor, application, latest, "Pending", remarks or None, body)
            self._advance_to_selection(actor, application)
            self._db.commit()
            return {"id": selection_id, "status": "Pending Selection", "approvalStage": "HR Recommendation"}
        if level1 and str(level1.get("action") or "") == "Pending":
            raise ApiError("This selection is waiting for the hiring manager.")
        if decision == "Selected":
            if not manager_id:
                raise ApiError("Hiring Manager not assigned. Assign a hiring manager on the requisition before continuing.")
            self._active_approver(manager_id, "hiring manager")
        selection_id = self._store_selection(actor, application, latest, "Pending" if decision == "Selected" else decision, remarks, body)
        if decision == "Selected":
            self._exec(
                """
                INSERT INTO hr.recruitment_decision (
                    entity_type, entity_id, level_no, approver_employee_id, action, decided_by_user_id
                ) VALUES (N'selection', :id, 1, :approver, N'Pending', :user_id)
                """,
                {"id": selection_id, "approver": manager_id, "user_id": actor.id},
            )
            status = "Pending Selection"
            stage = "Hiring Manager"
            self._notify(
                "approval_pending",
                "application",
                int(application["id"]),
                "A selection is waiting for the hiring manager.",
                [manager_id],
            )
        else:
            action = "Rejected" if decision == "Rejected" else "Hold"
            self._exec(
                """
                INSERT INTO hr.recruitment_decision (
                    entity_type, entity_id, level_no, approver_employee_id, action, comments, decided_by_user_id, decided_at
                ) VALUES (N'selection', :id, 1, :approver, :action, :comments, :user_id, SYSUTCDATETIME())
                """,
                {
                    "id": selection_id,
                    "approver": manager_id or None,
                    "action": action,
                    "comments": remarks[:1000],
                    "user_id": actor.id,
                },
            )
            status = "Rejected" if decision == "Rejected" else "On Hold"
            stage = "Hiring Manager"
        self._set_selection_status(actor, application, status)
        self._activity("application", int(application["id"]), f"HR recommendation submitted: {decision}.", actor)
        self._db.commit()
        return {"id": selection_id, "status": status, "approvalStage": stage}

    def decide_selection(self, actor: CurrentUser, selection_id: int, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "")
        if action not in {"Approved", "Rejected", "Hold"}:
            raise ApiError("Choose approve, reject or hold.")
        remarks = str(body.get("remarks") or "").strip()
        if not remarks:
            raise ApiError("Enter the approval remarks.")
        if actor.employee_id is None:
            raise Forbidden("Link this login to an employee before deciding this selection.")
        manager_pending = self._one(
            """
            SELECT TOP 1 d.id, s.application_id
            FROM hr.recruitment_selection s
            JOIN hr.recruitment_decision d ON d.entity_type = N'selection' AND d.entity_id = s.id AND d.level_no = 1
            WHERE s.id = :id
              AND d.id = (
                SELECT MAX(latest.id)
                FROM hr.recruitment_decision latest
                WHERE latest.entity_type = N'selection' AND latest.entity_id = s.id AND latest.level_no = 1
              )
              AND d.action IN (N'Pending', N'Hold')
            """,
            {"id": selection_id},
        )
        hod_pending = self._one(
            """
            SELECT TOP 1 id
            FROM hr.recruitment_decision
            WHERE entity_type = N'selection' AND entity_id = :id AND level_no = 2 AND action IN (N'Pending', N'Hold')
            ORDER BY id DESC
            """,
            {"id": selection_id},
        )
        if manager_pending:
            application = self._require("hr.recruitment_application", int(manager_pending["applicationId"]))
            if str(application.get("status") or "") in {"Offer", "Pre-Joining", "Onboarding", "Joined", "Hired"}:
                raise ApiError("This selection has already been submitted.")
            job = self._selection_job(int(application["id"]))
            manager_id = self._active_approver(int(job.get("hiringManagerEmployeeId") or 0), "hiring manager")
            if int(actor.employee_id) != manager_id:
                raise Forbidden("Only the assigned hiring manager can decide this selection.")
            decision = {"Approved": "Selected", "Rejected": "Rejected", "Hold": "Hold"}[action]
            return self._complete_manager_selection(actor, application, selection_id, int(manager_pending["id"]), decision, remarks, job)
        row = self._one(
            """
            SELECT s.id, s.application_id, s.decision, a.candidate_id, a.status AS application_status, d.head_employee_id,
                   pending.id AS pending_id
            FROM hr.recruitment_selection s WITH (UPDLOCK, HOLDLOCK)
            JOIN hr.recruitment_application a ON a.id = s.application_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = q.department_id
            OUTER APPLY (
                SELECT TOP 1 id
                FROM hr.recruitment_decision
                WHERE entity_type = N'selection' AND entity_id = s.id AND level_no = 2 AND action IN (N'Pending', N'Hold')
                ORDER BY id DESC
            ) pending
            WHERE s.id = :id
            """,
            {"id": selection_id},
        )
        if row is None:
            raise NotFound("Selection approval was not found.")
        if str(row.get("applicationStatus") or "") in {"Offer", "Pre-Joining", "Onboarding", "Joined", "Hired"}:
            raise ApiError("This selection has already been submitted.")
        if str(row.get("decision") or "") != "Selected" or row.get("pendingId") is None:
            raise ApiError("The hiring manager has not submitted this selection for approval.")
        head_id = self._active_approver(int(row.get("headEmployeeId") or 0), "head of department")
        if int(actor.employee_id) != head_id:
            raise Forbidden("Only the assigned head of department can decide this selection.")
        saved = self._db.execute(
            text(
                """
                UPDATE hr.recruitment_decision
                SET action=:action, comments=:comments, approver_employee_id=:employee_id,
                    decided_at=SYSUTCDATETIME(), decided_by_user_id=:user_id
                OUTPUT INSERTED.id
                WHERE id=:id AND action IN (N'Pending', N'Hold')
                """
            ),
            {"id": row["pendingId"], "employee_id": actor.employee_id, "action": action, "comments": remarks[:1000], "user_id": actor.id},
        ).scalar()
        if saved is None:
            raise ApiError("This selection has already been submitted.")
        status = {"Approved": "Selected", "Rejected": "Rejected", "Hold": "On Hold"}[action]
        self._exec(
            "UPDATE hr.recruitment_application SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": row["applicationId"], "status": status, "user_id": actor.id},
        )
        self._exec(
            """
            UPDATE hr.recruitment_candidate
            SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id AND status NOT IN (N'Joined', N'Hired')
            """,
            {"id": row["candidateId"], "status": status, "user_id": actor.id},
        )
        note = {"Approved": "Head of department approved the selection.", "Rejected": "Head of department rejected the selection.", "Hold": "Head of department put the selection on hold."}[action]
        self._activity("application", int(row["applicationId"]), note, actor)
        self._db.commit()
        return {"id": selection_id, "status": status, "approvalStage": "Final Selection" if action == "Approved" else "HOD Approval"}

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

    def _same_email(self, actor: CurrentUser, email: Any) -> bool:
        left = str(actor.email or "").strip().lower()
        right = str(email or "").strip().lower()
        return bool(left and left == right)

    def _offer_response_open(self, row: dict[str, Any]) -> bool:
        if row.get("status") not in {"Sent", "Released"}:
            return False
        until = row.get("validUntil", row.get("valid_until"))
        if isinstance(until, datetime):
            until = until.date()
        elif isinstance(until, str) and until.strip():
            until = date.fromisoformat(until.strip()[:10])
        return not isinstance(until, date) or until >= date.today()

    def _may_record_offer_response(self, actor: CurrentUser, row: dict[str, Any]) -> bool:
        return self._offer_response_open(row) and ("HR_ADMIN" in actor.roles or self._same_email(actor, row.get("email")))

    def offer_approval(self, actor: CurrentUser, offer_id: int) -> dict[str, Any]:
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
                OR (:actor_email <> N'' AND LOWER(LTRIM(RTRIM(c.email))) = LOWER(:actor_email))
              )
            """,
            {"id": offer_id, "scope": scope, "me": me or 0, "actor_email": str(actor.email or "").strip()},
        )
        if row is None:
            raise NotFound("Offer not found.")
        is_candidate = self._same_email(actor, row.get("email"))
        if not actor.can("hr.offer.view", "hr.offer.manage", "hr.recruitment.approve", "hr.recruitment.reject") and not is_candidate:
            raise Forbidden("Only HR Admin or the candidate can open this offer.")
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
            "canRespond": self._may_record_offer_response(actor, row),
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
        status = _text(body, "status", 30)
        if status not in {"Accepted", "Declined", "Negotiation", "Withdrawn", "Expired"}:
            raise ApiError("Status must be Accepted, Declined, Negotiation, Withdrawn or Expired.")
        if status in {"Declined", "Withdrawn"} and not str(body.get("comments") or "").strip():
            raise ApiError("Record the reason.")
        row = self._require("hr.recruitment_offer", offer_id)
        candidate = self._one(
            """
            SELECT c.email
            FROM hr.recruitment_application a
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            WHERE a.id = :id
            """,
            {"id": row["application_id"]},
        ) or {}
        if status in {"Accepted", "Declined"}:
            response_row = {"status": row["status"], "valid_until": row.get("valid_until"), "email": candidate.get("email")}
            if not self._offer_response_open(response_row):
                raise ApiError("Record a response only while the offer is awaiting the candidate.")
            if not self._may_record_offer_response(actor, response_row):
                raise Forbidden("Only HR Admin or the candidate can record this response.")
        else:
            self._need(actor, "hr.offer.manage")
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
        scope, me = self._scope(actor)
        case_status = self._background_status_sql()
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
              SELECT TOP 1
                CASE WHEN CHARINDEX(N'|', act.message, 5) > 5
                  THEN SUBSTRING(act.message, 5, CHARINDEX(N'|', act.message, 5) - 5)
                  ELSE NULL END AS bgv_status
              FROM hr.recruitment_activity act
              WHERE act.entity_type = N'prejoining' AND act.entity_id = p.id AND act.message LIKE N'BGV|%'
              ORDER BY act.id DESC
            ) bgv
            OUTER APPLY (
              SELECT COUNT(*) AS total_docs,
                     SUM(CASE WHEN doc.verification_status = N'Verified' THEN 1 ELSE 0 END) AS verified_docs,
                     SUM(CASE WHEN ISNULL(doc.verification_status, N'Pending') <> N'Pending' THEN 1 ELSE 0 END) AS started_docs
              FROM hr.recruitment_document doc
              WHERE doc.candidate_id = c.id
            ) alldocs
        """
        shared = """
            WHERE (:search IS NULL OR c.full_name LIKE :search OR o.offer_no LIKE :search OR q.job_title LIKE :search)
              AND (:department_id IS NULL OR o.department_id = :department_id)
              AND (:joining_month IS NULL OR CONVERT(char(7), p.expected_joining, 126) = :joining_month)
              AND (:verifier_id IS NULL OR EXISTS (
                    SELECT 1 FROM hr.recruitment_document df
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
                   ISNULL(alldocs.total_docs, 0) AS documents_total,
                   ISNULL(alldocs.verified_docs, 0) AS documents_verified,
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
              SUM(CASE WHEN case_status = N'In Progress' THEN 1 ELSE 0 END) AS progress_count,
              SUM(CASE WHEN case_status = N'Verified' THEN 1 ELSE 0 END) AS verified_count,
              SUM(CASE WHEN case_status = N'Pending' THEN 1 ELSE 0 END) AS pending_count,
              SUM(CASE WHEN case_status = N'Failed' THEN 1 ELSE 0 END) AS failed_count,
              SUM(CASE WHEN case_status = N'On Hold' THEN 1 ELSE 0 END) AS hold_count
            FROM (
              SELECT {case_status} AS case_status
              {from_sql}
              {shared}
            ) cases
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

    def background_case(self, actor: CurrentUser, prejoining_id: int) -> dict[str, Any]:
        self._need(actor, "hr.background.view", "hr.background.manage")
        scope, me = self._scope(actor)
        row = self._one(
            f"""
            SELECT p.id, p.status AS prejoining_status, p.expected_joining, p.confirmed_on, p.remarks,
                   o.id AS offer_id, o.offer_no, o.status AS offer_status,
                   c.id AS candidate_id, c.full_name, c.email, c.mobile, c.current_location,
                   q.job_title, d.name AS department_name,
                   ISNULL(alldocs.total_docs, 0) AS documents_total,
                   ISNULL(alldocs.verified_docs, 0) AS documents_verified,
                   bgv.bgv_message,
                   {self._background_status_sql()} AS case_status
            FROM hr.recruitment_prejoining p
            JOIN hr.recruitment_offer o ON o.id = p.offer_id
            JOIN hr.recruitment_application a ON a.id = p.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.department d ON d.id = o.department_id
            OUTER APPLY (
              SELECT TOP 1
                CASE WHEN CHARINDEX(N'|', act.message, 5) > 5
                  THEN SUBSTRING(act.message, 5, CHARINDEX(N'|', act.message, 5) - 5)
                  ELSE NULL END AS bgv_status,
                act.message AS bgv_message
              FROM hr.recruitment_activity act
              WHERE act.entity_type = N'prejoining' AND act.entity_id = p.id AND act.message LIKE N'BGV|%'
              ORDER BY act.id DESC
            ) bgv
            OUTER APPLY (
              SELECT COUNT(*) AS total_docs,
                     SUM(CASE WHEN doc.verification_status = N'Verified' THEN 1 ELSE 0 END) AS verified_docs,
                     SUM(CASE WHEN ISNULL(doc.verification_status, N'Pending') <> N'Pending' THEN 1 ELSE 0 END) AS started_docs
              FROM hr.recruitment_document doc
              WHERE doc.candidate_id = c.id
            ) alldocs
            WHERE p.id = :id AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
            """,
            {"id": prejoining_id, "scope": scope, "me": me or 0},
        )
        if row is None:
            raise NotFound("Verification case not found.")
        row["backgroundRemarks"] = self._background_remarks(row.get("bgvMessage"))
        documents = self._rows(
            """
            SELECT d.id, d.file_name, d.verification_status, d.remarks, d.created_at, d.verified_at, t.name AS document_type
            FROM hr.recruitment_document d
            LEFT JOIN hr.recruitment_document_type t ON t.id = d.document_type_id
            WHERE d.candidate_id = :candidate_id
            ORDER BY d.id
            """,
            {"candidate_id": row["candidateId"]},
        )
        activity = self._rows(
            """
            SELECT message, created_at FROM hr.recruitment_activity
            WHERE (entity_type = N'prejoining' AND entity_id = :prejoining_id)
               OR (entity_type = N'candidate' AND entity_id = :candidate_id)
            ORDER BY id DESC
            """,
            {"prejoining_id": prejoining_id, "candidate_id": row["candidateId"]},
        )
        onboarding = self._one(
            "SELECT TOP 1 id, status FROM hr.recruitment_onboarding WHERE offer_id = :offer_id ORDER BY id DESC",
            {"offer_id": row["offerId"]},
        )
        return {"case": row, "documents": documents, "activity": activity, "onboarding": onboarding}

    def _ensure_prejoining_rows(self, actor: CurrentUser) -> None:
        missing = self._rows(
            """
            SELECT o.id AS offer_id, o.application_id, o.joining_date
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            WHERE o.is_active = 1 AND o.status = N'Accepted' AND a.status = N'Pre-Joining'
              AND NOT EXISTS (SELECT 1 FROM hr.recruitment_prejoining p WHERE p.offer_id = o.id)
            """
        )
        if not missing:
            return
        for row in missing:
            prejoining_id = self._insert(
                """
                INSERT INTO hr.recruitment_prejoining (offer_id, application_id, expected_joining, status, created_by_user_id)
                OUTPUT INSERTED.id VALUES (:offer_id, :application_id, :expected_joining, N'Pending', :user_id)
                """,
                {
                    "offer_id": row["offerId"],
                    "application_id": row["applicationId"],
                    "expected_joining": row.get("joiningDate"),
                    "user_id": actor.id,
                },
            )
            self._activity("prejoining", prejoining_id, "Pre-joining started.", actor)
        self._db.commit()

    def _document_types(self, active_only: bool = True) -> list[dict[str, Any]]:
        where = "WHERE is_active = 1" if active_only else ""
        rows = self._rows(
            f"""
            SELECT id, code, name, is_active
            FROM hr.recruitment_document_type
            {where}
            ORDER BY is_active DESC, id
            """
        )
        for index, row in enumerate(rows, start=1):
            row["sequenceNo"] = index
            row["mandatory"] = bool(row.get("isActive"))
        return rows

    @staticmethod
    def _document_progress(has_file: bool, verification: str | None) -> str:
        if not has_file:
            return "Pending"
        status = str(verification or "Pending")
        if status in {"Verified", "Rejected", "In Progress", "Submitted", "Completed"}:
            return status
        return "Submitted"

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
              WHERE t.is_active = 1 AND t.code NOT LIKE N'BGV-%'
            ) req
            OUTER APPLY (
              SELECT COUNT(DISTINCT doc.document_type_id) AS uploaded_docs
              FROM hr.recruitment_document doc
              JOIN hr.recruitment_document_type t ON t.id = doc.document_type_id
              WHERE doc.candidate_id = c.id AND doc.storage_key <> N'checklist'
                AND t.is_active = 1 AND t.code NOT LIKE N'BGV-%'
            ) up
            OUTER APPLY (
              SELECT COUNT(*) AS verified_required
              FROM hr.recruitment_document_type t
              OUTER APPLY (
                SELECT TOP 1 doc.id, doc.verification_status
                FROM hr.recruitment_document doc
                WHERE doc.candidate_id = c.id AND doc.document_type_id = t.id AND doc.storage_key <> N'checklist'
                ORDER BY doc.id DESC
              ) latest
              WHERE t.is_active = 1 AND t.code NOT LIKE N'BGV-%'
                AND latest.id IS NOT NULL
                AND ISNULL(latest.verification_status, N'') NOT IN (N'Rejected', N'In Progress')
            ) verified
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
                  ELSE NULL END AS bgv_status,
                act.message AS bgv_message
              FROM hr.recruitment_activity act
              WHERE act.entity_type = N'prejoining' AND act.entity_id = p.id AND act.message LIKE N'BGV|%'
              ORDER BY act.id DESC
            ) bgv
            OUTER APPLY (
              SELECT COUNT(*) AS total_docs,
                     SUM(CASE WHEN doc.verification_status = N'Verified' THEN 1 ELSE 0 END) AS verified_docs,
                     SUM(CASE WHEN ISNULL(doc.verification_status, N'Pending') <> N'Pending' THEN 1 ELSE 0 END) AS started_docs
              FROM hr.recruitment_document doc
              WHERE doc.candidate_id = c.id
            ) alldocs
        """

    @staticmethod
    def _background_outcome(recorded: str | None, total: int, verified: int, started: int) -> str:
        """One overall verification status for the dashboard and the candidate drawer.

        An explicit On Hold or Failed decision is kept. Verified means every stored check
        is verified. Started checks, or an explicit In Progress decision, mean In Progress.
        Pre-joining completion does not decide this status.
        """
        if recorded not in {"Pending", "In Progress", "On Hold", "Verified", "Failed"}:
            recorded = None
        if recorded == "On Hold":
            return "On Hold"
        if recorded == "Failed":
            return "Failed"
        if total > 0 and verified == total:
            return "Verified"
        if recorded == "In Progress" or started > 0:
            return "In Progress"
        return "Pending"

    def _background_status_sql(self) -> str:
        return """
            CASE
              WHEN bgv.bgv_status = N'On Hold' THEN N'On Hold'
              WHEN bgv.bgv_status = N'Failed' THEN N'Failed'
              WHEN ISNULL(alldocs.total_docs, 0) > 0 AND ISNULL(alldocs.verified_docs, 0) = alldocs.total_docs THEN N'Verified'
              WHEN bgv.bgv_status = N'In Progress' OR ISNULL(alldocs.started_docs, 0) > 0 THEN N'In Progress'
              ELSE N'Pending'
            END
        """

    @staticmethod
    def _background_remarks(message: str | None) -> str:
        text = str(message or "")
        if not text.startswith("BGV|"):
            return ""
        parts = text.split("|", 2)
        if len(parts) < 3:
            return ""
        return parts[2].strip("|").strip()

    def _prejoining_steps_sql(self) -> str:
        return """
            ISNULL(verified.verified_required, 0)
        """

    def _prejoining_stage_sql(self) -> str:
        return """
            CASE
              WHEN p.status = N'Confirmed' THEN N'Completed'
              WHEN p.status <> N'Withdrawn' AND p.expected_joining < CAST(SYSUTCDATETIME() AS DATE) THEN N'Overdue'
              WHEN p.status = N'Pending' AND ISNULL(up.uploaded_docs, 0) = 0
                   AND ISNULL(bgvdocs.verified_docs, 0) = 0
                   AND (bgv.bgv_status IS NULL OR bgv.bgv_status = N'Pending') THEN N'Not Started'
              WHEN p.status = N'Withdrawn' THEN N'Withdrawn'
              ELSE N'In Progress'
            END
        """

    def prejoining(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.prejoining.view", "hr.prejoining.manage", "hr.background.view", "hr.background.manage")
        self._ensure_prejoining_rows(actor)
        scope, me = self._scope(actor)
        stage = self._prejoining_stage_sql()
        queue = str(filters.get("status") or "")
        if queue not in {"Not Started", "In Progress", "Completed", "Overdue"}:
            queue = None
        candidate_id = int(filters["candidateId"]) if filters.get("candidateId") else None
        params = {
            "search": f"%{filters['search'].strip()}%" if filters.get("search") else None,
            "department_id": filters.get("departmentId") or None,
            "joining_month": filters.get("joiningMonth") or None,
            "queue": queue,
            "candidate_id": candidate_id,
            "scope": scope,
            "me": me or 0,
        }
        page = self._page(filters)
        from_sql = self._prejoining_from_sql()
        shared = """
            WHERE (:search IS NULL OR c.full_name LIKE :search OR c.candidate_no LIKE :search OR o.offer_no LIKE :search OR q.job_title LIKE :search)
              AND (:department_id IS NULL OR o.department_id = :department_id)
              AND (:joining_month IS NULL OR CONVERT(char(7), p.expected_joining, 126) = :joining_month)
              AND (:candidate_id IS NULL OR c.id = :candidate_id)
              AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
        """
        where = shared + f" AND (:queue IS NULL OR ({stage}) = :queue)"
        rows = self._rows(
            f"""
            SELECT p.id, p.status AS prejoining_status, p.expected_joining, p.confirmed_on, p.remarks,
                   o.id AS offer_id, o.offer_no, c.id AS candidate_id, c.candidate_no, c.full_name, c.email,
                   q.job_title, d.name AS department_name,
                   {self._prejoining_steps_sql()} AS steps_done, ISNULL(req.required_docs, 0) AS steps_total,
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
            SELECT o.id AS offer_id, o.offer_no, o.joining_date, c.id AS candidate_id, c.full_name, q.job_title, p.id AS prejoining_id
            FROM hr.recruitment_offer o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.recruitment_prejoining p ON p.offer_id = o.id
            WHERE o.status = N'Accepted' AND o.is_active = 1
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
        self._activity("prejoining", prejoining_id, "Pre-joining started.", actor)
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Pre-Joining', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id AND status NOT IN (N'Onboarding', N'Joined', N'Hired')",
            {"id": offer["application_id"], "user_id": actor.id},
        )
        self._db.commit()
        return {"id": prejoining_id}

    def prejoining_case(self, actor: CurrentUser, prejoining_id: int) -> dict[str, Any]:
        self._need(actor, "hr.prejoining.view", "hr.prejoining.manage", "hr.background.view", "hr.background.manage")
        scope, me = self._scope(actor)
        row = self._one(
            f"""
            SELECT p.id, p.status AS prejoining_status, p.expected_joining, p.confirmed_on, p.remarks,
                   o.id AS offer_id, o.offer_no, c.id AS candidate_id, c.candidate_no, c.full_name, c.email, c.mobile,
                   c.date_of_birth, c.current_location, c.total_experience, q.job_title, d.name AS department_name,
                   ISNULL(req.required_docs, 0) AS required_docs, ISNULL(up.uploaded_docs, 0) AS uploaded_docs,
                   ISNULL(verified.verified_required, 0) AS verified_required,
                   ISNULL(bgvdocs.total_docs, 0) AS bgv_total, ISNULL(bgvdocs.verified_docs, 0) AS bgv_verified,
                   ISNULL(bgvdocs.rejected_docs, 0) AS bgv_rejected, bgv.bgv_status, bgv.bgv_message,
                   ISNULL(alldocs.total_docs, 0) AS check_total, ISNULL(alldocs.verified_docs, 0) AS check_verified,
                   ISNULL(alldocs.started_docs, 0) AS check_started
            {self._prejoining_from_sql()}
            WHERE p.id = :id AND (:scope = 1 OR q.recruiter_employee_id = :me OR q.hiring_manager_employee_id = :me)
            """,
            {"id": prejoining_id, "scope": scope, "me": me or 0},
        )
        if row is None:
            raise NotFound("Pre-joining record not found.")
        uploaded = int(row.get("uploadedDocs") or 0)
        bgv_verified = int(row.get("bgvVerified") or 0)
        recorded = row.get("bgvStatus")
        background = self._background_outcome(
            recorded,
            int(row.get("checkTotal") or 0),
            int(row.get("checkVerified") or 0),
            int(row.get("checkStarted") or 0),
        )
        documents_rows = self._rows(
            """
            SELECT t.id AS document_type_id, t.code, t.name AS document_type, t.is_active,
                   d.id, d.file_name, d.verification_status, d.remarks,
                   CASE WHEN d.id IS NULL OR d.storage_key = N'checklist' THEN 0 ELSE 1 END AS has_file
            FROM hr.recruitment_document_type t
            OUTER APPLY (
              SELECT TOP 1 id, file_name, verification_status, remarks, storage_key
              FROM hr.recruitment_document
              WHERE candidate_id = :candidate_id AND document_type_id = t.id AND storage_key <> N'checklist'
              ORDER BY id DESC
            ) d
            WHERE t.is_active = 1 AND t.code NOT LIKE N'BGV-%'
            ORDER BY t.id
            """,
            {"candidate_id": row["candidateId"]},
        )
        checklist = []
        for index, item in enumerate(documents_rows, start=1):
            has_file = bool(item.get("hasFile"))
            active = bool(item.get("isActive"))
            status = self._document_progress(has_file, item.get("verificationStatus"))
            item["name"] = item.get("documentType")
            item["sequenceNo"] = index
            item["mandatory"] = active
            item["description"] = None
            item["status"] = status
            checklist.append(item)
        mandatory_items = [item for item in checklist if item["mandatory"]]
        done = sum(1 for item in mandatory_items if item["status"] in {"Submitted", "Verified", "Completed"})
        joining_text = str(row.get("expectedJoining") or "")[:10]
        joining = date.fromisoformat(joining_text) if joining_text else None
        today = date.today()
        if row.get("prejoiningStatus") == "Confirmed":
            stage = "Completed"
        elif row.get("prejoiningStatus") != "Withdrawn" and joining is not None and joining < today:
            stage = "Overdue"
        elif row.get("prejoiningStatus") == "Pending" and uploaded == 0 and bgv_verified == 0 and recorded in {None, "Pending"}:
            stage = "Not Started"
        elif row.get("prejoiningStatus") == "Withdrawn":
            stage = "Withdrawn"
        else:
            stage = "In Progress"
        if stage == "Completed":
            readiness = "Ready"
        elif stage == "Overdue":
            readiness = "Delayed"
        elif row.get("prejoiningStatus") == "Postponed":
            readiness = "At Risk"
        else:
            readiness = "On Track"
        row["stage"] = stage
        row["readiness"] = readiness
        row["backgroundStatus"] = background
        row["documentsTotal"] = int(row.get("checkTotal") or 0)
        row["documentsVerified"] = int(row.get("checkVerified") or 0)
        row["backgroundRemarks"] = self._background_remarks(row.get("bgvMessage"))
        row["stepsDone"] = done
        row["stepsTotal"] = len(mandatory_items)
        activity = self._rows(
            """
            SELECT a.id, a.message, a.created_at,
                   NULLIF(LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))), N'') AS actor_line
            FROM hr.recruitment_activity a
            LEFT JOIN core.app_user u ON u.id = a.created_by_user_id
            LEFT JOIN core.employee e ON e.id = u.employee_id
            WHERE (
                (a.entity_type = N'prejoining' AND a.entity_id = :prejoining_id)
                OR (a.entity_type = N'candidate' AND a.entity_id = :candidate_id)
            ) AND a.message NOT LIKE N'BGV|%'
            ORDER BY a.id DESC
            """,
            {"prejoining_id": prejoining_id, "candidate_id": row["candidateId"]},
        )
        checks = self._rows(
            """
            SELECT d.id, d.file_name, d.verification_status, d.remarks, d.verified_at, t.name AS document_type
            FROM hr.recruitment_document d
            LEFT JOIN hr.recruitment_document_type t ON t.id = d.document_type_id
            WHERE d.candidate_id = :candidate_id
            ORDER BY d.id
            """,
            {"candidate_id": row["candidateId"]},
        )
        return {"case": row, "checklist": checklist, "documents": checklist, "checks": checks, "activity": activity}

    def update_background(self, actor: CurrentUser, prejoining_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.background.manage")
        status = _text(body, "status", 30)
        if status not in {"Pending", "In Progress", "On Hold", "Verified", "Failed"}:
            raise ApiError("Choose Pending, In Progress, On Hold, Verified or Failed.")
        remarks = str(body.get("remarks") or "").strip().replace("|", "/")
        if status in {"Failed", "On Hold"} and not remarks:
            raise ApiError("Record the reason.")
        current = self._require("hr.recruitment_prejoining", prejoining_id)
        if status == "Verified":
            counts = self._one(
                """
                SELECT COUNT(*) AS total_docs,
                       SUM(CASE WHEN d.verification_status = N'Verified' THEN 1 ELSE 0 END) AS verified_docs
                FROM hr.recruitment_document d
                JOIN hr.recruitment_application a ON a.candidate_id = d.candidate_id
                WHERE a.id = :application_id
                """,
                {"application_id": current["application_id"]},
            ) or {}
            total = int(counts.get("totalDocs") or 0)
            verified = int(counts.get("verifiedDocs") or 0)
            if total < 1 or verified != total:
                raise ApiError("Complete every verification check before marking the case verified.")
        self._activity("prejoining", prejoining_id, f"BGV|{status}|{remarks}|", actor)
        self._exec(
            """
            UPDATE hr.recruitment_prejoining
            SET updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {"id": prejoining_id, "user_id": actor.id},
        )
        self._db.commit()
        return self.prejoining_case(actor, prejoining_id)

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
        if status == "Confirmed":
            current = self._require("hr.recruitment_prejoining", prejoining_id)
            application = self._require("hr.recruitment_application", int(current["application_id"]))
            missing = self._rows(
                """
                SELECT t.name
                FROM hr.recruitment_document_type t
                OUTER APPLY (
                  SELECT TOP 1 id, verification_status
                  FROM hr.recruitment_document
                  WHERE candidate_id = :candidate_id AND document_type_id = t.id AND storage_key <> N'checklist'
                  ORDER BY id DESC
                ) latest
                WHERE t.is_active = 1 AND t.code NOT LIKE N'BGV-%'
                  AND (
                    latest.id IS NULL
                    OR latest.verification_status IN (N'Rejected', N'In Progress')
                  )
                ORDER BY t.id
                """,
                {"candidate_id": application["candidate_id"]},
            )
            if missing:
                names = ", ".join(str(item["name"]) for item in missing)
                raise ApiError(f"Submit the mandatory documents before completing pre-joining: {names}.")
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
        if self._sync_all_checklists(actor):
            self._db.commit()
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
              AND (:candidate_id IS NULL OR c.id = :candidate_id)
        """
        params["candidate_id"] = int(filters["candidateId"]) if filters.get("candidateId") else None
        items = self._hide(actor, self._rows(
            f"""
            SELECT o.*, c.id AS candidate_id, c.full_name, c.candidate_no, c.email, c.mobile, f.offer_no,
                   g.name AS designation_name, d.name AS department_name, b.name AS branch_name, f.annual_ctc,
                   0 AS task_total,
                   0 AS task_done,
                   0 AS open_tasks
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
        for item in items:
            checklist = self._onboarding_checklist(int(item["id"]))
            item["taskTotal"] = len(checklist)
            item["taskDone"] = sum(1 for task in checklist if task.get("status") == "Completed")
            item["openTasks"] = sum(1 for task in checklist if task.get("status") not in {"Completed", "Cancelled"})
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
        self._sync_onboarding_tasks(actor, int(onboarding_id), True)
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Onboarding', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": offer["application_id"], "user_id": actor.id},
        )
        self._activity("onboarding", int(onboarding_id), "Onboarding started from the active checklist.", actor)
        self._notify("onboarding_started", "onboarding", int(onboarding_id), "Onboarding started.", [])
        self._db.commit()
        return {"id": onboarding_id}

    def onboarding_detail(self, actor: CurrentUser, onboarding_id: int, scope: str = "onboarding") -> dict[str, Any]:
        self._need(actor, "hr.onboarding.view", "hr.onboarding.manage", "hr.induction.view", "hr.induction.manage")
        row = self._one(
            """
            SELECT o.*, c.id AS candidate_id, c.full_name, c.candidate_no, c.email, c.mobile, c.date_of_birth, c.current_location,
                   f.offer_no, f.annual_ctc, f.department_id, f.designation_id, f.reporting_manager_employee_id,
                   g.name AS designation_name, d.name AS department_name, b.name AS branch_name,
                   q.hiring_manager_employee_id,
                   NULLIF(LTRIM(RTRIM(mgr.first_name + N' ' + ISNULL(mgr.last_name, N''))), N'') AS hiring_manager_name,
                   e.employee_code
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN hr.department d ON d.id = f.department_id
            LEFT JOIN core.branch b ON b.id = q.branch_id
            LEFT JOIN core.employee mgr ON mgr.id = q.hiring_manager_employee_id
            LEFT JOIN core.employee e ON e.id = o.employee_id
            WHERE o.id=:id
            """,
            {"id": onboarding_id},
        )
        if row is None:
            raise NotFound("Onboarding not found.")
        if scope not in {"onboarding", "induction"}:
            scope = "onboarding"
        if self._sync_all_checklists(actor):
            self._db.commit()
        tasks = self._onboarding_checklist(onboarding_id)
        induction_tasks = self._induction_tasks(onboarding_id)
        shown = induction_tasks if scope == "induction" else tasks
        done = sum(1 for task in shown if task.get("status") == "Completed")
        return {
            "onboarding": self._hide_one(actor, row),
            "tasks": tasks,
            "inductionTasks": induction_tasks,
            "induction": self._induction_state(induction_tasks),
            "progress": 0 if not shown else round(done * 100 / len(shown), 2),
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

    def _ensure_onboarding_templates(self) -> bool:
        changed = False
        for code, name, description, previous in _JOINING_TEMPLATE_SEEDS:
            row = self._one("SELECT id, name, is_active FROM hr.recruitment_task_template WHERE code=:code", {"code": code})
            if row is None:
                self._exec(
                    """
                    INSERT INTO hr.recruitment_task_template (code, name, description, due_days, priority, is_active)
                    VALUES (:code, :name, :description, 7, N'Medium', 1)
                    """,
                    {"code": code, "name": name, "description": description},
                )
                changed = True
            elif _task_key(row.get("name")) == _task_key(previous):
                self._exec(
                    """
                    UPDATE hr.recruitment_task_template
                    SET name=:name, description=:description, is_active=1, updated_at=SYSUTCDATETIME()
                    WHERE id=:id
                    """,
                    {"id": row["id"], "name": name, "description": description},
                )
                changed = True
        department = self._one(
            "SELECT id FROM hr.recruitment_task_template WHERE code=:code OR name=:name",
            {"code": _DEPARTMENT_TEMPLATE[0], "name": _DEPARTMENT_TEMPLATE[1]},
        )
        if department is None:
            code, name, description, due_days, priority = _DEPARTMENT_TEMPLATE
            self._exec(
                """
                INSERT INTO hr.recruitment_task_template (code, name, description, due_days, priority, is_active)
                VALUES (:code, :name, :description, :due_days, :priority, 1)
                """,
                {"code": code, "name": name, "description": description, "due_days": due_days, "priority": priority},
            )
            changed = True
        for code, name in _RETIRED_TEMPLATE_SEEDS:
            row = self._one(
                "SELECT id, name, is_active, updated_by_user_id FROM hr.recruitment_task_template WHERE code=:code",
                {"code": code},
            )
            if row and row.get("isActive") and row.get("updatedByUserId") is None and _task_key(row.get("name")) == _task_key(name):
                self._exec(
                    "UPDATE hr.recruitment_task_template SET is_active=0, updated_at=SYSUTCDATETIME() WHERE id=:id",
                    {"id": row["id"]},
                )
                changed = True
        return changed

    def _task_templates(self) -> list[dict[str, Any]]:
        return self._rows(
            f"""
            SELECT id, code, name, description, due_days, priority, is_active
            FROM hr.recruitment_task_template
            ORDER BY {_TEMPLATE_ORDER}, id
            """
        )

    def _template_names(self, template: dict[str, Any]) -> set[str]:
        names = {_task_key(template.get("name"))}
        names.update(_task_key(name) for name in _LEGACY_TASK_NAMES.get(str(template.get("code")), ()))
        return names

    def _induction_names(self) -> set[str]:
        names = {_task_key(name) for name in _INDUCTION_SESSIONS}
        for template in self._task_templates():
            if str(template.get("code")) in _INDUCTION_CODES:
                names.add(_task_key(template.get("name")))
        return names

    def _open_onboarding(self, status: object) -> bool:
        return str(status or "") not in {"Completed", "Joined", "Cancelled"}

    def _sync_all_checklists(self, actor: CurrentUser) -> bool:
        changed = self._ensure_onboarding_templates()
        for row in self._rows("SELECT id, status FROM hr.recruitment_onboarding"):
            if self._sync_onboarding_tasks(actor, int(row["id"]), self._open_onboarding(row.get("status"))):
                changed = True
        return changed

    def _sync_onboarding_tasks(self, actor: CurrentUser, onboarding_id: int, assign_missing: bool) -> bool:
        changed = False
        existing = self._rows(
            "SELECT id, name, description, status FROM hr.recruitment_task WHERE onboarding_id=:id ORDER BY id",
            {"id": onboarding_id},
        )
        for template in self._task_templates():
            if not template.get("isActive"):
                continue
            names = self._template_names(template)
            matches = [
                task for task in existing
                if task.get("status") != "Cancelled" and _task_key(task.get("name")) in names
            ]
            if not matches:
                if not assign_missing:
                    continue
                due_days = int(template.get("dueDays") or 7)
                self._exec(
                    """
                    INSERT INTO hr.recruitment_task (onboarding_id, name, description, due_on, priority, status, created_by_user_id)
                    VALUES (:onboarding_id, :name, :description, :due_on, :priority, N'Open', :user_id)
                    """,
                    {
                        "onboarding_id": onboarding_id,
                        "name": template.get("name"),
                        "description": template.get("description"),
                        "due_on": (date.today() + timedelta(days=due_days)).isoformat(),
                        "priority": template.get("priority") or "Medium",
                        "user_id": actor.id,
                    },
                )
                changed = True
                continue
            primary = matches[0]
            for task in matches[1:]:
                if self._task_rank(task) < self._task_rank(primary):
                    primary = task
            next_name = str(template.get("name") or "")
            next_description = str(template.get("description") or "")
            if str(primary.get("name") or "") != next_name or str(primary.get("description") or "") != next_description:
                self._exec(
                    """
                    UPDATE hr.recruitment_task
                    SET name=:name, description=:description, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                    WHERE id=:id
                    """,
                    {"id": primary["id"], "name": next_name, "description": next_description, "user_id": actor.id},
                )
                changed = True
        return changed

    def _present_task(self, task: dict[str, Any], template: dict[str, Any] | None) -> dict[str, Any]:
        if template is None:
            return task
        return {
            **task,
            "name": template.get("name"),
            "description": template.get("description") or task.get("description"),
            "templateId": template.get("id"),
            "templateCode": template.get("code"),
        }

    def _onboarding_checklist(self, onboarding_id: int) -> list[dict[str, Any]]:
        templates = [row for row in self._task_templates() if row.get("isActive")]
        induction_names = self._induction_names()
        stored = self._rows(
            "SELECT * FROM hr.recruitment_task WHERE onboarding_id=:id ORDER BY id",
            {"id": onboarding_id},
        )
        grouped: dict[Any, dict[str, Any]] = {}
        used: set[Any] = set()
        for task in stored:
            if task.get("status") == "Cancelled":
                continue
            key = _task_key(task.get("name"))
            if key in induction_names:
                continue
            match = next((template for template in templates if key in self._template_names(template)), None)
            if match is None:
                continue
            current = grouped.get(match["id"])
            if current is None or self._task_rank(task) < self._task_rank(current):
                grouped[match["id"]] = task
        for task in grouped.values():
            used.add(task.get("id"))
        rows = [self._present_task(grouped[template["id"]], template) for template in templates if template["id"] in grouped]
        for task in stored:
            if task.get("status") == "Cancelled" or task.get("id") in used:
                continue
            if _task_key(task.get("name")) in induction_names:
                continue
            if any(_task_key(task.get("name")) in self._template_names(template) for template in templates):
                continue
            rows.append(task)
        return rows

    def _induction_scope(self, actor: CurrentUser) -> tuple[str, dict[str, Any]]:
        if actor.can("hr.induction.manage", "hr.onboarding.manage"):
            return "", {}
        return (
            """
              AND EXISTS (
                SELECT 1 FROM hr.recruitment_task mine
                WHERE mine.onboarding_id = o.id
                  AND mine.assigned_employee_id = :actor_employee_id
                  AND mine.status <> N'Cancelled'
                  AND mine.name <> N'Induction plan'
              )
            """,
            {"actor_employee_id": actor.employee_id or 0},
        )

    def _induction_tasks(self, onboarding_id: int) -> list[dict[str, Any]]:
        names = self._induction_names()
        return [
            task for task in self._rows(
                """
                SELECT t.*,
                       NULLIF(LTRIM(RTRIM(tr.first_name + N' ' + ISNULL(tr.last_name, N''))), N'') AS trainer_name,
                       tr.employee_code AS trainer_code,
                       td.name AS trainer_department_name,
                       tg.name AS trainer_designation_name
                FROM hr.recruitment_task t
                LEFT JOIN core.employee tr ON tr.id = t.assigned_employee_id
                LEFT JOIN hr.department td ON td.id = tr.department_id
                LEFT JOIN hr.designation tg ON tg.id = tr.designation_id
                WHERE t.onboarding_id=:id
                ORDER BY t.id
                """,
                {"id": onboarding_id},
            )
            if task.get("status") != "Cancelled" and _task_key(task.get("name")) in names
        ]

    def _task_rank(self, task: dict[str, Any]) -> tuple[int, int]:
        order = {"Completed": 0, "In Progress": 1, "Open": 2}
        return (order.get(str(task.get("status")), 9), int(task.get("id") or 0))

    def tasks(self, actor: CurrentUser, onboarding_id: int) -> list[dict[str, Any]]:
        self._need(actor, "hr.onboarding.view", "hr.onboarding.manage", "hr.induction.view", "hr.induction.manage")
        row = self._one("SELECT id, status FROM hr.recruitment_onboarding WHERE id=:id", {"id": onboarding_id})
        if row is None:
            raise NotFound("Onboarding not found.")
        if self._sync_onboarding_tasks(actor, onboarding_id, self._open_onboarding(row.get("status"))):
            self._db.commit()
        return self._onboarding_checklist(onboarding_id)

    def save_onboarding_setup(self, actor: CurrentUser, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage")
        onboarding = self._require("hr.recruitment_onboarding", onboarding_id)
        offer = self._require("hr.recruitment_offer", int(onboarding["offer_id"]))
        department_id = _optional_id(body, "departmentId")
        designation_id = _optional_id(body, "designationId")
        manager_id = _optional_id(body, "reportingManagerEmployeeId")
        team_id = _optional_id(body, "teamId")
        if department_id and self._one("SELECT id FROM hr.department WHERE id=:id AND is_active=1", {"id": department_id}) is None:
            raise ApiError("Choose a saved department.", {"departmentId": ["That department was not found."]})
        if designation_id:
            designation = self._one(
                "SELECT id, department_id FROM hr.designation WHERE id=:id AND is_active=1",
                {"id": designation_id},
            )
            if designation is None:
                raise ApiError("Choose a saved designation.", {"designationId": ["That designation was not found."]})
            owner = designation.get("departmentId")
            if department_id and owner and int(owner) != department_id:
                raise ApiError("That designation is not in the selected department.", {"designationId": ["Choose a designation for this department."]})
        if manager_id and self._one("SELECT id FROM core.employee WHERE id=:id AND is_active=1", {"id": manager_id}) is None:
            raise ApiError("Choose an active reporting manager.", {"reportingManagerEmployeeId": ["That employee was not found."]})
        if team_id:
            team = self._one("SELECT id, department_id FROM core.team WHERE id=:id AND is_active=1", {"id": team_id})
            if team is None:
                raise ApiError("Choose a saved team.", {"teamId": ["That team was not found."]})
            owner = team.get("departmentId")
            if department_id and owner and int(owner) != department_id:
                raise ApiError("That team is not in the selected department.", {"teamId": ["Choose a team for this department."]})
        values: dict[str, Any] = {"id": offer["id"], "user_id": actor.id}
        columns: list[str] = []
        if department_id:
            columns.append("department_id=:department_id")
            values["department_id"] = department_id
        if designation_id:
            columns.append("designation_id=:designation_id")
            values["designation_id"] = designation_id
        if manager_id:
            columns.append("reporting_manager_employee_id=:reporting_manager_employee_id")
            values["reporting_manager_employee_id"] = manager_id
        if columns:
            self._exec(
                f"""
                UPDATE hr.recruitment_offer
                SET {", ".join(columns)}, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id
                """,
                values,
            )
        self._activity("onboarding", onboarding_id, "Department and reporting setup saved.", actor)
        self._db.commit()
        return {"id": onboarding_id, "offerId": int(offer["id"])}

    def update_task(self, actor: CurrentUser, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage", "hr.induction.manage")
        task = self._require("hr.recruitment_task", task_id)
        status = _text(body, "status", 30)
        if status not in {"Open", "In Progress", "Completed", "Cancelled"}:
            raise ApiError("Task status must be Open, In Progress, Completed or Cancelled.")
        remarks = body.get("remarks")
        remarks = None if remarks in (None, "") else str(remarks)[:500]
        due_on = _due_on(body.get("dueOn"))
        if "assignedEmployeeId" in body:
            assignee = _optional_id(body, "assignedEmployeeId")
        else:
            assignee = task.get("assignedEmployeeId")
        self._exec(
            """
            UPDATE hr.recruitment_task
            SET status=:status, assigned_employee_id=:assigned_employee_id, due_on=COALESCE(:due_on, due_on), remarks=:remarks,
                completed_on=CASE WHEN :status=N'Completed' THEN CAST(SYSUTCDATETIME() AS DATE) ELSE completed_on END,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {
                "id": task_id,
                "status": status,
                "assigned_employee_id": assignee,
                "due_on": due_on,
                "remarks": remarks,
                "user_id": actor.id,
            },
        )
        if body.get("assignedEmployeeId"):
            self._notify("task_assigned", "task", task_id, "An onboarding task was assigned to you.", [int(body["assignedEmployeeId"])])
        self._activity("onboarding", int(self._require("hr.recruitment_task", task_id)["onboarding_id"]), f"Checklist updated: {status}.", actor)
        self._db.commit()
        return {"id": task_id, "status": status}

    def convert(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.onboarding.manage")
        onboarding = self._require("hr.recruitment_onboarding", _int(body, "onboardingId"))
        if onboarding["employee_id"]:
            raise ApiError("This candidate is already an employee.")
        open_tasks = sum(
            1 for task in self._onboarding_checklist(int(onboarding["id"]))
            if task.get("status") not in {"Completed", "Cancelled"}
        )
        if open_tasks:
            raise ApiError("Complete the checklist before creating the employee.")
        offer = self._require("hr.recruitment_offer", int(onboarding["offer_id"]))
        if offer["status"] != "Accepted":
            raise ApiError("The offer must be accepted.")
        pre = self._one("SELECT TOP 1 * FROM hr.recruitment_prejoining WHERE offer_id=:id ORDER BY id DESC", {"id": offer["id"]})
        if pre is None or pre["status"] != "Confirmed" or not pre.get("confirmedOn"):
            raise ApiError("Joining must be confirmed before the employee is created.")
        application = self._require("hr.recruitment_application", int(offer["application_id"]))
        candidate = self._require("hr.recruitment_candidate", int(application["candidate_id"]))
        requisition = self._require("hr.recruitment_requisition", int(application["requisition_id"]))
        branch = self._one("SELECT id, company_id FROM core.branch WHERE id=:id", {"id": requisition["branch_id"]})
        if branch is None:
            raise ApiError("The requisition branch no longer exists.")
        names = str(candidate["full_name"]).split(" ", 1)
        first, last = names[0], names[1] if len(names) > 1 else None
        joining = body.get("joiningDate") or onboarding["joining_date"] or pre.get("expectedJoining") or date.today().isoformat()
        existing = self._resolve_existing_employee(candidate)
        manager_id = body.get("reportingManagerEmployeeId")
        team_id = body.get("teamId")
        hr_employee_id = body.get("hrEmployeeId")
        if manager_id and int(manager_id) == int(requisition["hiring_manager_employee_id"]) and not body.get("confirmHiringManager"):
            raise ApiError(
                "The hiring manager is not assigned as reporting manager unless you confirm that choice.",
                {"reportingManagerEmployeeId": ["Confirm the reporting manager."]},
            )
        if existing:
            if candidate.get("employee_id") and int(candidate["employee_id"]) != int(existing["id"]):
                raise ApiError("This candidate is already linked to a different employee. A second link was not created.")
            linked = self._one(
                "SELECT id, candidate_no FROM hr.recruitment_candidate WHERE employee_id=:employee_id AND id<>:id",
                {"employee_id": existing["id"], "id": candidate["id"]},
            )
            if linked:
                raise ApiError(f"Employee {existing['employeeCode']} is already linked to {linked['candidateNo']}. A second link was not created.")
            employee_id = int(existing["id"])
            employee_code = str(existing["employeeCode"])
        else:
            if candidate.get("employee_id"):
                raise ApiError("This candidate is already linked to an employee.")
            if not offer.get("designation_id"):
                raise ApiError("Designation is required.", {"designationId": ["Designation is required."]})
            platform = body.get("mobilePlatform") or candidate.get("mobile_platform")
            if platform not in {"Android", "iOS"}:
                raise ApiError("Mobile app platform is required.", {"mobilePlatform": ["Mobile app platform is required."]})
            detail = EmployeeService(self._db).create(
                actor,
                EmployeeCreate(
                    employee_code=None,
                    first_name=first[:60],
                    last_name=last[:60] if last else None,
                    mobile=_mobile(candidate["mobile"]),
                    email=candidate["email"],
                    company_id=self._company_for_employee(body.get("companyId"), branch.get("companyId")),
                    branch_id=int(branch["id"]),
                    department_id=int(offer.get("department_id") or requisition["department_id"]),
                    designation_id=int(offer["designation_id"]),
                    reporting_manager_id=None,
                    employee_type=_employment(str(offer["employment_type"])),
                    status="Active",
                    mobile_platform=platform,
                    date_of_joining=date.fromisoformat(str(joining)[:10]),
                    personal_email=candidate["email"],
                ),
            )
            employee_id = int(detail.id)
            employee_code = str(detail.employee_code)
        if manager_id:
            ReportingService(self._db).assign(
                actor,
                ReportingAssignmentCreate(
                    employee_id=employee_id,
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
                    employee_id=employee_id,
                    from_date=date.fromisoformat(str(joining)[:10]),
                    created_by_user_id=actor.id,
                    is_active=True,
                )
            )
            self._db.commit()
        self._db.execute(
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
        self._exec(
            "UPDATE hr.recruitment_candidate SET employee_id=:employee_id, status=N'Hired', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": candidate["id"], "employee_id": employee_id, "user_id": actor.id},
        )
        self._exec(
            "UPDATE hr.recruitment_application SET status=N'Hired', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": application["id"], "user_id": actor.id},
        )
        self._exec(
            "UPDATE hr.recruitment_onboarding SET employee_id=:employee_id, status=N'Joined', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": onboarding["id"], "employee_id": employee_id, "user_id": actor.id},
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
                "employee_id": employee_id,
                "reporting_manager_employee_id": manager_id,
                "team_id": team_id,
                "hr_employee_id": hr_employee_id,
                "joining_date": joining,
                "account_note": _ACCOUNT_NOTE,
                "user_id": actor.id,
            },
        )
        self._activity("candidate", int(candidate["id"]), f"Hired as employee {employee_code}. HR contact {hr_employee_id or 'not set'} is separate from the reporting manager.", actor)
        self._db.commit()
        return {"employeeId": employee_id, "employeeCode": employee_code, "accountNote": _ACCOUNT_NOTE, "status": "Hired"}

    def start_induction(self, actor: CurrentUser, onboarding_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.induction.manage", "hr.onboarding.manage")
        onboarding = self._require("hr.recruitment_onboarding", onboarding_id)
        if not onboarding.get("employee_id"):
            raise ApiError("The employee ID must be created before induction is scheduled.")
        plan = self._one(
            "SELECT id, status FROM hr.recruitment_task WHERE onboarding_id=:id AND name=N'Induction plan'",
            {"id": onboarding_id},
        )
        start = str(body.get("startDate") or onboarding.get("joining_date") or date.today().isoformat())[:10]
        end = str(body.get("endDate") or start)[:10]
        owner_id = body.get("ownerEmployeeId") or None
        remarks = json.dumps({
            "startDate": start,
            "endDate": end,
            "ownerEmployeeId": owner_id,
            "trainers": body.get("trainerIds") or [],
            "template": body.get("template") or "STANDARD",
        })[:500]
        if plan:
            self._ensure_induction_sessions(onboarding_id, start, actor.id)
            self._db.commit()
            return {"id": onboarding_id, "status": plan.get("status") or "Scheduled"}
        self._exec(
            """
            INSERT INTO hr.recruitment_task (onboarding_id, name, description, due_on, priority, status, assigned_employee_id, remarks, created_by_user_id)
            VALUES (:onboarding_id, N'Induction plan', N'Induction scheduled from onboarding.', :due_on, N'Induction', N'Scheduled', :owner_id, :remarks, :user_id)
            """,
            {"onboarding_id": onboarding_id, "due_on": end, "owner_id": owner_id, "remarks": remarks, "user_id": actor.id},
        )
        self._ensure_induction_sessions(onboarding_id, start, actor.id)
        self._activity("onboarding", onboarding_id, "Induction scheduled.", actor)
        self._db.commit()
        return {"id": onboarding_id, "status": "Scheduled"}

    def _ensure_induction_sessions(self, onboarding_id: int, start: str, user_id: int) -> None:
        for name in _INDUCTION_SESSIONS:
            if name == "Induction plan":
                continue
            self._exec(
                """
                INSERT INTO hr.recruitment_task (onboarding_id, name, description, due_on, priority, status, created_by_user_id)
                SELECT :onboarding_id, :name, :name, :due_on, N'Induction', N'Open', :user_id
                WHERE NOT EXISTS (
                    SELECT 1 FROM hr.recruitment_task
                    WHERE onboarding_id=:onboarding_id AND name=:name AND status <> N'Cancelled'
                )
                """,
                {"onboarding_id": onboarding_id, "name": name, "due_on": start, "user_id": user_id},
            )

    def induction_list(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.induction.view", "hr.induction.manage", "hr.onboarding.view", "hr.onboarding.manage")
        params = self._page(filters)
        session_names = ", ".join(f"N'{name}'" for name in _INDUCTION_SESSIONS if name != "Induction plan")
        stage = """
            CASE
              WHEN t.status = N'Completed' THEN N'Completed'
              WHEN t.due_on IS NOT NULL AND t.due_on < CAST(SYSUTCDATETIME() AS DATE)
                   AND t.status <> N'Cancelled' THEN N'Overdue'
              WHEN t.status = N'In Progress' THEN N'In Progress'
              ELSE N'Scheduled'
            END
        """
        shared = f"""
            FROM hr.recruitment_onboarding o
            JOIN hr.recruitment_task t ON t.id = (
                SELECT MAX(p.id) FROM hr.recruitment_task p
                WHERE p.onboarding_id = o.id AND p.name = N'Induction plan' AND p.status <> N'Cancelled'
            )
            JOIN hr.recruitment_application a ON a.id = o.application_id
            JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
            JOIN hr.recruitment_offer f ON f.id = o.offer_id
            JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
            LEFT JOIN core.employee e ON e.id = o.employee_id
            LEFT JOIN hr.department d ON d.id = f.department_id
            LEFT JOIN hr.designation g ON g.id = f.designation_id
            LEFT JOIN core.employee owner ON owner.id = t.assigned_employee_id
            OUTER APPLY (
                SELECT STRING_AGG(names.trainer_name, N', ') AS trainer_name
                FROM (
                    SELECT DISTINCT LTRIM(RTRIM(tr.first_name + N' ' + ISNULL(tr.last_name, N''))) AS trainer_name
                    FROM hr.recruitment_task s
                    JOIN core.employee tr ON tr.id = s.assigned_employee_id
                    WHERE s.onboarding_id = o.id AND s.status <> N'Cancelled' AND s.name IN ({session_names})
                ) names
            ) trainer
            OUTER APPLY (
                SELECT COUNT(*) AS session_total,
                       SUM(CASE WHEN s.status = N'Completed' THEN 1 ELSE 0 END) AS session_done
                FROM hr.recruitment_task s
                WHERE s.onboarding_id = o.id AND s.status <> N'Cancelled' AND s.name IN ({session_names})
            ) sessions
            WHERE (:search IS NULL OR c.full_name LIKE :search OR e.employee_code LIKE :search OR f.offer_no LIKE :search OR c.candidate_no LIKE :search)
              AND (:department_id IS NULL OR f.department_id = :department_id OR q.department_id = :department_id)
        """
        scope_sql, scope_params = self._induction_scope(actor)
        where = shared + scope_sql + f" AND (:status IS NULL OR ({stage}) = :status)"
        list_params = {
            "search": params["search"],
            "department_id": params["department_id"] or None,
            "status": params["status"],
            "offset": params["offset"],
            "limit": params["limit"],
            **scope_params,
        }
        items = self._rows(
            f"""
            SELECT o.id, o.joining_date, o.employee_id, c.full_name, e.employee_code, d.name AS department_name,
                   g.name AS designation_name, t.status, t.due_on AS start_date, t.created_at, t.remarks,
                   NULLIF(LTRIM(RTRIM(owner.first_name + N' ' + ISNULL(owner.last_name, N''))), N'') AS owner_name,
                   trainer.trainer_name, ISNULL(sessions.session_total, 0) AS session_total,
                   ISNULL(sessions.session_done, 0) AS session_done, {stage} AS stage
            {where}
            ORDER BY t.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            list_params,
        )
        raw_counts = self._one(
            f"""
            SELECT COUNT(DISTINCT o.id) AS all_count,
              SUM(CASE WHEN ({stage}) = N'Scheduled' THEN 1 ELSE 0 END) AS scheduled_count,
              SUM(CASE WHEN ({stage}) = N'In Progress' THEN 1 ELSE 0 END) AS progress_count,
              SUM(CASE WHEN ({stage}) = N'Completed' THEN 1 ELSE 0 END) AS completed_count,
              SUM(CASE WHEN ({stage}) = N'Overdue' THEN 1 ELSE 0 END) AS overdue_count
            {shared}{scope_sql}
            """,
            {"search": list_params["search"], "department_id": list_params["department_id"], **scope_params},
        ) or {}
        counts = {key: int(raw_counts.get(key) or 0) for key in ("allCount", "scheduledCount", "progressCount", "completedCount", "overdueCount")}
        total = self._one(
            f"SELECT COUNT(*) AS total {where}",
            {key: list_params[key] for key in ("search", "department_id", "status", *scope_params)},
        )
        return {"items": items, "total": int((total or {}).get("total") or 0), "counts": counts}

    def update_induction_session(self, actor: CurrentUser, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        task = self._one("SELECT * FROM hr.recruitment_task WHERE id=:id AND name <> N'Induction plan'", {"id": task_id})
        if task is None or _task_key(task.get("name")) not in {_task_key(name) for name in _INDUCTION_SESSIONS}:
            raise NotFound("Induction session not found.")
        manages = actor.can("hr.induction.manage", "hr.onboarding.manage")
        try:
            extra = json.loads(task.get("remarks") or "{}")
        except json.JSONDecodeError:
            extra = {}
        if not isinstance(extra, dict):
            extra = {}
        trainers = [int(item) for item in extra.get("trainers") or [] if str(item).isdigit()]
        assigned = int(task["assignedEmployeeId"]) if task.get("assignedEmployeeId") else None
        is_trainer = actor.employee_id is not None and (actor.employee_id == assigned or actor.employee_id in trainers)
        if not manages and not (is_trainer and actor.can("hr.induction.view")):
            raise Forbidden("You can update only the induction sessions assigned to you.")
        status = str(body.get("status") or "").strip() or ("Pending" if task.get("status") == "Open" else str(task.get("status") or "Pending"))
        if not manages and status == "Cancelled":
            raise Forbidden("Only HR can cancel an induction session.")
        mapped = {"Pending": "Open", "Open": "Open", "In Progress": "In Progress", "Completed": "Completed", "Cancelled": "Cancelled"}.get(status)
        if mapped is None:
            raise ApiError("Session status must be Pending, In Progress, Completed or Cancelled.")
        trainer_id = assigned
        if manages and "trainerId" in body:
            raw = body.get("trainerId")
            trainer_id = int(raw) if raw not in (None, "", 0, "0") else None
            if trainer_id and self._one("SELECT id FROM core.employee WHERE id=:id AND is_active = 1", {"id": trainer_id}) is None:
                raise ApiError("Choose an active employee as the trainer.")
        history = extra.get("history") if isinstance(extra.get("history"), list) else []
        if assigned and assigned != trainer_id:
            history.append({"trainerId": assigned, "status": task.get("status"), "on": date.today().isoformat()})
        progress = extra.get("progress") or 0
        if "progress" in body:
            try:
                progress = int(body.get("progress") or 0)
            except (TypeError, ValueError):
                progress = 0
        progress = 100 if mapped == "Completed" else max(0, min(100, int(progress or 0)))
        if manages:
            extra["time"] = str(body.get("startsAt") or extra.get("time") or "09:00")[:8]
            extra["duration"] = int(body.get("duration") or extra.get("duration") or 60)
            due = str(body.get("sessionDate") or task.get("dueOn") or "")[:10] or None
            scheduled = str(body.get("scheduledDate") or extra.get("scheduledDate") or due or "")[:10]
            description = str(body.get("description") or task.get("description") or task.get("name") or "")[:300]
        else:
            due = str(task.get("dueOn") or "")[:10] or None
            scheduled = str(extra.get("scheduledDate") or due or "")[:10]
            description = str(task.get("description") or task.get("name") or "")
        extra.update({
            "scheduledDate": scheduled,
            "attendance": str(body.get("attendance") if "attendance" in body else extra.get("attendance") or "")[:160],
            "feedback": str(body.get("feedback") if "feedback" in body else extra.get("feedback") or "")[:160],
            "note": str(body.get("remarks") if "remarks" in body else extra.get("note") or "")[:160],
            "progress": progress,
            "history": history[-4:],
        })
        self._exec(
            """
            UPDATE hr.recruitment_task
            SET status=:status, assigned_employee_id=:trainer_id, due_on=:due_on, description=:description, remarks=:remarks,
                completed_on=CASE WHEN :status=N'Completed' THEN CAST(SYSUTCDATETIME() AS DATE) ELSE completed_on END,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {
                "id": task_id,
                "status": mapped,
                "trainer_id": trainer_id,
                "due_on": due,
                "description": description,
                "remarks": _fit_remarks(extra),
                "user_id": actor.id,
            },
        )
        plan = self._one(
            "SELECT id, status FROM hr.recruitment_task WHERE onboarding_id=:id AND name=N'Induction plan' AND status <> N'Cancelled'",
            {"id": task["onboardingId"]},
        )
        if plan and plan.get("status") == "Scheduled" and mapped in {"Open", "In Progress", "Completed"}:
            self._exec(
                "UPDATE hr.recruitment_task SET status=N'In Progress', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id AND status=N'Scheduled'",
                {"id": plan["id"], "user_id": actor.id},
            )
        change = f"assigned to employee {trainer_id}" if assigned != trainer_id else f"set to {status}"
        self._activity("onboarding", int(task["onboardingId"]), f"Induction session {task['name']} {change}.", actor)
        self._db.commit()
        return {"id": task_id, "status": status}

    def complete_induction(self, actor: CurrentUser, onboarding_id: int) -> dict[str, Any]:
        self._need(actor, "hr.induction.manage", "hr.onboarding.manage")
        tasks = self._induction_tasks(onboarding_id)
        state = self._induction_state(tasks)
        if state is None:
            raise ApiError("Start induction before completing it.")
        open_sessions = [item for item in state["sessions"] if item.get("status") not in {"Completed", "Cancelled"}]
        if open_sessions or not state["sessions"]:
            raise ApiError("Complete every induction session before closing induction.")
        self._exec(
            """
            UPDATE hr.recruitment_task
            SET status=N'Completed', completed_on=CAST(SYSUTCDATETIME() AS DATE), updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE onboarding_id=:id AND name=N'Induction plan' AND status <> N'Cancelled'
            """,
            {"id": onboarding_id, "user_id": actor.id},
        )
        self._activity("onboarding", onboarding_id, "Induction completed.", actor)
        self._db.commit()
        return self._induction_state(self._induction_tasks(onboarding_id)) or {"id": onboarding_id, "status": "Completed"}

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
            "institutions": ("hr.recruitment_institution", "code, name, is_active, created_by_user_id", ":code, :name, :is_active, :user_id"),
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
                "description": body.get("description") if kind == "documents" else (body.get("description") or body.get("name")),
                "due_days": int(body.get("dueDays") or 7),
                "priority": body.get("priority") or "Medium",
                "body": body.get("body") or "",
                "validity_days": int(body.get("validityDays") or 7),
                "is_active": 1 if body.get("isActive", True) else 0,
                "user_id": actor.id,
            }
            previous_task = self._one(
                "SELECT name, description FROM hr.recruitment_task_template WHERE id=:id",
                {"id": row_id},
            ) if kind == "tasks" and row_id else None
            if row_id:
                if kind == "tasks":
                    self._exec(
                        f"""
                        UPDATE {table}
                        SET code=:code, name=:name, description=:description, due_days=:due_days, priority=:priority,
                            is_active=:is_active, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                        WHERE id=:id
                        """,
                        {**values, "id": row_id},
                    )
                else:
                    self._exec(f"UPDATE {table} SET is_active=:is_active, name=:name, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id", {**values, "id": row_id})
            else:
                row_id = self._insert(f"INSERT INTO {table} ({columns}) OUTPUT INSERTED.id VALUES ({places})", values)
            if kind == "tasks":
                if previous_task and _task_key(previous_task.get("name")) != _task_key(values["name"]):
                    self._exec(
                        """
                        UPDATE hr.recruitment_task
                        SET name=:name, description=:description, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                        WHERE status <> N'Cancelled' AND name=:old_name
                        """,
                        {
                            "name": values["name"],
                            "description": values["description"],
                            "old_name": previous_task.get("name"),
                            "user_id": actor.id,
                        },
                    )
                self._sync_all_checklists(actor)
        else:
            raise NotFound("Configuration section not found.")
        self._db.commit()
        return {"id": row_id}

    def parse_resume(self, actor: CurrentUser, filename: str, raw: bytes) -> dict[str, Any]:
        from trishul_api.modules.hr.recruitment.resume_parse import parse_resume_file

        self._need(actor, "hr.candidate.manage")
        extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
        if extension not in {"pdf", "doc", "docx"}:
            raise ApiError("Upload a PDF, DOC, or DOCX resume.")
        if not raw or len(raw) > 5 * 1024 * 1024:
            raise ApiError("The resume must be 5 MB or smaller.")
        fields = parse_resume_file(filename, raw)
        return {
            "fileName": filename,
            "fileSize": len(raw),
            "fields": fields,
            "message": "Resume parsed successfully." if fields else "The resume was read, but no matching details were found. Enter the remaining fields yourself.",
        }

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

    def _induction_state(self, tasks: list[dict[str, Any]]) -> dict[str, Any] | None:
        plan = next((task for task in tasks if _task_key(task.get("name")) == "induction plan"), None)
        if plan is None:
            return None
        sessions = []
        for task in tasks:
            if task is plan or task.get("status") == "Cancelled":
                continue
            try:
                extra = json.loads(task.get("remarks") or "{}")
            except json.JSONDecodeError:
                extra = {}
            if not isinstance(extra, dict):
                extra = {}
            sessions.append({
                **task,
                "sessionStatus": "Pending" if task.get("status") == "Open" else task.get("status"),
                "startsAt": extra.get("time") or "09:00",
                "duration": extra.get("duration") or 60,
                "attendance": extra.get("attendance") or "",
                "feedback": extra.get("feedback") or "",
                "scheduledDate": extra.get("scheduledDate") or task.get("dueOn"),
                "dueDate": task.get("dueOn"),
                "progress": 100 if task.get("status") == "Completed" else int(extra.get("progress") or 0),
                "note": extra.get("note") or "",
                "trainerHistory": extra.get("history") if isinstance(extra.get("history"), list) else [],
            })
        done = sum(1 for task in sessions if task.get("status") == "Completed")
        try:
            plan_extra = json.loads(plan.get("remarks") or "{}")
        except json.JSONDecodeError:
            plan_extra = {}
        if not isinstance(plan_extra, dict):
            plan_extra = {}
        owner = None
        if plan.get("assignedEmployeeId"):
            owner = self._one(
                "SELECT NULLIF(LTRIM(RTRIM(first_name + N' ' + ISNULL(last_name, N''))), N'') AS name FROM core.employee WHERE id=:id",
                {"id": plan["assignedEmployeeId"]},
            )
        return {
            "status": plan.get("status") or "Scheduled",
            "startDate": plan_extra.get("startDate") or plan.get("dueOn"),
            "endDate": plan_extra.get("endDate") or plan.get("dueOn"),
            "ownerName": (owner or {}).get("name"),
            "progress": 0 if not sessions else round(done * 100 / len(sessions), 2),
            "sessions": sessions,
        }

    def _company_for_employee(self, requested: Any, branch_company_id: Any) -> int:
        company_id = int(requested) if requested not in (None, "", 0) else None
        if company_id is None:
            named = self._one(
                """
                SELECT TOP 1 id FROM core.company
                WHERE is_active = 1
                  AND employee_code_prefix IS NOT NULL
                  AND LEN(LTRIM(RTRIM(employee_code_prefix))) = 2
                  AND (legal_name = N'Trishul' OR code = N'TRISHUL')
                ORDER BY id
                """
            )
            company_id = int(named["id"]) if named else int(branch_company_id)
        row = self._one(
            "SELECT id, legal_name, employee_code_prefix FROM core.company WHERE id=:id AND is_active = 1",
            {"id": company_id},
        )
        if row is None:
            raise ApiError("Choose a company.", {"companyId": ["That company was not found."]})
        prefix = str(row.get("employeeCodePrefix") or "").strip()
        if len(prefix) != 2:
            raise ApiError(
                f"Set a two-letter employee code prefix for {row.get('legalName') or 'this company'} before adding an employee.",
                {"companyId": ["Missing company prefix."]},
            )
        return int(row["id"])

    def _resolve_existing_employee(self, candidate: dict[str, Any]) -> dict[str, Any] | None:
        email = str(candidate.get("email") or "").strip()
        mobile = _mobile(candidate.get("mobile")) or ""
        if not email and not mobile:
            return None
        rows = self._rows(
            """
            SELECT id, employee_code, email, mobile
            FROM core.employee
            WHERE is_active = 1
              AND (
                (:email <> N'' AND LOWER(email) = LOWER(:email))
                OR (:mobile <> N'' AND mobile = :mobile)
              )
            """,
            {"email": email, "mobile": mobile},
        )

        def same_email(row: dict[str, Any]) -> bool:
            other = str(row.get("email") or "").strip()
            return bool(email and other) and other.casefold() == email.casefold()

        def same_mobile(row: dict[str, Any]) -> bool:
            return bool(mobile) and str(row.get("mobile") or "") == mobile

        def conflicts(row: dict[str, Any]) -> bool:
            other_email = str(row.get("email") or "").strip()
            other_mobile = str(row.get("mobile") or "")
            email_conflict = bool(email and other_email and other_email.casefold() != email.casefold())
            mobile_conflict = bool(mobile and other_mobile and other_mobile != mobile)
            return email_conflict or mobile_conflict

        confirmed = [row for row in rows if (same_email(row) or same_mobile(row)) and not conflicts(row)]
        blocked = [row for row in rows if conflicts(row)]
        if blocked and not confirmed:
            codes = ", ".join(str(row.get("employeeCode")) for row in blocked)
            raise ApiError(
                f"This email or mobile belongs to employee {codes}, who is not this candidate. "
                "The employee was not created and the candidate was not marked Hired. Verify the contact details."
            )
        if len(confirmed) == 1 and not blocked:
            return confirmed[0]
        if confirmed or blocked:
            raise ApiError(
                "More than one employee matches this email or mobile. "
                "The employee was not created and the candidate was not marked Hired. Verify the person before linking."
            )
        return None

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


def _optional_id(body: dict[str, Any], key: str) -> int | None:
    value = body.get(key)
    if value in (None, "", 0):
        return None
    return int(value)


def _due_on(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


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
