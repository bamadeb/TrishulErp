"""Shared pieces of the pre-sales module: permissions, who may see which lead or activity, lookups, the visit
target and the geofence.

Leads: a salesperson sees the leads assigned to or created by them; pre.lead.view.team shows every lead of the
user's branches. Activities follow the employee: one's own, or with pre.activity.view.team those of the
employees in the user's branches.
"""

from datetime import date, datetime, time

from sqlalchemy import ColumnElement, Select, case, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden
from trishul_api.db.models import (
    AppUser,
    CustomerSite,
    Employee,
    Lead,
    LookupType,
    LookupValue,
    Opportunity,
    Role,
    SalesActivity,
    UserRole,
)
from trishul_api.modules.inv.common import now
from trishul_api.modules.trk.distance import haversine_km

__all__ = ["now"]

#: Who leads and deals can be given to: people who sign in with one of these roles.
SALES_TEAM_ROLES = ("SALESPERSON", "SALES_MANAGER")


def sales_team_employee_ids() -> Select[tuple[int]]:
    """Employees of the sales team: an active user with a sales role is linked to them."""
    return (
        select(AppUser.employee_id)
        .join(UserRole, UserRole.app_user_id == AppUser.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            AppUser.is_active,
            AppUser.employee_id.is_not(None),
            UserRole.is_active,
            Role.is_active,
            Role.code.in_(SALES_TEAM_ROLES),
        )
    )


def check_sales_team(db: Session, employee_id: int, field: str) -> None:
    """Refuses an employee who is not in the sales team (they could not sign in to work the lead or deal)."""
    if (
        db.scalar(select(Employee.id).where(Employee.id == employee_id, Employee.id.in_(sales_team_employee_ids())))
        is None
    ):
        raise err(field, "Leads and deals can only be given to the sales team (Salesperson or Sales manager users).")


LEAD_VIEW = "pre.lead.view"
LEAD_VIEW_TEAM = "pre.lead.view.team"
LEAD_MANAGE = "pre.lead.manage"
LEAD_ASSIGN = "pre.lead.assign"
ACTIVITY_MANAGE = "pre.activity.manage"
ACTIVITY_VIEW_ASSIGNED = "pre.activity.view.assigned"
ACTIVITY_VIEW_TEAM = "pre.activity.view.team"
CHECKIN_MANAGE = "pre.checkin.manage"
MASTER_MANAGE = "pre.master.manage"
OPP_VIEW = "pre.opportunity.view"
OPP_VIEW_TEAM = "pre.opportunity.view.team"
OPP_MANAGE = "pre.opportunity.manage"
OPP_STAGE_OVERRIDE = "pre.opportunity.stage.override"
SOP_MANAGE = "pre.sop.manage"
FINANCE_MANAGE = "pre.finance.manage"
ADVANCE_MANAGE = "pre.advance.manage"
TARGET_MANAGE = "pre.target.manage"
TRACKING_VIEW_TEAM = "pre.tracking.view.team"
RATING_MANAGE = "pre.rating.manage"
PERFORMANCE_VIEW = "pre.performance.view"

PRESALES_USERS = (
    LEAD_VIEW,
    LEAD_VIEW_TEAM,
    LEAD_MANAGE,
    LEAD_ASSIGN,
    ACTIVITY_MANAGE,
    ACTIVITY_VIEW_ASSIGNED,
    ACTIVITY_VIEW_TEAM,
    CHECKIN_MANAGE,
    MASTER_MANAGE,
    OPP_VIEW,
    OPP_VIEW_TEAM,
    OPP_MANAGE,
    SOP_MANAGE,
    FINANCE_MANAGE,
    ADVANCE_MANAGE,
    TARGET_MANAGE,
    TRACKING_VIEW_TEAM,
    RATING_MANAGE,
    PERFORMANCE_VIEW,
)

#: A check-in this close to the customer (metres) counts as at the customer.
DEFAULT_GEOFENCE_M = 200

OPEN_LEAD_STATUSES = ("New", "Contacted", "Qualified")


def err(field: str, message: str) -> ApiError:
    return ApiError(message, errors={field: [message]})


def require(actor: CurrentUser, permission: str, message: str = "You do not have permission for this action.") -> None:
    if not actor.can(permission):
        raise Forbidden(message)


def visible_leads(actor: CurrentUser) -> list[ColumnElement[bool]]:
    """Conditions a lead row must meet for the user to see it."""
    conditions: list[ColumnElement[bool]] = [Lead.is_active]
    if actor.branch_ids is not None:
        conditions.append(Lead.branch_id.in_(actor.branch_ids))
    if not actor.can(LEAD_VIEW_TEAM):
        # A salesperson sees the leads they own. (Someone with no employee record has no leads of their own to be
        # assigned, so they see what they captured.) A lead given to someone else leaves their list.
        if actor.employee_id is not None:
            conditions.append(Lead.assigned_to_employee_id == actor.employee_id)
        else:
            conditions.append(Lead.created_by_user_id == actor.id)
    if actor.principal_ids is not None:
        conditions.append(or_(Lead.principal_id.is_(None), Lead.principal_id.in_(actor.principal_ids)))
    return conditions


def visible_opportunities(actor: CurrentUser) -> list[ColumnElement[bool]]:
    """A salesperson sees the deals they own or created; pre.opportunity.view.team shows the branches' deals."""
    conditions: list[ColumnElement[bool]] = [Opportunity.is_active]
    if actor.branch_ids is not None:
        conditions.append(Opportunity.branch_id.in_(actor.branch_ids))
    if actor.principal_ids is not None:
        conditions.append(Opportunity.principal_id.in_(actor.principal_ids))
    if not actor.can(OPP_VIEW_TEAM):
        own = [Opportunity.created_by_user_id == actor.id]
        if actor.employee_id is not None:
            own.append(Opportunity.salesperson_employee_id == actor.employee_id)
        conditions.append(or_(*own))
    return conditions


def task_status(today: date) -> ColumnElement[str]:
    """A task's status, worked out from its dates (never stored): Completed, Overdue (planned for an earlier day and
    not done), In Progress (started) or Pending."""
    start = datetime.combine(today, time.min)
    return case(
        (SalesActivity.ended_at.is_not(None), "Completed"),
        (SalesActivity.planned_at < start, "Overdue"),
        (SalesActivity.started_at.is_not(None), "In Progress"),
        else_="Pending",
    )


def visible_activities(actor: CurrentUser) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [SalesActivity.is_active]
    if actor.can(ACTIVITY_VIEW_TEAM):
        if actor.branch_ids is not None:
            conditions.append(
                SalesActivity.employee_id.in_(select(Employee.id).where(Employee.branch_id.in_(actor.branch_ids)))
            )
    else:
        conditions.append(SalesActivity.employee_id == (actor.employee_id if actor.employee_id is not None else -1))
    return conditions


def lookup_id(db: Session, type_code: str, value_id: int | None, field: str) -> int | None:
    """Checks that value_id is an active value of the lookup type; None passes."""
    if value_id is None:
        return None
    found = db.scalar(
        select(LookupValue.id)
        .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
        .where(LookupType.code == type_code, LookupValue.id == value_id, LookupValue.is_active)
    )
    if found is None:
        raise err(field, "That is not a valid choice.")
    return value_id


def customer_site_coordinates(db: Session, customer_id: int | None) -> tuple[float, float] | None:
    if customer_id is None:
        return None
    site = db.scalars(
        select(CustomerSite)
        .where(
            CustomerSite.customer_id == customer_id,
            CustomerSite.is_active,
            CustomerSite.latitude.is_not(None),
            CustomerSite.longitude.is_not(None),
        )
        .order_by(CustomerSite.is_default.desc(), CustomerSite.id)
    ).first()
    if site is None or site.latitude is None or site.longitude is None:
        return None
    return float(site.latitude), float(site.longitude)


def activity_target(db: Session, activity: SalesActivity) -> tuple[float, float] | None:
    """Where a visit is meant to happen: the customer's site, else where the lead was captured."""
    target = customer_site_coordinates(db, activity.customer_id)
    if target is not None:
        return target
    if activity.lead_id is not None:
        lead = db.get(Lead, activity.lead_id)
        if lead is not None and lead.captured_latitude is not None and lead.captured_longitude is not None:
            return float(lead.captured_latitude), float(lead.captured_longitude)
    return None


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> int:
    return round(haversine_km(a, b) * 1000)
