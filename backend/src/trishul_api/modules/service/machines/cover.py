"""Insurance and finance on a machine (core.machine_insurance, core.machine_finance), client point 68.

A renewal or a new loan is a new row, so the machine's past policies and loans stay on record. A row typed in
by mistake is removed (is_active = 0), not deleted. Loans are from the banks / NBFCs in pre.financer, the same
list Pre-Sales uses for loan applications.

Each row has a status worked out from today's date: a policy or loan ending within EXPIRY_WARNING_DAYS shows
as expiring / ending soon; the same window drives the expiry alerts (point 69).
"""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import Financer, MachineFinance, MachineInsurance

EXPIRY_WARNING_DAYS = 30

InsuranceStatus = Literal["Upcoming", "Active", "Expiring soon", "Expired"]
FinanceStatus = Literal["Upcoming", "Running", "Ending soon", "Ended", "Closed"]


class MachineInsuranceIn(InputModel):
    insurer_name: str = Field(min_length=1, max_length=120)
    policy_number: str | None = Field(None, max_length=60)
    cover_type: str | None = Field(None, max_length=60, description="Comprehensive, third party, fire and theft...")
    start_date: dt.date | None = None
    end_date: dt.date = Field(description="Last day the policy covers the machine.")
    insured_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    premium: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    remarks: str | None = Field(None, max_length=500)


class MachineFinanceIn(InputModel):
    financer_id: int = Field(gt=0)
    loan_account_no: str | None = Field(None, max_length=60)
    loan_amount: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    emi_amount: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    start_date: dt.date | None = Field(None, description="First EMI date.")
    end_date: dt.date = Field(description="Last EMI date.")
    closed_on: dt.date | None = Field(None, description="Set when the loan was paid off (early or on time).")
    remarks: str | None = Field(None, max_length=500)


class MachineInsuranceOut(ApiModel):
    id: int
    insurer_name: str
    policy_number: str | None
    cover_type: str | None
    start_date: dt.date | None
    end_date: dt.date
    insured_value: Decimal | None
    premium: Decimal | None
    remarks: str | None
    status: InsuranceStatus
    days_left: int = Field(description="Days from today to the end date; negative once expired.")
    row_version: RowVersion


class MachineFinanceOut(ApiModel):
    id: int
    financer_id: int
    financer_name: str
    loan_account_no: str | None
    loan_amount: Decimal | None
    emi_amount: Decimal | None
    start_date: dt.date | None
    end_date: dt.date
    closed_on: dt.date | None
    remarks: str | None
    status: FinanceStatus
    days_left: int = Field(description="Days from today to the last EMI date; negative once ended.")
    row_version: RowVersion


class MachineCover(ApiModel):
    """A machine's insurance policies and loans, latest first."""

    insurance: list[MachineInsuranceOut]
    finance: list[MachineFinanceOut]


class FinancerOption(ApiModel):
    id: int
    name: str
    financer_type: str


def insurance_status(start: dt.date | None, end: dt.date, today: dt.date) -> InsuranceStatus:
    if end < today:
        return "Expired"
    if start is not None and start > today:
        return "Upcoming"
    return "Expiring soon" if (end - today).days <= EXPIRY_WARNING_DAYS else "Active"


def finance_status(start: dt.date | None, end: dt.date, closed_on: dt.date | None, today: dt.date) -> FinanceStatus:
    if closed_on is not None and closed_on <= today:
        return "Closed"
    if end < today:
        return "Ended"
    if start is not None and start > today:
        return "Upcoming"
    return "Ending soon" if (end - today).days <= EXPIRY_WARNING_DAYS else "Running"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


class MachineCovers:
    def __init__(self, db: Session, actor_id: int, today: dt.date | None = None) -> None:
        self._db = db
        self._actor_id = actor_id
        self._today = today or dt.date.today()

    # ------------------------------------------------------------------ read
    def cover(self, machine_id: int) -> MachineCover:
        policies = self._db.scalars(
            select(MachineInsurance)
            .where(MachineInsurance.machine_unit_id == machine_id, MachineInsurance.is_active)
            .order_by(MachineInsurance.end_date.desc(), MachineInsurance.id.desc())
        ).all()
        loans = self._db.execute(
            select(MachineFinance, Financer.name)
            .join(Financer, Financer.id == MachineFinance.financer_id)
            .where(MachineFinance.machine_unit_id == machine_id, MachineFinance.is_active)
            .order_by(MachineFinance.end_date.desc(), MachineFinance.id.desc())
        ).all()
        return MachineCover(
            insurance=[self._insurance_out(p) for p in policies],
            finance=[self._finance_out(loan, name) for loan, name in loans],
        )

    def financer_options(self) -> list[FinancerOption]:
        rows = self._db.scalars(select(Financer).where(Financer.is_active).order_by(Financer.name)).all()
        return [FinancerOption(id=r.id, name=r.name, financer_type=r.financer_type) for r in rows]

    def insurance_machine(self, insurance_id: int) -> int:
        return self._insurance(insurance_id).machine_unit_id

    def finance_machine(self, finance_id: int) -> int:
        return self._finance(finance_id).machine_unit_id

    # ------------------------------------------------------------------ insurance
    def add_insurance(self, machine_id: int, data: MachineInsuranceIn) -> None:
        row = MachineInsurance(machine_unit_id=machine_id, created_by_user_id=self._actor_id)
        self._fill_insurance(row, data)
        self._db.add(row)
        self._db.commit()

    def update_insurance(self, insurance_id: int, expected: bytes, data: MachineInsuranceIn) -> None:
        row = self._insurance(insurance_id)
        check_row_version(row.row_version, expected)
        self._fill_insurance(row, data)
        self._touch(row)
        self._db.commit()

    def remove_insurance(self, insurance_id: int) -> None:
        row = self._insurance(insurance_id)
        row.is_active = False
        self._touch(row)
        self._db.commit()

    # ------------------------------------------------------------------ finance
    def add_finance(self, machine_id: int, data: MachineFinanceIn) -> None:
        self._check_financer(data.financer_id, current=None)
        row = MachineFinance(machine_unit_id=machine_id, created_by_user_id=self._actor_id)
        self._fill_finance(row, data)
        self._db.add(row)
        self._db.commit()

    def update_finance(self, finance_id: int, expected: bytes, data: MachineFinanceIn) -> None:
        row = self._finance(finance_id)
        check_row_version(row.row_version, expected)
        self._check_financer(data.financer_id, current=row.financer_id)
        self._fill_finance(row, data)
        self._touch(row)
        self._db.commit()

    def remove_finance(self, finance_id: int) -> None:
        row = self._finance(finance_id)
        row.is_active = False
        self._touch(row)
        self._db.commit()

    # ------------------------------------------------------------------ helpers
    def _insurance(self, insurance_id: int) -> MachineInsurance:
        row = self._db.get(MachineInsurance, insurance_id)
        if row is None or not row.is_active:
            raise NotFound("Insurance policy not found.")
        return row

    def _finance(self, finance_id: int) -> MachineFinance:
        row = self._db.get(MachineFinance, finance_id)
        if row is None or not row.is_active:
            raise NotFound("Loan not found.")
        return row

    def _check_financer(self, financer_id: int, current: int | None) -> None:
        """A new loan needs an active financer; an existing loan may keep one that has since been deactivated."""
        financer = self._db.get(Financer, financer_id)
        if financer is None or (not financer.is_active and financer_id != current):
            raise ApiError(
                "That financer doesn't exist.", errors={"financerId": [f"Unknown or inactive {financer_id}"]}
            )

    @staticmethod
    def _check_dates(start: dt.date | None, end: dt.date, start_field: str) -> None:
        if start is not None and start > end:
            raise ApiError("The start date is after the end date.", errors={start_field: ["After the end date."]})

    def _fill_insurance(self, row: MachineInsurance, data: MachineInsuranceIn) -> None:
        self._check_dates(data.start_date, data.end_date, "startDate")
        row.insurer_name = data.insurer_name
        row.policy_number = data.policy_number or None
        row.cover_type = data.cover_type or None
        row.start_date = data.start_date
        row.end_date = data.end_date
        row.insured_value = data.insured_value
        row.premium = data.premium
        row.remarks = data.remarks or None

    def _fill_finance(self, row: MachineFinance, data: MachineFinanceIn) -> None:
        self._check_dates(data.start_date, data.end_date, "startDate")
        if data.closed_on is not None and data.start_date is not None and data.closed_on < data.start_date:
            raise ApiError("The loan can't close before it starts.", errors={"closedOn": ["Before the start date."]})
        row.financer_id = data.financer_id
        row.loan_account_no = data.loan_account_no or None
        row.loan_amount = data.loan_amount
        row.emi_amount = data.emi_amount
        row.start_date = data.start_date
        row.end_date = data.end_date
        row.closed_on = data.closed_on
        row.remarks = data.remarks or None

    def _touch(self, row: MachineInsurance | MachineFinance) -> None:
        row.updated_at = _now()
        row.updated_by_user_id = self._actor_id

    def _insurance_out(self, row: MachineInsurance) -> MachineInsuranceOut:
        return MachineInsuranceOut(
            id=row.id,
            insurer_name=row.insurer_name,
            policy_number=row.policy_number,
            cover_type=row.cover_type,
            start_date=row.start_date,
            end_date=row.end_date,
            insured_value=row.insured_value,
            premium=row.premium,
            remarks=row.remarks,
            status=insurance_status(row.start_date, row.end_date, self._today),
            days_left=(row.end_date - self._today).days,
            row_version=row.row_version,
        )

    def _finance_out(self, row: MachineFinance, financer_name: str) -> MachineFinanceOut:
        return MachineFinanceOut(
            id=row.id,
            financer_id=row.financer_id,
            financer_name=financer_name,
            loan_account_no=row.loan_account_no,
            loan_amount=row.loan_amount,
            emi_amount=row.emi_amount,
            start_date=row.start_date,
            end_date=row.end_date,
            closed_on=row.closed_on,
            remarks=row.remarks,
            status=finance_status(row.start_date, row.end_date, row.closed_on, self._today),
            days_left=(row.end_date - self._today).days,
            row_version=row.row_version,
        )
