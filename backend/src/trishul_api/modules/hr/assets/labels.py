"""QR labels for assets (client point 12.4), as a PDF to print and stick on.

Each label carries a QR code of the asset tag, with the tag in large type beside it (so it can be typed when a phone
can't scan), the description, the branch and the company. Two layouts, the same as the inventory labels:

  roll   one 50 x 25 mm label per page, for a roll label printer;
  sheet  A4 sticker sheet, 3 columns x 8 rows of 70 x 37 mm.
"""

from io import BytesIO

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError
from trishul_api.db.models import Asset, Branch, Company
from trishul_api.modules.hr.assets.schemas import AssetLabelQuery
from trishul_api.modules.hr.assets.service import OUT_OF_USE, visibility

ROLL = (50 * mm, 25 * mm)
SHEET_CELL = (70 * mm, 37 * mm)
SHEET_COLS, SHEET_ROWS = 3, 8
MAX_LABELS = 500


def _fit(text: str, font: str, size: float, width: float) -> str:
    if stringWidth(text, font, size) <= width:
        return text
    while text and stringWidth(text + "…", font, size) > width:
        text = text[:-1]
    return text + "…"


def _draw(pdf: canvas.Canvas, tag: str, lines: list[str], x: float, y: float, width: float, height: float) -> None:
    pad = 1.5 * mm
    side = height - 2 * pad
    # The standard quiet zone (4 modules) is kept: phone cameras read the code far more reliably with it.
    drawing = createBarcodeDrawing("QR", value=tag, width=side, height=side)
    renderPDF.draw(drawing, pdf, x + pad, y + pad)
    left = x + pad + side + 2 * mm
    room = width - (left - x) - pad
    tag_size = 11 if height < 30 * mm else 13
    pdf.setFont("Helvetica-Bold", tag_size)
    top = y + height - pad - tag_size * 0.85
    pdf.drawString(left, top, _fit(tag, "Helvetica-Bold", tag_size, room))
    small = 6 if height < 30 * mm else 7
    pdf.setFont("Helvetica", small)
    line_y = top - small - 2
    for line in lines[: 3 if height < 30 * mm else 4]:
        if line:
            pdf.drawString(left, line_y, _fit(line, "Helvetica", small, room))
            line_y -= small + 1.5


def asset_labels(db: Session, user: CurrentUser, query: AssetLabelQuery) -> bytes:
    statement = (
        select(Asset, Branch.name, Company.trade_name, Company.legal_name)
        .outerjoin(Branch, Branch.id == Asset.branch_id)  # type: ignore[attr-defined]
        .outerjoin(Company, Company.id == Asset.company_id)  # type: ignore[attr-defined]
        .where(*visibility(user), Asset.status.not_in(OUT_OF_USE))
        .order_by(Asset.asset_tag)
    )
    if query.asset_ids:
        statement = statement.where(Asset.id.in_(query.asset_ids))
    elif query.branch_id or query.asset_category_id:
        if query.branch_id:
            statement = statement.where(Asset.branch_id == query.branch_id)  # type: ignore[attr-defined]
        if query.asset_category_id:
            statement = statement.where(Asset.asset_category_id == query.asset_category_id)  # type: ignore[attr-defined]
    else:
        raise ApiError("Choose the assets, or a branch or category, to print labels for.")
    rows = db.execute(statement.limit(MAX_LABELS + 1)).all()
    if not rows:
        raise ApiError("No assets in use match: nothing to print.")
    if len(rows) > MAX_LABELS:
        raise ApiError(f"At most {MAX_LABELS} labels at a time: choose a branch or category.")

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=ROLL if query.layout == "roll" else A4)
    width, height = ROLL if query.layout == "roll" else SHEET_CELL
    left = (A4[0] - SHEET_COLS * width) / 2
    top = A4[1] - (A4[1] - SHEET_ROWS * height) / 2
    for index, (asset, branch, trade_name, legal_name) in enumerate(rows):
        lines = [
            asset.description or "",
            " ".join(p for p in (asset.make, asset.model) if p),  # type: ignore[attr-defined]
            branch or "",
            trade_name or legal_name or "",
        ]
        if query.layout == "roll":
            _draw(pdf, asset.asset_tag, lines, 0, 0, width, height)
            pdf.showPage()
            continue
        slot = index % (SHEET_COLS * SHEET_ROWS)
        if index and slot == 0:
            pdf.showPage()
        column, row = slot % SHEET_COLS, slot // SHEET_COLS
        _draw(pdf, asset.asset_tag, lines, left + column * width, top - (row + 1) * height, width, height)
    if query.layout != "roll":
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()
