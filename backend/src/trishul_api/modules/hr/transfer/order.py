"""Transfer order PDF. It records the completed posting change."""

from io import BytesIO

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

_NAVY = HexColor("#0f2744")
_BODY = ParagraphStyle("trf-body", fontName="Times-Roman", fontSize=11, leading=15, textColor=_NAVY)
_TITLE = ParagraphStyle("trf-title", fontName="Times-Bold", fontSize=16, leading=20, textColor=HexColor("#1565C0"), alignment=1)


def transfer_order_pdf(lines: list[str]) -> bytes:
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=48, bottomMargin=48)
    story = [Paragraph("Transfer Order", _TITLE), Spacer(1, 16)]
    story.extend(Paragraph(line, _BODY) for line in lines)
    document.build(story)
    return buffer.getvalue()
