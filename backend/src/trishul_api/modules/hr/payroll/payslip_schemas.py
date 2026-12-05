"""Payslip document for one employee. Company fields come from that employee's company."""

from datetime import date, datetime
from decimal import Decimal

from trishul_api.common.schemas import ApiModel


class PayslipCompany(ApiModel):
    company_id: int
    name: str
    address: str | None
    city: str | None
    state: str | None
    pin_code: str | None
    country: str | None
    gstin: str | None
    pan: str | None
    logo_url: str | None


class PayslipAmountLine(ApiModel):
    code: str
    name: str
    master: Decimal
    amount: Decimal


class PayslipDocument(ApiModel):
    employee_id: int
    employee_code: str
    employee_name: str
    joining_date: date | None
    designation: str | None
    department: str | None
    location: str | None
    bank_name: str | None
    account_masked: str | None
    pan: str | None
    pf_number: str | None
    pf_uan: str | None
    paid_days: Decimal
    lop_days: Decimal
    period_month: date
    period_start: date
    period_end: date
    earnings: list[PayslipAmountLine]
    deductions: list[PayslipAmountLine]
    total_earnings: Decimal
    total_deductions: Decimal
    net_pay: Decimal
    net_pay_words: str
    company: PayslipCompany
    generated: bool
    generated_at: datetime | None


class PayslipListItem(ApiModel):
    employee_id: int
    employee_code: str
    employee_name: str
    company_id: int
    company_name: str
    department: str | None
    designation: str | None
    paid_days: Decimal
    lop_days: Decimal
    gross: Decimal
    deductions: Decimal
    net_pay: Decimal
    generated: bool
    generated_at: datetime | None
    eligible: bool
