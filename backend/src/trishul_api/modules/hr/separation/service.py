"""Employee separation on the existing exit, clearance and settlement tables."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from trishul_api.auth.users import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound

_OPEN = {
    "Submitted",
    "Manager Approval",
    "HOD Approval",
    "HR Approval",
    "Notice Period",
    "Exit Clearance",
    "F&F Settlement",
    "Sent Back",
}
_TYPES = {"Resignation": "Resigned", "Termination": "Terminated", "Retirement": "Retired"}
_CLEARANCE = (
    ("Reporting Manager / HOD", "Confirm notice, handover and team release."),
    ("IT Department", "Revoke system access and collect IT assets."),
    ("Administration", "Collect identity card and administration assets."),
    ("Finance", "Confirm loans, advances and recoveries."),
    ("HR", "Confirm letters, last working day and employee status."),
)


def _camel(key: str) -> str:
    parts = key.split("_")
    return parts[0] + "".join(part.capitalize() for part in parts[1:])


def _value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return value


class SeparationService:
    def __init__(self, db) -> None:
        self._db = db

    def _hr(self, actor: CurrentUser) -> bool:
        return actor.can("hr.management.view", "core.employee.manage")

    def _rows(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        rows = self._db.execute(text(sql), params or {}).mappings().all()
        return [{_camel(key): _value(value) for key, value in row.items()} for row in rows]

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

    def summary(self, actor: CurrentUser, mine: bool) -> dict[str, Any]:
        rows = self._visible(actor, mine)
        today = date.today()
        fy_start = date(today.year if today.month >= 4 else today.year - 1, 4, 1)
        return {
            "openCount": sum(1 for row in rows if row["status"] in {"Submitted", "Sent Back"}),
            "processCount": sum(1 for row in rows if row["status"] in {"Notice Period", "Exit Clearance", "F&F Settlement"}),
            "approvalCount": sum(1 for row in rows if row["status"] in {"Manager Approval", "HOD Approval", "HR Approval"}),
            "completedCount": sum(1 for row in rows if row["status"] == "Completed" and str(row.get("updatedAt") or "")[:10] >= fy_start.isoformat()),
            "items": rows,
        }

    def detail(self, actor: CurrentUser, request_id: int) -> dict[str, Any]:
        row = self._request(request_id)
        self._guard(actor, int(row["employeeId"]))
        row["clearance"] = self._clearance(int(row["employeeId"]))
        row["settlement"] = self._settlement(int(row["employeeId"]))
        row["activity"] = self._rows(
            """
            SELECT h.id, h.from_status, h.to_status, h.remarks, h.changed_at,
                   NULLIF(LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))), N'') AS actor_name
            FROM core.status_history h
            LEFT JOIN core.app_user u ON u.id = h.changed_by_user_id
            LEFT JOIN core.employee e ON e.id = u.employee_id
            WHERE h.entity_type = N'separation' AND h.entity_id = :id
            ORDER BY h.id
            """,
            {"id": request_id},
        )
        row["approvals"] = self._rows(
            """
            SELECT r.approval_level, r.status, r.remarks, r.requested_at, r.acted_at,
                   NULLIF(LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))), N'') AS approver_name
            FROM core.approval_request r
            LEFT JOIN core.app_user u ON u.id = r.approver_user_id
            LEFT JOIN core.employee e ON e.id = u.employee_id
            WHERE r.document_type = N'SEPARATION' AND r.document_id = :id AND r.is_active = 1
            ORDER BY r.approval_level, r.id
            """,
            {"id": request_id},
        )
        row["documents"] = self._rows(
            """
            SELECT d.id, a.file_name, a.id AS attachment_id
            FROM hr.employee_document d
            JOIN core.attachment a ON a.id = d.attachment_id
            WHERE d.employee_id = :id AND d.is_active = 1
            ORDER BY d.id DESC
            """,
            {"id": row["employeeId"]},
        )
        row["canDecide"] = self._can_decide(actor, request_id)
        return row

    def submit(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        employee_id = int(body.get("employeeId") or 0)
        code = str(body.get("employeeCode") or "").strip()
        if not employee_id and code:
            found = self._one("SELECT id FROM core.employee WHERE employee_code=:code", {"code": code})
            if found is None:
                raise NotFound("Employee not found.")
            employee_id = int(found["id"])
        if not employee_id:
            employee_id = int(actor.employee_id or 0)
        if not employee_id:
            raise ApiError("This login is not linked to an employee.")
        if employee_id != actor.employee_id and not self._hr(actor):
            raise Forbidden("You can submit a separation only for yourself.")
        employee = self._employee(employee_id)
        if str(employee.get("status") or "") == "Exited":
            raise ApiError("This employee has already separated.")
        if self._open_request(employee_id):
            raise ApiError("This employee already has an open separation request.")
        kind = str(body.get("separationType") or "Resignation")
        if kind not in _TYPES:
            raise ApiError("Separation type must be Resignation, Termination or Retirement.")
        if kind != "Resignation" and not self._hr(actor):
            raise Forbidden("Only HR can initiate this separation type.")
        reason = str(body.get("reason") or "").strip()
        if not reason:
            raise ApiError("Enter the separation reason.")
        last_day = str(body.get("proposedLastWorking") or "")[:10]
        if not last_day:
            raise ApiError("Select the proposed last working day.")
        notice = int(body.get("noticeDays") or 30)
        if notice < 0 or notice > 365:
            raise ApiError("Notice period must be between 0 and 365 days.")
        waiver = 1 if body.get("noticeWaiver") else 0
        remarks = f"{notice}|{waiver}|{reason[:430]}"
        request_id = self._insert(
            """
            INSERT INTO hr.employment_history (
                employee_id, event_type, effective_date, remarks, created_by_user_id
            )
            OUTPUT INSERTED.id VALUES (:employee_id, :event_type, :effective_date, :remarks, :user_id)
            """,
            {
                "employee_id": employee_id,
                "event_type": _TYPES[kind],
                "effective_date": last_day,
                "remarks": remarks,
                "user_id": actor.id,
            },
        )
        self._status(request_id, None, "Submitted", actor, reason[:500])
        self._queue(actor, request_id, employee, 1)
        self._db.commit()
        return self.detail(actor, request_id)

    def update(self, actor: CurrentUser, request_id: int, body: dict[str, Any]) -> dict[str, Any]:
        if not self._hr(actor):
            raise Forbidden("Only HR can edit a separation request.")
        row = self._request(request_id)
        if row["status"] not in {"Submitted", "Sent Back", "Manager Approval"}:
            raise ApiError("This request can be edited only before the next approval.")
        notice = int(body.get("noticeDays") or row["noticeDays"])
        waiver = 1 if body.get("noticeWaiver") else 0
        reason = str(body.get("reason") or row["reason"]).strip()
        last_day = str(body.get("proposedLastWorking") or row["lastWorkingDay"])[:10]
        if not reason or not last_day:
            raise ApiError("Reason and last working day are required.")
        self._exec(
            """
            UPDATE hr.employment_history
            SET effective_date=:day, remarks=:remarks, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {"id": request_id, "day": last_day, "remarks": f"{notice}|{waiver}|{reason[:430]}", "user_id": actor.id},
        )
        self._status(request_id, row["status"], row["status"], actor, "Separation details updated.")
        self._db.commit()
        return self.detail(actor, request_id)

    def decide(self, actor: CurrentUser, request_id: int, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "")
        if action not in {"Approved", "Rejected", "Sent Back"}:
            raise ApiError("Choose approve, reject or send back.")
        remarks = str(body.get("remarks") or "").strip()
        if not remarks:
            raise ApiError("Enter the remarks.")
        row = self._request(request_id)
        pending = self._pending(request_id)
        if pending is None:
            raise ApiError("This separation has no pending approval.")
        if not self._can_decide(actor, request_id):
            raise Forbidden("Only the assigned approver can decide this separation.")
        level = int(pending["approvalLevel"])
        if action == "Sent Back":
            self._close_approval(int(pending["id"]), "Cancelled", remarks, actor)
            if level == 1:
                employee = self._employee(int(row["employeeId"]))
                self._queue(actor, request_id, employee, 1)
                self._status(request_id, row["status"], "Sent Back", actor, remarks)
            else:
                employee = self._employee(int(row["employeeId"]))
                self._queue(actor, request_id, employee, level - 1)
                self._status(request_id, row["status"], self._stage_name(level - 1), actor, remarks)
            self._db.commit()
            return self.detail(actor, request_id)
        self._close_approval(int(pending["id"]), "Rejected" if action == "Rejected" else "Approved", remarks, actor)
        if action == "Rejected":
            self._status(request_id, row["status"], "Rejected", actor, remarks)
            self._db.commit()
            return self.detail(actor, request_id)
        if level < 3:
            employee = self._employee(int(row["employeeId"]))
            self._queue(actor, request_id, employee, level + 1)
            self._status(request_id, row["status"], self._stage_name(level + 1), actor, remarks)
        else:
            approved = str(body.get("approvedLastWorking") or row["lastWorkingDay"])[:10]
            self._exec(
                "UPDATE hr.employment_history SET effective_date=:day, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": request_id, "day": approved, "user_id": actor.id},
            )
            self._exec(
                "UPDATE core.employee SET status=N'Notice', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id AND status<>N'Exited'",
                {"id": row["employeeId"], "user_id": actor.id},
            )
            self._ensure_clearance(actor, int(row["employeeId"]), approved)
            self._prepare_settlement(actor, int(row["employeeId"]), approved)
            stage = "Notice Period" if approved >= date.today().isoformat() else "Exit Clearance"
            self._status(request_id, row["status"], stage, actor, remarks)
        self._db.commit()
        return self.detail(actor, request_id)

    def withdraw(self, actor: CurrentUser, request_id: int, body: dict[str, Any]) -> dict[str, Any]:
        row = self._request(request_id)
        self._guard(actor, int(row["employeeId"]))
        if row["status"] in {"Completed", "Rejected", "Withdrawn"}:
            raise ApiError("This separation is already closed.")
        if row["status"] not in {"Submitted", "Sent Back", "Manager Approval"} and not self._hr(actor):
            raise ApiError("Withdrawal is available before the manager approves, or by HR.")
        remarks = str(body.get("remarks") or "Withdrawn.").strip()
        self._exec(
            """
            UPDATE core.approval_request
            SET status=N'Cancelled', acted_at=SYSUTCDATETIME(), remarks=:remarks, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE document_type=N'SEPARATION' AND document_id=:id AND status=N'Pending'
            """,
            {"id": request_id, "remarks": remarks[:500], "user_id": actor.id},
        )
        self._status(request_id, row["status"], "Withdrawn", actor, remarks)
        self._db.commit()
        return self.detail(actor, request_id)

    def update_clearance(self, actor: CurrentUser, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        task = self._one(
            "SELECT id, employee_id, owner_employee_id, status FROM hr.onboarding_task WHERE id=:id AND task_type=N'Offboarding' AND is_active=1",
            {"id": task_id},
        )
        if task is None:
            raise NotFound("Clearance task not found.")
        owner = task.get("ownerEmployeeId")
        if not self._hr(actor) and actor.employee_id != owner and actor.employee_id != task["employeeId"]:
            raise Forbidden("Only HR or the assigned owner can update this clearance.")
        label = str(body.get("status") or "Pending")
        status = {"Pending": "Pending", "Cleared": "Done", "Rejected": "Not applicable"}.get(label)
        if status is None:
            raise ApiError("Clearance status must be Pending, Cleared or Rejected.")
        self._exec(
            """
            UPDATE hr.onboarding_task
            SET status=:status, completed_at=CASE WHEN :status=N'Pending' THEN NULL ELSE SYSUTCDATETIME() END,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {"id": task_id, "status": status, "user_id": actor.id},
        )
        request = self._open_request(int(task["employeeId"]))
        if request and self._clearance_done(int(task["employeeId"])):
            self._status(int(request["id"]), request["status"], "F&F Settlement", actor, "Exit clearance completed.")
        self._db.commit()
        return {"id": task_id, "status": label}

    def remind(self, actor: CurrentUser, request_id: int) -> dict[str, Any]:
        if not self._hr(actor):
            raise Forbidden("Only HR can send a clearance reminder.")
        row = self._request(request_id)
        self._status(request_id, row["status"], row["status"], actor, "Clearance reminder sent.")
        self._db.commit()
        return {"id": request_id}

    def settle(self, actor: CurrentUser, request_id: int, body: dict[str, Any]) -> dict[str, Any]:
        if not self._hr(actor):
            raise Forbidden("Only HR can update the settlement.")
        action = str(body.get("action") or "Draft")
        if action not in {"Draft", "Submit", "Approve", "Paid"}:
            raise ApiError("Choose draft, submit, approve or paid.")
        row = self._request(request_id)
        current = self._settlement(int(row["employeeId"]))
        if current and current["status"] == "Paid" and action != "Paid":
            raise ApiError("This settlement is already paid.")
        if action == "Paid" and (current is None or current["status"] not in {"Approved", "Paid"}):
            raise ApiError("Approve the settlement before marking it paid.")
        if action == "Approve" and not self._clearance_done(int(row["employeeId"])):
            raise ApiError("Clear the exit tasks before approving the settlement.")
        status = {"Draft": "Draft", "Submit": "Draft", "Approve": "Approved", "Paid": "Paid"}[action]
        self._prepare_settlement(actor, int(row["employeeId"]), str(row["lastWorkingDay"])[:10], status)
        if action == "Paid":
            self._exec(
                "UPDATE hr.full_final_settlement SET paid_on=CAST(SYSUTCDATETIME() AS DATE), status=N'Paid' WHERE employee_id=:id",
                {"id": row["employeeId"]},
            )
        note = "Settlement submitted for approval." if action == "Submit" else f"Settlement {status}."
        self._status(request_id, row["status"], "F&F Settlement" if action != "Paid" else row["status"], actor, note)
        self._db.commit()
        return self.detail(actor, request_id)

    def complete(self, actor: CurrentUser, request_id: int) -> dict[str, Any]:
        if not self._hr(actor):
            raise Forbidden("Only HR can complete a separation.")
        row = self._request(request_id)
        settlement = self._settlement(int(row["employeeId"]))
        if settlement is None or settlement["status"] not in {"Approved", "Paid"}:
            raise ApiError("Approve the settlement before completing the separation.")
        if not self._clearance_done(int(row["employeeId"])):
            raise ApiError("Clear the exit tasks before completing the separation.")
        self._exec(
            """
            UPDATE core.employee
            SET status=N'Exited', date_of_exit=:day, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {"id": row["employeeId"], "day": row["lastWorkingDay"], "user_id": actor.id},
        )
        login = self._one(
            "SELECT TOP 1 id FROM core.app_user WHERE employee_id=:id AND is_active=1",
            {"id": row["employeeId"]},
        )
        if login is None:
            self._exec(
                "UPDATE core.employee SET is_active=0, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
                {"id": row["employeeId"], "user_id": actor.id},
            )
        self._status(request_id, row["status"], "Completed", actor, "Separation completed.")
        self._db.commit()
        result = self.detail(actor, request_id)
        result["accessNote"] = None if login is None else "The employee is exited. The sign-in account is still active and must be deactivated from user administration."
        return result

    def _visible(self, actor: CurrentUser, mine: bool) -> list[dict[str, Any]]:
        if mine:
            if not actor.employee_id:
                return []
            where = "AND h.employee_id = :employee_id"
            params: dict[str, Any] = {"employee_id": actor.employee_id, "user_id": actor.id}
        elif self._hr(actor):
            where = ""
            params = {"user_id": actor.id}
        else:
            where = """
              AND (
                e.reporting_manager_id = :me
                OR d.head_employee_id = :me
                OR EXISTS (
                  SELECT 1 FROM core.approval_request mine
                  WHERE mine.document_type = N'SEPARATION' AND mine.document_id = h.id
                    AND mine.status = N'Pending' AND mine.approver_user_id = :user_id
                )
              )
            """
            params = {"me": actor.employee_id or 0, "user_id": actor.id}
        rows = self._rows(
            f"""
            SELECT h.id, h.employee_id, h.event_type, h.effective_date AS last_working_day, h.remarks, h.created_at,
                   e.employee_code, e.first_name, e.last_name, e.status AS employee_status,
                   d.name AS department_name, g.name AS designation_name,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS manager_name,
                   ISNULL(st.to_status, N'Submitted') AS status, st.changed_at AS updated_at
            FROM hr.employment_history h
            JOIN core.employee e ON e.id = h.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            LEFT JOIN hr.designation g ON g.id = e.designation_id
            LEFT JOIN core.employee m ON m.id = e.reporting_manager_id
            OUTER APPLY (
                SELECT TOP 1 to_status, changed_at
                FROM core.status_history
                WHERE entity_type = N'separation' AND entity_id = h.id
                ORDER BY id DESC
            ) st
            WHERE h.is_active = 1 AND h.event_type IN (N'Resigned', N'Terminated', N'Retired')
            {where}
            ORDER BY h.id DESC
            """,
            params,
        )
        for row in rows:
            notice, waiver, reason = self._parse(str(row.get("remarks") or ""))
            row["noticeDays"] = notice
            row["noticeWaiver"] = waiver
            row["reason"] = reason
            row["separationType"] = { "Resigned": "Resignation", "Terminated": "Termination", "Retired": "Retirement" }.get(row["eventType"], row["eventType"])
            row["fullName"] = f"{row.get('firstName') or ''} {row.get('lastName') or ''}".strip()
            row["resignationDate"] = str(row.get("createdAt") or "")[:10]
            row["canDecide"] = self._can_decide(actor, int(row["id"]))
        return rows

    def _request(self, request_id: int) -> dict[str, Any]:
        row = next((item for item in self._rows(
            """
            SELECT h.id, h.employee_id, h.event_type, h.effective_date AS last_working_day, h.remarks, h.created_at,
                   e.employee_code, e.first_name, e.last_name, e.status AS employee_status, e.date_of_joining,
                   d.name AS department_name, g.name AS designation_name,
                   LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS manager_name,
                   ISNULL(st.to_status, N'Submitted') AS status
            FROM hr.employment_history h
            JOIN core.employee e ON e.id = h.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            LEFT JOIN hr.designation g ON g.id = e.designation_id
            LEFT JOIN core.employee m ON m.id = e.reporting_manager_id
            OUTER APPLY (
                SELECT TOP 1 to_status FROM core.status_history
                WHERE entity_type = N'separation' AND entity_id = h.id ORDER BY id DESC
            ) st
            WHERE h.id = :id
            """,
            {"id": request_id},
        )), None)
        if row is None:
            raise NotFound("Separation request not found.")
        notice, waiver, reason = self._parse(str(row.get("remarks") or ""))
        row["noticeDays"] = notice
        row["noticeWaiver"] = waiver
        row["reason"] = reason
        row["separationType"] = {"Resigned": "Resignation", "Terminated": "Termination", "Retired": "Retirement"}.get(row["eventType"], row["eventType"])
        row["fullName"] = f"{row.get('firstName') or ''} {row.get('lastName') or ''}".strip()
        row["resignationDate"] = str(row.get("createdAt") or "")[:10]
        return row

    def _guard(self, actor: CurrentUser, employee_id: int) -> None:
        if self._hr(actor):
            return
        if actor.employee_id == employee_id:
            return
        employee = self._employee(employee_id)
        if actor.employee_id and int(employee.get("reportingManagerId") or 0) == int(actor.employee_id):
            return
        if actor.employee_id and int(employee.get("headEmployeeId") or 0) == int(actor.employee_id):
            return
        raise Forbidden("You can view only your own separation.")

    def _employee(self, employee_id: int) -> dict[str, Any]:
        row = self._one(
            """
            SELECT e.id, e.status, e.reporting_manager_id, d.head_employee_id
            FROM core.employee e
            LEFT JOIN hr.department d ON d.id = e.department_id
            WHERE e.id = :id
            """,
            {"id": employee_id},
        )
        if row is None:
            raise NotFound("Employee not found.")
        return row

    def _open_request(self, employee_id: int) -> dict[str, Any] | None:
        rows = [row for row in self._visible_employee(employee_id) if row["status"] in _OPEN or row["status"] == "Sent Back"]
        return rows[0] if rows else None

    def _visible_employee(self, employee_id: int) -> list[dict[str, Any]]:
        return self._rows(
            """
            SELECT h.id, h.created_at, h.remarks, ISNULL(st.to_status, N'Submitted') AS status
            FROM hr.employment_history h
            OUTER APPLY (
                SELECT TOP 1 to_status FROM core.status_history
                WHERE entity_type = N'separation' AND entity_id = h.id ORDER BY id DESC
            ) st
            WHERE h.employee_id = :id AND h.is_active = 1
              AND h.event_type IN (N'Resigned', N'Terminated', N'Retired')
            ORDER BY h.id DESC
            """,
            {"id": employee_id},
        )

    def _pending(self, request_id: int) -> dict[str, Any] | None:
        return self._one(
            """
            SELECT TOP 1 id, approval_level, approver_user_id
            FROM core.approval_request
            WHERE document_type = N'SEPARATION' AND document_id = :id AND status = N'Pending' AND is_active = 1
            ORDER BY approval_level, id DESC
            """,
            {"id": request_id},
        )

    def _can_decide(self, actor: CurrentUser, request_id: int) -> bool:
        pending = self._pending(request_id)
        if pending is None:
            return False
        if pending.get("approverUserId") and int(pending["approverUserId"]) == actor.id:
            return True
        if int(pending["approvalLevel"]) == 3 and self._hr(actor):
            return True
        return False

    def _queue(self, actor: CurrentUser, request_id: int, employee: dict[str, Any], level: int) -> None:
        approver_employee = None
        if level == 1:
            approver_employee = employee.get("reportingManagerId")
            if not approver_employee:
                raise ApiError("This employee has no reporting manager.")
        elif level == 2:
            approver_employee = employee.get("headEmployeeId")
            if not approver_employee:
                raise ApiError("This department has no head. Assign one before continuing this approval.")
        user_id = None
        if approver_employee:
            user = self._one("SELECT TOP 1 id FROM core.app_user WHERE employee_id=:id AND is_active=1", {"id": approver_employee})
            user_id = user["id"] if user else None
            if level < 3 and user_id is None:
                raise ApiError("The assigned approver has no active login.")
        self._insert(
            """
            INSERT INTO core.approval_request (
                document_type, document_id, approval_level, requested_by_user_id, requested_at,
                approver_user_id, status, created_by_user_id
            )
            OUTPUT INSERTED.id VALUES (
                N'SEPARATION', :document_id, :level, :requested_by, SYSUTCDATETIME(),
                :approver, N'Pending', :requested_by
            )
            """,
            {"document_id": request_id, "level": level, "requested_by": actor.id, "approver": user_id},
        )

    def _close_approval(self, approval_id: int, status: str, remarks: str, actor: CurrentUser) -> None:
        saved = self._db.execute(
            text(
                """
                UPDATE core.approval_request
                SET status=:status, remarks=:remarks, acted_at=SYSUTCDATETIME(),
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                OUTPUT INSERTED.id
                WHERE id=:id AND status=N'Pending'
                """
            ),
            {"id": approval_id, "status": status, "remarks": remarks[:500], "user_id": actor.id},
        ).scalar()
        if saved is None:
            raise ApiError("This approval has already been decided.")

    def _status(self, request_id: int, previous: str | None, status: str, actor: CurrentUser, remarks: str) -> None:
        self._exec(
            """
            INSERT INTO core.status_history (
                entity_type, entity_id, from_status, to_status, changed_by_user_id, changed_at, remarks
            ) VALUES (N'separation', :id, :previous, :status, :user_id, SYSUTCDATETIME(), :remarks)
            """,
            {"id": request_id, "previous": previous, "status": status[:30], "user_id": actor.id, "remarks": remarks[:500]},
        )

    def _ensure_clearance(self, actor: CurrentUser, employee_id: int, due: str) -> None:
        existing = self._one(
            "SELECT TOP 1 id FROM hr.onboarding_task WHERE employee_id=:id AND task_type=N'Offboarding' AND is_active=1",
            {"id": employee_id},
        )
        if existing:
            return
        employee = self._employee(employee_id)
        owners = {
            "Reporting Manager / HOD": employee.get("headEmployeeId") or employee.get("reportingManagerId"),
        }
        for name, description in _CLEARANCE:
            self._exec(
                """
                INSERT INTO hr.onboarding_task (
                    employee_id, task_type, task_name, owner_employee_id, due_date, status, created_by_user_id
                ) VALUES (:employee_id, N'Offboarding', :task_name, :owner, :due, N'Pending', :user_id)
                """,
                {
                    "employee_id": employee_id,
                    "task_name": f"{name}: {description}"[:200],
                    "owner": owners.get(name),
                    "due": due,
                    "user_id": actor.id,
                },
            )

    def _clearance(self, employee_id: int) -> list[dict[str, Any]]:
        rows = self._rows(
            """
            SELECT t.id, t.task_name, t.status, t.due_date, t.completed_at,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS owner_name
            FROM hr.onboarding_task t
            LEFT JOIN core.employee e ON e.id = t.owner_employee_id
            WHERE t.employee_id = :id AND t.task_type = N'Offboarding' AND t.is_active = 1
            ORDER BY t.id
            """,
            {"id": employee_id},
        )
        labels = {"Pending": "Pending", "Done": "Cleared", "Not applicable": "Rejected"}
        for row in rows:
            name, _, description = str(row.get("taskName") or "").partition(": ")
            row["department"] = name
            row["description"] = description or name
            row["label"] = labels.get(str(row.get("status") or ""), "Pending")
        return rows

    def _clearance_done(self, employee_id: int) -> bool:
        rows = self._clearance(employee_id)
        return bool(rows) and all(row["status"] in {"Done", "Not applicable"} for row in rows)

    def _prepare_settlement(self, actor: CurrentUser, employee_id: int, last_day: str, status: str = "Draft") -> None:
        figures = self._figures(employee_id, last_day)
        existing = self._one("SELECT id, status FROM hr.full_final_settlement WHERE employee_id=:id", {"id": employee_id})
        if existing and existing["status"] == "Paid":
            return
        params = {
            "employee_id": employee_id,
            "last_working_day": last_day,
            "leave_encashment": figures["leaveEncashment"],
            "gratuity": 0,
            "notice_recovery": figures["noticeRecovery"],
            "loan_recovery": figures["loanRecovery"],
            "net_payable": figures["netPayable"],
            "status": status,
            "user_id": actor.id,
        }
        if existing:
            if status == "Draft" and existing["status"] == "Approved":
                params["status"] = "Approved"
            self._exec(
                """
                UPDATE hr.full_final_settlement
                SET last_working_day=:last_working_day, leave_encashment=:leave_encashment, gratuity=:gratuity,
                    notice_recovery=:notice_recovery, loan_recovery=:loan_recovery, net_payable=:net_payable,
                    status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE employee_id=:employee_id AND status<>N'Paid'
                """,
                params,
            )
            return
        self._exec(
            """
            INSERT INTO hr.full_final_settlement (
                employee_id, last_working_day, leave_encashment, gratuity, notice_recovery, loan_recovery,
                net_payable, status, created_by_user_id
            ) VALUES (
                :employee_id, :last_working_day, :leave_encashment, :gratuity, :notice_recovery, :loan_recovery,
                :net_payable, :status, :user_id
            )
            """,
            params,
        )

    def _figures(self, employee_id: int, last_day: str) -> dict[str, float]:
        payslip = self._one(
            """
            SELECT TOP 1 net_pay, gross, total_deductions
            FROM hr.payslip
            WHERE employee_id=:id AND is_active=1
            ORDER BY id DESC
            """,
            {"id": employee_id},
        ) or {}
        net = float(payslip.get("netPay") or 0)
        daily = round(net / 30, 2) if net else 0
        leave = self._one(
            """
            SELECT ISNULL(SUM(closing), 0) AS days
            FROM hr.leave_balance
            WHERE employee_id=:id AND is_active=1 AND leave_year=YEAR(GETDATE())
            """,
            {"id": employee_id},
        ) or {}
        days = float(leave.get("days") or 0)
        loans = self._one(
            "SELECT ISNULL(SUM(balance), 0) AS amount FROM hr.employee_loan WHERE employee_id=:id AND status=N'Active' AND is_active=1",
            {"id": employee_id},
        ) or {}
        assets = self._one(
            """
            SELECT ISNULL(SUM(a.purchase_value), 0) AS amount
            FROM hr.asset_assignment s
            JOIN hr.asset a ON a.id = s.asset_id
            WHERE s.employee_id=:id AND s.returned_on IS NULL AND s.is_active=1
            """,
            {"id": employee_id},
        ) or {}
        request = self._open_request(employee_id) or {}
        notice, waiver, _reason = self._parse(str(request.get("remarks") or ""))
        recovery = 0.0
        if not waiver and daily and last_day:
            try:
                end = date.fromisoformat(last_day[:10])
                start = date.fromisoformat(str(request.get("createdAt") or last_day)[:10])
            except ValueError:
                start = end = date.today()
            shortfall = notice - (end - start).days
            if shortfall > 0:
                recovery = round(shortfall * daily, 2)
        encashment = round(max(days, 0) * daily, 2)
        loan_recovery = float(loans.get("amount") or 0)
        asset_recovery = float(assets.get("amount") or 0)
        net_payable = round(net + encashment - recovery - loan_recovery - asset_recovery, 2)
        return {
            "salaryPayable": net,
            "gross": float(payslip.get("gross") or 0),
            "deductions": float(payslip.get("totalDeductions") or 0),
            "leaveEncashment": encashment,
            "noticeRecovery": recovery,
            "loanRecovery": loan_recovery,
            "assetRecovery": asset_recovery,
            "netPayable": net_payable,
        }

    def _settlement(self, employee_id: int) -> dict[str, Any] | None:
        row = self._one(
            """
            SELECT id, employee_id, last_working_day, leave_encashment, gratuity, notice_recovery,
                   loan_recovery, net_payable, status, paid_on
            FROM hr.full_final_settlement WHERE employee_id=:id
            """,
            {"id": employee_id},
        )
        if row is None:
            return None
        figures = self._figures(employee_id, str(row.get("lastWorkingDay") or "")[:10] or date.today().isoformat())
        row["salaryPayable"] = figures["salaryPayable"]
        row["assetRecovery"] = figures["assetRecovery"]
        row["grossSettlement"] = round(figures["salaryPayable"] + float(row.get("leaveEncashment") or 0), 2)
        row["totalDeductions"] = round(float(row.get("noticeRecovery") or 0) + float(row.get("loanRecovery") or 0) + figures["assetRecovery"], 2)
        return row

    @staticmethod
    def _parse(remarks: str) -> tuple[int, bool, str]:
        parts = (remarks or "").split("|", 2)
        if len(parts) == 3 and parts[0].isdigit():
            return int(parts[0]), parts[1] == "1", parts[2]
        return 30, False, remarks

    @staticmethod
    def _stage_name(level: int) -> str:
        return {1: "Manager Approval", 2: "HOD Approval", 3: "HR Approval"}.get(level, "Submitted")
