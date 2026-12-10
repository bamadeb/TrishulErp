"""Certificate PDF. Branding is Kashi Group / TTPL. No cash figure is printed."""

from datetime import date
from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas


def certificate_pdf(
    *,
    certificate_no: str,
    employee_name: str,
    employee_code: str,
    award: str,
    achievement: str,
    period: str,
    issued_on: date,
) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=landscape(A4))
    width, height = landscape(A4)
    pdf.setStrokeColorRGB(0.03, 0.33, 0.72)
    pdf.setLineWidth(3)
    pdf.rect(18, 18, width - 36, height - 36)
    pdf.setFillColorRGB(0.03, 0.33, 0.72)
    pdf.setFont("Times-Bold", 14)
    pdf.drawCentredString(width / 2, height - 58, "KASHI GROUP  ·  TTPL")
    pdf.setFillColorRGB(0.06, 0.09, 0.16)
    pdf.setFont("Times-Bold", 28)
    pdf.drawCentredString(width / 2, height - 110, "Certificate of Recognition")
    pdf.setFont("Times-Roman", 12)
    pdf.drawCentredString(width / 2, height - 140, "This certificate is presented to")
    pdf.setFont("Times-Bold", 22)
    pdf.drawCentredString(width / 2, height - 175, employee_name)
    pdf.setFont("Times-Roman", 12)
    pdf.drawCentredString(width / 2, height - 198, employee_code)
    pdf.drawCentredString(width / 2, height - 230, award)
    pdf.drawCentredString(width / 2, height - 252, period)
    text = pdf.beginText(70, height - 290)
    text.setFont("Times-Italic", 11)
    for line in _wrap(achievement, 110)[:4]:
        text.textLine(line)
    pdf.drawText(text)
    pdf.setFont("Times-Roman", 10)
    pdf.drawString(70, 55, f"Certificate no. {certificate_no}")
    pdf.drawRightString(width - 70, 55, f"Issued {issued_on.strftime('%d %b %Y')}")
    pdf.drawRightString(width - 70, 78, "Authorised signatory")
    pdf.save()
    return buffer.getvalue()


def _wrap(value: str, width: int) -> list[str]:
    words = value.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if len(trial) > width:
            if current:
                lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines or [""]
