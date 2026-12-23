"""Payslip preview and PDF. Branding is the employee's company, read at generation time."""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.request import urlopen
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import (
    Branch,
    Company,
    Department,
    Designation,
    Employee,
    EmployeeProfile,
    GstinRegistration,
    PayrollPayment,
    PayrollRun,
    Payslip,
    PayslipLine,
    SalaryComponent,
    SalaryStructure,
    SalaryStructureLine,
    State,
    StatusHistory,
)
from trishul_api.modules.core.employees.identity import reveal_pan
from trishul_api.modules.hr.payroll.cycle import payroll_cycle
from trishul_api.modules.hr.payroll.payment_ops import mask_account
from trishul_api.modules.hr.payroll.payslip_schemas import (
    PayslipAmountLine,
    PayslipCompany,
    PayslipDocument,
    PayslipListItem,
)

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def amount_in_words(amount: Decimal) -> str:
    """Indian grouping for the net pay line. The amount itself is not invented here."""
    value = Decimal(amount).quantize(Decimal("0.01"))
    rupees = int(value)
    paise = int((value - rupees) * 100)
    words = _indian(rupees) if rupees else "Zero"
    if paise:
        return f"Rupees {words} and Paise {_indian(paise)} Only"
    return f"Rupees {words} Only"


def _indian(value: int) -> str:
    if value < 20:
        return _ONES[value]
    if value < 100:
        rest = value % 10
        return _TENS[value // 10] + (f" {_ONES[rest]}" if rest else "")
    if value < 1000:
        rest = value % 100
        return _ONES[value // 100] + " Hundred" + (f" {_indian(rest)}" if rest else "")
    for size, name in ((10000000, "Crore"), (100000, "Lakh"), (1000, "Thousand")):
        if value >= size:
            rest = value % size
            return _indian(value // size) + f" {name}" + (f" {_indian(rest)}" if rest else "")
    return str(value)


def payslip_list(session: Session, month: date) -> list[PayslipListItem]:
    run = _run(session, month)
    if run is None or str(run.status) not in {"Paid", "Locked"}:
        return []
    rows = []
    for slip, employee, department, designation, company in _people(session, run):
        generated_at = _generated_at(session, int(slip.id))
        rows.append(
            PayslipListItem(
                employee_id=int(employee.id),
                employee_code=employee.employee_code,
                employee_name=_name(employee),
                company_id=int(company.id),
                company_name=company.legal_name,
                department=department,
                designation=designation,
                paid_days=slip.paid_days,
                lop_days=slip.lop_days,
                gross=slip.gross,
                deductions=slip.total_deductions,
                net_pay=slip.net_pay,
                generated=generated_at is not None,
                generated_at=generated_at,
                eligible=_has_success(session, int(slip.id)),
            )
        )
    rows.sort(key=lambda item: item.employee_code)
    return rows


def payslip_document(session: Session, month: date, employee_id: int) -> PayslipDocument:
    run = _run(session, month)
    if run is None or str(run.status) not in {"Paid", "Locked"}:
        raise ApiError("Payslip generation opens after bank payment is reconciled.")
    found = next((row for row in _people(session, run) if int(row[1].id) == employee_id), None)
    if found is None:
        raise NotFound("This employee is not in the selected payroll run.")
    slip, employee, department, designation, company = found
    profile = session.scalar(select(EmployeeProfile).where(EmployeeProfile.employee_id == employee.id))
    branch = session.get(Branch, employee.branch_id)
    start, end = payroll_cycle(run.period_month)
    earnings, deductions = _lines(session, slip, int(employee.id))
    generated_at = _generated_at(session, int(slip.id))
    return PayslipDocument(
        employee_id=int(employee.id),
        employee_code=employee.employee_code,
        employee_name=_name(employee),
        joining_date=employee.date_of_joining,
        designation=designation,
        department=department,
        location=branch.name if branch else None,
        bank_name=profile.bank_name if profile else None,
        account_masked=mask_account(profile.bank_account_no if profile else None),
        pan=reveal_pan(profile.pan) if profile else None,
        pf_number=None,
        pf_uan=profile.uan if profile else None,
        paid_days=slip.paid_days,
        lop_days=slip.lop_days,
        period_month=run.period_month,
        period_start=start,
        period_end=end,
        earnings=earnings,
        deductions=deductions,
        total_earnings=slip.gross,
        total_deductions=slip.total_deductions,
        net_pay=slip.net_pay,
        net_pay_words=amount_in_words(slip.net_pay),
        company=_company(session, company, branch),
        generated=generated_at is not None,
        generated_at=generated_at,
    )


def payslip_pdf(document: PayslipDocument) -> bytes:
    """PDF of the same company and figures shown in the preview."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        pageCompression=0,
    )
    story = _story(document)
    doc.build(story)
    return buffer.getvalue()


def _story(document: PayslipDocument) -> list[object]:
    company = document.company
    title = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=13, alignment=TA_CENTER, leading=16)
    center = ParagraphStyle("center", fontName="Helvetica", fontSize=8, alignment=TA_CENTER, leading=11)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=8, leading=10)
    right = ParagraphStyle("right", fontName="Helvetica", fontSize=8, alignment=TA_RIGHT, leading=10)
    bold = ParagraphStyle("bold", fontName="Helvetica-Bold", fontSize=8, leading=10)
    logo = _logo(company.logo_url)
    heading = [Paragraph(escape(company.name or ""), title)]
    address = _address(company)
    if address:
        heading.append(Paragraph(escape(address).replace("\n", "<br/>"), center))
    month = document.period_month.strftime("%b %Y")
    heading.append(Spacer(1, 2 * mm))
    heading.append(Paragraph(f"Payslip for the month of {escape(month)}", ParagraphStyle("month", parent=title, fontSize=11)))
    header = Table([[logo or "", heading]], colWidths=[28 * mm, 158 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    facts = [
        ["Name:", document.employee_name, "Employee No:", document.employee_code],
        ["Joining Date:", _date(document.joining_date), "Bank Name:", document.bank_name or "—"],
        ["Designation:", document.designation or "—", "Bank Account No:", document.account_masked or "—"],
        ["Department:", document.department or "—", "PAN Number:", document.pan or "—"],
        ["Location:", document.location or "—", "PF No:", document.pf_number or "—"],
        ["Effective working days:", f"{document.paid_days}", "PF UAN:", document.pf_uan or "—"],
        ["Total LOP days:", f"{document.lop_days}", "", ""],
    ]
    info = Table(facts, colWidths=[38 * mm, 55 * mm, 38 * mm, 55 * mm])
    info.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.black),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f4f7fb")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f4f7fb")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    earn_rows = [["Earnings", "Master", "Amount", "Deductions", "Amount"]]
    width = max(len(document.earnings), len(document.deductions), 1)
    for index in range(width):
        earning = document.earnings[index] if index < len(document.earnings) else None
        deduction = document.deductions[index] if index < len(document.deductions) else None
        earn_rows.append([
            earning.name if earning else "",
            f"{earning.master:.2f}" if earning else "",
            f"{earning.amount:.2f}" if earning else "",
            deduction.name if deduction else "",
            f"{deduction.amount:.2f}" if deduction else "",
        ])
    earn_rows.append(["Total Earnings", "", f"{document.total_earnings:.2f}", "Total Deductions", f"{document.total_deductions:.2f}"])
    grid = Table(earn_rows, colWidths=[46 * mm, 28 * mm, 28 * mm, 46 * mm, 38 * mm])
    grid.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef6")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.black),
        ("ALIGN", (1, 1), (2, -1), "RIGHT"),
        ("ALIGN", (4, 1), (4, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    net = Table(
        [[Paragraph("Net Pay for the Month", bold), Paragraph(f"{document.net_pay:.2f}", ParagraphStyle("net", parent=right, fontName="Helvetica-Bold", fontSize=11))]],
        colWidths=[148 * mm, 38 * mm],
    )
    net.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, colors.black), ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc"))]))
    footer = ParagraphStyle("footer", fontName="Helvetica-Oblique", fontSize=8, alignment=TA_CENTER, leading=11)
    return [
        header,
        Spacer(1, 3 * mm),
        info,
        Spacer(1, 3 * mm),
        grid,
        Spacer(1, 2 * mm),
        net,
        Paragraph(f"({escape(document.net_pay_words)})", small),
        Spacer(1, 6 * mm),
        Paragraph("This is a system generated payslip and does not require signature.", footer),
    ]


def _logo(url: str | None) -> Image | str:
    raw = _logo_bytes(url)
    if raw is None:
        return ""
    reader = ImageReader(io.BytesIO(raw))
    width, height = reader.getSize()
    if not width or not height:
        return ""
    max_w, max_h = 22 * mm, 18 * mm
    scale = min(max_w / float(width), max_h / float(height))
    return Image(io.BytesIO(raw), width=float(width) * scale, height=float(height) * scale)


def _logo_bytes(url: str | None) -> bytes | None:
    if not url:
        return None
    try:
        if url.startswith(("http://", "https://")):
            with urlopen(url, timeout=5) as response:  # noqa: S310
                kind = response.headers.get_content_type()
                if kind and not kind.startswith("image/"):
                    return None
                return response.read(2_000_000)
        path = Path(url)
        if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            return path.read_bytes()
    except Exception:
        return None
    return None


def _address(company: PayslipCompany) -> str:
    place = ", ".join(part for part in (company.address, company.city, company.state, company.pin_code, company.country) if part)
    marks = [f"GSTIN: {company.gstin}" if company.gstin else "", f"PAN: {company.pan}" if company.pan else ""]
    tail = " | ".join(part for part in marks if part)
    return "\n".join(part for part in (place, tail) if part)


def _lines(session: Session, slip: Payslip, employee_id: int) -> tuple[list[PayslipAmountLine], list[PayslipAmountLine]]:
    rows = session.execute(
        select(SalaryComponent.code, SalaryComponent.name, SalaryComponent.component_type, PayslipLine.amount, SalaryComponent.display_order)
        .join(SalaryComponent, SalaryComponent.id == PayslipLine.salary_component_id)
        .where(PayslipLine.payslip_id == slip.id, PayslipLine.is_active == True)  # noqa: E712
        .order_by(SalaryComponent.display_order, SalaryComponent.code)
    ).all()
    masters = _masters(session, employee_id)
    earnings: list[PayslipAmountLine] = []
    deductions: list[PayslipAmountLine] = []
    for code, name, kind, amount, _order in rows:
        line = PayslipAmountLine(code=code, name=name, master=masters.get(code, amount), amount=amount)
        if kind == "Employee Deduction":
            deductions.append(line)
        elif kind in {"Earning", "Reimbursement"}:
            earnings.append(line)
    return earnings, deductions


def _masters(session: Session, employee_id: int) -> dict[str, Decimal]:
    structure_id = session.scalar(
        select(SalaryStructure.id)
        .where(SalaryStructure.employee_id == employee_id, SalaryStructure.is_active == True, SalaryStructure.approval_status == "Approved")  # noqa: E712
        .order_by(SalaryStructure.effective_from.desc())
    )
    if structure_id is None:
        return {}
    rows = session.execute(
        select(SalaryComponent.code, SalaryStructureLine.monthly_amount)
        .join(SalaryComponent, SalaryComponent.id == SalaryStructureLine.salary_component_id)
        .where(SalaryStructureLine.salary_structure_id == structure_id, SalaryStructureLine.monthly_amount.is_not(None))
    ).all()
    return {code: amount for code, amount in rows if amount is not None}


def _company(session: Session, company: Company, branch: Branch | None) -> PayslipCompany:
    state = session.get(State, company.state_id) if company.state_id else None
    gstin = None
    if branch is not None and branch.gstin_registration_id:
        gstin = session.scalar(select(GstinRegistration.gstin).where(GstinRegistration.id == branch.gstin_registration_id))
    if not gstin:
        gstin = session.scalar(
            select(GstinRegistration.gstin)
            .where(GstinRegistration.company_id == company.id, GstinRegistration.is_active == True)  # noqa: E712
            .order_by(GstinRegistration.id)
        )
    return PayslipCompany(
        company_id=int(company.id),
        name=company.legal_name,
        address=company.address,
        city=None,
        state=state.name if state else None,
        pin_code=None,
        country=None,
        gstin=gstin,
        pan=company.pan,
        logo_url=company.logo_url,
    )


def _people(session: Session, run: PayrollRun):
    return session.execute(
        select(Payslip, Employee, Department.name, Designation.name, Company)
        .join(Employee, Employee.id == Payslip.employee_id)
        .join(Company, Company.id == Employee.company_id)
        .outerjoin(Department, Department.id == Employee.department_id)
        .outerjoin(Designation, Designation.id == Employee.designation_id)
        .where(Payslip.payroll_run_id == run.id, Payslip.is_active == True)  # noqa: E712
    ).all()


def _run(session: Session, month: date) -> PayrollRun | None:
    return session.scalar(
        select(PayrollRun).where(PayrollRun.period_month == month.replace(day=1), PayrollRun.is_active == True).order_by(PayrollRun.id)  # noqa: E712
    )


def _generated_at(session: Session, payslip_id: int):
    return session.scalar(
        select(StatusHistory.changed_at)
        .where(StatusHistory.entity_type == "hr.payslip", StatusHistory.entity_id == payslip_id, StatusHistory.to_status == "Generated")
        .order_by(StatusHistory.id.desc())
    )


def _has_success(session: Session, payslip_id: int) -> bool:
    found = session.scalar(
        select(PayrollPayment.id).where(
            PayrollPayment.payslip_id == payslip_id,
            PayrollPayment.status == "Success",
            PayrollPayment.is_active == True,  # noqa: E712
        )
    )
    return found is not None


def _name(employee: Employee) -> str:
    return f"{employee.first_name} {employee.last_name or ''}".strip()


def _date(value: date | None) -> str:
    return value.strftime("%d %b %Y") if value else "—"
