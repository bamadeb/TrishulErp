"""Offer letter PDF. Salary is included only when the caller already checked permission."""

import re
from datetime import date, datetime
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_NAVY = colors.HexColor("#0f2744")
_BLUE = colors.HexColor("#1d4ed8")
_LINE = colors.HexColor("#dbe3ee")
_MUTED = colors.HexColor("#475569")
_ROW = colors.HexColor("#f8fafc")

_BODY = ParagraphStyle("letter", fontName="Times-Roman", fontSize=11, leading=15, textColor=_NAVY, alignment=TA_JUSTIFY)
_BOLD = ParagraphStyle("letter-bold", parent=_BODY, fontName="Times-Bold", alignment=TA_CENTER)
_SMALL = ParagraphStyle("letter-small", parent=_BODY, fontName="Times-Roman", fontSize=9, leading=12, textColor=_MUTED, alignment=TA_CENTER)
_RIGHT = ParagraphStyle("letter-right", parent=_BODY, fontName="Times-Roman", fontSize=10, leading=13, alignment=TA_RIGHT)
_LABEL = ParagraphStyle("letter-label", fontName="Times-Bold", fontSize=10, leading=13, textColor=_MUTED)
_VALUE = ParagraphStyle("letter-value", fontName="Times-Roman", fontSize=10.5, leading=13, textColor=_NAVY)
_SIGN = ParagraphStyle("letter-sign", fontName="Times-Roman", fontSize=11, leading=14, textColor=_NAVY)


def _text(value: object) -> str:
    return escape("" if value is None else str(value))


def _long_date(value: object) -> str:
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text).strftime("%d %b %Y")
    except ValueError:
        return text or "—"


def _inr(amount: object) -> str:
    try:
        whole = int(round(float(amount or 0)))
    except (TypeError, ValueError):
        return "—"
    if whole <= 0:
        return "—"
    text = str(whole)
    if len(text) > 3:
        head, tail = text[:-3], text[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        text = f"{head},{tail}"
    return f"Rs. {text}"


def _words(amount: object) -> str:
    try:
        number = int(round(float(amount or 0)))
    except (TypeError, ValueError):
        return ""
    if number <= 0:
        return ""
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
            "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def two(value: int) -> str:
        if value < 20:
            return ones[value]
        return f"{tens[value // 10]} {ones[value % 10]}".strip()

    parts: list[str] = []
    for name, size in (("Crore", 10000000), ("Lakh", 100000), ("Thousand", 1000)):
        count, number = divmod(number, size)
        if count:
            parts.append(f"{two(count)} {name}")
    if number >= 100:
        parts.append(f"{ones[number // 100]} Hundred")
        number %= 100
    if number:
        parts.append(two(number))
    return f"{' '.join(parts)} Rupees only"


def offer_pdf(letter: dict[str, object]) -> bytes:
    company = str(letter.get("company") or "Trishul")
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"Offer {letter.get('offerNo') or ''}", author=company,
    )
    rows = [
        ["Position", letter.get("jobTitle") or "—", "Designation", letter.get("designation") or "—"],
        ["Department", letter.get("department") or "—", "Place of posting", letter.get("branch") or "—"],
        ["Employment type", letter.get("employmentType") or "—", "Reporting to", letter.get("reportingTo") or "—"],
        ["Annual CTC", _inr(letter.get("annualCtc")), "Date of joining", _long_date(letter.get("joiningDate"))],
        ["Notice period", f"{letter.get('noticeDays')} days" if letter.get("noticeDays") else "—", "Offer valid until", _long_date(letter.get("validUntil"))],
    ]
    table = Table(
        [[Paragraph(_text(cell), _LABEL if index % 2 == 0 else _VALUE) for index, cell in enumerate(row)] for row in rows],
        colWidths=[32 * mm, 55 * mm, 36 * mm, 51 * mm],
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), _ROW),
        ("BACKGROUND", (2, 0), (2, -1), _ROW),
        ("BOX", (0, 0), (-1, -1), 0.4, _LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, _LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    salary = _inr(letter.get("annualCtc"))
    words = _words(letter.get("annualCtc"))
    story = [
        Paragraph(_text(company), ParagraphStyle("co", fontName="Times-Bold", fontSize=18, leading=22, textColor=_NAVY, alignment=TA_CENTER)),
        Paragraph("OFFER OF EMPLOYMENT", ParagraphStyle("ttl", fontName="Times-Bold", fontSize=13, leading=16, textColor=_BLUE, alignment=TA_CENTER, spaceBefore=2)),
        Paragraph(_text(letter.get("address") or ""), _SMALL) if letter.get("address") else Spacer(1, 2),
        Spacer(1, 4),
        HRFlowable(width="100%", thickness=1.5, color=_NAVY, spaceAfter=8),
        Paragraph(f"Offer No. {_text(letter.get('offerNo') or '—')}", _RIGHT),
        Paragraph(f"Date: {_long_date(letter.get('issuedOn') or date.today())}", _RIGHT),
        Spacer(1, 8),
        Paragraph(f"Dear {_text(letter.get('candidate') or 'Candidate')},", _BODY),
        Spacer(1, 6),
        Paragraph(
            f"We are pleased to offer you employment with {_text(company)} for the position of "
            f"<b>{_text(letter.get('jobTitle') or 'the role applied for')}</b>. "
            "This offer sets out the principal terms recorded in Trishul HRMS.",
            _BODY,
        ),
        Spacer(1, 8),
        table,
        Spacer(1, 8),
        Paragraph(
            f"The annual cost to company is <b>{_text(salary)}</b>"
            + (f" ({_text(words)})" if words else "")
            + ". Statutory deductions, as applicable, will be made from this compensation.",
            _BODY,
        ),
        Spacer(1, 6),
        Paragraph(
            "This offer is made on the basis of the information and documents you have provided. "
            f"Please confirm your acceptance on or before {_long_date(letter.get('validUntil'))}. "
            "The offer stands withdrawn if it is not accepted by that date, or if you do not join on the date of joining, unless the company agrees otherwise in writing.",
            _BODY,
        ),
    ]
    remarks = str(letter.get("remarks") or "").strip()
    if remarks:
        story.extend([Spacer(1, 6), Paragraph(f"<b>Remarks.</b> {_text(remarks)}", _BODY)])
    extra = str(letter.get("extraTerms") or "").strip()
    if extra and extra != remarks:
        story.extend([Spacer(1, 6), Paragraph(f"<b>Further terms.</b> {_text(extra)}", _BODY)])
    story.extend([
        Spacer(1, 12),
        Paragraph("We look forward to you joining us.", _BODY),
        Spacer(1, 16),
        Paragraph("Yours sincerely,", _SIGN),
        Spacer(1, 18),
        Paragraph(f"For {_text(company)}", _SIGN),
        Paragraph("Human Resources", _SIGN),
        Spacer(1, 14),
        HRFlowable(width="100%", thickness=0.4, color=_LINE, spaceBefore=4, spaceAfter=4),
        Paragraph("This letter is confidential and is generated from Trishul HRMS.", _SMALL),
    ])
    document.build(story)
    return buffer.getvalue()
