"""Stock issues and defective returns.

Stock issue (inv.stock_issue): parts handed from a warehouse location to an engineer, for a service call, or for
internal use / samples. Saving it posts the stock out at once (ISSUE_SERVICE / ISSUE_INTERNAL), oldest GRN batch
first unless a rack, batch or serial numbers are named, using the call's reservations first.

    Issued -> Dispatched (mode, courier, docket) -> Delivered (site, received by)
    Issued / Dispatched -> Cancelled: the same batches (and serial numbers) go back where they came from
                           (ISSUE_RETURN).

Part requests the lines supply follow along: Issued, Dispatched, Delivered to site (back to Approved on cancel).

Defective return (inv.defective_return): a faulty part received back from the field. It is not saleable stock,
so it does not enter the stock ledger; it waits (Pending) until someone decides: Return to OEM, Scrap or Repair.
A returned serial number shows Returned (Scrapped once scrapped).
"""

from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.common.paging import order_by_sort, paginate
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Bin,
    Branch,
    Customer,
    CustomerSite,
    DefectiveReturn,
    Employee,
    Item,
    Location,
    SerialBatch,
    ServiceCall,
    ServicePartRequest,
    StockIssue,
    StockIssueLine,
    StockLot,
    StockMove,
    StockReservation,
    Uom,
)
from trishul_api.modules.acc.stock_posting import post_stock, reverse_stock
from trishul_api.modules.inv.common import (
    ZERO,
    branch_document_no,
    company_of_branch,
    now,
    rack_of,
    stock_item,
    stock_location,
    today,
    visible_location,
)
from trishul_api.modules.inv.issue_schemas import (
    DefectiveCreate,
    DefectiveDecision,
    DefectiveOut,
    DefectiveQuery,
    IssueCancel,
    IssueContext,
    IssueCreate,
    IssueDeliver,
    IssueDetail,
    IssueDispatch,
    IssueEngineer,
    IssueLineOut,
    IssueListItem,
    IssuePartRequest,
    IssueQuery,
    IssueSite,
)
from trishul_api.modules.inv.ledger import Source, StockLedger
from trishul_api.modules.inv.reservations import Owner
from trishul_api.modules.service.access import FINISHED_STATUSES
from trishul_api.modules.service.assignment import assignees

DOCUMENT = "STOCK_ISSUE"
_COST = Decimal("0.0001")
#: Part requests an issue may supply.
SUPPLIABLE = ("Requested", "Under review", "Quoted", "Customer approved", "Approved", "Reserved", "Ordered")


def _err(field: str, message: str) -> ApiError:
    return ApiError(message, errors={field: [message]})


def _name(first: Any, last: Any) -> str | None:
    text = f"{first or ''} {last or ''}".strip()
    return text or None


class IssueService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ================================================================ stock issues

    def create(self, data: IssueCreate) -> IssueDetail:
        location = stock_location(self._db, self._actor, data.from_location_id, "fromLocationId")
        issue_date = data.issue_date or today()
        if issue_date > today():
            raise _err("issueDate", "The date can't be in the future.")
        call: ServiceCall | None = None
        if data.service_call_id is not None:
            call = self._db.get(ServiceCall, data.service_call_id)
            if call is None:
                raise _err("serviceCallId", "Choose a service call from the list.")
            if call.current_status in FINISHED_STATUSES:
                raise _err("serviceCallId", f"Call {call.call_no} is {call.current_status.lower()}.")
        if data.issued_to_employee_id is not None and self._db.get(Employee, data.issued_to_employee_id) is None:
            raise _err("issuedToEmployeeId", "Choose an engineer from the list.")

        prepared = []
        for index, line in enumerate(data.lines):
            field = f"lines[{index}]"
            item = stock_item(self._db, self._actor, line.item_id, f"{field}.itemId")
            if call is not None and item.principal_id is not None and item.principal_id != call.principal_id:
                raise _err(f"{field}.itemId", f"{item.item_code} is of another brand than call {call.call_no}.")
            bin_id = rack_of(self._db, location, line.bin_id, f"{field}.binId")
            if line.stock_lot_id is not None:
                lot = self._db.get(StockLot, line.stock_lot_id)
                if lot is None or lot.item_id != item.id:
                    raise _err(f"{field}.stockLotId", f"That batch is not a batch of {item.item_code}.")
            request = None
            if line.service_part_request_id is not None:
                request = self._db.get(ServicePartRequest, line.service_part_request_id)
                if request is None or call is None or request.service_call_id != call.id:
                    raise _err(f"{field}.servicePartRequestId", "That part request is not on this call.")
                if request.item_id != item.id:
                    raise _err(f"{field}.servicePartRequestId", "That part request is for another item.")
                if request.status not in SUPPLIABLE:
                    raise _err(f"{field}.servicePartRequestId", f"That part request is {request.status.lower()}.")
            prepared.append((line, item, bin_id, request))

        company_id = company_of_branch(self._db, location.branch_id)
        at = now()
        issue = StockIssue(
            issue_no=branch_document_no(
                self._db,
                company_id=company_id,
                branch_id=location.branch_id,
                document_type=DOCUMENT,
                part="/SI/",
                user_id=self._actor.id,
            ),
            branch_id=location.branch_id,
            issue_date=issue_date,
            issue_type=data.issue_type,
            principal_id=call.principal_id if call else None,
            service_call_id=call.id if call else None,
            issued_to_employee_id=data.issued_to_employee_id,
            from_location_id=location.id,
            status="Issued",
            remarks=data.remarks,
            created_at=at,
            created_by_user_id=self._actor.id,
        )
        self._db.add(issue)
        self._db.flush()
        ledger = StockLedger(self._db, company_id=company_id, user_id=self._actor.id, at=at)
        movement = "ISSUE_SERVICE" if data.issue_type == "Service" else "ISSUE_INTERNAL"
        owner = Owner(service_call_id=call.id) if call else None
        for line, item, bin_id, request in prepared:
            row = StockIssueLine(
                stock_issue_id=issue.id,
                item_id=item.id,
                quantity=line.quantity,
                bin_id=bin_id,
                stock_lot_id=line.stock_lot_id,
                service_part_request_id=request.id if request else None,
                remarks=line.remarks,
                created_at=at,
                created_by_user_id=self._actor.id,
            )
            self._db.add(row)
            self._db.flush()
            taken = ledger.take(
                item=item,
                location_id=location.id,
                bin_id=bin_id,
                quantity=line.quantity,
                movement=movement,
                source=Source(DOCUMENT, issue.id, issue.issue_no, row.id),
                lot_id=line.stock_lot_id,
                location_label=location.name,
                serial_ids=line.serial_ids or None,
                owner=owner,
            )
            value = sum((t.quantity * t.lot.unit_cost for t in taken), ZERO)
            row.unit_cost = (value / line.quantity).quantize(_COST)
            serial_ids = [i for t in taken for i in t.serial_ids]
            if len(serial_ids) == 1:
                row.serial_batch_id = serial_ids[0]
            if request is not None:
                self._request_status(request, "Issued", at)
        post_stock(self._db, company_id=company_id, document_type=DOCUMENT, document_id=issue.id,
                   journal_date=issue.issue_date, reference=issue.issue_no, user_id=self._actor.id)  # fmt: skip
        self._commit()
        return self.get(issue.id)

    def dispatch(self, issue_id: int, data: IssueDispatch) -> IssueDetail:
        issue = self._visible(issue_id)
        if issue.status != "Issued":
            raise Conflict(f"Issue {issue.issue_no} is {issue.status.lower()}.")
        at = now()
        issue.status = "Dispatched"
        issue.dispatch_mode = data.dispatch_mode
        issue.courier_name = data.courier_name
        issue.docket_no = data.docket_no
        issue.dispatched_at = at
        self._requests_to(issue, "Dispatched", at)
        self._touch(issue, at)
        return self.get(issue.id)

    def deliver(self, issue_id: int, data: IssueDeliver) -> IssueDetail:
        issue = self._visible(issue_id)
        if issue.status not in ("Issued", "Dispatched"):
            raise Conflict(f"Issue {issue.issue_no} is {issue.status.lower()}.")
        at = now()
        if data.delivered_to_site_id is not None:
            site = self._db.get(CustomerSite, data.delivered_to_site_id)
            call = self._db.get(ServiceCall, issue.service_call_id) if issue.service_call_id else None
            if site is None or (call is not None and site.customer_id != call.customer_id):
                raise _err("deliveredToSiteId", "Choose one of the customer's sites.")
        issue.status = "Delivered"
        issue.delivered_to_site_id = data.delivered_to_site_id
        issue.received_by_name = data.received_by_name
        issue.delivered_at = data.delivered_at.replace(tzinfo=None) if data.delivered_at else at
        if issue.dispatched_at is None:
            issue.dispatched_at = issue.delivered_at
        self._requests_to(issue, "Delivered to site", at)
        self._touch(issue, at)
        return self.get(issue.id)

    def cancel(self, issue_id: int, data: IssueCancel) -> IssueDetail:
        issue = self._visible(issue_id)
        if issue.status not in ("Issued", "Dispatched"):
            raise Conflict(f"Issue {issue.issue_no} is {issue.status.lower()}; it can't be cancelled.")
        at = now()
        location = self._db.get(Location, issue.from_location_id)
        assert location is not None
        ledger = StockLedger(
            self._db, company_id=company_of_branch(self._db, location.branch_id), user_id=self._actor.id, at=at
        )
        for move in self._db.scalars(
            select(StockMove)
            .where(
                StockMove.source_document_type == DOCUMENT,
                StockMove.source_document_id == issue.id,
                StockMove.quantity < 0,
            )
            .order_by(StockMove.id)
        ).all():
            lot = self._db.get(StockLot, move.stock_lot_id)
            assert lot is not None
            ledger.put(
                lot, move.location_id, move.bin_id, -move.quantity, "ISSUE_RETURN",
                Source(f"{DOCUMENT}_CANCEL", issue.id, issue.issue_no, move.source_line_id),
                [move.serial_batch_id] if move.serial_batch_id is not None else [],
            )  # fmt: skip
        reverse_stock(self._db, company_id=company_of_branch(self._db, location.branch_id), document_type=DOCUMENT,
                      document_id=issue.id, on=at.date(), user_id=self._actor.id)  # fmt: skip
        issue.status = "Cancelled"
        issue.cancelled_at = at
        issue.cancelled_by_user_id = self._actor.id
        issue.cancel_reason = data.reason
        self._requests_to(issue, "Approved", at)
        self._touch(issue, at)
        return self.get(issue.id)

    def search(self, query: IssueQuery) -> Page[IssueListItem]:
        statement = self._select()
        if query.status is not None:
            statement = statement.where(StockIssue.status == query.status)
        if query.issue_type is not None:
            statement = statement.where(StockIssue.issue_type == query.issue_type)
        if query.location_id is not None:
            statement = statement.where(StockIssue.from_location_id == query.location_id)
        if query.service_call_id is not None:
            statement = statement.where(StockIssue.service_call_id == query.service_call_id)
        if query.from_date is not None:
            statement = statement.where(StockIssue.issue_date >= query.from_date)
        if query.to_date is not None:
            statement = statement.where(StockIssue.issue_date <= query.to_date)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    StockIssue.issue_no.contains(term, autoescape=True),
                    ServiceCall.call_no.contains(term, autoescape=True),
                    Customer.name.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {"issueDate": StockIssue.issue_date, "issueNo": StockIssue.issue_no},
            default="-issueDate",
            tiebreaker=StockIssue.id.desc(),
        )
        return paginate(self._db, statement, query, IssueListItem)

    def get(self, issue_id: int) -> IssueDetail:
        creator = aliased(AppUser)
        header = (
            self._db.execute(
                self._select()
                .add_columns(
                    StockIssue.issued_to_employee_id,
                    StockIssue.remarks,
                    StockIssue.dispatch_mode,
                    StockIssue.courier_name,
                    StockIssue.docket_no,
                    StockIssue.dispatched_at,
                    StockIssue.delivered_at,
                    StockIssue.delivered_to_site_id,
                    CustomerSite.site_name.label("delivered_to_site_name"),
                    StockIssue.received_by_name,
                    StockIssue.cancelled_at,
                    StockIssue.cancel_reason,
                    creator.username.label("created_by"),
                )
                .outerjoin(CustomerSite, CustomerSite.id == StockIssue.delivered_to_site_id)
                .outerjoin(creator, creator.id == StockIssue.created_by_user_id)
                .where(StockIssue.id == issue_id)
            )
            .mappings()
            .first()
        )
        if header is None:
            raise NotFound("Stock issue not found.")
        serials: dict[int, list[str]] = {}
        for line_id, number in self._db.execute(
            select(StockMove.source_line_id, SerialBatch.serial_or_batch_no)
            .join(SerialBatch, SerialBatch.id == StockMove.serial_batch_id)
            .where(
                StockMove.source_document_type == DOCUMENT,
                StockMove.source_document_id == issue_id,
                StockMove.quantity < 0,
            )
            .order_by(StockMove.id)
        ):
            serials.setdefault(line_id, []).append(number)
        lines = [
            IssueLineOut.model_validate({**row, "serial_numbers": serials.get(row["id"], [])})
            for row in self._db.execute(
                select(
                    StockIssueLine.id,
                    StockIssueLine.item_id,
                    Item.item_code,
                    Item.description.label("item_description"),
                    Uom.code.label("uom_code"),
                    StockIssueLine.quantity,
                    StockIssueLine.unit_cost,
                    Bin.code.label("bin_code"),
                    StockIssueLine.service_part_request_id,
                    StockIssueLine.remarks,
                )
                .join(Item, Item.id == StockIssueLine.item_id)
                .join(Uom, Uom.id == Item.uom_id)
                .outerjoin(Bin, Bin.id == StockIssueLine.bin_id)
                .where(StockIssueLine.stock_issue_id == issue_id)
                .order_by(StockIssueLine.id)
            ).mappings()
        ]
        total = sum(((line.unit_cost or ZERO) * line.quantity for line in lines), ZERO).quantize(Decimal("0.01"))
        return IssueDetail.model_validate({**header, "lines": lines, "total_value": total})

    def context(self, call_id: int) -> IssueContext:
        call = self._db.get(ServiceCall, call_id)
        if call is None:
            raise NotFound("Service call not found.")
        customer = self._db.get(Customer, call.customer_id)
        on_call = assignees(self._db, call)
        engineers = [
            IssueEngineer(
                employee_id=e.id,
                name=_name(e.first_name, e.last_name) or e.employee_code,
                is_lead=e.id == call.assigned_engineer_id,
            )
            for e in self._db.scalars(select(Employee).where(Employee.id.in_(on_call or {0})))
        ]
        sites = [
            IssueSite(id=s.id, site_name=s.site_name, address=s.address)
            for s in self._db.scalars(
                select(CustomerSite)
                .where(CustomerSite.customer_id == call.customer_id)
                .order_by(CustomerSite.site_name)
            )
        ]
        requests = [
            IssuePartRequest(
                id=r.id,
                item_id=r.item_id,
                item_code=r.item_code,
                description=r.description or r.part_description or "",
                quantity=r.quantity,
                status=r.status,
                reserved_location_id=r.reserved_location_id,
            )
            for r in self._db.execute(
                select(
                    ServicePartRequest.id,
                    ServicePartRequest.item_id,
                    Item.item_code,
                    Item.description,
                    ServicePartRequest.part_description,
                    ServicePartRequest.quantity,
                    ServicePartRequest.status,
                    StockReservation.location_id.label("reserved_location_id"),
                )
                .outerjoin(Item, Item.id == ServicePartRequest.item_id)
                .outerjoin(StockReservation, StockReservation.id == ServicePartRequest.stock_reservation_id)
                .where(ServicePartRequest.service_call_id == call.id, ServicePartRequest.status.in_(SUPPLIABLE))
                .order_by(ServicePartRequest.id)
            )
        ]
        return IssueContext(
            service_call_id=call.id,
            call_no=call.call_no,
            call_status=call.current_status,
            customer_name=customer.name if customer else "",
            principal_id=call.principal_id,
            branch_id=call.branch_id,
            engineers=sorted(engineers, key=lambda e: (not e.is_lead, e.name)),
            sites=sites,
            part_requests=requests,
        )

    def _select(self) -> Select[Any]:
        totals = (
            select(
                StockIssueLine.stock_issue_id,
                func.count(StockIssueLine.id).label("line_count"),
                func.sum(StockIssueLine.quantity).label("total_qty"),
            )
            .group_by(StockIssueLine.stock_issue_id)
            .subquery()
        )
        return (
            select(
                StockIssue.id,
                StockIssue.issue_no,
                StockIssue.issue_date,
                StockIssue.issue_type,
                StockIssue.status,
                StockIssue.from_location_id,
                Location.name.label("from_location_name"),
                Branch.name.label("branch_name"),
                StockIssue.service_call_id,
                ServiceCall.call_no,
                Customer.name.label("customer_name"),
                func.nullif(
                    func.trim(func.coalesce(Employee.first_name, "") + " " + func.coalesce(Employee.last_name, "")),
                    "",
                ).label("issued_to_name"),
                func.coalesce(totals.c.line_count, 0).label("line_count"),
                func.coalesce(totals.c.total_qty, 0).label("total_qty"),
                StockIssue.created_at,
            )
            .join(Location, Location.id == StockIssue.from_location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .outerjoin(ServiceCall, ServiceCall.id == StockIssue.service_call_id)
            .outerjoin(Customer, Customer.id == ServiceCall.customer_id)
            .outerjoin(Employee, Employee.id == StockIssue.issued_to_employee_id)
            .outerjoin(totals, totals.c.stock_issue_id == StockIssue.id)
            .where(visible_location(self._actor))
        )

    def _visible(self, issue_id: int) -> StockIssue:
        issue = self._db.get(StockIssue, issue_id)
        if issue is None or not self._actor.can_use_branch(issue.branch_id):
            raise NotFound("Stock issue not found.")
        return issue

    def _requests_to(self, issue: StockIssue, status: str, at: Any) -> None:
        for request in self._db.scalars(
            select(ServicePartRequest)
            .join(StockIssueLine, StockIssueLine.service_part_request_id == ServicePartRequest.id)
            .where(StockIssueLine.stock_issue_id == issue.id)
        ):
            self._request_status(request, status, at)

    def _request_status(self, request: ServicePartRequest, status: Any, at: Any) -> None:
        request.status = status
        request.updated_at = at
        request.updated_by_user_id = self._actor.id

    def _touch(self, issue: StockIssue, at: Any) -> None:
        issue.updated_at = at
        issue.updated_by_user_id = self._actor.id
        self._commit()

    # ================================================================ defective returns

    def receive_defective(self, data: DefectiveCreate) -> DefectiveOut:
        location = stock_location(self._db, self._actor, data.received_location_id, "receivedLocationId")
        item = self._db.get(Item, data.item_id)
        if item is None or (item.principal_id is not None and not self._actor.can_see_principal(item.principal_id)):
            raise _err("itemId", "Choose an item from the list.")
        serial: SerialBatch | None = None
        if data.serial_id is not None:
            serial = self._db.get(SerialBatch, data.serial_id)
            if serial is None or serial.item_id != item.id:
                raise _err("serialId", f"That serial number is not one of {item.item_code}'s.")
            if serial.status == "In stock":
                raise _err("serialId", f"Serial number {serial.serial_or_batch_no} is still in stock.")
            if data.quantity != 1:
                raise _err("quantity", "One serial number is one unit.")
        if data.service_call_id is not None and self._db.get(ServiceCall, data.service_call_id) is None:
            raise _err("serviceCallId", "Choose a service call from the list.")
        if data.stock_issue_id is not None:
            issue = self._db.get(StockIssue, data.stock_issue_id)
            if issue is None:
                raise _err("stockIssueId", "Choose a stock issue from the list.")
            if data.service_call_id is not None and issue.service_call_id not in (None, data.service_call_id):
                raise _err("stockIssueId", "That issue is for another service call.")
        if data.returned_by_employee_id is not None and self._db.get(Employee, data.returned_by_employee_id) is None:
            raise _err("returnedByEmployeeId", "Choose an employee from the list.")
        at = now()
        received_at = data.received_at.replace(tzinfo=None) if data.received_at else at
        if received_at > at:
            raise _err("receivedAt", "The time can't be in the future.")
        row = DefectiveReturn(
            return_no=branch_document_no(
                self._db,
                company_id=company_of_branch(self._db, location.branch_id),
                branch_id=location.branch_id,
                document_type="DEFECTIVE_RETURN",
                part="/DR/",
                user_id=self._actor.id,
            ),
            service_call_id=data.service_call_id,
            item_id=item.id,
            serial_batch_id=serial.id if serial else None,
            quantity=data.quantity,
            received_location_id=location.id,
            received_at=received_at,
            disposition="Pending",
            stock_issue_id=data.stock_issue_id,
            returned_by_employee_id=data.returned_by_employee_id,
            fault_description=data.fault_description,
            remarks=data.remarks,
            created_at=at,
            created_by_user_id=self._actor.id,
        )
        self._db.add(row)
        if serial is not None:
            serial.status = "Returned"
            serial.current_location_id = location.id
            serial.updated_at = at
            serial.updated_by_user_id = self._actor.id
        self._db.flush()
        self._commit()
        return self.defective(row.id)

    def decide_defective(self, return_id: int, data: DefectiveDecision) -> DefectiveOut:
        row = self._db.get(DefectiveReturn, return_id)
        if row is None or not self._sees_location(row.received_location_id):
            raise NotFound("Defective return not found.")
        if row.disposition != "Pending":
            raise Conflict(f"{row.return_no} is already decided ({row.disposition}).")
        at = now()
        row.disposition = data.disposition
        row.disposition_reference = data.reference
        row.disposition_note = data.note
        row.disposition_at = at
        row.disposition_by_user_id = self._actor.id
        row.updated_at = at
        row.updated_by_user_id = self._actor.id
        if data.disposition == "Scrap" and row.serial_batch_id is not None:
            serial = self._db.get(SerialBatch, row.serial_batch_id)
            if serial is not None:
                serial.status = "Scrapped"
                serial.updated_at = at
                serial.updated_by_user_id = self._actor.id
        self._commit()
        return self.defective(row.id)

    def defectives(self, query: DefectiveQuery) -> Page[DefectiveOut]:
        statement = self._defective_select()
        if query.disposition is not None:
            statement = statement.where(DefectiveReturn.disposition == query.disposition)
        if query.location_id is not None:
            statement = statement.where(DefectiveReturn.received_location_id == query.location_id)
        if query.item_id is not None:
            statement = statement.where(DefectiveReturn.item_id == query.item_id)
        if query.service_call_id is not None:
            statement = statement.where(DefectiveReturn.service_call_id == query.service_call_id)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    DefectiveReturn.return_no.contains(term, autoescape=True),
                    Item.item_code.contains(term, autoescape=True),
                    ServiceCall.call_no.contains(term, autoescape=True),
                    SerialBatch.serial_or_batch_no.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {"receivedAt": DefectiveReturn.received_at, "returnNo": DefectiveReturn.return_no},
            default="-receivedAt",
            tiebreaker=DefectiveReturn.id.desc(),
        )
        return paginate(self._db, statement, query, DefectiveOut)

    def defective(self, return_id: int) -> DefectiveOut:
        row = self._db.execute(self._defective_select().where(DefectiveReturn.id == return_id)).mappings().first()
        if row is None:
            raise NotFound("Defective return not found.")
        return DefectiveOut.model_validate(row)

    def _defective_select(self) -> Select[Any]:
        creator, decider = aliased(AppUser), aliased(AppUser)
        return (
            select(
                DefectiveReturn.id,
                DefectiveReturn.return_no,
                DefectiveReturn.received_at,
                DefectiveReturn.received_location_id,
                Location.name.label("received_location_name"),
                Branch.name.label("branch_name"),
                DefectiveReturn.item_id,
                Item.item_code,
                Item.description.label("item_description"),
                Uom.code.label("uom_code"),
                DefectiveReturn.quantity,
                DefectiveReturn.serial_batch_id.label("serial_id"),
                SerialBatch.serial_or_batch_no.label("serial_no"),
                DefectiveReturn.service_call_id,
                ServiceCall.call_no,
                DefectiveReturn.stock_issue_id,
                StockIssue.issue_no,
                func.nullif(
                    func.trim(func.coalesce(Employee.first_name, "") + " " + func.coalesce(Employee.last_name, "")),
                    "",
                ).label("returned_by_name"),
                DefectiveReturn.fault_description,
                DefectiveReturn.remarks,
                DefectiveReturn.disposition,
                DefectiveReturn.disposition_reference,
                DefectiveReturn.disposition_note,
                DefectiveReturn.disposition_at,
                decider.username.label("disposition_by"),
                creator.username.label("created_by"),
            )
            .join(Item, Item.id == DefectiveReturn.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .join(Location, Location.id == DefectiveReturn.received_location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .outerjoin(SerialBatch, SerialBatch.id == DefectiveReturn.serial_batch_id)
            .outerjoin(ServiceCall, ServiceCall.id == DefectiveReturn.service_call_id)
            .outerjoin(StockIssue, StockIssue.id == DefectiveReturn.stock_issue_id)
            .outerjoin(Employee, Employee.id == DefectiveReturn.returned_by_employee_id)
            .outerjoin(creator, creator.id == DefectiveReturn.created_by_user_id)
            .outerjoin(decider, decider.id == DefectiveReturn.disposition_by_user_id)
            .where(visible_location(self._actor))
        )

    def _sees_location(self, location_id: int) -> bool:
        location = self._db.get(Location, location_id)
        return location is not None and self._actor.can_use_branch(location.branch_id)

    def _commit(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise Conflict("Stock changed while this was being saved. Check the quantities and try again.") from error
