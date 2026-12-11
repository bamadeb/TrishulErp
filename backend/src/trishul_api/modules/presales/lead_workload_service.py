"""How busy each salesperson is, shown to whoever assigns a lead.

Counts are the person's real load: every open lead assigned to them, whoever may see it. Only someone who may assign
leads can ask. The team is the same as for assigning: active sales-team employees of the branches the user works in.
"""

from datetime import timedelta
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import Branch, Employee, Lead, Opportunity, SalesActivity
from trishul_api.modules.presales.common import (
    LEAD_ASSIGN,
    OPEN_LEAD_STATUSES,
    now,
    require,
    sales_team_employee_ids,
)
from trishul_api.modules.presales.lead_workload_schemas import LeadWorkloadItem


class LeadWorkloadService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def team(self, branch_id: int | None = None) -> list[LeadWorkloadItem]:
        require(self._actor, LEAD_ASSIGN, "Seeing the workload needs the lead assign permission.")
        people = (
            select(Employee.id, Employee.first_name, Employee.last_name, Branch.name)
            .outerjoin(Branch, Branch.id == Employee.branch_id)
            .where(Employee.is_active, Employee.status == "Active", Employee.id.in_(sales_team_employee_ids()))
        )
        if self._actor.branch_ids is not None:
            people = people.where(Employee.branch_id.in_(self._actor.branch_ids))
        if branch_id is not None:
            people = people.where(Employee.branch_id == branch_id)
        rows = self._db.execute(people).all()
        ids = [r[0] for r in rows]
        if not ids:
            return []

        stamp = now()
        open_leads = self._by_employee(
            select(Lead.assigned_to_employee_id, func.count())
            .where(Lead.is_active, Lead.status.in_(OPEN_LEAD_STATUSES), Lead.assigned_to_employee_id.in_(ids))
            .group_by(Lead.assigned_to_employee_id)
        )
        not_contacted = self._by_employee(
            select(Lead.assigned_to_employee_id, func.count())
            .where(Lead.is_active, Lead.status == "New", Lead.assigned_to_employee_id.in_(ids))
            .group_by(Lead.assigned_to_employee_id)
        )
        recent = self._by_employee(
            select(Lead.assigned_to_employee_id, func.count())
            .where(
                Lead.is_active,
                Lead.status.in_(OPEN_LEAD_STATUSES),
                Lead.assigned_to_employee_id.in_(ids),
                Lead.created_at >= stamp - timedelta(days=7),
            )
            .group_by(Lead.assigned_to_employee_id)
        )
        # The follow-up of a lead is the earliest one set at the end of a visit or call, as on the lead list.
        next_follow_up = (
            select(SalesActivity.lead_id.label("lead_id"), func.min(SalesActivity.next_follow_up_at).label("due"))
            .where(
                SalesActivity.is_active,
                SalesActivity.next_follow_up_at.is_not(None),
                SalesActivity.ended_at.is_not(None),
                SalesActivity.lead_id.is_not(None),
            )
            .group_by(SalesActivity.lead_id)
            .subquery()
        )
        overdue = self._by_employee(
            select(Lead.assigned_to_employee_id, func.count())
            .join(next_follow_up, next_follow_up.c.lead_id == Lead.id)
            .where(
                Lead.is_active,
                Lead.status.in_(OPEN_LEAD_STATUSES),
                Lead.assigned_to_employee_id.in_(ids),
                next_follow_up.c.due <= stamp,
            )
            .group_by(Lead.assigned_to_employee_id)
        )
        deals = self._by_employee(
            select(Opportunity.salesperson_employee_id, func.count())
            .where(Opportunity.is_active, Opportunity.status == "Open", Opportunity.salesperson_employee_id.in_(ids))
            .group_by(Opportunity.salesperson_employee_id)
        )
        day_start = stamp.replace(hour=0, minute=0, second=0, microsecond=0)
        today = self._by_employee(
            select(SalesActivity.employee_id, func.count())
            .where(
                SalesActivity.is_active,
                SalesActivity.employee_id.in_(ids),
                SalesActivity.ended_at.is_(None),
                SalesActivity.planned_at >= day_start,
                SalesActivity.planned_at < day_start + timedelta(days=1),
            )
            .group_by(SalesActivity.employee_id)
        )

        items = [
            LeadWorkloadItem(
                employee_id=i,
                name=f"{first} {last or ''}".strip(),
                branch_name=branch,
                open_leads=open_leads.get(i, 0),
                not_contacted=not_contacted.get(i, 0),
                new_last_7_days=recent.get(i, 0),
                overdue_follow_ups=overdue.get(i, 0),
                open_deals=deals.get(i, 0),
                activities_today=today.get(i, 0),
                is_lightest=False,
            )
            for i, first, last, branch in rows
        ]
        items.sort(key=lambda w: (w.open_leads, w.overdue_follow_ups, w.name.lower()))
        fewest = items[0].open_leads
        for item in items:
            item.is_lightest = item.open_leads == fewest
        return items

    def _by_employee(self, statement: Select[Any]) -> dict[int, int]:
        return {employee: count for employee, count in self._db.execute(statement)}
