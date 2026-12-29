"""Insert sample employee transfer requests on TrishulDev for the transfer list.

Uses existing active employees. Does not create employee masters and does not change
live postings. Refuses every database except TrishulDev. Safe to run more than once.

    .venv\\Scripts\\python.exe -m scripts.seed_employee_transfers
"""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

# Live employee codes already on TrishulDev. Each code is used once.
SAMPLES = [
    {
        "transfer_no": "TRF/2026/0001",
        "employee_code": "EMP0001",
        "transfer_type": "Inter-Department",
        "to_department": "HR",
        "to_branch": None,
        "effective_date": date(2026, 12, 28),
        "reason": "Department requirement",
        "remarks": "Move to HR support.",
        "status": "Draft",
        "stage": "Draft",
        "approvals": [],
    },
    {
        "transfer_no": "TRF/2026/0002",
        "employee_code": "EMP0002",
        "transfer_type": "Inter-Department",
        "to_department": "OPERATION",
        "to_branch": None,
        "effective_date": date(2026, 12, 30),
        "reason": "Operations support",
        "remarks": "Waiting for department head.",
        "status": "Pending",
        "stage": "HodApproval",
        "approvals": [("HodApproval", "HOD", "Pending")],
    },
    {
        "transfer_no": "TRF/2026/0003",
        "employee_code": "EMP0003",
        "transfer_type": "Inter-Location",
        "to_department": None,
        "to_branch": "Bhubaneswar",
        "effective_date": date(2027, 1, 5),
        "reason": "Site requirement",
        "remarks": "Waiting for department head.",
        "status": "Pending",
        "stage": "HodApproval",
        "approvals": [("HodApproval", "HOD", "Pending")],
    },
    {
        "transfer_no": "TRF/2026/0004",
        "employee_code": "EMP0004",
        "transfer_type": "Inter-Department",
        "to_department": "SALES",
        "to_branch": None,
        "effective_date": date(2026, 12, 26),
        "reason": "Sales support",
        "remarks": "HOD approved. Waiting for HR.",
        "status": "Pending",
        "stage": "HrApproval",
        "approvals": [("HodApproval", "HOD", "Approved"), ("HrApproval", "HR", "Pending")],
    },
    {
        "transfer_no": "TRF/2026/0005",
        "employee_code": "EMP0005",
        "transfer_type": "Inter-Location",
        "to_department": None,
        "to_branch": "Cuttack",
        "effective_date": date(2027, 1, 15),
        "reason": "Branch staffing",
        "remarks": "Approved and scheduled.",
        "status": "Approved",
        "stage": "Scheduled",
        "order_no": "TRF-ORD/2026/0001",
        "approvals": [("HodApproval", "HOD", "Approved"), ("HrApproval", "HR", "Approved")],
    },
    {
        "transfer_no": "TRF/2026/0006",
        "employee_code": "EMP0009",
        "transfer_type": "Inter-Plant",
        "to_department": None,
        "to_branch": "Angul",
        "effective_date": date(2026, 12, 20),
        "reason": "Plant requirement",
        "remarks": "Rejected by department head.",
        "status": "Rejected",
        "stage": "HodApproval",
        "decision_remarks": "Current site still needs this engineer.",
        "approvals": [("HodApproval", "HOD", "Rejected")],
    },
    {
        "transfer_no": "TRF/2026/0007",
        "employee_code": "EMP0015",
        "transfer_type": "Inter-Department",
        "to_department": "Maintainance",
        "to_branch": None,
        "effective_date": date(2027, 1, 8),
        "reason": "Maintenance support",
        "remarks": "Waiting for HR verification.",
        "status": "Pending",
        "stage": "HrApproval",
        "approvals": [("HodApproval", "HOD", "Approved"), ("HrApproval", "HR", "Pending")],
    },
    {
        "transfer_no": "TRF/2026/0008",
        "employee_code": "EMP0016",
        "transfer_type": "Inter-Location",
        "to_department": None,
        "to_branch": "Head office",
        "effective_date": date(2027, 2, 1),
        "reason": "Head office support",
        "remarks": "Draft saved for later.",
        "status": "Draft",
        "stage": "Draft",
        "approvals": [],
    },
]


def _one(connection, sql: str, **params):
    return connection.execute(text(sql), params).first()


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to insert because this is not TrishulDev.")

        initiator = _one(
            connection,
            """
            SELECT TOP 1 u.id
            FROM core.app_user u
            JOIN core.employee e ON e.id = u.employee_id
            WHERE u.is_active = 1 AND e.status = N'Active'
            ORDER BY CASE WHEN e.employee_code = N'EMP0001' THEN 1 ELSE 0 END, u.id
            """,
        )
        # Prefer the HR-linked login when it exists, without printing the username.
        hr_user = _one(
            connection,
            """
            SELECT TOP 1 u.id
            FROM core.app_user u
            JOIN core.user_role ur ON ur.app_user_id = u.id
            JOIN core.role_permission rp ON rp.role_id = ur.role_id
            JOIN core.permission p ON p.id = rp.permission_id
            WHERE u.is_active = 1 AND p.code = N'core.employee.manage'
            ORDER BY u.id
            """,
        )
        user_id = (hr_user or initiator).id

        inserted = 0
        for sample in SAMPLES:
            exists = connection.execute(
                text("SELECT id FROM hr.employee_transfer WHERE transfer_no = :transfer_no"),
                {"transfer_no": sample["transfer_no"]},
            ).scalar()
            if exists:
                print("exists", sample["transfer_no"], flush=True)
                continue

            employee = _one(
                connection,
                """
                SELECT e.id, e.company_id, e.branch_id, e.department_id, e.designation_id,
                       e.reporting_manager_id, d.head_employee_id
                FROM core.employee e
                LEFT JOIN hr.department d ON d.id = e.department_id
                WHERE e.employee_code = :code AND e.status = N'Active' AND e.is_active = 1
                """,
                code=sample["employee_code"],
            )
            if employee is None:
                raise SystemExit(f"Active employee {sample['employee_code']} was not found.")

            to_department_id = employee.department_id
            if sample["to_department"]:
                department = _one(
                    connection,
                    "SELECT id FROM hr.department WHERE name = :name",
                    name=sample["to_department"],
                )
                if department is None:
                    raise SystemExit(f"Department {sample['to_department']} was not found.")
                to_department_id = department.id

            to_branch_id = employee.branch_id
            if sample["to_branch"]:
                branch = _one(
                    connection,
                    "SELECT id FROM core.branch WHERE name = :name",
                    name=sample["to_branch"],
                )
                if branch is None:
                    # Fall back to another live branch so the sample still inserts.
                    branch = _one(
                        connection,
                        """
                        SELECT TOP 1 id FROM core.branch
                        WHERE id <> :branch_id
                        ORDER BY name
                        """,
                        branch_id=employee.branch_id,
                    )
                to_branch_id = branch.id

            now = datetime.utcnow().replace(microsecond=0)
            connection.execute(
                text(
                    """
                    INSERT INTO hr.employee_transfer (
                        transfer_no, employee_id, transfer_type,
                        from_company_id, to_company_id, from_branch_id, to_branch_id,
                        from_department_id, to_department_id, from_designation_id, to_designation_id,
                        from_manager_id, to_manager_id, effective_date, reason, remarks,
                        status, stage, hod_employee_id, initiated_by_user_id, requested_at,
                        decision_remarks, order_no, created_by_user_id
                    ) VALUES (
                        :transfer_no, :employee_id, :transfer_type,
                        :company_id, :company_id, :from_branch_id, :to_branch_id,
                        :from_department_id, :to_department_id, :designation_id, :designation_id,
                        :manager_id, :manager_id, :effective_date, :reason, :remarks,
                        :status, :stage, :hod_employee_id, :user_id, :requested_at,
                        :decision_remarks, :order_no, :user_id
                    )
                    """
                ),
                {
                    "transfer_no": sample["transfer_no"],
                    "employee_id": employee.id,
                    "transfer_type": sample["transfer_type"],
                    "company_id": employee.company_id,
                    "from_branch_id": employee.branch_id,
                    "to_branch_id": to_branch_id,
                    "from_department_id": employee.department_id,
                    "to_department_id": to_department_id,
                    "designation_id": employee.designation_id,
                    "manager_id": employee.reporting_manager_id,
                    "effective_date": sample["effective_date"],
                    "reason": sample["reason"],
                    "remarks": sample["remarks"],
                    "status": sample["status"],
                    "stage": sample["stage"],
                    "hod_employee_id": employee.head_employee_id,
                    "user_id": user_id,
                    "requested_at": now,
                    "decision_remarks": sample.get("decision_remarks"),
                    "order_no": sample.get("order_no"),
                },
            )
            transfer_id = connection.execute(
                text("SELECT id FROM hr.employee_transfer WHERE transfer_no = :transfer_no"),
                {"transfer_no": sample["transfer_no"]},
            ).scalar()
            for stage, role, status in sample["approvals"]:
                connection.execute(
                    text(
                        """
                        INSERT INTO hr.employee_transfer_approval (
                            transfer_id, stage, approver_employee_id, approver_role, status, remarks
                        ) VALUES (
                            :transfer_id, :stage, :approver_employee_id, :role, :status, :remarks
                        )
                        """
                    ),
                    {
                        "transfer_id": transfer_id,
                        "stage": stage,
                        "approver_employee_id": employee.head_employee_id if role == "HOD" else None,
                        "role": role,
                        "status": status,
                        "remarks": sample.get("decision_remarks") if status == "Rejected" else None,
                    },
                )
            inserted += 1
            print("inserted", sample["transfer_no"], sample["employee_code"], sample["status"], flush=True)

        total = connection.execute(text("SELECT COUNT(*) FROM hr.employee_transfer")).scalar()
        print("inserted_now", inserted, "total", total, flush=True)


if __name__ == "__main__":
    main()
