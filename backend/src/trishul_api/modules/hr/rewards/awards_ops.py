"""Nominations follow a configurable path. The handbook does not fix the hierarchy.

Default path: manager, then HOD, then HR, then the selection committee.
Selecting a winner issues a certificate. There is no cash amount.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Attachment,
    AwardCategory,
    AwardCommitteeAssignment,
    AwardCommitteeVote,
    AwardNewsletter,
    AwardNotice,
    AwardNomination,
    AwardPolicy,
    Department,
    Designation,
    Employee,
    Notification,
    Role,
    StatusHistory,
    UserRole,
)
from trishul_api.modules.core.documents import storage
from trishul_api.modules.hr.rewards.awards_pdf import certificate_pdf
from trishul_api.modules.hr.rewards.awards_schemas import (
    HANDBOOK,
    AwardCategoryRow,
    AwardCategoryWrite,
    AwardDashboard,
    AwardDetail,
    AwardHistoryItem,
    AwardListQuery,
    AwardNewsletterRow,
    AwardNewsletterWrite,
    AwardNominationWrite,
    AwardNoticeRow,
    AwardPerson,
    AwardPolicyRow,
    AwardPolicyWrite,
    AwardPublish,
    AwardReport,
    AwardReview,
    AwardRow,
    AwardVoteView,
    AwardWinner,
    VoteWrite,
)

ENTITY = "hr.award_nomination"
STEPS = ("manager", "hod", "hr", "committee")
STEP_STATUS = {"manager": "With manager", "hod": "With HOD", "hr": "With HR", "committee": "With committee"}
OPEN = {"With manager", "With HOD", "With HR", "With committee", "Pending committee", "Awaiting chair", "Clarification"}
SOURCE_COVERS = {
    "Employee": set(),
    "Manager": {"manager"},
    "HOD": {"manager", "hod"},
    "HR": {"manager", "hod", "hr"},
}


def fiscal_year(day: date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"FY {start}-{str(start + 1)[-2:]}"


def _name(employee: Employee | None) -> str:
    if employee is None:
        return "—"
    return " ".join(part for part in (employee.first_name, employee.last_name) if part)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class AwardService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def ensure(self) -> AwardPolicy:
        changed = False
        if self._db.scalar(select(func.count()).select_from(AwardCategory)) == 0:
            for code, name, description, frequency, order in HANDBOOK:
                self._db.add(AwardCategory(
                    code=code, name=name, description=description, frequency=frequency,
                    sort_order=order, is_active=True, created_at=_now(),
                ))
            changed = True
        policy = self._db.scalar(select(AwardPolicy).where(AwardPolicy.is_active == True))  # noqa: E712
        if policy is None:
            policy = AwardPolicy(
                version=1, workflow="manager,hod,hr,committee",
                allow_manager=True, allow_hod=True, allow_hr=True, allow_employee=False,
                evidence_required=False, effective_on=date.today(), is_active=True, created_at=_now(),
            )
            self._db.add(policy)
            changed = True
        if changed:
            self._db.commit()
        return policy

    def dashboard(self, actor: CurrentUser, audience: str, year: str | None) -> AwardDashboard:
        policy = self.ensure()
        year = year or fiscal_year(date.today())
        rows = [row for row in self._scoped(actor, audience) if row.fiscal_year == year]
        previous = fiscal_year(_shift_fy(year))
        previous_total = sum(1 for row in self._scoped(actor, audience) if row.fiscal_year == previous)
        counts = {item.id: 0 for item in self._categories()}
        for row in rows:
            counts[row.category_id] = counts.get(row.category_id, 0) + 1
        return AwardDashboard(
            fiscal_year=year,
            total=len(rows),
            pending=sum(1 for row in rows if row.status in OPEN),
            approved=sum(1 for row in rows if row.status == "Selected"),
            conferred=sum(1 for row in rows if row.certificate_no),
            previous_total=previous_total,
            categories=[self._category_row(item, counts.get(int(item.id), 0)) for item in self._categories()],
            recent=[self._row(actor, item) for item in rows[:8]],
            winners=[self._winner(item) for item in rows if item.status == "Selected"][:6],
            policy=self._policy_row(policy),
        )

    def list_nominations(self, actor: CurrentUser, query: AwardListQuery) -> Page[AwardRow]:
        self.ensure()
        if query.audience == "committee":
            from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
            CommitteeService(self._db).remind(actor)
        rows = self._filtered(actor, query)
        start = (query.page - 1) * query.page_size
        page = rows[start:start + query.page_size]
        return Page(items=[self._row(actor, item) for item in page], total=len(rows), page=query.page, page_size=query.page_size)

    def detail(self, actor: CurrentUser, nomination_id: int) -> AwardDetail:
        self.ensure()
        return self._detail(actor, self._one(actor, nomination_id))

    def people(self, actor: CurrentUser, audience: str) -> list[AwardPerson]:
        self.ensure()
        query = (
            select(Employee, Department.name, Designation.name)
            .outerjoin(Department, Department.id == Employee.department_id)
            .outerjoin(Designation, Designation.id == Employee.designation_id)
            .where(Employee.is_active == True, Employee.status == "Active")  # noqa: E712
            .order_by(Employee.first_name, Employee.last_name, Employee.id)
        )
        if audience == "mine":
            if actor.employee_id is None:
                raise ApiError("Your login is not linked to an employee.")
            query = query.where(Employee.id == actor.employee_id)
        elif audience == "team":
            if actor.employee_id is None:
                raise Forbidden("Your login is not linked to an employee.")
            ids = self._report_ids(actor.employee_id)
            query = query.where(Employee.id.in_(ids or [-1]))
        elif audience == "hod":
            if actor.employee_id is None:
                raise Forbidden("Your login is not linked to an employee.")
            ids = self._hod_ids(actor.employee_id)
            query = query.where(Employee.id.in_(ids or [-1]))
        elif not self._is_hr(actor):
            raise Forbidden("You cannot nominate from this view.")
        role_names: dict[int, list[str]] = {}
        for employee_id, role_name in self._db.execute(
            select(AppUser.employee_id, Role.name)
            .join(UserRole, UserRole.app_user_id == AppUser.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(AppUser.employee_id.is_not(None), UserRole.is_active == True, AppUser.is_active == True)  # noqa: E712
        ).all():
            names = role_names.setdefault(int(employee_id), [])
            if role_name and role_name not in names:
                names.append(role_name)
        return [
            AwardPerson(
                id=int(employee.id),
                employee_code=employee.employee_code,
                employee_name=_name(employee),
                department=department or "—",
                designation=designation or "—",
                roles=", ".join(role_names.get(int(employee.id), [])),
            )
            for employee, department, designation in self._db.execute(query).all()
        ]

    def create(self, actor: CurrentUser, data: AwardNominationWrite, file_name: str | None, raw: bytes | None) -> AwardDetail:
        policy = self.ensure()
        employee = self._db.get(Employee, data.employee_id)
        if employee is None or not employee.is_active or employee.status != "Active":
            raise ApiError("Nominate an active employee.")
        category = self._db.get(AwardCategory, data.category_id)
        if category is None or not category.is_active:
            raise ApiError("Choose an active award category.")
        self._check_source(actor, policy, data.source, employee)
        if not _period_ok(category.frequency, data.period_label.strip()):
            raise ApiError(f"The period does not match the {category.frequency.lower()} frequency.")
        if policy.evidence_required and not raw:
            raise ApiError("This policy requires supporting evidence.")
        duplicate = self._db.scalar(select(AwardNomination.id).where(
            AwardNomination.employee_id == employee.id,
            AwardNomination.category_id == category.id,
            AwardNomination.period_label == data.period_label.strip(),
            AwardNomination.is_active == True,  # noqa: E712
            AwardNomination.status != "Rejected",
        ))
        if duplicate is not None:
            raise ApiError("This employee already has a nomination for that award and period.")
        manager, hod = self._chain(employee)
        steps = _steps(policy.workflow)
        current = _first_open(steps, data.source)
        row = AwardNomination(
            nomination_no="PENDING",
            employee_id=int(employee.id),
            category_id=int(category.id),
            period_label=data.period_label.strip(),
            fiscal_year=fiscal_year(date.today()),
            achievement_title=data.achievement_title.strip(),
            achievement=data.achievement.strip(),
            impact=data.impact.strip() or None,
            evidence_note=data.evidence_note.strip() or None,
            source=data.source,
            nominated_by_user_id=actor.id,
            nominated_on=date.today(),
            status=STEP_STATUS[current],
            current_step=current,
            workflow=",".join(steps),
            manager_employee_id=int(manager.id) if manager else None,
            hod_employee_id=int(hod.id) if hod else None,
            created_at=_now(),
            created_by_user_id=actor.id,
            is_active=True,
        )
        self._db.add(row)
        self._db.flush()
        row.nomination_no = f"NR-{date.today().year}-{int(row.id):04d}"
        if raw and file_name:
            row.attachment_id = self._store(actor, int(row.id), file_name, raw)
        self._log(row, None, row.status, actor, f"Nominated by {data.source}")
        self._notify_step(row, f"{row.nomination_no} is waiting for review.")
        self._db.commit()
        return self._detail(actor, row)

    def review(self, actor: CurrentUser, nomination_id: int, data: AwardReview) -> AwardDetail:
        self.ensure()
        row = self._one(actor, nomination_id)
        if row.status in {"Selected", "Rejected", "Not selected"}:
            raise ApiError("This nomination is already closed.")
        self._require_step(actor, row)
        remarks = data.remarks.strip()
        if data.action in {"Reject", "Clarify"} and len(remarks) < 2:
            raise ApiError("Remarks are required.")
        previous = row.status
        if data.action == "Reject":
            if row.current_step == "committee":
                from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
                CommitteeService(self._db).chair_decide(actor, row, False, remarks)
            else:
                row.status = "Rejected"
                row.current_step = "done"
                row.decision_note = remarks
        elif data.action == "Clarify":
            row.status = "Clarification"
        elif data.action == "Select":
            from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
            CommitteeService(self._db).chair_decide(actor, row, True, remarks or "Selected")
            if row.status == "Selected":
                self._write_certificate(actor, row)
        else:
            from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
            if row.current_step == "committee" and not self._has_assignment(row):
                CommitteeService(self._db).assign(actor, row)
            else:
                nxt = _next(row.workflow, row.current_step)
                if nxt is None:
                    raise ApiError("Record your committee decision with a vote. A recommendation is not the final award.")
                if nxt == "committee":
                    CommitteeService(self._db).assign(actor, row)
                else:
                    row.current_step = nxt
                    row.status = STEP_STATUS[nxt]
        row.updated_at = _now()
        row.updated_by_user_id = actor.id
        self._log(row, previous, row.status, actor, remarks or data.action)
        if row.current_step != "committee" and row.status not in {"Selected", "Not selected"}:
            self._notify_step(row, f"{row.nomination_no} is now {row.status}.")
        self._db.commit()
        return self._detail(actor, row)

    def cast_vote(self, actor: CurrentUser, nomination_id: int, data: VoteWrite) -> AwardDetail:
        self.ensure()
        row = self._one(actor, nomination_id)
        if row.status in {"Selected", "Rejected", "Not selected"}:
            raise ApiError("This nomination is already closed.")
        self._require_step(actor, row)
        from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
        CommitteeService(self._db).vote(actor, row, data)
        if row.status == "Selected":
            self._write_certificate(actor, row)
        self._db.commit()
        return self._detail(actor, row)

    def publish_notice(self, actor: CurrentUser, nomination_id: int, data: AwardPublish) -> AwardNoticeRow:
        self._require_hr(actor)
        row = self._selected(actor, nomination_id)
        notice = AwardNotice(
            nomination_id=int(row.id), scope=data.scope, title=data.title.strip(), body=data.body.strip(),
            published_on=data.published_on, expires_on=data.expires_on, is_active=True,
            created_at=_now(), created_by_user_id=actor.id,
        )
        self._db.add(notice)
        self._log(row, row.status, row.status, actor, f"Notice published ({data.scope})")
        self._db.commit()
        return self._notice_row(notice)

    def notices(self, actor: CurrentUser, audience: str) -> list[AwardNoticeRow]:
        self.ensure()
        today = date.today()
        rows = list(self._db.scalars(select(AwardNotice).where(AwardNotice.is_active == True).order_by(AwardNotice.published_on.desc())))  # noqa: E712
        visible = []
        mine = self._self(actor) if audience == "mine" else None
        for notice in rows:
            if notice.expires_on and notice.expires_on < today:
                continue
            nomination = self._db.get(AwardNomination, notice.nomination_id)
            if nomination is None or nomination.status != "Selected":
                continue
            if audience == "mine" and notice.scope == "Department":
                employee = self._db.get(Employee, nomination.employee_id)
                if mine is None or employee is None or employee.department_id != mine.department_id:
                    continue
            visible.append(self._notice_row(notice))
        return visible

    def remove_notice(self, actor: CurrentUser, notice_id: int) -> None:
        self._require_hr(actor)
        notice = self._db.get(AwardNotice, notice_id)
        if notice is None:
            raise NotFound("Notice was not found.")
        notice.is_active = False
        self._db.commit()

    def publish_newsletter(self, actor: CurrentUser, nomination_id: int, data: AwardNewsletterWrite) -> AwardNewsletterRow:
        self._require_hr(actor)
        row = self._selected(actor, nomination_id)
        item = AwardNewsletter(
            nomination_id=int(row.id), title=data.title.strip(), body=data.body.strip(),
            published_on=data.published_on, is_active=True, created_at=_now(), created_by_user_id=actor.id,
        )
        self._db.add(item)
        self._log(row, row.status, row.status, actor, "Newsletter announcement published")
        self._db.commit()
        return self._newsletter_row(item)

    def newsletters(self, actor: CurrentUser) -> list[AwardNewsletterRow]:
        if not self._can_read(actor):
            raise Forbidden("You cannot open the newsletter.")
        self.ensure()
        rows = self._db.scalars(select(AwardNewsletter).where(AwardNewsletter.is_active == True).order_by(AwardNewsletter.published_on.desc()))  # noqa: E712
        return [self._newsletter_row(item) for item in rows]

    def save_policy(self, actor: CurrentUser, data: AwardPolicyWrite) -> AwardPolicyRow:
        self._require_hr(actor)
        steps = _steps(data.workflow)
        if not steps or any(step not in STEPS for step in steps):
            raise ApiError("Workflow steps must be manager, hod, hr or committee.")
        current = self.ensure()
        current.is_active = False
        saved = AwardPolicy(
            version=int(current.version) + 1, workflow=",".join(steps),
            allow_manager=data.allow_manager, allow_hod=data.allow_hod, allow_hr=data.allow_hr,
            allow_employee=data.allow_employee, evidence_required=data.evidence_required,
            effective_on=data.effective_on, is_active=True, created_at=_now(), created_by_user_id=actor.id,
        )
        self._db.add(saved)
        self._db.commit()
        return self._policy_row(saved)

    def save_category(self, actor: CurrentUser, category_id: int, data: AwardCategoryWrite) -> AwardCategoryRow:
        self._require_hr(actor)
        self.ensure()
        category = self._db.get(AwardCategory, category_id)
        if category is None:
            raise NotFound("Award category was not found.")
        category.frequency = data.frequency
        category.is_active = data.is_active
        category.updated_at = _now()
        category.updated_by_user_id = actor.id
        self._db.commit()
        return self._category_row(category, 0)

    def report(self, actor: CurrentUser, kind: str, year: str | None) -> AwardReport:
        if not self._can_read(actor):
            raise Forbidden("You cannot open award reports.")
        self.ensure()
        year = year or fiscal_year(date.today())
        rows = [row for row in self._scoped(actor, "hr") if row.fiscal_year == year or kind == "history"]
        if kind == "category":
            grouped: dict[str, int] = {}
            for row in rows:
                category = self._db.get(AwardCategory, row.category_id)
                grouped[category.name if category else "—"] = grouped.get(category.name if category else "—", 0) + 1
            body = [{"label": key, "count": value} for key, value in grouped.items()]
            title = "Award category"
        elif kind == "department":
            grouped = {}
            for row in rows:
                employee = self._db.get(Employee, row.employee_id)
                department = self._db.get(Department, employee.department_id) if employee and employee.department_id else None
                label = department.name if department else "—"
                grouped[label] = grouped.get(label, 0) + 1
            body = [{"label": key, "count": value} for key, value in grouped.items()]
            title = "Department"
        elif kind == "status":
            grouped = {}
            for row in rows:
                grouped[row.status] = grouped.get(row.status, 0) + 1
            body = [{"label": key, "count": value} for key, value in grouped.items()]
            title = "Nomination status"
        else:
            body = [{"nomination": row.nomination_no, "employee": _name(self._db.get(Employee, row.employee_id)), "period": row.period_label, "status": row.status} for row in rows]
            title = "Employee recognition history" if kind == "history" else f"{kind.title()} awards"
        return AwardReport(title=title, rows=body)

    def certificate(self, actor: CurrentUser, nomination_id: int) -> tuple[str, bytes]:
        row = self._one(actor, nomination_id)
        if row.status != "Selected" or not row.certificate_no:
            raise ApiError("A certificate is issued only after the committee selects a winner.")
        if row.certificate_attachment_id:
            attachment = self._db.get(Attachment, row.certificate_attachment_id)
            if attachment is not None:
                raw = storage.read(attachment.s3_key)
                if raw is not None:
                    return attachment.file_name, raw
        return self._write_certificate(actor, row)

    def document(self, actor: CurrentUser, nomination_id: int) -> tuple[str, str, bytes]:
        row = self._one(actor, nomination_id)
        if row.attachment_id is None:
            raise NotFound("No document is attached.")
        attachment = self._db.get(Attachment, row.attachment_id)
        if attachment is None:
            raise NotFound("No document is attached.")
        raw = storage.read(attachment.s3_key)
        if raw is None:
            raise NotFound("The document file is missing.")
        return attachment.file_name, attachment.content_type or "application/octet-stream", raw

    def _write_certificate(self, actor: CurrentUser, row: AwardNomination) -> tuple[str, bytes]:
        employee = self._db.get(Employee, row.employee_id)
        category = self._db.get(AwardCategory, row.category_id)
        raw = certificate_pdf(
            certificate_no=row.certificate_no or "",
            employee_name=_name(employee),
            employee_code=employee.employee_code if employee else "",
            award=category.name if category else "",
            achievement=row.achievement,
            period=row.period_label,
            issued_on=row.certificate_issued_on or date.today(),
        )
        name = f"{row.certificate_no}.pdf"
        key = storage.store(ENTITY, int(row.id), name, raw)
        attachment = Attachment(
            entity_type=ENTITY, entity_id=int(row.id), category="Report PDF", file_name=name,
            content_type="application/pdf", file_size_bytes=len(raw), s3_key=key, is_active=True,
            created_by_user_id=actor.id,
        )
        self._db.add(attachment)
        self._db.flush()
        row.certificate_attachment_id = int(attachment.id)
        self._db.commit()
        return name, raw

    def _check_source(self, actor: CurrentUser, policy: AwardPolicy, source: str, employee: Employee) -> None:
        if source == "Employee":
            if not policy.allow_employee:
                raise Forbidden("Employee nomination is not enabled.")
            if actor.employee_id != int(employee.id):
                raise Forbidden("You can nominate only yourself.")
            return
        if source == "Manager":
            if not policy.allow_manager:
                raise Forbidden("Manager nomination is not enabled.")
            if actor.employee_id not in self._manager_ids(employee):
                raise Forbidden("This employee is outside your team.")
            return
        if source == "HOD":
            if not policy.allow_hod:
                raise Forbidden("HOD nomination is not enabled.")
            if int(employee.id) not in self._hod_ids(actor.employee_id or 0):
                raise Forbidden("This employee is outside your department review.")
            return
        if source == "HR":
            if not policy.allow_hr or not self._is_hr(actor):
                raise Forbidden("HR nomination is not enabled for you.")
            return
        raise Forbidden("Unknown nomination source.")

    def _require_step(self, actor: CurrentUser, row: AwardNomination) -> None:
        if actor.employee_id is not None and actor.employee_id == int(row.employee_id):
            raise Forbidden("You cannot review your own nomination.")
        step = row.current_step
        if step == "manager" and actor.employee_id == row.manager_employee_id:
            return
        if step == "hod" and actor.employee_id == row.hod_employee_id:
            return
        if step == "hod" and row.hod_employee_id is None and self._is_hr(actor):
            return
        if step == "manager" and row.manager_employee_id is None and self._is_hr(actor):
            return
        if step == "hr" and self._is_hr(actor):
            return
        if step == "committee" and self._pending_ballot(actor, row):
            return
        if step == "committee" and self._is_hr(actor) and not self._has_assignment(row):
            return
        if row.status == "Clarification" and (
            actor.employee_id == row.manager_employee_id or self._is_hr(actor)
        ):
            return
        raise Forbidden("This nomination is not assigned to you.")

    def _scoped(self, actor: CurrentUser, audience: str) -> list[AwardNomination]:
        query = select(AwardNomination).where(AwardNomination.is_active == True)  # noqa: E712
        if audience == "mine":
            employee = self._self(actor)
            query = query.where(AwardNomination.employee_id == employee.id, AwardNomination.status == "Selected")
        elif audience == "team":
            if actor.employee_id is None:
                raise Forbidden("Your login is not linked to an employee.")
            reports = self._report_ids(actor.employee_id)
            query = query.where(or_(
                AwardNomination.manager_employee_id == actor.employee_id,
                AwardNomination.employee_id.in_(reports or [-1]),
            ))
        elif audience == "hod":
            if actor.employee_id is None:
                raise Forbidden("Your login is not linked to an employee.")
            people = self._hod_ids(actor.employee_id)
            query = query.where(or_(
                AwardNomination.hod_employee_id == actor.employee_id,
                AwardNomination.employee_id.in_(people or [-1]),
            ))
        elif audience == "committee":
            if self._is_hr(actor) or "ADMIN" in actor.roles:
                query = query.where(AwardNomination.current_step.in_(("committee", "done")))
            elif actor.employee_id is None:
                raise Forbidden("Your login is not linked to an employee.")
            else:
                assigned = list(self._db.scalars(
                    select(AwardCommitteeAssignment.nomination_id)
                    .join(AwardCommitteeVote, AwardCommitteeVote.assignment_id == AwardCommitteeAssignment.id)
                    .where(AwardCommitteeVote.employee_id == actor.employee_id)
                ))
                query = query.where(AwardNomination.id.in_(assigned or [-1]))
        elif audience == "hr":
            if not self._can_read(actor):
                raise Forbidden("You cannot open award administration.")
        else:
            raise Forbidden("Unknown award view.")
        return list(self._db.scalars(query.order_by(AwardNomination.nominated_on.desc(), AwardNomination.id.desc())))

    def _filtered(self, actor: CurrentUser, query: AwardListQuery) -> list[AwardNomination]:
        tabs = {
            "pending": OPEN,
            "approved": {"Selected"},
            "completed": {"Selected", "Not selected", "Rejected"},
            "rejected": {"Rejected"},
            "winners": {"Selected"},
            "certificates": {"Selected"},
            "history": {"Selected"},
        }
        wanted = tabs.get(query.tab)
        search = (query.search or "").strip().lower()
        result = []
        for row in self._scoped(actor, query.audience):
            if query.fiscal_year and row.fiscal_year != query.fiscal_year:
                continue
            if query.category_id and int(row.category_id) != query.category_id:
                continue
            if query.status and row.status != query.status:
                continue
            if wanted is not None and row.status not in wanted:
                continue
            if query.tab == "certificates" and not row.certificate_no:
                continue
            employee = self._db.get(Employee, row.employee_id)
            category = self._db.get(AwardCategory, row.category_id)
            haystack = " ".join((row.nomination_no, _name(employee), employee.employee_code if employee else "", category.name if category else "")).lower()
            if search and search not in haystack:
                continue
            result.append(row)
        return result

    def _one(self, actor: CurrentUser, nomination_id: int) -> AwardNomination:
        row = self._db.get(AwardNomination, nomination_id)
        if row is None or not row.is_active:
            raise NotFound("Nomination was not found.")
        if row not in self._visible(actor, row):
            raise Forbidden("You cannot open this nomination.")
        return row

    def _visible(self, actor: CurrentUser, row: AwardNomination) -> list[AwardNomination]:
        for audience in ("mine", "team", "hod", "committee", "hr"):
            try:
                if row in self._scoped(actor, audience):
                    return [row]
            except (Forbidden, ApiError):
                continue
        return []

    def _selected(self, actor: CurrentUser, nomination_id: int) -> AwardNomination:
        row = self._one(actor, nomination_id)
        if row.status != "Selected":
            raise ApiError("Publish only a selected winner.")
        return row

    def _has_assignment(self, row: AwardNomination) -> bool:
        return self._db.scalar(select(AwardCommitteeAssignment.id).where(AwardCommitteeAssignment.nomination_id == row.id)) is not None

    def _pending_ballot(self, actor: CurrentUser, row: AwardNomination) -> bool:
        if actor.employee_id is None or row.current_step != "committee":
            return False
        ballot = self._db.scalar(
            select(AwardCommitteeVote)
            .join(AwardCommitteeAssignment, AwardCommitteeAssignment.id == AwardCommitteeVote.assignment_id)
            .where(
                AwardCommitteeAssignment.nomination_id == row.id,
                AwardCommitteeVote.employee_id == actor.employee_id,
                AwardCommitteeVote.decision == "Pending",
            )
        )
        return ballot is not None

    def _committee_status(self, row: AwardNomination) -> tuple[str, str]:
        shown, pending, _, _ = self._committee_bundle(row)
        return shown or row.status, pending

    def _committee_bundle(self, row: AwardNomination):
        if row.current_step != "committee" and row.status not in {"Selected", "Not selected", "Pending committee", "Awaiting chair"}:
            return row.status, "", "", []
        from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
        shown, pending, name, votes = CommitteeService(self._db).progress(int(row.id))
        return shown or row.status, pending, name, votes

    def _row(self, actor: CurrentUser, row: AwardNomination) -> AwardRow:
        employee = self._db.get(Employee, row.employee_id)
        department = self._db.get(Department, employee.department_id) if employee and employee.department_id else None
        designation = self._db.get(Designation, employee.designation_id) if employee and employee.designation_id else None
        category = self._db.get(AwardCategory, row.category_id)
        nominator = self._db.get(AppUser, row.nominated_by_user_id) if row.nominated_by_user_id else None
        review = False
        try:
            self._require_step(actor, row)
            review = row.status not in {"Selected", "Rejected", "Not selected"}
        except (Forbidden, ApiError):
            review = False
        shown, pending_with = self._committee_status(row)
        assignment = self._db.scalar(select(AwardCommitteeAssignment).where(AwardCommitteeAssignment.nomination_id == row.id).order_by(AwardCommitteeAssignment.id.desc()))
        return AwardRow(
            id=int(row.id), nomination_no=row.nomination_no, employee_id=int(row.employee_id),
            employee_code=employee.employee_code if employee else "—", employee_name=_name(employee),
            department=department.name if department else "—", designation=designation.name if designation else "—",
            category=category.name if category else "—", frequency=category.frequency if category else "—",
            period_label=row.period_label, fiscal_year=row.fiscal_year, achievement_title=row.achievement_title,
            source=row.source, nominated_by=nominator.username if nominator else "—", nominated_on=row.nominated_on,
            status=shown, current_step=row.current_step, can_review=review, pending_with=pending_with,
            due_on=assignment.due_on if assignment else None,
        )

    def _detail(self, actor: CurrentUser, row: AwardNomination) -> AwardDetail:
        base = self._row(actor, row)
        attachment = self._db.get(Attachment, row.attachment_id) if row.attachment_id else None
        hide = actor.employee_id == int(row.employee_id)
        _, _, committee_name, ballots = self._committee_bundle(row)
        votes = [] if hide else [
            AwardVoteView(
                employee_name=_name(self._db.get(Employee, item.employee_id)),
                role=item.role_snapshot,
                decision=item.decision,
                decided_on=item.decided_at.date() if item.decided_at else None,
                remarks=item.remarks or "",
            )
            for item in ballots
        ]
        rule = ""
        if ballots:
            from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
            assignment = CommitteeService(self._db)._assignment(int(row.id))
            rule = assignment.rule_snapshot.split("|")[0] if assignment else ""
        return AwardDetail(
            **base.model_dump(),
            achievement=row.achievement,
            impact=row.impact or "",
            evidence_note=row.evidence_note or "",
            certificate_no=row.certificate_no,
            certificate_issued_on=row.certificate_issued_on,
            decision_note=None if hide else row.decision_note,
            document_name=attachment.file_name if attachment else None,
            history=self._history(int(row.id), hide),
            policy_note="The handbook recognises winners with a certificate, a notice-board photograph and a newsletter mention. It does not set a cash amount. The review path is the active policy, not a fixed company rule.",
            committee_name=committee_name,
            decision_rule=rule,
            votes=votes,
        )

    def _history(self, nomination_id: int, hide_remarks: bool) -> list[AwardHistoryItem]:
        rows = self._db.execute(
            select(StatusHistory, AppUser.username)
            .outerjoin(AppUser, AppUser.id == StatusHistory.changed_by_user_id)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == nomination_id)
            .order_by(StatusHistory.id)
        ).all()
        return [
            AwardHistoryItem(at=history.changed_at, actor=username or "User", to_status=history.to_status, remarks="" if hide_remarks else (history.remarks or ""))
            for history, username in rows
        ]

    def _winner(self, row: AwardNomination) -> AwardWinner:
        employee = self._db.get(Employee, row.employee_id)
        department = self._db.get(Department, employee.department_id) if employee and employee.department_id else None
        category = self._db.get(AwardCategory, row.category_id)
        return AwardWinner(
            id=int(row.id), employee_name=_name(employee), employee_code=employee.employee_code if employee else "—",
            department=department.name if department else "—", category=category.name if category else "—",
            period_label=row.period_label, fiscal_year=row.fiscal_year,
        )

    def _category_row(self, category: AwardCategory, nominations: int) -> AwardCategoryRow:
        return AwardCategoryRow(
            id=int(category.id), code=category.code, name=category.name, description=category.description,
            frequency=category.frequency, nominations=nominations, is_active=bool(category.is_active),
        )

    def _policy_row(self, policy: AwardPolicy) -> AwardPolicyRow:
        return AwardPolicyRow(
            version=int(policy.version), workflow=policy.workflow, allow_manager=bool(policy.allow_manager),
            allow_hod=bool(policy.allow_hod), allow_hr=bool(policy.allow_hr), allow_employee=bool(policy.allow_employee),
            evidence_required=bool(policy.evidence_required), effective_on=policy.effective_on,
        )

    def _person(self, employee: Employee) -> AwardPerson:
        department = self._db.get(Department, employee.department_id) if employee.department_id else None
        designation = self._db.get(Designation, employee.designation_id) if employee.designation_id else None
        return AwardPerson(
            id=int(employee.id), employee_code=employee.employee_code, employee_name=_name(employee),
            department=department.name if department else "—", designation=designation.name if designation else "—",
        )

    def _notice_row(self, notice: AwardNotice) -> AwardNoticeRow:
        row = self._db.get(AwardNomination, notice.nomination_id)
        employee = self._db.get(Employee, row.employee_id) if row else None
        department = self._db.get(Department, employee.department_id) if employee and employee.department_id else None
        category = self._db.get(AwardCategory, row.category_id) if row else None
        return AwardNoticeRow(
            id=int(notice.id), nomination_id=int(notice.nomination_id), scope=notice.scope, title=notice.title, body=notice.body,
            employee_name=_name(employee), department=department.name if department else "—",
            category=category.name if category else "—", period_label=row.period_label if row else "—",
            published_on=notice.published_on, expires_on=notice.expires_on,
        )

    def _newsletter_row(self, item: AwardNewsletter) -> AwardNewsletterRow:
        row = self._db.get(AwardNomination, item.nomination_id)
        employee = self._db.get(Employee, row.employee_id) if row else None
        category = self._db.get(AwardCategory, row.category_id) if row else None
        return AwardNewsletterRow(
            id=int(item.id), nomination_id=int(item.nomination_id), title=item.title, body=item.body,
            employee_name=_name(employee), category=category.name if category else "—",
            period_label=row.period_label if row else "—", published_on=item.published_on,
        )

    def _categories(self) -> list[AwardCategory]:
        return list(self._db.scalars(select(AwardCategory).order_by(AwardCategory.sort_order, AwardCategory.id)))

    def _chain(self, employee: Employee) -> tuple[Employee | None, Employee | None]:
        manager = self._active(employee.reporting_manager_id, {int(employee.id)})
        hod = self._active(manager.reporting_manager_id, {int(employee.id), int(manager.id)}) if manager else None
        return manager, hod

    def _active(self, employee_id: int | None, skip: set[int]) -> Employee | None:
        if not employee_id or int(employee_id) in skip:
            return None
        person = self._db.get(Employee, employee_id)
        if person is None or not person.is_active or person.status == "Exited":
            return None
        return person

    def _manager_ids(self, employee: Employee) -> set[int]:
        manager, _hod = self._chain(employee)
        return {int(manager.id)} if manager else set()

    def _report_ids(self, manager_id: int) -> set[int]:
        rows = self._db.execute(select(Employee.id, Employee.reporting_manager_id)).all()
        children: dict[int | None, list[int]] = {}
        for employee_id, reports_to in rows:
            children.setdefault(reports_to, []).append(int(employee_id))
        found: set[int] = set()
        stack = list(children.get(manager_id, []))
        while stack:
            current = stack.pop()
            if current in found or current == manager_id:
                continue
            found.add(current)
            stack.extend(children.get(current, []))
        return found

    def _hod_ids(self, actor_id: int) -> set[int]:
        """Employees whose reporting manager reports to this person."""
        rows = self._db.execute(select(Employee.id, Employee.reporting_manager_id)).all()
        manager_of = {int(employee_id): reports_to for employee_id, reports_to in rows}
        return {
            int(employee_id)
            for employee_id, reports_to in rows
            if reports_to and manager_of.get(int(reports_to)) == actor_id and int(employee_id) != actor_id
        }

    def _self(self, actor: CurrentUser) -> Employee:
        if actor.employee_id is None:
            raise ApiError("Your login is not linked to an employee.")
        employee = self._db.get(Employee, actor.employee_id)
        if employee is None or not employee.is_active:
            raise ApiError("Your employee record was not found.")
        return employee

    def _is_hr(self, actor: CurrentUser) -> bool:
        return actor.can("hr.management.view", "core.employee.manage")

    def _can_read(self, actor: CurrentUser) -> bool:
        return self._is_hr(actor) or "ADMIN" in actor.roles or actor.can("core.employee.view")

    def _require_hr(self, actor: CurrentUser) -> None:
        if not self._is_hr(actor):
            raise Forbidden("Only HR can change award publication and policy.")

    def _store(self, actor: CurrentUser, nomination_id: int, file_name: str, raw: bytes) -> int:
        content_type = storage.validate_file(file_name, raw)
        clean = storage.clean_file_name(file_name)
        key = storage.store(ENTITY, nomination_id, clean, raw)
        attachment = Attachment(
            entity_type=ENTITY, entity_id=nomination_id, category="Document", file_name=clean,
            content_type=content_type, file_size_bytes=len(raw), s3_key=key, is_active=True, created_by_user_id=actor.id,
        )
        self._db.add(attachment)
        self._db.flush()
        return int(attachment.id)

    def _log(self, row: AwardNomination, previous: str | None, status: str, actor: CurrentUser, remarks: str) -> None:
        self._db.add(StatusHistory(
            entity_type=ENTITY, entity_id=int(row.id), from_status=previous, to_status=status,
            changed_by_user_id=actor.id, changed_at=_now(), remarks=(remarks or "")[:500],
        ))

    def _notify_step(self, row: AwardNomination, message: str) -> None:
        if row.current_step == "manager":
            self._notify_employee_id(row, row.manager_employee_id, message)
        elif row.current_step == "hod":
            self._notify_employee_id(row, row.hod_employee_id, message)
        elif row.current_step == "hr":
            self._notify_role(row, "HR", message)
        elif row.current_step == "committee":
            self._notify_role(row, "ADMIN", message)

    def _notify_employee(self, row: AwardNomination, message: str) -> None:
        self._notify_employee_id(row, int(row.employee_id), message)

    def _notify_employee_id(self, row: AwardNomination, employee_id: int | None, message: str) -> None:
        if employee_id is None:
            return
        user = self._db.scalar(select(AppUser).where(AppUser.employee_id == employee_id, AppUser.is_active == True))  # noqa: E712
        self._notify_user(row, user, message)

    def _notify_role(self, row: AwardNomination, role_code: str, message: str) -> None:
        users = self._db.scalars(
            select(AppUser).join(UserRole, UserRole.app_user_id == AppUser.id).join(Role, Role.id == UserRole.role_id)
            .where(Role.code == role_code, UserRole.is_active == True, AppUser.is_active == True)  # noqa: E712
        ).all()
        for user in users:
            self._notify_user(row, user, message)

    def _notify_user(self, row: AwardNomination, user: AppUser | None, message: str) -> None:
        if user is None:
            return
        exists = self._db.scalar(select(Notification.id).where(
            Notification.entity_type == ENTITY, Notification.entity_id == row.id,
            Notification.recipient_user_id == user.id, Notification.payload == message,
        ))
        if exists is not None:
            return
        self._db.add(Notification(
            channel="Email", recipient_user_id=int(user.id), recipient_address=user.username,
            entity_type=ENTITY, entity_id=int(row.id), payload=message, status="Queued",
        ))


def _steps(workflow: str) -> list[str]:
    return [part.strip() for part in workflow.split(",") if part.strip() in STEPS]


def _first_open(steps: list[str], source: str) -> str:
    covered = SOURCE_COVERS.get(source, set())
    for step in steps:
        if step not in covered:
            return step
    return "committee"


def _next(workflow: str, current: str) -> str | None:
    steps = _steps(workflow)
    if current not in steps:
        return steps[0] if steps else None
    index = steps.index(current)
    if index + 1 >= len(steps):
        return None
    return steps[index + 1]


def _period_ok(frequency: str, period: str) -> bool:
    if frequency == "Monthly":
        return re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period) is not None
    if frequency == "Quarterly":
        return re.fullmatch(r"\d{4}-Q[1-4]", period) is not None
    return re.fullmatch(r"FY \d{4}-\d{2}", period) is not None


def _shift_fy(label: str) -> date:
    match = re.fullmatch(r"FY (\d{4})-(\d{2})", label)
    year = int(match.group(1)) - 1 if match else date.today().year
    return date(year, 4, 1)
