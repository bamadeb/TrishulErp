"""Putting cheques in the register (step 3.2). Called by the documents that take or give a cheque: customer receipts,
supplier payments and vouchers. Kept free of those modules' imports so they can all use it.

A cheque taken on a receipt / receipt voucher starts "In hand"; one written on a supplier payment / payment voucher
starts "Issued". Post-dated cheques are not documents yet: they go in the register as "PDC" (cheque_service) and
become a receipt or payment when they are banked.
"""

from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError
from trishul_api.db.models import Cheque
from trishul_api.modules.acc.common import now

CUSTOMER_RECEIPT = "CUSTOMER_RECEIPT"
SUPPLIER_PAYMENT = "SUPPLIER_PAYMENT"
VOUCHER = "VOUCHER"


def check_not_post_dated(cheque_date: date | None, document_date: date, field: str = "chequeDate") -> None:
    """A cheque dated after its document is post-dated: it belongs in the register as a PDC until its date."""
    if cheque_date is not None and cheque_date > document_date:
        raise ApiError(
            f"The cheque is dated {cheque_date:%d %b %Y}, after this document. Enter a post-dated cheque under "
            "Accounts > Cheques; it becomes a receipt or payment when it is banked.",
            errors={field: ["Post-dated."]},
        )


def register_cheque(
    db: Session,
    *,
    company_id: int,
    branch_id: int | None,
    direction: Literal["Received", "Issued"],
    cheque_no: str | None,
    cheque_date: date,
    amount: Decimal,
    bank_name: str | None,
    bank_account_id: int | None,
    source_type: str,
    source_id: int,
    user_id: int | None,
    customer_id: int | None = None,
    supplier_id: int | None = None,
    party_name: str | None = None,
) -> Cheque:
    cheque = Cheque(
        company_id=company_id,
        branch_id=branch_id,
        direction=direction,
        cheque_no=(cheque_no or "").strip() or "-",
        cheque_date=cheque_date,
        amount=amount,
        bank_name=bank_name,
        bank_account_id=bank_account_id,
        customer_id=customer_id,
        supplier_id=supplier_id,
        party_name=party_name,
        status="In hand" if direction == "Received" else "Issued",
        source_document_type=source_type,
        source_document_id=source_id,
        created_at=now(),
        created_by_user_id=user_id,
    )
    db.add(cheque)
    db.flush()
    return cheque


def link_cheque(db: Session, cheque_id: int, source_type: str, source_id: int, user_id: int | None) -> Cheque:
    """A banked PDC now belongs to the document made from it."""
    cheque = db.get(Cheque, cheque_id)
    assert cheque is not None
    cheque.source_document_type, cheque.source_document_id = source_type, source_id
    cheque.updated_at, cheque.updated_by_user_id = now(), user_id
    return cheque
