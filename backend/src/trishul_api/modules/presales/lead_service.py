"""Leads: an enquiry before it is qualified.

    New --contact--> Contacted --qualify--> Qualified --(convert, phase 2)--> Converted
     \\______________\\___________________lose___________/---> Lost --reopen--> Contacted

Who sees what: see common.visible_leads. A salesperson captures a lead for themself and owns it; assigning to someone
else needs pre.lead.assign, and someone who has it leaves the lead unassigned until they choose a salesperson.
A phone number already on an open lead is refused unless the user confirms (allow_duplicate), and the duplicates
check also looks at customers and contacts.
"""

from datetime import date
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.common.numbering import next_document_no
from trishul_api.common.paging import SortColumns, order_by_sort, paginate
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Branch,
    Campaign,
    Contact,
    Customer,
    District,
    Employee,
    EntityRating,
    Lead,
    LeadFeedback,
    LeadSource,
    LookupValue,
    MachineModel,
    Opportunity,
    Principal,
    SalesActivity,
    StatusHistory,
    TrackableActivity,
    TrkTrip,
)
from trishul_api.modules.presales.common import (
    LEAD_ASSIGN,
    LEAD_MANAGE,
    OPEN_LEAD_STATUSES,
    check_sales_team,
    err,
    lookup_id,
    now,
    require,
    visible_leads,
)
from trishul_api.modules.presales.lead_schemas import (
    DuplicateMatch,
    LeadAssign,
    LeadCreate,
    LeadCustomerOption,
    LeadDetail,
    LeadFeedbackIn,
    LeadFeedbackItem,
    LeadHistoryItem,
    LeadListItem,
    LeadLose,
    LeadNote,
    LeadQualify,
    LeadQuery,
    LeadUpdate,
)
from trishul_api.modules.presales.rating_service import refresh_quietly
from trishul_api.modules.trk.constants import IN_PROGRESS
from trishul_api.modules.trk.repository import EFFECTIVE_DISTANCE_KM
from trishul_api.modules.trk.schemas import LeadTripHistoryItem
from trishul_api.modules.trk.service import TripService

ENTITY = "pre.lead"
_SORT: SortColumns = {
    "leadNo": Lead.lead_no,
    "prospectName": Lead.prospect_name,
    "status": Lead.status,
    "createdAt": Lead.created_at,
    "expectedPurchaseMonth": Lead.expected_purchase_month,
    "leadDate": Lead.lead_date,
}


def _next_month(first: date) -> date:
    return date(first.year + (first.month == 12), first.month % 12 + 1, 1)


def _full_name(first: Any, last: Any) -> Any:
    return func.trim(first + " " + func.coalesce(last, ""))


class LeadService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ list and detail

    def search(self, query: LeadQuery) -> Page[LeadListItem]:
        assignee = aliased(Employee)
        follow_up = (
            select(func.min(SalesActivity.next_follow_up_at))
            .where(
                SalesActivity.lead_id == Lead.id,
                SalesActivity.is_active,
                SalesActivity.next_follow_up_at.is_not(None),
                SalesActivity.ended_at.is_not(None),
            )
            .correlate(Lead)
            .scalar_subquery()
        )
        feedback_count = (
            select(func.count())
            .where(LeadFeedback.lead_id == Lead.id, LeadFeedback.is_active)
            .correlate(Lead)
            .scalar_subquery()
        )
        last_feedback = (
            select(LeadFeedback.id)
            .where(LeadFeedback.lead_id == Lead.id, LeadFeedback.is_active)
            .order_by(LeadFeedback.feedback_date.desc(), LeadFeedback.sequence_no.desc())
            .limit(1)
            .correlate(Lead)
            .scalar_subquery()
        )
        last_feedback_row = aliased(LeadFeedback)
        # Who is travelling for the lead now: trips of its activities (and its deals') not yet stopped.
        trip_employee = aliased(Employee)
        ongoing_by = (
            self._lead_trips(Lead.id, _full_name(trip_employee.first_name, trip_employee.last_name), running=True)
            .join(trip_employee, trip_employee.id == TrkTrip.employee_id)
            .order_by(TrkTrip.start_at.desc())
            .limit(1)
            .correlate(Lead)
            .scalar_subquery()
        )
        # What the user may see of the lead's trips: how many, how far, and when the last one started.
        trip_count = self._lead_trips(Lead.id, func.count()).correlate(Lead).scalar_subquery()
        trip_km = (
            self._lead_trips(Lead.id, func.coalesce(func.sum(EFFECTIVE_DISTANCE_KM), 0))
            .correlate(Lead)
            .scalar_subquery()
        )
        last_trip = self._lead_trips(Lead.id, func.max(TrkTrip.start_at)).correlate(Lead).scalar_subquery()
        statement: Select[Any] = (
            select(
                Lead.id,
                Lead.lead_no,
                Lead.prospect_name,
                Lead.company_name,
                Lead.customer_id,
                Customer.name.label("customer_name"),
                Lead.phone,
                Lead.status,
                LeadSource.name.label("source_name"),
                Branch.name.label("branch_name"),
                _full_name(assignee.first_name, assignee.last_name).label("assigned_to_name"),
                MachineModel.model_name.label("interested_model_name"),
                Lead.expected_purchase_month,
                Lead.expected_purchase_note,
                Lead.lead_date,
                Lead.location_text,
                Lead.requirement_note,
                feedback_count.label("feedback_count"),
                last_feedback_row.feedback_date.label("last_feedback_date"),
                last_feedback_row.feedback_text.label("last_feedback_text"),
                follow_up.label("next_follow_up_at"),
                EntityRating.stars.label("stars"),
                ongoing_by.label("ongoing_trip_by"),
                trip_count.label("trip_count"),
                trip_km.label("trip_km"),
                last_trip.label("last_trip_at"),
                Lead.created_at,
                Lead.row_version,
            )
            .join(LeadSource, LeadSource.id == Lead.lead_source_id)
            .join(Branch, Branch.id == Lead.branch_id)
            .outerjoin(assignee, assignee.id == Lead.assigned_to_employee_id)
            .outerjoin(Customer, Customer.id == Lead.customer_id)
            .outerjoin(MachineModel, MachineModel.id == Lead.interested_model_id)
            .outerjoin(last_feedback_row, last_feedback_row.id == last_feedback)
            .outerjoin(EntityRating, (EntityRating.subject == "Lead") & (EntityRating.entity_id == Lead.id))
            .where(*visible_leads(self._actor))
        )
        if query.status:
            statement = statement.where(Lead.status.in_(query.status))
        if query.source_id is not None:
            statement = statement.where(Lead.lead_source_id == query.source_id)
        if query.branch_id is not None:
            statement = statement.where(Lead.branch_id == query.branch_id)
        if query.assigned_to_employee_id is not None:
            statement = statement.where(Lead.assigned_to_employee_id == query.assigned_to_employee_id)
        if query.unassigned:
            statement = statement.where(Lead.assigned_to_employee_id.is_(None))
        if query.follow_up_due:
            statement = statement.where(Lead.status.in_(OPEN_LEAD_STATUSES), follow_up <= now())
        if query.lead_month is not None:
            first = query.lead_month.replace(day=1)
            statement = statement.where(Lead.lead_date >= first, Lead.lead_date < _next_month(first))
        if query.expected_month is not None:
            first = query.expected_month.replace(day=1)
            statement = statement.where(
                Lead.expected_purchase_month >= first, Lead.expected_purchase_month < _next_month(first)
            )
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    Lead.prospect_name.contains(term, autoescape=True),
                    Lead.company_name.contains(term, autoescape=True),
                    Lead.phone.contains(term, autoescape=True),
                    Lead.lead_no.contains(term, autoescape=True),
                    Lead.location_text.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(statement, query.sort, _SORT, default="-createdAt", tiebreaker=Lead.id.desc())
        return paginate(self._db, statement, query, LeadListItem)

    def customers(self, search: str | None) -> list[LeadCustomerOption]:
        """Active customers to pick from when the enquiry is from an existing customer (by name, code or phone)."""
        require(self._actor, LEAD_MANAGE, "Capturing a lead needs the lead permission.")
        statement = select(Customer).where(Customer.is_active).order_by(Customer.name).limit(20)
        term = (search or "").strip()
        if term:
            statement = statement.where(
                or_(
                    Customer.name.contains(term, autoescape=True),
                    Customer.code.contains(term, autoescape=True),
                    Customer.primary_phone.contains(term, autoescape=True),
                    Customer.alternate_phone.contains(term, autoescape=True),
                )
            )
        return [
            LeadCustomerOption(
                id=c.id,
                code=c.code,
                name=c.name,
                phone=c.primary_phone,
                email=c.email,
                customer_type=c.customer_type,
            )
            for c in self._db.scalars(statement)
        ]

    def trips(self, lead_id: int) -> list[LeadTripHistoryItem]:
        """Trips made for the lead, oldest first: a salesperson sees their own, a reviewer everyone's."""
        lead = self._visible(lead_id)
        return TripService(self._db).trips_for_lead(self._actor, lead.id)

    def get(self, lead_id: int) -> LeadDetail:
        lead = self._visible(lead_id)
        assignee = self._db.get(Employee, lead.assigned_to_employee_id) if lead.assigned_to_employee_id else None
        changed_by = aliased(AppUser)
        history = self._db.execute(
            select(
                StatusHistory.from_status,
                StatusHistory.to_status,
                StatusHistory.changed_at,
                changed_by.username,
                StatusHistory.remarks,
            )
            .outerjoin(changed_by, changed_by.id == StatusHistory.changed_by_user_id)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == lead.id)
            .order_by(StatusHistory.changed_at, StatusHistory.id)
        ).all()

        def name(model: Any, row_id: int | None, column: str) -> str | None:
            if row_id is None:
                return None
            row = self._db.get(model, row_id)
            return getattr(row, column) if row is not None else None

        reason = self._db.get(LookupValue, lead.lost_reason_lookup_id) if lead.lost_reason_lookup_id else None
        return LeadDetail(
            id=lead.id,
            lead_no=lead.lead_no,
            branch_id=lead.branch_id,
            branch_name=name(Branch, lead.branch_id, "name") or "",
            principal_id=lead.principal_id,
            principal_name=name(Principal, lead.principal_id, "name"),
            lead_source_id=lead.lead_source_id,
            source_name=name(LeadSource, lead.lead_source_id, "name") or "",
            campaign_id=lead.campaign_id,
            campaign_name=name(Campaign, lead.campaign_id, "name"),
            customer_id=lead.customer_id,
            customer_name=name(Customer, lead.customer_id, "name"),
            referred_by_customer_id=lead.referred_by_customer_id,
            referred_by_employee_id=lead.referred_by_employee_id,
            prospect_name=lead.prospect_name,
            company_name=lead.company_name,
            phone=lead.phone,
            alternate_phone=lead.alternate_phone,
            email=lead.email,
            district_id=lead.district_id,
            district_name=name(District, lead.district_id, "name"),
            pincode_id=lead.pincode_id,
            interested_model_id=lead.interested_model_id,
            interested_model_name=name(MachineModel, lead.interested_model_id, "model_name"),
            quantity=lead.quantity,
            application_lookup_id=lead.application_lookup_id,
            expected_purchase_month=lead.expected_purchase_month,
            expected_purchase_note=lead.expected_purchase_note,
            lead_date=lead.lead_date,
            location_text=lead.location_text,
            requirement_note=lead.requirement_note,
            assigned_to_employee_id=lead.assigned_to_employee_id,
            assigned_to_name=(f"{assignee.first_name} {assignee.last_name or ''}".strip() if assignee else None),
            status=lead.status,
            lost_reason_lookup_id=lead.lost_reason_lookup_id,
            lost_reason=reason.label if reason else None,
            converted_customer_id=lead.converted_customer_id,
            captured_latitude=lead.captured_latitude,
            captured_longitude=lead.captured_longitude,
            created_at=lead.created_at,
            activity_count=self._db.scalar(
                select(func.count())
                .select_from(SalesActivity)
                .where(SalesActivity.lead_id == lead.id, SalesActivity.is_active)
            )
            or 0,
            **self._trip_summary(lead.id),
            history=[
                LeadHistoryItem(from_status=a, to_status=b, changed_at=c, changed_by=d, remarks=e)
                for a, b, c, d, e in history
            ],
            feedback=self._feedback(lead.id),
            row_version=lead.row_version,
        )

    # ------------------------------------------------------------------ duplicates

    def duplicates(
        self, phone: str | None, gstin: str | None, exclude_lead_id: int | None = None
    ) -> list[DuplicateMatch]:
        matches: list[DuplicateMatch] = []
        if phone:
            lead_filter = [Lead.phone == phone, Lead.alternate_phone == phone]
            leads = self._db.scalars(
                select(Lead)
                .where(or_(*lead_filter), Lead.is_active, Lead.id != (exclude_lead_id or 0))
                .order_by(Lead.id.desc())
                .limit(10)
            )
            matches += [
                DuplicateMatch(
                    kind="Lead", id=le.id, name=le.prospect_name, phone=le.phone, detail=f"{le.lead_no} - {le.status}"
                )
                for le in leads
            ]
            contacts = self._db.execute(
                select(Contact.id, Contact.name, Contact.phone, Customer.name)
                .join(Customer, Customer.id == Contact.customer_id)
                .where(or_(Contact.phone == phone, Contact.alternate_phone == phone, Contact.whatsapp_number == phone))
                .limit(10)
            )
            matches += [DuplicateMatch(kind="Contact", id=i, name=n, phone=p, detail=c) for i, n, p, c in contacts]
        if phone or gstin:
            conditions = []
            if phone:
                conditions += [Customer.primary_phone == phone, Customer.alternate_phone == phone]
            if gstin:
                conditions.append(Customer.gstin == gstin.upper())
            customers = self._db.execute(
                select(Customer.id, Customer.name, Customer.primary_phone, Customer.gstin)
                .where(or_(*conditions))
                .limit(10)
            )
            matches += [DuplicateMatch(kind="Customer", id=i, name=n, phone=p, detail=g) for i, n, p, g in customers]
        return matches

    # ------------------------------------------------------------------ create and update

    def create(self, data: LeadCreate) -> LeadDetail:
        require(self._actor, LEAD_MANAGE, "Capturing a lead needs the lead permission.")
        if data.client_uuid is not None:
            existing = self._db.scalar(select(Lead).where(Lead.client_uuid == data.client_uuid))
            if existing is not None:  # the app is sending the same lead again
                return self.get(self._visible(existing.id).id)
        branch_id = data.branch_id or self._actor.default_branch_id
        if branch_id is None:
            raise err("branchId", "Choose the branch.")
        branch = self._db.get(Branch, branch_id)
        if branch is None or not self._actor.can_use_branch(branch_id):
            raise err("branchId", "You can't use that branch.")
        assignee_id = self._assignee(data.assigned_to_employee_id)
        self._check_refs(data, branch_id, None)
        # A repeat enquiry from an existing customer is expected to share their phone number: no duplicate check.
        if not data.allow_duplicate and data.customer_id is None:
            open_duplicate = self._db.scalar(
                select(Lead.lead_no).where(
                    or_(Lead.phone == data.phone, Lead.alternate_phone == data.phone),
                    Lead.status.in_(OPEN_LEAD_STATUSES),
                    Lead.is_active,
                )
            )
            if open_duplicate is not None:
                raise Conflict(
                    f"Lead {open_duplicate} already has this phone number. Open it, or save again to add a duplicate."
                )
        lead = Lead(
            lead_no=next_document_no(self._db, company_id=branch.company_id, document_type="LEAD", branch_id=branch.id),
            branch_id=branch.id,
            client_uuid=data.client_uuid,
            status="New",
            created_by_user_id=self._actor.id,
        )
        self._fill(lead, data, assignee_id)
        lead.lead_date = data.lead_date or date.today()
        self._db.add(lead)
        self._db.flush()
        if data.source_activity_id is not None:
            self._link_source_activity(lead, data.source_activity_id)
        self._log(lead, None, "New", "Lead captured")
        self._commit()
        refresh_quietly(self._db, "Lead", lead.id)
        return self.get(lead.id)

    def update(self, lead_id: int, expected: bytes, data: LeadUpdate) -> LeadDetail:
        require(self._actor, LEAD_MANAGE, "Changing a lead needs the lead permission.")
        lead = self._visible(lead_id)
        check_row_version(lead.row_version, expected)
        if lead.status in ("Converted", "Lost"):
            raise Conflict(f"Lead {lead.lead_no} is {lead.status.lower()}, so it can't be edited.")
        assignee_id = lead.assigned_to_employee_id
        if data.assigned_to_employee_id not in (None, lead.assigned_to_employee_id):
            assignee_id = self._assignee(data.assigned_to_employee_id)
        self._check_refs(data, lead.branch_id, lead.expected_purchase_month)
        self._fill(lead, data, assignee_id)
        if data.lead_date is not None:
            lead.lead_date = data.lead_date
        self._touch(lead)
        self._commit()
        refresh_quietly(self._db, "Lead", lead.id)
        return self.get(lead.id)

    def _fill(self, lead: Lead, data: LeadCreate, assignee_id: int | None) -> None:
        lead.principal_id = data.principal_id
        lead.lead_source_id = data.lead_source_id
        lead.campaign_id = data.campaign_id
        lead.customer_id = data.customer_id
        lead.referred_by_customer_id = data.referred_by_customer_id
        lead.referred_by_employee_id = data.referred_by_employee_id
        lead.prospect_name = data.prospect_name
        lead.company_name = data.company_name
        lead.phone = data.phone
        lead.alternate_phone = data.alternate_phone
        lead.email = data.email
        lead.district_id = data.district_id
        lead.pincode_id = data.pincode_id
        lead.interested_model_id = data.interested_model_id
        lead.quantity = data.quantity
        lead.application_lookup_id = lookup_id(
            self._db, "LEAD_APPLICATION", data.application_lookup_id, "applicationLookupId"
        )
        lead.expected_purchase_month = (
            data.expected_purchase_month.replace(day=1) if data.expected_purchase_month else None
        )
        lead.expected_purchase_note = data.expected_purchase_note
        lead.location_text = data.location_text
        lead.requirement_note = data.requirement_note
        lead.assigned_to_employee_id = assignee_id
        if data.captured_latitude is not None and data.captured_longitude is not None:
            lead.captured_latitude, lead.captured_longitude = data.captured_latitude, data.captured_longitude

    def _check_refs(self, data: LeadCreate, branch_id: int, current_month: date | None) -> None:
        db = self._db
        source = db.get(LeadSource, data.lead_source_id)
        if source is None or not source.is_active:
            raise err("leadSourceId", "Choose an active lead source.")
        if data.customer_id is not None:
            customer = db.get(Customer, data.customer_id)
            if customer is None or not customer.is_active:
                raise err("customerId", "Choose an active customer.")
        if data.campaign_id is not None and db.get(Campaign, data.campaign_id) is None:
            raise err("campaignId", "That campaign does not exist.")
        if data.principal_id is not None:
            principal = db.get(Principal, data.principal_id)
            if principal is None or not self._actor.can_see_principal(data.principal_id):
                raise err("principalId", "You can't use that brand.")
        if data.interested_model_id is not None and db.get(MachineModel, data.interested_model_id) is None:
            raise err("interestedModelId", "That machine model does not exist.")
        if data.referred_by_customer_id is not None and db.get(Customer, data.referred_by_customer_id) is None:
            raise err("referredByCustomerId", "That customer does not exist.")
        if data.referred_by_employee_id is not None and db.get(Employee, data.referred_by_employee_id) is None:
            raise err("referredByEmployeeId", "That employee does not exist.")
        month = data.expected_purchase_month
        # An old lead keeps the month it was saved with; only a month newly chosen must not be in the past.
        if month is not None and month < date.today().replace(day=1) and month.replace(day=1) != current_month:
            raise err("expectedPurchaseMonth", "The expected month can't be in the past.")
        if data.lead_date is not None and data.lead_date > date.today():
            raise err("leadDate", "The lead date can't be in the future.")

    def _assignee(self, employee_id: int | None) -> int | None:
        """A salesperson takes their own lead; handing it to anyone else needs pre.lead.assign.

        Someone who may assign leads (an admin, a sales manager) leaves a lead unassigned until they pick a person."""
        own = self._actor.employee_id
        if employee_id is None:
            return None if self._actor.can(LEAD_ASSIGN) else own
        if employee_id == own:
            return own
        if not self._actor.can(LEAD_ASSIGN):
            raise Forbidden("Assigning a lead to someone else needs the lead assign permission.")
        employee = self._db.get(Employee, employee_id)
        if employee is None or not employee.is_active:
            raise err("assignedToEmployeeId", "That employee is not active.")
        if employee.branch_id is not None and not self._actor.can_use_branch(employee.branch_id):
            raise err("assignedToEmployeeId", "That employee is in a branch you can't use.")
        check_sales_team(self._db, employee_id, "assignedToEmployeeId")
        return employee_id

    # ------------------------------------------------------------------ status changes

    def assign(self, lead_id: int, data: LeadAssign) -> LeadDetail:
        require(self._actor, LEAD_ASSIGN, "Assigning a lead needs the lead assign permission.")
        lead = self._visible(lead_id)
        self._expect(lead, OPEN_LEAD_STATUSES, "assigned")
        lead.assigned_to_employee_id = self._assignee(data.employee_id)
        self._touch(lead)
        self._commit()
        refresh_quietly(self._db, "Lead", lead.id)
        return self.get(lead.id)

    def contact(self, lead_id: int, data: LeadNote) -> LeadDetail:
        lead = self._manageable(lead_id)
        self._expect(lead, ("New",), "marked as contacted")
        return self._move(lead, "Contacted", data.note)

    def qualify(self, lead_id: int, data: LeadQualify) -> LeadDetail:
        lead = self._manageable(lead_id)
        self._expect(lead, ("New", "Contacted"), "qualified")
        principal_id = data.principal_id or lead.principal_id
        if principal_id is None:
            raise err("principalId", "Choose the brand before qualifying the lead.")
        if not self._actor.can_see_principal(principal_id) or self._db.get(Principal, principal_id) is None:
            raise err("principalId", "You can't use that brand.")
        if lead.interested_model_id is None:
            raise err("interestedModelId", "Say which machine model the prospect wants before qualifying.")
        lead.principal_id = principal_id
        return self._move(lead, "Qualified", data.note)

    def lose(self, lead_id: int, data: LeadLose) -> LeadDetail:
        lead = self._manageable(lead_id)
        self._expect(lead, OPEN_LEAD_STATUSES, "marked as lost")
        lead.lost_reason_lookup_id = lookup_id(self._db, "LOST_REASON", data.reason_lookup_id, "reasonLookupId")
        return self._move(lead, "Lost", data.note)

    def reopen(self, lead_id: int, data: LeadNote) -> LeadDetail:
        lead = self._manageable(lead_id)
        self._expect(lead, ("Lost",), "reopened")
        lead.lost_reason_lookup_id = None
        return self._move(lead, "Contacted", data.note or "Reopened")

    def _move(self, lead: Lead, status: str, remarks: str | None) -> LeadDetail:
        previous = lead.status
        lead.status = status  # type: ignore[assignment]
        self._touch(lead)
        self._log(lead, previous, status, remarks)
        self._commit()
        refresh_quietly(self._db, "Lead", lead.id)
        return self.get(lead.id)

    def _log(self, lead: Lead, from_status: str | None, to_status: str, remarks: str | None) -> None:
        self._db.add(
            StatusHistory(
                entity_type=ENTITY,
                entity_id=lead.id,
                from_status=from_status,
                to_status=to_status,
                changed_by_user_id=self._actor.id,
                changed_at=now(),
                remarks=remarks,
            )
        )

    # ------------------------------------------------------------------ feedback

    def _feedback(self, lead_id: int) -> list[LeadFeedbackItem]:
        by = aliased(AppUser)
        rows = self._db.execute(
            select(LeadFeedback, by.username)
            .outerjoin(by, by.id == LeadFeedback.created_by_user_id)
            .where(LeadFeedback.lead_id == lead_id, LeadFeedback.is_active)
            .order_by(LeadFeedback.sequence_no)
        ).all()
        return [
            LeadFeedbackItem(
                id=f.id,
                sequence_no=f.sequence_no,
                feedback_date=f.feedback_date,
                feedback_text=f.feedback_text,
                created_by=username,
                created_at=f.created_at,
                row_version=f.row_version,
            )
            for f, username in rows
        ]

    def feedback(self, lead_id: int) -> list[LeadFeedbackItem]:
        return self._feedback(self._visible(lead_id).id)

    def add_feedback(self, lead_id: int, data: LeadFeedbackIn) -> list[LeadFeedbackItem]:
        lead = self._manageable(lead_id)
        when = data.feedback_date or date.today()
        if when > date.today():
            raise err("feedbackDate", "The feedback date can't be in the future.")
        last = self._db.scalar(select(func.max(LeadFeedback.sequence_no)).where(LeadFeedback.lead_id == lead.id))
        self._db.add(
            LeadFeedback(
                lead_id=lead.id,
                sequence_no=(last or 0) + 1,
                feedback_date=when,
                feedback_text=data.feedback_text.strip(),
                created_by_user_id=self._actor.id,
            )
        )
        self._touch(lead)
        self._commit()
        return self._feedback(lead.id)

    def remove_feedback(self, lead_id: int, feedback_id: int, expected: bytes) -> None:
        """Whoever wrote the remark takes it back; so can someone who may assign leads."""
        lead = self._manageable(lead_id)
        row = self._db.scalar(
            select(LeadFeedback).where(
                LeadFeedback.id == feedback_id, LeadFeedback.lead_id == lead.id, LeadFeedback.is_active
            )
        )
        if row is None:
            raise NotFound("No such feedback on this lead.")
        check_row_version(row.row_version, expected)
        if row.created_by_user_id != self._actor.id and not self._actor.can(LEAD_ASSIGN):
            raise Forbidden("Only the person who wrote it, or a lead manager, can remove this feedback.")
        row.is_active = False
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._commit()

    # ------------------------------------------------------------------ helpers

    def _visible(self, lead_id: int) -> Lead:
        lead = self._db.scalar(select(Lead).where(Lead.id == lead_id, *visible_leads(self._actor)))
        if lead is None:
            raise NotFound("No such lead, or you may not see it.")
        return lead

    def _manageable(self, lead_id: int) -> Lead:
        require(self._actor, LEAD_MANAGE, "Changing a lead needs the lead permission.")
        return self._visible(lead_id)

    @staticmethod
    def _expect(lead: Lead, statuses: tuple[str, ...], action: str) -> None:
        if lead.status not in statuses:
            raise Conflict(f"Lead {lead.lead_no} is {lead.status.lower()}, so it can't be {action}.")

    def _trip_summary(self, lead_id: int) -> dict[str, Any]:
        count, km, last_at = self._db.execute(
            self._lead_trips(
                lead_id, func.count(), func.coalesce(func.sum(EFFECTIVE_DISTANCE_KM), 0), func.max(TrkTrip.start_at)
            )
        ).one()
        by = _full_name(Employee.first_name, Employee.last_name)
        last_by = self._db.scalar(
            self._lead_trips(lead_id, by)
            .join(Employee, Employee.id == TrkTrip.employee_id)
            .order_by(TrkTrip.start_at.desc(), TrkTrip.id.desc())
            .limit(1)
        )
        ongoing_by = self._db.scalar(
            self._lead_trips(lead_id, by, running=True)
            .join(Employee, Employee.id == TrkTrip.employee_id)
            .order_by(TrkTrip.start_at.desc())
            .limit(1)
        )
        return {
            "trip_count": count or 0,
            "trip_km": float(km or 0),
            "last_trip_at": last_at,
            "last_trip_by": last_by,
            "ongoing_trip_by": ongoing_by,
        }

    def _lead_trips(
        self, lead_id: Any, *columns: Any, running: bool = False, everyone: bool | None = None
    ) -> Select[Any]:
        """The trips of a lead's sales activities, and of the activities of the deals it became, over `columns`.

        Who is travelling now (`running`) is shown to everyone who sees the lead; the counts and kilometres follow the
        trip history: a salesperson's own trips, or everyone's for a reviewer."""
        # Correlate to the lead being asked about only: without this the deals of every lead would match.
        deals = select(Opportunity.id).where(Opportunity.lead_id == lead_id).correlate_except(Opportunity)
        statement = (
            select(*columns)
            .select_from(TrkTrip)
            .join(TrackableActivity, TrackableActivity.id == TrkTrip.trackable_activity_id)
            .join(SalesActivity, SalesActivity.id == TrackableActivity.source_id)
            .where(
                TrackableActivity.module_code == "PRE",
                TrackableActivity.source_table == "sales_activity",
                TrkTrip.is_active,
                or_(
                    SalesActivity.lead_id == lead_id,
                    SalesActivity.opportunity_id.in_(deals),
                ),
            )
        )
        if running:
            statement = statement.where(TrkTrip.status == IN_PROGRESS)
        if everyone is None:
            everyone = running or self._actor.can("trk.trip.view.team", "trk.trip.adjust")
        if not everyone:
            own = self._actor.employee_id if self._actor.employee_id is not None else -1
            statement = statement.where(TrkTrip.employee_id == own)
        return statement

    def _link_source_activity(self, lead: Lead, activity_id: int) -> None:
        """The visit this lead came out of becomes the lead's own, so its trips show in the lead's history."""
        activity = self._db.get(SalesActivity, activity_id)
        mine = (
            self._actor.employee_id is not None
            and activity is not None
            and activity.employee_id == self._actor.employee_id
        )
        if activity is None or not activity.is_active or not mine:
            raise err("sourceActivityId", "That visit was not found, or it is not yours.")
        if activity.lead_id is not None or activity.opportunity_id is not None:
            raise err("sourceActivityId", "That visit already belongs to a lead or a deal.")
        activity.lead_id = lead.id
        activity.updated_at = now()
        activity.updated_by_user_id = self._actor.id

    def _touch(self, lead: Lead) -> None:
        lead.updated_at = now()
        lead.updated_by_user_id = self._actor.id

    def _commit(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError(
                "The lead could not be saved; someone else changed it or a number clashes. Reload and try again."
            ) from error
