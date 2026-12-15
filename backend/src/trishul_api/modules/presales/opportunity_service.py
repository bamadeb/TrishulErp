"""Opportunities: a qualified deal moving through the SOP stages of its brand.

    Open --hold--> On hold --resume--> Open        Open --lose--> Lost        (Won comes with the sales order, phase 5)

A deal sits in one SOP stage. It moves to the next stage only when every mandatory task of the current stage is
done (a task that needs a document also needs the document attached to the deal); a user with the override
permission may move it on with a reason. Every move is logged with the days spent in the stage it left.
A lead becomes a deal through convert_lead(): the customer and contact are created (or reused) in the same
transaction, and the lead's open activities follow it to the deal.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, delete, func, or_, select, update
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
    Attachment,
    Branch,
    Competitor,
    Contact,
    Customer,
    Employee,
    EntityRating,
    Lead,
    LookupValue,
    MachineModel,
    Opportunity,
    OpportunityItem,
    OpportunityStageLog,
    Principal,
    SalesActivity,
    SopChecklistItem,
    SopProgress,
    SopStage,
    StatusHistory,
    TrackableActivity,
    TrkTrip,
)
from trishul_api.modules.presales.common import (
    LEAD_ASSIGN,
    OPP_MANAGE,
    OPP_STAGE_OVERRIDE,
    check_sales_team,
    err,
    lookup_id,
    now,
    require,
    visible_leads,
    visible_opportunities,
)
from trishul_api.modules.presales.opportunity_schemas import (
    AdvanceStage,
    BackStage,
    Board,
    BoardCard,
    BoardColumn,
    BoardQuery,
    ChecklistUpdate,
    ChecklistView,
    ConvertLead,
    DealItem,
    DealItemIn,
    OpportunityDetail,
    OpportunityListItem,
    OpportunityLose,
    OpportunityNote,
    OpportunityQuery,
    OpportunityUpdate,
    StageView,
    TimelineEvent,
)
from trishul_api.modules.presales.rating_service import refresh_quietly
from trishul_api.modules.presales.sop_service import items_for_stage, stages_for_brand
from trishul_api.modules.trk.constants import IN_PROGRESS
from trishul_api.modules.trk.schemas import LeadTripHistoryItem
from trishul_api.modules.trk.service import TripService

ENTITY = "pre.opportunity"
BOARD_LIMIT = 300
_SORT: SortColumns = {
    "opportunityNo": Opportunity.opportunity_no,
    "estimatedValue": Opportunity.estimated_value,
    "expectedCloseDate": Opportunity.expected_close_date,
    "createdAt": Opportunity.created_at,
    "stageEnteredAt": Opportunity.stage_entered_at,
}


def _name(first: Any, last: Any) -> Any:
    return func.trim(first + " " + func.coalesce(last, ""))


def _machines(first: str | None, lines: int | None) -> str | None:
    """The first machine of a deal, with how many more it has."""
    if first is not None and lines is not None and lines > 1:
        return f"{first} +{lines - 1} more"
    return first


def _days(since: datetime | None) -> int | None:
    if since is None:
        return None
    return max((now() - since).days, 0)


class _Row:
    """A list row with attribute access, so one shaping routine serves the paged list and the board."""

    def __init__(self, **values: Any) -> None:
        self.__dict__.update(values)

    @classmethod
    def model_validate(cls, mapping: Any) -> "_Row":
        return cls(**dict(mapping))


class OpportunityService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ list

    def _select(self) -> Select[Any]:
        owner = aliased(Employee)
        trip_employee = aliased(Employee)
        # Who is travelling for the deal now: trips of its sales activities not yet stopped.
        ongoing_by = (
            select(_name(trip_employee.first_name, trip_employee.last_name))
            .select_from(TrkTrip)
            .join(TrackableActivity, TrackableActivity.id == TrkTrip.trackable_activity_id)
            .join(SalesActivity, SalesActivity.id == TrackableActivity.source_id)
            .join(trip_employee, trip_employee.id == TrkTrip.employee_id)
            .where(
                TrackableActivity.module_code == "PRE",
                TrackableActivity.source_table == "sales_activity",
                TrkTrip.status == IN_PROGRESS,
                TrkTrip.is_active,
                SalesActivity.opportunity_id == Opportunity.id,
            )
            .order_by(TrkTrip.start_at.desc())
            .limit(1)
            .correlate(Opportunity)
            .scalar_subquery()
        )
        return (
            select(
                Opportunity.id,
                Opportunity.opportunity_no,
                Opportunity.customer_id,
                Customer.name.label("customer_name"),
                MachineModel.model_name.label("machine_model_name"),
                Opportunity.quantity,
                Opportunity.estimated_value,
                Opportunity.expected_close_date,
                _name(owner.first_name, owner.last_name).label("salesperson_name"),
                SopStage.name.label("stage_name"),
                SopStage.sequence.label("stage_sequence"),
                SopStage.expected_days.label("expected_days"),
                Opportunity.stage_entered_at,
                Opportunity.status,
                Branch.name.label("branch_name"),
                Principal.name.label("principal_name"),
                EntityRating.stars.label("stars"),
                select(func.count())
                .where(OpportunityItem.opportunity_id == Opportunity.id, OpportunityItem.is_active)
                .correlate(Opportunity)
                .scalar_subquery()
                .label("line_count"),
                ongoing_by.label("ongoing_trip_by"),
                Opportunity.row_version,
            )
            .join(Customer, Customer.id == Opportunity.customer_id)
            .join(owner, owner.id == Opportunity.salesperson_employee_id)
            .join(Branch, Branch.id == Opportunity.branch_id)
            .join(Principal, Principal.id == Opportunity.principal_id)
            .outerjoin(MachineModel, MachineModel.id == Opportunity.machine_model_id)
            .outerjoin(SopStage, SopStage.id == Opportunity.current_sop_stage_id)
            .outerjoin(
                EntityRating, (EntityRating.subject == "Opportunity") & (EntityRating.entity_id == Opportunity.id)
            )
            .where(*visible_opportunities(self._actor))
        )

    def search(self, query: OpportunityQuery) -> Page[OpportunityListItem]:
        statement = self._select()
        if query.status:
            statement = statement.where(Opportunity.status.in_(query.status))
        if query.stage_id is not None:
            statement = statement.where(Opportunity.current_sop_stage_id == query.stage_id)
        if query.salesperson_employee_id is not None:
            statement = statement.where(Opportunity.salesperson_employee_id == query.salesperson_employee_id)
        if query.customer_id is not None:
            statement = statement.where(Opportunity.customer_id == query.customer_id)
        if query.branch_id is not None:
            statement = statement.where(Opportunity.branch_id == query.branch_id)
        if query.lead_id is not None:
            statement = statement.where(Opportunity.lead_id == query.lead_id)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    Opportunity.opportunity_no.contains(term, autoescape=True),
                    Customer.name.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(statement, query.sort, _SORT, default="-createdAt", tiebreaker=Opportunity.id.desc())
        if query.overdue:
            # Ageing depends on each stage's allowance, so it is judged on the shaped rows (open deals only).
            rows = [
                _Row.model_validate(r)
                for r in self._db.execute(statement.where(Opportunity.status == "Open").limit(1000)).mappings()
            ]
            late = [i for i in (self._list_item(r) for r in rows) if i.is_overdue]
            start = (query.page - 1) * query.page_size
            return Page(
                items=late[start : start + query.page_size], total=len(late), page=query.page, page_size=query.page_size
            )
        page = paginate(self._db, statement, query, _Row)
        return Page(
            items=[self._list_item(r) for r in page.items], total=page.total, page=page.page, page_size=page.page_size
        )

    @staticmethod
    def _list_item(row: Any) -> OpportunityListItem:
        days = _days(row.stage_entered_at)
        overdue = (
            row.status == "Open" and days is not None and row.expected_days is not None and days > row.expected_days
        )
        return OpportunityListItem(
            id=row.id,
            opportunity_no=row.opportunity_no,
            customer_id=row.customer_id,
            customer_name=row.customer_name,
            machine_model_name=_machines(row.machine_model_name, row.line_count),
            quantity=row.quantity,
            estimated_value=row.estimated_value,
            expected_close_date=row.expected_close_date,
            salesperson_name=row.salesperson_name,
            stage_name=row.stage_name,
            stage_sequence=row.stage_sequence,
            days_in_stage=days,
            is_overdue=overdue,
            status=row.status,
            branch_name=row.branch_name,
            principal_name=row.principal_name,
            stars=row.stars,
            ongoing_trip_by=row.ongoing_trip_by,
            row_version=row.row_version,
        )

    # ------------------------------------------------------------------ detail

    def trips(self, opportunity_id: int) -> list[LeadTripHistoryItem]:
        """Trips made for the deal, oldest first: a salesperson sees their own, a reviewer everyone's."""
        opp = self._visible(opportunity_id)
        return TripService(self._db).trips_for_opportunity(self._actor, opp.id)

    def get(self, opportunity_id: int) -> OpportunityDetail:
        opp = self._visible(opportunity_id)
        db = self._db

        def name(model: Any, row_id: int | None, column: str) -> str | None:
            row = db.get(model, row_id) if row_id is not None else None
            return getattr(row, column) if row is not None else None

        owner = db.get(Employee, opp.salesperson_employee_id)
        contact = db.get(Contact, opp.contact_id) if opp.contact_id else None
        lead = db.get(Lead, opp.lead_id) if opp.lead_id else None
        stages, open_tasks = self._stage_views(opp)
        current = next((s for s in stages if s.state == "Current"), None)
        days = _days(opp.stage_entered_at)
        expected = current.expected_days if current else None
        reason = db.get(LookupValue, opp.lost_reason_lookup_id) if opp.lost_reason_lookup_id else None
        return OpportunityDetail(
            id=opp.id,
            opportunity_no=opp.opportunity_no,
            principal_id=opp.principal_id,
            principal_name=name(Principal, opp.principal_id, "name") or "",
            branch_id=opp.branch_id,
            branch_name=name(Branch, opp.branch_id, "name") or "",
            lead_id=opp.lead_id,
            lead_no=lead.lead_no if lead else None,
            customer_id=opp.customer_id,
            customer_name=name(Customer, opp.customer_id, "name") or "",
            contact_id=opp.contact_id,
            contact_name=contact.name if contact else None,
            contact_phone=contact.phone if contact else None,
            machine_model_id=opp.machine_model_id,
            machine_model_name=name(MachineModel, opp.machine_model_id, "model_name"),
            quantity=opp.quantity,
            items=self.items_of(opp.id),
            estimated_value=opp.estimated_value,
            probability_pct=opp.probability_pct,
            expected_close_date=opp.expected_close_date,
            salesperson_employee_id=opp.salesperson_employee_id,
            salesperson_name=f"{owner.first_name} {owner.last_name or ''}".strip() if owner else "",
            finance_mode=opp.finance_mode,
            is_exchange_offered=opp.is_exchange_offered,
            competitor_id=opp.competitor_id,
            competitor_name=name(Competitor, opp.competitor_id, "name"),
            competitor_price=opp.competitor_price,
            status=opp.status,
            lost_reason=reason.label if reason else None,
            lost_to_competitor_name=name(Competitor, opp.lost_to_competitor_id, "name"),
            won_sales_order_id=opp.won_sales_order_id,
            closed_at=opp.closed_at,
            current_stage_id=opp.current_sop_stage_id,
            current_stage_name=current.name if current else None,
            stage_entered_at=opp.stage_entered_at,
            days_in_stage=days,
            expected_days=expected,
            is_overdue=opp.status == "Open" and days is not None and expected is not None and days > expected,
            can_advance=not open_tasks,
            open_tasks=open_tasks,
            stages=stages,
            activity_count=db.scalar(
                select(func.count())
                .select_from(SalesActivity)
                .where(SalesActivity.opportunity_id == opp.id, SalesActivity.is_active)
            )
            or 0,
            created_at=opp.created_at,
            row_version=opp.row_version,
        )

    def items_of(self, opportunity_id: int) -> list[DealItem]:
        rows = self._db.execute(
            select(OpportunityItem, MachineModel.model_name)
            .join(MachineModel, MachineModel.id == OpportunityItem.machine_model_id)
            .where(OpportunityItem.opportunity_id == opportunity_id, OpportunityItem.is_active)
            .order_by(OpportunityItem.line_no)
        ).all()
        return [
            DealItem(
                id=i.id, line_no=i.line_no, machine_model_id=i.machine_model_id, machine_model_name=model_name,
                quantity=i.quantity, expected_unit_price=i.expected_unit_price, remarks=i.remarks,
            )
            for i, model_name in rows
        ]  # fmt: skip

    def _check_items(self, items: list[DealItemIn], principal_id: int | None, field: str = "items") -> int:
        """Every machine exists and they are all of one brand (the deal's, if it has one); returns that brand."""
        brands: set[int] = set()
        for item in items:
            model = self._db.get(MachineModel, item.machine_model_id)
            if model is None or not model.is_active:
                raise err(field, "Choose active machine models.")
            brands.add(model.principal_id)
        if len(brands) > 1:
            raise err(field, "A deal covers one brand. Put machines of another brand on a separate deal.")
        brand = next(iter(brands)) if brands else principal_id
        if principal_id is not None and brand != principal_id:
            raise err(field, "Choose models of the deal's brand.")
        assert brand is not None
        return brand

    def _save_items(self, opp: Opportunity, items: list[DealItemIn]) -> None:
        """Replace the machine lines. The deal keeps the first line's model and quantity in its own columns."""
        db = self._db
        db.execute(delete(OpportunityItem).where(OpportunityItem.opportunity_id == opp.id))
        for number, item in enumerate(items, start=1):
            db.add(
                OpportunityItem(
                    opportunity_id=opp.id, line_no=number, machine_model_id=item.machine_model_id,
                    quantity=item.quantity, expected_unit_price=item.expected_unit_price, remarks=item.remarks,
                    created_by_user_id=self._actor.id,
                )
            )  # fmt: skip
        first = items[0] if items else None
        opp.machine_model_id = first.machine_model_id if first else None
        opp.quantity = first.quantity if first else 1
        if opp.estimated_value is None and items and all(i.expected_unit_price is not None for i in items):
            opp.estimated_value = sum((i.quantity * i.expected_unit_price for i in items), Decimal(0))  # type: ignore[operator]

    def _stage_views(self, opp: Opportunity) -> tuple[list[StageView], list[str]]:
        stages = stages_for_brand(self._db, opp.principal_id)
        current_seq = next((s.sequence for s in stages if s.id == opp.current_sop_stage_id), None)
        progress = {
            p.sop_checklist_item_id: p
            for p in self._db.scalars(
                select(SopProgress).where(SopProgress.opportunity_id == opp.id, SopProgress.is_active)
            )
        }
        users = dict(self._db.execute(select(AppUser.id, AppUser.username)).all()) if progress else {}
        views: list[StageView] = []
        open_tasks: list[str] = []
        for stage in stages:
            if current_seq is None or stage.sequence > current_seq:
                state = "Upcoming"
            elif stage.sequence == current_seq:
                state = "Current"
            else:
                state = "Done"
            items: list[ChecklistView] = []
            for item in items_for_stage(self._db, stage.id):
                p = progress.get(item.id)
                done = bool(p and p.is_done)
                items.append(
                    ChecklistView(
                        item_id=item.id,
                        item_text=item.item_text,
                        is_mandatory=item.is_mandatory,
                        requires_attachment=item.requires_attachment,
                        is_done=done,
                        done_at=p.done_at if p and done else None,
                        done_by=users.get(p.done_by_user_id) if p and done and p.done_by_user_id else None,
                        remarks=p.remarks if p else None,
                        attachment_id=p.attachment_id if p else None,
                    )
                )
                satisfied = done and (not item.requires_attachment or bool(p and p.attachment_id))
                if state == "Current" and item.is_mandatory and not satisfied:
                    open_tasks.append(item.item_text)
            views.append(
                StageView(
                    id=stage.id,
                    code=stage.code,
                    name=stage.name,
                    sequence=stage.sequence,
                    expected_days=stage.expected_days,
                    state=state,
                    items=items,
                )
            )
        return views, open_tasks

    def sop_gaps(self, opp: Opportunity) -> list[str]:
        """What stands between the deal and a won order: not at the last stage, or tasks still open there."""
        stages = stages_for_brand(self._db, opp.principal_id)
        if not stages:
            return []
        gaps: list[str] = []
        if opp.current_sop_stage_id != stages[-1].id:
            gaps.append(f"the deal is not at the last stage ({stages[-1].name})")
        _, open_tasks = self._stage_views(opp)
        if open_tasks:
            gaps.append("tasks still open: " + "; ".join(open_tasks[:5]) + ("..." if len(open_tasks) > 5 else ""))
        return gaps

    def timeline(self, opportunity_id: int) -> list[TimelineEvent]:
        opp = self._visible(opportunity_id)
        events: list[TimelineEvent] = []
        to_stage, from_stage, user = aliased(SopStage), aliased(SopStage), aliased(AppUser)
        for log, to_name, from_name, who in self._db.execute(
            select(OpportunityStageLog, to_stage.name, from_stage.name, user.username)
            .join(to_stage, to_stage.id == OpportunityStageLog.to_stage_id)
            .outerjoin(from_stage, from_stage.id == OpportunityStageLog.from_stage_id)
            .outerjoin(user, user.id == OpportunityStageLog.changed_by_user_id)
            .where(OpportunityStageLog.opportunity_id == opp.id)
        ):
            title = f"Moved to {to_name}" if from_name else f"Started at {to_name}"
            detail = log.remarks
            if from_name and log.days_in_previous_stage is not None:
                detail = f"{log.days_in_previous_stage} day(s) in {from_name}" + (
                    f" - {log.remarks}" if log.remarks else ""
                )
            events.append(TimelineEvent(at=log.changed_at, kind="Stage", title=title, detail=detail, by=who))
        for history, who in self._db.execute(
            select(StatusHistory, user.username)
            .outerjoin(user, user.id == StatusHistory.changed_by_user_id)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == opp.id)
        ):
            events.append(
                TimelineEvent(
                    at=history.changed_at, kind="Status", title=f"Status: {history.to_status}",
                    detail=history.remarks, by=who,
                )
            )  # fmt: skip
        owner = aliased(Employee)
        for activity, who_name in self._db.execute(
            select(SalesActivity, _name(owner.first_name, owner.last_name))
            .join(owner, owner.id == SalesActivity.employee_id)
            .where(SalesActivity.opportunity_id == opp.id, SalesActivity.is_active)
        ):
            at = activity.ended_at or activity.started_at or activity.planned_at or activity.created_at
            state = "done" if activity.ended_at else "planned"
            events.append(
                TimelineEvent(
                    at=at, kind="Activity", title=f"{activity.activity_type} {state}",
                    detail=activity.notes, by=who_name,
                )
            )  # fmt: skip
        for progress, item_text, who in self._db.execute(
            select(SopProgress, SopChecklistItem.item_text, user.username)
            .join(SopChecklistItem, SopChecklistItem.id == SopProgress.sop_checklist_item_id)
            .outerjoin(user, user.id == SopProgress.done_by_user_id)
            .where(SopProgress.opportunity_id == opp.id, SopProgress.is_done, SopProgress.done_at.is_not(None))
        ):
            events.append(
                TimelineEvent(
                    at=progress.done_at, kind="Task", title=f"Done: {item_text}", detail=progress.remarks, by=who
                )
            )
        return sorted(events, key=lambda e: e.at, reverse=True)

    # ------------------------------------------------------------------ board

    def board(self, query: BoardQuery) -> Board:
        statement = self._select().where(Opportunity.status.in_(("Open", "On hold")))
        if query.principal_id is not None:
            statement = statement.where(Opportunity.principal_id == query.principal_id)
        if query.branch_id is not None:
            statement = statement.where(Opportunity.branch_id == query.branch_id)
        if query.salesperson_employee_id is not None:
            statement = statement.where(Opportunity.salesperson_employee_id == query.salesperson_employee_id)
        statement = statement.order_by(Opportunity.stage_entered_at).limit(BOARD_LIMIT + 1)
        rows = [_Row.model_validate(r) for r in self._db.execute(statement).mappings()]
        truncated = len(rows) > BOARD_LIMIT
        rows = rows[:BOARD_LIMIT]
        columns: dict[int, BoardColumn] = {
            s.sequence: BoardColumn(
                sequence=s.sequence, name=s.name, expected_days=s.expected_days, count=0, value=Decimal(0), cards=[]
            )
            for s in stages_for_brand(self._db, None)
        }
        on_hold = 0
        for row in rows:
            if row.status == "On hold":
                on_hold += 1
                continue
            item = self._list_item(row)
            sequence = row.stage_sequence or 0
            column = columns.setdefault(
                sequence,
                BoardColumn(
                    sequence=sequence, name=row.stage_name or "No stage", expected_days=row.expected_days,
                    count=0, value=Decimal(0), cards=[],
                ),
            )  # fmt: skip
            column.count += 1
            column.value += row.estimated_value or Decimal(0)
            column.cards.append(
                BoardCard(
                    id=item.id, opportunity_no=item.opportunity_no, customer_name=item.customer_name,
                    machine_model_name=item.machine_model_name, quantity=item.quantity,
                    estimated_value=item.estimated_value, salesperson_name=item.salesperson_name,
                    days_in_stage=item.days_in_stage or 0, is_overdue=item.is_overdue,
                )
            )  # fmt: skip
        for column in columns.values():
            column.cards.sort(key=lambda c: c.days_in_stage, reverse=True)
        return Board(columns=[columns[k] for k in sorted(columns)], on_hold=on_hold, truncated=truncated)

    # ------------------------------------------------------------------ change

    def update(self, opportunity_id: int, expected: bytes, data: OpportunityUpdate) -> OpportunityDetail:
        opp = self._manageable(opportunity_id)
        check_row_version(opp.row_version, expected)
        self._expect(opp, ("Open", "On hold"), "changed")
        db = self._db
        if data.contact_id is not None:
            contact = db.get(Contact, data.contact_id)
            if contact is None or contact.customer_id != opp.customer_id:
                raise err("contactId", "Choose a contact of this customer.")
        lines = data.items
        if lines is None and data.machine_model_id is not None:
            lines = [DealItemIn(machine_model_id=data.machine_model_id, quantity=data.quantity)]
            if len(self.items_of(opp.id)) > 1:
                lines = None  # a deal with several machines is changed through its lines only
        if lines is not None:
            self._check_items(lines, opp.principal_id)
        if data.competitor_id is not None and db.get(Competitor, data.competitor_id) is None:
            raise err("competitorId", "That competitor does not exist.")
        if data.salesperson_employee_id not in (None, opp.salesperson_employee_id):
            self._check_owner(data.salesperson_employee_id, opp.branch_id)
            opp.salesperson_employee_id = data.salesperson_employee_id  # type: ignore[assignment]
        opp.contact_id = data.contact_id
        opp.estimated_value, opp.probability_pct = data.estimated_value, data.probability_pct
        opp.expected_close_date, opp.finance_mode = data.expected_close_date, data.finance_mode
        opp.is_exchange_offered = data.is_exchange_offered
        opp.competitor_id, opp.competitor_price = data.competitor_id, data.competitor_price
        if lines is not None:
            self._save_items(opp, lines)
        self._touch(opp)
        self._commit()
        refresh_quietly(self._db, "Opportunity", opp.id)
        return self.get(opp.id)

    def advance(self, opportunity_id: int, data: AdvanceStage) -> OpportunityDetail:
        opp = self._manageable(opportunity_id)
        self._expect(opp, ("Open",), "moved to the next stage")
        stages = stages_for_brand(self._db, opp.principal_id)
        index = next((i for i, s in enumerate(stages) if s.id == opp.current_sop_stage_id), None)
        if index is None:
            raise Conflict("This deal is not on a stage of the current SOP. Ask an administrator to check the SOP.")
        if index == len(stages) - 1:
            raise Conflict("This is the last stage. The deal is won when its sales order is created.")
        _, open_tasks = self._stage_views(opp)
        remarks = data.remarks
        if open_tasks:
            if not data.override:
                shown = "; ".join(open_tasks[:5]) + ("..." if len(open_tasks) > 5 else "")
                raise Conflict(f"Finish the mandatory tasks of this stage first: {shown}.")
            if not self._actor.can(OPP_STAGE_OVERRIDE):
                raise Forbidden("Moving on with open tasks needs the stage override permission.")
            if not data.remarks:
                raise err("remarks", "Say why the open tasks are skipped.")
            remarks = f"Override: {data.remarks}"
        self._move_stage(opp, stages[index + 1], remarks)
        self._touch(opp)
        self._commit()
        refresh_quietly(self._db, "Opportunity", opp.id)
        return self.get(opp.id)

    def back(self, opportunity_id: int, data: BackStage) -> OpportunityDetail:
        opp = self._manageable(opportunity_id)
        self._expect(opp, ("Open",), "moved back a stage")
        stages = stages_for_brand(self._db, opp.principal_id)
        index = next((i for i, s in enumerate(stages) if s.id == opp.current_sop_stage_id), None)
        if index is None or index == 0:
            raise Conflict("This deal is already at the first stage.")
        self._move_stage(opp, stages[index - 1], f"Moved back: {data.remarks}")
        self._touch(opp)
        self._commit()
        refresh_quietly(self._db, "Opportunity", opp.id)
        return self.get(opp.id)

    def hold(self, opportunity_id: int, data: OpportunityNote) -> OpportunityDetail:
        opp = self._manageable(opportunity_id)
        self._expect(opp, ("Open",), "put on hold")
        return self._set_status(opp, "On hold", data.note)

    def resume(self, opportunity_id: int, data: OpportunityNote) -> OpportunityDetail:
        opp = self._manageable(opportunity_id)
        self._expect(opp, ("On hold",), "resumed")
        return self._set_status(opp, "Open", data.note)

    def lose(self, opportunity_id: int, data: OpportunityLose) -> OpportunityDetail:
        opp = self._manageable(opportunity_id)
        self._expect(opp, ("Open", "On hold"), "marked as lost")
        opp.lost_reason_lookup_id = lookup_id(self._db, "LOST_REASON", data.reason_lookup_id, "reasonLookupId")
        if data.lost_to_competitor_id is not None:
            if self._db.get(Competitor, data.lost_to_competitor_id) is None:
                raise err("lostToCompetitorId", "That competitor does not exist.")
            opp.lost_to_competitor_id = data.lost_to_competitor_id
        opp.closed_at = now()
        return self._set_status(opp, "Lost", data.note)

    def _set_status(self, opp: Opportunity, status: str, note: str | None) -> OpportunityDetail:
        previous = opp.status
        opp.status = status  # type: ignore[assignment]
        self._db.add(
            StatusHistory(
                entity_type=ENTITY, entity_id=opp.id, from_status=previous, to_status=status,
                changed_by_user_id=self._actor.id, changed_at=now(), remarks=note,
            )
        )  # fmt: skip
        self._touch(opp)
        self._commit()
        refresh_quietly(self._db, "Opportunity", opp.id)
        return self.get(opp.id)

    # ------------------------------------------------------------------ checklist

    def set_task(self, opportunity_id: int, item_id: int, data: ChecklistUpdate) -> OpportunityDetail:
        opp = self._manageable(opportunity_id)
        self._expect(opp, ("Open",), "changed")
        db = self._db
        stages = stages_for_brand(db, opp.principal_id)
        current = next((s for s in stages if s.id == opp.current_sop_stage_id), None)
        item = db.get(SopChecklistItem, item_id)
        stage = next((s for s in stages if item is not None and s.id == item.sop_stage_id), None)
        if item is None or stage is None or not item.is_active:
            raise NotFound("That task is not part of this deal's SOP.")
        if current is None or stage.sequence > current.sequence:
            raise Conflict("That task belongs to a later stage. Finish the stages in order.")
        if data.attachment_id is not None:
            attachment = db.get(Attachment, data.attachment_id)
            if attachment is None or attachment.entity_type != ENTITY or attachment.entity_id != opp.id:
                raise err("attachmentId", "Attach the document to this deal first (Documents), then choose it here.")
        progress = db.scalar(
            select(SopProgress).where(
                SopProgress.opportunity_id == opp.id, SopProgress.sop_checklist_item_id == item.id
            )
        )
        if (
            data.is_done
            and item.requires_attachment
            and data.attachment_id is None
            and (progress is None or progress.attachment_id is None)
        ):
            raise err("attachmentId", "This task needs a document. Attach it to the deal and choose it here.")
        if progress is None:
            progress = SopProgress(
                opportunity_id=opp.id, sop_checklist_item_id=item.id, created_by_user_id=self._actor.id
            )
            db.add(progress)
        else:
            progress.updated_at, progress.updated_by_user_id = now(), self._actor.id
        progress.is_done = data.is_done
        progress.done_at = now() if data.is_done else None
        progress.done_by_user_id = self._actor.id if data.is_done else None
        progress.remarks = data.remarks
        if data.attachment_id is not None:
            progress.attachment_id = data.attachment_id
        self._commit()
        refresh_quietly(self._db, "Opportunity", opp.id)
        return self.get(opp.id)

    # ------------------------------------------------------------------ lead -> opportunity

    def convert_lead(self, lead_id: int, data: ConvertLead) -> OpportunityDetail:
        require(self._actor, OPP_MANAGE, "Turning a lead into a deal needs the opportunity permission.")
        db = self._db
        lead = db.scalar(select(Lead).where(Lead.id == lead_id, *visible_leads(self._actor)))
        if lead is None:
            raise NotFound("No such lead, or you may not see it.")
        if lead.status not in ("Qualified", "Converted"):
            raise Conflict(f"Lead {lead.lead_no} is {lead.status.lower()}; only a qualified lead can become a deal.")
        again = lead.status == "Converted"  # one lead, another requirement: a further deal for the same customer
        if again and lead.converted_customer_id is None:
            raise Conflict(f"Lead {lead.lead_no} has no customer to add a deal to.")
        if data.items:
            items = data.items
            principal_id = self._check_items(items, None)
        elif lead.principal_id is None or lead.interested_model_id is None:
            raise Conflict("Set the brand and machine model on the lead, or choose the machines, before converting it.")
        else:
            items = [DealItemIn(machine_model_id=lead.interested_model_id, quantity=lead.quantity or 1)]
            principal_id = lead.principal_id
        branch = db.get(Branch, lead.branch_id)
        assert branch is not None
        stages = stages_for_brand(db, principal_id)
        if not stages:
            raise Conflict("No SOP stages are set up. Ask an administrator to add them under Pre-sales lists.")
        owner_id = data.salesperson_employee_id or lead.assigned_to_employee_id or self._actor.employee_id
        if owner_id is None:
            raise err("salespersonEmployeeId", "Choose the salesperson who owns the deal.")
        if owner_id not in (self._actor.employee_id, lead.assigned_to_employee_id):
            self._check_owner(owner_id, lead.branch_id)

        if again:
            customer = db.get(Customer, lead.converted_customer_id)
            if customer is None or not customer.is_active:
                raise Conflict("The customer of this lead is no longer active.")
        else:
            customer = self._customer_for(lead, branch, data)
        contact = self._contact_for(lead, customer)
        first = stages[0]
        stamp = now()
        opp = Opportunity(
            opportunity_no=next_document_no(
                db, company_id=branch.company_id, document_type="OPPORTUNITY", branch_id=branch.id
            ),
            principal_id=principal_id,
            branch_id=lead.branch_id,
            lead_id=lead.id,
            customer_id=customer.id,
            contact_id=contact.id,
            quantity=1,
            estimated_value=data.estimated_value,
            expected_close_date=data.expected_close_date or lead.expected_purchase_month,
            salesperson_employee_id=owner_id,
            current_sop_stage_id=first.id,
            stage_entered_at=stamp,
            finance_mode=data.finance_mode,
            status="Open",
            created_by_user_id=self._actor.id,
        )
        db.add(opp)
        db.flush()
        self._save_items(opp, items)
        db.add(
            OpportunityStageLog(
                opportunity_id=opp.id, from_stage_id=None, to_stage_id=first.id, changed_at=stamp,
                changed_by_user_id=self._actor.id, remarks=data.remarks or f"Converted from lead {lead.lead_no}",
            )
        )  # fmt: skip
        db.add(
            StatusHistory(
                entity_type=ENTITY, entity_id=opp.id, from_status=None, to_status="Open",
                changed_by_user_id=self._actor.id, changed_at=stamp, remarks=f"From lead {lead.lead_no}",
            )
        )  # fmt: skip
        lead.status = "Converted"
        lead.converted_customer_id = customer.id
        lead.updated_at, lead.updated_by_user_id = stamp, self._actor.id
        db.add(
            StatusHistory(
                entity_type="pre.lead", entity_id=lead.id, from_status=lead.status if again else "Qualified",
                to_status="Converted", changed_by_user_id=self._actor.id, changed_at=stamp,
                remarks=f"{'Another deal' if again else 'Deal'} {opp.opportunity_no}",
            )
        )  # fmt: skip
        if not again:
            # What was planned for the lead is now planned for the deal.
            db.execute(
                update(SalesActivity)
                .where(
                    SalesActivity.lead_id == lead.id,
                    SalesActivity.opportunity_id.is_(None),
                    SalesActivity.ended_at.is_(None),
                )
                .values(opportunity_id=opp.id, customer_id=customer.id)
            )
        self._commit()
        refresh_quietly(self._db, "Opportunity", opp.id)
        return self.get(opp.id)

    def _customer_for(self, lead: Lead, branch: Branch, data: ConvertLead) -> Customer:
        db = self._db
        # A lead captured for an existing customer is converted for that customer.
        existing_id = data.existing_customer_id or lead.customer_id
        if existing_id is not None:
            customer = db.get(Customer, existing_id)
            if customer is None or not customer.is_active:
                raise err("existingCustomerId", "Choose an active customer.")
            return customer
        gstin = data.gstin.upper() if data.gstin else None
        if not data.allow_duplicate_customer:
            conditions = [Customer.primary_phone == lead.phone, Customer.alternate_phone == lead.phone]
            if gstin:
                conditions.append(Customer.gstin == gstin)
            clash = db.scalar(select(Customer.name).where(or_(*conditions)))
            if clash is not None:
                raise Conflict(
                    f"Customer {clash} already has this phone number or GSTIN. "
                    "Choose that customer, or confirm to create another."
                )
        customer = Customer(
            company_id=branch.company_id,
            code=self._next_customer_code(),
            name=lead.company_name or lead.prospect_name,
            customer_type=data.customer_type or ("Company" if lead.company_name else "Individual"),
            gst_registration_type="Registered" if gstin else "Unregistered",
            gstin=gstin,
            primary_phone=lead.phone,
            alternate_phone=lead.alternate_phone,
            email=lead.email,
            billing_address=data.billing_address,
            is_asc_customer=False,
            opening_balance=Decimal(0),
            created_by_user_id=self._actor.id,
        )
        db.add(customer)
        db.flush()
        return customer

    def _next_customer_code(self) -> str:
        highest = 0
        for code in self._db.scalars(select(Customer.code).where(Customer.code.like("CUST%"))):
            suffix = code[4:]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        return f"CUST{highest + 1:04d}"

    def _contact_for(self, lead: Lead, customer: Customer) -> Contact:
        db = self._db
        existing = db.scalar(
            select(Contact).where(Contact.customer_id == customer.id, Contact.phone == lead.phone, Contact.is_active)
        )
        if existing is not None:
            return existing
        has_primary = db.scalar(
            select(Contact.id).where(Contact.customer_id == customer.id, Contact.is_primary, Contact.is_active)
        )
        contact = Contact(
            customer_id=customer.id,
            name=lead.prospect_name,
            phone=lead.phone,
            alternate_phone=lead.alternate_phone,
            email=lead.email,
            is_primary=has_primary is None,
            created_by_user_id=self._actor.id,
        )
        db.add(contact)
        db.flush()
        return contact

    # ------------------------------------------------------------------ helpers

    def _move_stage(self, opp: Opportunity, to_stage: SopStage, remarks: str | None) -> None:
        stamp = now()
        days = (stamp - opp.stage_entered_at).days if opp.stage_entered_at else None
        self._db.add(
            OpportunityStageLog(
                opportunity_id=opp.id,
                from_stage_id=opp.current_sop_stage_id,
                to_stage_id=to_stage.id,
                changed_at=stamp,
                changed_by_user_id=self._actor.id,
                days_in_previous_stage=min(days, 32000) if days is not None else None,
                remarks=remarks,
            )
        )
        opp.current_sop_stage_id = to_stage.id
        opp.stage_entered_at = stamp

    def _check_owner(self, employee_id: int, branch_id: int) -> None:
        if not self._actor.can(LEAD_ASSIGN):
            raise Forbidden("Giving a deal to someone else needs the lead assign permission.")
        employee = self._db.get(Employee, employee_id)
        if employee is None or not employee.is_active:
            raise err("salespersonEmployeeId", "That employee is not active.")
        if employee.branch_id is not None and not self._actor.can_use_branch(employee.branch_id):
            raise err("salespersonEmployeeId", "That employee is in a branch you can't use.")
        check_sales_team(self._db, employee_id, "salespersonEmployeeId")

    def _visible(self, opportunity_id: int) -> Opportunity:
        opp = self._db.scalar(
            select(Opportunity).where(Opportunity.id == opportunity_id, *visible_opportunities(self._actor))
        )
        if opp is None:
            raise NotFound("No such deal, or you may not see it.")
        return opp

    def _manageable(self, opportunity_id: int) -> Opportunity:
        require(self._actor, OPP_MANAGE, "Changing a deal needs the opportunity permission.")
        return self._visible(opportunity_id)

    @staticmethod
    def _expect(opp: Opportunity, statuses: tuple[str, ...], action: str) -> None:
        if opp.status not in statuses:
            raise Conflict(f"Deal {opp.opportunity_no} is {opp.status.lower()}, so it can't be {action}.")

    def _touch(self, opp: Opportunity) -> None:
        opp.updated_at, opp.updated_by_user_id = now(), self._actor.id

    def _commit(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError(
                "The deal could not be saved; someone else changed it or a number clashes. Reload and try again."
            ) from error
