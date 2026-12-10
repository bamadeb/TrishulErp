"""Offer letter PDF from the stored template text. Salary is included only when the caller already checked permission."""

from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def offer_pdf(*, offer_no: str, candidate: str, body: str) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    pdf.setFont("Times-Bold", 14)
    pdf.drawString(48, height - 56, "Trishul ERP")
    pdf.setFont("Times-Bold", 16)
    pdf.drawString(48, height - 84, f"Offer {offer_no}")
    pdf.setFont("Times-Roman", 12)
    pdf.drawString(48, height - 108, candidate)
    text = pdf.beginText(48, height - 140)
    text.setFont("Times-Roman", 11)
    for line in body.replace("\r", "").split("\n"):
        text.textLine(line[:140] or " ")
    pdf.drawText(text)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()
