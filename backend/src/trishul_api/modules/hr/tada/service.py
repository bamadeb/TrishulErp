"""TA/DA report: distance priority, vehicle rates and payable totals. Trip rows are not modified."""

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import TadaRate
from trishul_api.modules.hr.tada.calculation import (
    DEFAULT_BIKE_RATE,
    applicable_distance_km,
    apply_decision,
    approval_and_settlement,
    is_payable,
    ta_amount,
)
from trishul_api.modules.core.employees.photos import read_photo
from trishul_api.modules.hr.tada.repository import TadaRepository
from trishul_api.modules.hr.tada.schemas import (
    TadaBulkResult,
    TadaBulkSkip,
    TadaDecisionCreate,
    TadaDecisionHistoryItem,
    TadaEmployeeItem,
    TadaEmployeeQuery,
    TadaEmployeeReport,
    TadaEmployeeSummary,
    TadaRates,
    TadaRatesUpdate,
    TadaReport,
    TadaReportQuery,
    TadaSettlementCreate,
    TadaSummary,
    TadaTripDecisionCreate,
    TadaTripDetail,
    TadaTripDocument,
    TadaTripItem,
    TripReviewStatus,
)

_NOTE = (
    "Payable TA includes Completed and Auto closed trips only. "
    "trk.trip has no approval or payroll-processed flag, and expense claim lines reference svc.trip, "
    "so this report does not mark a trip as paid."
)
_EMPLOYEE_NOTE = (
    "Payable kilometres are completed and auto-closed own-bike and own-car trips. "
    "Approval and payroll settlement are stored separately from the trip. "
    "Additional allowance is the current monthly salary component, not another trip payment."
)
_ALLOWANCE_NOTE = (
    "These amounts are the employee's current monthly salary components. "
    "They are not added to the trip TA."
)


class InvalidDecision(ApiError):
    status = 422
    title = "Invalid input"


class TadaService:
    def __init__(self, session: Session) -> None:
        self._trips = TadaRepository(session)

    def report(self, query: TadaReportQuery) -> TadaReport:
        start, end, month = _month_window(query.month)
        rows, total = self._trips.list_rows(query, start, end)
        if query.include_summary:
            engineers, trips, kilometres, grouped = self._trips.summary(query, start, end)
            bike, car = _allowances(grouped)
            summary = TadaSummary(
                service_engineers=engineers,
                trips=trips,
                travel_km=kilometres.quantize(Decimal("0.001")),
                bike_allowance=bike,
                car_allowance=car,
                total_ta_payable=(bike + car).quantize(Decimal("0.01")),
                month=month,
                note=_NOTE,
            )
        else:
            summary = TadaSummary(
                service_engineers=0,
                trips=total,
                travel_km=Decimal("0.000"),
                bike_allowance=Decimal("0.00"),
                car_allowance=Decimal("0.00"),
                total_ta_payable=Decimal("0.00"),
                month=month,
                note=_NOTE,
            )
        return TadaReport(
            items=self._items(rows),
            total=total,
            page=query.page,
            page_size=query.page_size,
            summary=summary,
        )

    def employees(self, query: TadaEmployeeQuery) -> TadaEmployeeReport:
        start, end, month = _month_window(query.month)
        rows, totals = self._trips.employee_page(query, start, end, month)
        page_ids = [int(row["employee_id"]) for row in rows]
        allowances = self._trips.allowance_amounts(page_ids, start)
        counts = self._trips.review_counts(page_ids, start, end)
        ta = (totals.bike_ta + totals.car_ta).quantize(Decimal("0.01"))
        if query.include_summary:
            previous = _shift_month(month, -1)
            previous_start, previous_end, _ = _month_window(previous)
            _, before = self._trips.employee_page(query, previous_start, previous_end, previous)
            previous_ta = (before.bike_ta + before.car_ta).quantize(Decimal("0.01"))
            extra = _allowance_total(
                self._trips.allowance_amounts(self._trips.filtered_employee_ids(query, start, end, month), start)
            )
            previous_extra = _allowance_total(
                self._trips.allowance_amounts(
                    self._trips.filtered_employee_ids(query, previous_start, previous_end, previous),
                    previous_start,
                )
            )
            previous_payable = (previous_ta + previous_extra).quantize(Decimal("0.01"))
        else:
            before = None
            extra = Decimal("0.00")
            previous_payable = Decimal("0.00")
        return TadaEmployeeReport(
            items=[
                self._employee(row, allowances, counts.get(int(row["employee_id"]), (0, 0, 0, 0)))
                for row in rows
            ],
            total=totals.engineers,
            page=query.page,
            page_size=query.page_size,
            summary=TadaEmployeeSummary(
                service_engineers=totals.engineers,
                trips=totals.trips,
                travel_km=totals.travel_km.quantize(Decimal("0.001")),
                bike_allowance=totals.bike_ta,
                car_allowance=totals.car_ta,
                total_ta_payable=(ta + extra).quantize(Decimal("0.01")),
                month=month,
                note=_EMPLOYEE_NOTE,
                previous_service_engineers=before.engineers if before else 0,
                previous_trips=before.trips if before else 0,
                previous_travel_km=(before.travel_km if before else Decimal("0")).quantize(Decimal("0.001")),
                previous_bike_allowance=before.bike_ta if before else Decimal("0.00"),
                previous_car_allowance=before.car_ta if before else Decimal("0.00"),
                previous_total_payable=previous_payable,
                payable_km=(totals.bike_km + totals.car_km).quantize(Decimal("0.001")),
                previous_payable_km=(before.bike_km + before.car_km if before else Decimal("0")).quantize(
                    Decimal("0.001")
                ),
            ),
        )

    def employee_trips(
        self,
        employee_id: int,
        month: str,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        status: str | None = None,
        search: str | None = None,
    ) -> list[TadaTripItem]:
        items = self.report(
            TadaReportQuery(
                employee_id=employee_id, month=month, page=1, page_size=200, sort="startAt", include_summary=False
            )
        ).items
        start, end, _month = _month_window(month)
        first = start.date()
        last = (end - timedelta(days=1)).date()
        start_on = first if from_date is None or from_date < first else from_date
        end_on = last if to_date is None or to_date > last else to_date
        if start_on > end_on:
            return []
        review = (status or "").strip()
        term = (search or "").strip().lower()
        matched: list[TadaTripItem] = []
        for item in items:
            if item.trip_date < start_on.isoformat() or item.trip_date > end_on.isoformat():
                continue
            if review and review != "All" and item.review_status != review:
                continue
            if term and term not in _trip_search_text(item):
                continue
            matched.append(item)
        return matched

    def decide(self, data: TadaDecisionCreate, actor: CurrentUser) -> TadaBulkResult:
        remarks = (data.remarks or "").strip() or None
        if data.decision == "Rejected" and remarks is None:
            raise InvalidDecision(
                "A rejection reason is required.",
                {"remarks": ["A rejection reason is required."]},
            )
        return self._change_state(data.payroll_month, data.employee_ids, data.decision, actor, remarks)

    def history(self, employee_id: int, month: str) -> list[TadaDecisionHistoryItem]:
        start, end, month = _month_window(month)
        employee_rows = [
            self._history_item(row, None, None) for row in self._trips.decision_history(month, employee_id)
        ]
        trip_rows = [
            self._history_item(row, int(row["trip_id"]), str(row["call_no"]) if row["call_no"] else None)
            for row in self._trips.trip_decision_history(employee_id, start, end)
        ]
        return sorted([*trip_rows, *employee_rows], key=lambda item: (item.changed_at, item.id), reverse=True)

    def decide_trip(self, trip_id: int, data: TadaTripDecisionCreate, actor: CurrentUser) -> TadaTripDetail:
        row = self._trips.get_row(trip_id)
        if row is None:
            raise NotFound("Trip not found.")
        if not is_payable(str(row["status"])):
            raise InvalidDecision("Only completed or auto-closed trips can be approved or rejected.")
        current = self._trips.latest_trip_decisions([trip_id]).get(trip_id, "Pending")
        nxt = apply_decision(current, data.decision)
        if nxt is None:
            raise InvalidDecision(_skip_reason(current))
        if data.decision == "Approved" and row["vehicle_type"] == "Public transport" and not _document_exception(data.remarks):
            self._require_verified_receipt(row)
        self._trips.record_trip_decision(
            trip_id=trip_id,
            from_status=current,
            to_status=nxt,
            actor_id=actor.id,
            remarks=data.remarks,
        )
        self._trips.commit()
        return self.trip(trip_id)

    def send_to_payroll(self, data: TadaSettlementCreate, actor: CurrentUser) -> TadaBulkResult:
        if data.payment_date is not None:
            return self.settle_payment(data, actor)
        settled = self._settle_approved_trips(data.payroll_month, data.employee_ids, actor)
        result = self._change_state(data.payroll_month, data.employee_ids, "Sent", actor, "Sent to payroll")
        if settled and result.updated == 0:
            return TadaBulkResult(updated=settled, skipped=[])
        return result

    def settle_payment(self, data: TadaSettlementCreate, actor: CurrentUser) -> TadaBulkResult:
        """Record payment for approved trip TA. Pending trips stay unpaid. Salary allowances are not included."""
        start, end, month = _month_window(data.payroll_month)
        codes = self._trips.employee_codes(data.employee_ids)
        counts = self._trips.review_counts(data.employee_ids, start, end)
        current = self._trips.current_decisions(month, data.employee_ids)
        skipped: list[TadaBulkSkip] = []
        payable_ids: list[int] = []
        remarks_for: dict[int, str] = {}
        ready: list[int] = []
        for employee_id in data.employee_ids:
            code = codes.get(employee_id, str(employee_id))
            if employee_id not in codes:
                skipped.append(TadaBulkSkip(employee_id=employee_id, employee_code=code, reason="Employee not found."))
                continue
            if current.get(employee_id) == "Paid":
                skipped.append(TadaBulkSkip(employee_id=employee_id, employee_code=code, reason="Payment is already settled."))
                continue
            pending, approved, _rejected, sent = counts.get(employee_id, (0, 0, 0, 0))
            if pending:
                skipped.append(
                    TadaBulkSkip(
                        employee_id=employee_id,
                        employee_code=code,
                        reason="Approve or reject the pending trips before settling payment.",
                    )
                )
                continue
            if approved + sent == 0:
                skipped.append(
                    TadaBulkSkip(employee_id=employee_id, employee_code=code, reason="There are no approved trips to settle.")
                )
                continue
            ready.append(employee_id)
        amounts = self._approved_amounts(ready, start, end) if ready else {}
        for employee_id in ready:
            code = codes.get(employee_id, str(employee_id))
            amount = amounts.get(employee_id, Decimal("0.00"))
            if amount <= 0:
                skipped.append(
                    TadaBulkSkip(employee_id=employee_id, employee_code=code, reason="There is no TA amount to settle.")
                )
                continue
            payable_ids.append(employee_id)
            remarks_for[employee_id] = _payment_remarks(amount, data)
        if payable_ids:
            self._settle_approved_trips(data.payroll_month, payable_ids, actor)
        updated = 0
        for employee_id in payable_ids:
            self._trips.record_decision(
                month=month,
                employee_id=employee_id,
                from_status=current.get(employee_id, "Pending"),
                to_status="Paid",
                actor_id=actor.id,
                remarks=remarks_for[employee_id],
            )
            updated += 1
        if updated:
            self._trips.commit()
        return TadaBulkResult(updated=updated, skipped=skipped)

    def document(self, attachment_id: int) -> tuple[bytes, str, str]:
        attachment = self._trips.attachment_for_review(attachment_id)
        if attachment is None:
            raise NotFound("Document not found.")
        raw = read_photo(attachment.s3_key)
        if raw is None:
            raise NotFound("The file is not available.")
        return raw, attachment.content_type or "application/octet-stream", attachment.file_name

    def _settle_approved_trips(self, month: str, employee_ids: list[int], actor: CurrentUser) -> int:
        start, end, _month = _month_window(month)
        trip_ids = self._trips.approved_trip_ids(employee_ids, start, end)
        for trip_id in trip_ids:
            self._trips.record_trip_decision(
                trip_id=trip_id,
                from_status="Approved",
                to_status="Sent",
                actor_id=actor.id,
                remarks="Sent to payroll",
            )
        if trip_ids:
            self._trips.commit()
        return len(trip_ids)

    def _approved_amounts(self, employee_ids: list[int], start: datetime, end: datetime) -> dict[int, Decimal]:
        rows = self._trips.settlement_trips(employee_ids, start, end)
        decisions = self._trips.latest_trip_decisions([int(row["id"]) for row in rows])
        public_ids = [int(row["id"]) for row in rows if row["vehicle_type"] == "Public transport"]
        remarks = self._trips.latest_trip_remarks(public_ids) if public_ids else {}
        totals = {employee_id: Decimal("0.00") for employee_id in employee_ids}
        for row in rows:
            if decisions.get(int(row["id"]), "Pending") not in {"Approved", "Sent"}:
                continue
            if row["vehicle_type"] == "Public transport":
                amount = _approved_amount(remarks.get(int(row["id"])))
                if amount is not None:
                    totals[int(row["employee_id"])] = (totals.get(int(row["employee_id"]), Decimal("0.00")) + amount).quantize(Decimal("0.01"))
                continue
            distance = applicable_distance_km(
                is_distance_adjusted=bool(row["is_distance_adjusted"]),
                adjusted_distance_km=_decimal(row["adjusted_distance_km"]),
                map_distance_km=_decimal(row["map_distance_km"]),
                gps_distance_km=_decimal(row["gps_distance_km"]),
            )
            amount = ta_amount(distance, _decimal(row["rate_per_km"]))
            if amount is None:
                continue
            totals[int(row["employee_id"])] = (totals.get(int(row["employee_id"]), Decimal("0.00")) + amount).quantize(
                Decimal("0.01")
            )
        return totals

    def _require_verified_receipt(self, row: dict[str, Any]) -> None:
        receipts = [item for item in self._trips.trip_documents(row) if item["source"] == "Fare receipt"]
        if not receipts:
            raise InvalidDecision("A public-transport trip needs an uploaded ticket before it can be approved.")
        if any(item["verification_status"] == "Rejected" for item in receipts):
            raise InvalidDecision("A rejected ticket cannot be approved. Reject the trip and record the reason.")
        if not any(item["verification_status"] in {"Verified", "Not required"} for item in receipts):
            raise InvalidDecision("The ticket must be verified before the trip can be approved.")

    def _history_item(
        self, row: dict[str, Any], trip_id: int | None, call_no: str | None
    ) -> TadaDecisionHistoryItem:
        return TadaDecisionHistoryItem(
            id=int(row["id"]),
            action=str(row["to_status"]),
            from_status=str(row["from_status"]) if row["from_status"] else None,
            to_status=str(row["to_status"]),
            remarks=str(row["remarks"]) if row["remarks"] else None,
            changed_by_user_id=int(row["changed_by_user_id"]) if row["changed_by_user_id"] is not None else None,
            changed_by_name=_person_name(row["first_name"], row["last_name"], row["username"]),
            changed_at=row["changed_at"],
            trip_id=trip_id,
            call_no=call_no,
        )

    def _change_state(
        self, month: str, employee_ids: list[int], action: str, actor: CurrentUser, label: str | None
    ) -> TadaBulkResult:
        start, end, month = _month_window(month)
        codes = self._trips.employee_codes(employee_ids)
        payable = self._trips.payable_employees(employee_ids, start, end)
        current = self._trips.current_decisions(month, employee_ids)
        skipped: list[TadaBulkSkip] = []
        updated = 0
        for employee_id in employee_ids:
            code = codes.get(employee_id, str(employee_id))
            if employee_id not in codes:
                skipped.append(TadaBulkSkip(employee_id=employee_id, employee_code=code, reason="Employee not found."))
                continue
            if employee_id not in payable:
                skipped.append(
                    TadaBulkSkip(
                        employee_id=employee_id,
                        employee_code=code,
                        reason="No completed own-bike or own-car trip in this month.",
                    )
                )
                continue
            state = current.get(employee_id, "Pending")
            nxt = apply_decision(state, action)
            if nxt is None:
                skipped.append(TadaBulkSkip(employee_id=employee_id, employee_code=code, reason=_skip_reason(state)))
                continue
            self._trips.record_decision(
                month=month,
                employee_id=employee_id,
                from_status=state,
                to_status=nxt,
                actor_id=actor.id,
                remarks=label,
            )
            updated += 1
        if updated:
            self._trips.commit()
        return TadaBulkResult(updated=updated, skipped=skipped)

    def trip(self, trip_id: int) -> TadaTripDetail:
        row = self._trips.get_row(trip_id)
        if row is None:
            raise NotFound("Trip not found.")
        review = self._trips.latest_trip_decisions([int(row["id"])]).get(int(row["id"]), "Pending")
        item = self._item(row, _review_status(review))
        started = row["start_at"]
        assert isinstance(started, datetime)
        return TadaTripDetail(
            **item.model_dump(),
            start_latitude=row["start_latitude"],
            start_longitude=row["start_longitude"],
            end_latitude=row["end_latitude"],
            end_longitude=row["end_longitude"],
            duration_minutes=row["duration_minutes"],
            route_polyline=row["route_polyline"],
            allowances=self._trips.monthly_allowances(int(row["employee_id"]), started),
            allowance_note=_ALLOWANCE_NOTE,
            documents=[TadaTripDocument.model_validate(item) for item in self._trips.trip_documents(row)],
        )

    def rates(self) -> list[TadaRates]:
        """TA rates of every company. A company without saved rates pays bike trips at 2.50 and car trips nothing."""
        return [_rates(row) for row in self._trips.company_rates()]

    def save_rates(self, data: TadaRatesUpdate, actor: CurrentUser) -> TadaRates:
        if self._trips.company(data.company_id) is None:
            raise ApiError("Choose a company.", errors={"companyId": ["Unknown company."]})
        row = self._trips.rate_row(data.company_id)
        if row is None:
            self._trips.add(
                TadaRate(
                    company_id=data.company_id,
                    bike_per_km=data.bike_per_km,
                    car_per_km=data.car_per_km,
                    created_by_user_id=actor.id,
                )
            )
        else:
            row.bike_per_km = data.bike_per_km
            row.car_per_km = data.car_per_km
            row.updated_at = datetime.now(UTC).replace(tzinfo=None)
            row.updated_by_user_id = actor.id
        self._trips.flush()
        self._trips.commit()
        return next(rates for rates in self.rates() if rates.company_id == data.company_id)

    def _items(self, rows: list[dict[str, Any]]) -> list[TadaTripItem]:
        decisions = self._trips.latest_trip_decisions([int(row["id"]) for row in rows])
        return [self._item(row, _review_status(decisions.get(int(row["id"]), "Pending"))) for row in rows]

    def _item(self, row: dict[str, Any], review_status: TripReviewStatus = "Pending") -> TadaTripItem:
        distance = applicable_distance_km(
            is_distance_adjusted=bool(row["is_distance_adjusted"]),
            adjusted_distance_km=_decimal(row["adjusted_distance_km"]),
            map_distance_km=_decimal(row["map_distance_km"]),
            gps_distance_km=_decimal(row["gps_distance_km"]),
        )
        vehicle = row["vehicle_type"]
        rate = _decimal(row["rate_per_km"])  # the employee's company rate for this vehicle
        status = str(row["status"])
        payable = is_payable(status)
        amount = ta_amount(distance, rate)
        travel_from, travel_to = _places(str(row["trip_type"]), str(row["branch_name"]), str(row["site_name"] or ""))
        started = row["start_at"]
        assert isinstance(started, datetime)
        last_name = row["last_name"]
        name = str(row["first_name"])
        if last_name:
            name = f"{name} {last_name}"
        return TadaTripItem(
            id=int(row["id"]),
            employee_code=str(row["employee_code"]),
            employee_name=name,
            designation=str(row["designation"]) if row["designation"] else None,
            company_name=str(row["company_name"]),
            branch_name=str(row["branch_name"]),
            trip_date=started.date().isoformat(),
            trip_type=row["trip_type"],
            start_at=started,
            end_at=row["end_at"] if isinstance(row["end_at"], datetime) else None,
            travel_from=travel_from,
            travel_to=travel_to,
            vehicle_type=vehicle,
            gps_distance_km=_decimal(row["gps_distance_km"]),
            map_distance_km=_decimal(row["map_distance_km"]),
            adjusted_distance_km=_decimal(row["adjusted_distance_km"]),
            is_distance_adjusted=bool(row["is_distance_adjusted"]),
            applicable_distance_km=distance,
            rate_per_km=rate,
            ta_amount=amount,
            status=row["status"],
            payable=payable,
            call_id=int(row["call_id"]) if row.get("call_id") is not None else None,
            call_no=str(row["call_no"]) if row.get("call_no") else None,
            complaint_description=str(row["complaint_description"]) if row.get("complaint_description") else None,
            oem_call_id=str(row["oem_call_id"]) if row.get("oem_call_id") else None,
            employee_mobile=str(row["employee_mobile"]) if row.get("employee_mobile") else None,
            review_status=review_status,
        )

    def _employee(
        self,
        row: dict[str, Any],
        allowances: dict[int, Decimal],
        counts: tuple[int, int, int, int] = (0, 0, 0, 0),
    ) -> TadaEmployeeItem:
        bike_km = _decimal(row["bike_km"]) or Decimal("0")
        car_km = _decimal(row["car_km"]) or Decimal("0")
        bike_ta = (_decimal(row["bike_ta"]) or Decimal("0")).quantize(Decimal("0.01"))
        car_ta = (_decimal(row["car_ta"]) or Decimal("0")).quantize(Decimal("0.01"))
        ta = (bike_ta + car_ta).quantize(Decimal("0.01"))
        extra = allowances.get(int(row["employee_id"]), Decimal("0.00")).quantize(Decimal("0.01"))
        approval, settlement = approval_and_settlement(str(row["decision"]) if row["decision"] else None)
        pending, approved, rejected, sent = counts
        if pending or approved or rejected or sent:
            if pending == 0 and rejected == 0 and (approved or sent):
                approval = "Approved"
            elif pending == 0 and approved == 0 and sent == 0 and rejected:
                approval = "Rejected"
            else:
                approval = "Pending"
            if str(row["decision"] or "") == "Paid":
                settlement = "Paid"
            elif sent and approved == 0:
                settlement = "Sent"
            elif approved or sent:
                settlement = "Open"
        last_name = row["last_name"]
        name = str(row["first_name"])
        if last_name:
            name = f"{name} {last_name}"
        return TadaEmployeeItem(
            employee_id=int(row["employee_id"]),
            employee_code=str(row["employee_code"]),
            employee_name=name,
            designation=str(row["designation"]) if row["designation"] else None,
            total_trips=int(row["total_trips"]),
            bike_km=bike_km.quantize(Decimal("0.001")),
            car_km=car_km.quantize(Decimal("0.001")),
            total_km=(bike_km + car_km).quantize(Decimal("0.001")),
            bike_ta_amount=bike_ta,
            car_ta_amount=car_ta,
            ta_amount=ta,
            additional_allowance=extra,
            total_payable=(ta + extra).quantize(Decimal("0.01")),
            approval_status=approval,
            settlement_status=settlement,
            pending_trips=pending,
            approved_trips=approved + sent,
            rejected_trips=rejected,
        )


def _document_exception(remarks: str | None) -> bool:
    if not remarks:
        return False
    match = re.search(r"Document:\s*(\S[^.]*)", remarks)
    return bool(match and match.group(1).strip())


def _approved_amount(remarks: str | None) -> Decimal | None:
    if not remarks:
        return None
    match = re.search(r"Approved amount:\s*₹?\s*([0-9][0-9,]*(?:\.\d+)?)", remarks)
    if match is None:
        return None
    return Decimal(match.group(1).replace(",", "")).quantize(Decimal("0.01"))


def _payment_remarks(amount: Decimal, data: TadaSettlementCreate) -> str:
    parts = [
        f"Paid amount: ₹{amount:.2f}",
        f"Payment date: {data.payment_date.isoformat() if data.payment_date else ''}",
        f"Payment mode: {data.payment_mode}",
    ]
    if data.payment_reference:
        parts.append(f"Payment reference: {data.payment_reference}")
    if data.remarks:
        parts.append(data.remarks)
    return " | ".join(parts)[:500]


def _review_status(value: str) -> TripReviewStatus:
    if value in {"Pending", "Approved", "Rejected", "Sent"}:
        return value  # type: ignore[return-value]
    return "Pending"


def _allowance_total(amounts: dict[int, Decimal]) -> Decimal:
    return sum(amounts.values(), Decimal("0.00")).quantize(Decimal("0.01"))


def _allowances(grouped: list[tuple[object, object, object, object]]) -> tuple[Decimal, Decimal]:
    """Bike and car TA of payable trips; each group's amount is already at the employees' company rates."""
    bike = Decimal("0.00")
    car = Decimal("0.00")
    for vehicle, status, _kilometres, amount in grouped:
        if not is_payable(str(status)):
            continue
        if vehicle == "Own bike":
            bike += Decimal(str(amount))
        elif vehicle == "Own car":
            car += Decimal(str(amount))
    return bike.quantize(Decimal("0.01")), car.quantize(Decimal("0.01"))


def _rates(row: dict[str, Any]) -> TadaRates:
    bike = _decimal(row["bike_per_km"])
    car = _decimal(row["car_per_km"])
    return TadaRates(
        company_id=int(row["company_id"]),
        company_name=str(row["company_name"]),
        bike_per_km=bike if bike is not None else DEFAULT_BIKE_RATE,
        car_per_km=car,
        bike_configured=bike is not None,
        car_configured=car is not None,
    )


def _person_name(first: object, last: object, username: object) -> str | None:
    parts = [str(part) for part in (first, last) if part]
    if parts:
        return " ".join(parts)
    if username:
        return str(username)
    return None


def _skip_reason(current: str) -> str:
    if current == "Sent":
        return "Already sent to payroll."
    if current == "Approved":
        return "Already approved."
    if current == "Rejected":
        return "Already rejected."
    return "This employee cannot be updated."


def _shift_month(month: str, delta: int) -> str:
    year, mon = (int(part) for part in month.split("-"))
    mon += delta
    while mon < 1:
        mon += 12
        year -= 1
    while mon > 12:
        mon -= 12
        year += 1
    return f"{year:04d}-{mon:02d}"


def _places(trip_type: str, branch_name: str, site_name: str) -> tuple[str, str]:
    site = site_name.strip() or "Site not recorded"
    office = branch_name.strip() or "Branch"
    if trip_type == "Return":
        return site, office
    return office, site


def _trip_search_text(item: TadaTripItem) -> str:
    return " ".join(
        part
        for part in (
            item.call_no,
            item.complaint_description,
            item.travel_from,
            item.travel_to,
            item.trip_type,
            item.vehicle_type,
        )
        if part
    ).lower()


def _month_window(month: str | None) -> tuple[datetime, datetime, str]:
    if month is None:
        today = datetime.now(UTC)
        month = f"{today.year:04d}-{today.month:02d}"
    year, mon = (int(part) for part in month.split("-"))
    start = datetime(year, mon, 1)
    end = datetime(year + 1, 1, 1) if mon == 12 else datetime(year, mon + 1, 1)
    return start, end, month


def _decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))
