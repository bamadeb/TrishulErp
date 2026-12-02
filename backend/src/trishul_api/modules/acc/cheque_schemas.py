from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.db.models import ChequeDirection, ChequeStatus

ChequeAction = Literal["deposit", "clear", "bounce", "bank", "cancel"]


class ChequeQuery(ApiModel):
    company_id: int = Field(gt=0)
    direction: ChequeDirection | None = None
    status: ChequeStatus | None = None
    due_only: bool = Field(False, description="Post-dated cheques whose date has come (to bank today).")
    date_from: date | None = Field(None, description="Cheque date from.")
    date_to: date | None = None
    search: str | None = Field(None, max_length=100, description="Cheque no, party, drawn-on bank or document no.")
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


class ChequeListItem(ApiModel):
    id: int
    cheque_no: str
    cheque_date: date
    amount: Decimal
    direction: ChequeDirection
    status: ChequeStatus
    party: str | None = Field(description="Customer, supplier or the voucher's party.")
    bank_name: str | None = Field(description="Drawn on.")
    account: str | None = Field(description="Our bank account it goes into / is drawn on.")
    branch_name: str | None
    source_document_type: str | None = Field(description="CUSTOMER_RECEIPT, SUPPLIER_PAYMENT or VOUCHER.")
    source_document_id: int | None
    source_no: str | None = Field(description="The receipt, payment or voucher number.")
    deposit_date: date | None
    clearing_date: date | None
    bounce_date: date | None
    is_due: bool = Field(description="A post-dated cheque whose date has come.")


class ChequeDetail(ChequeListItem):
    company_id: int
    branch_id: int | None
    customer_id: int | None
    supplier_id: int | None
    bank_account_id: int | None
    bounce_reason: str | None
    bank_charges: Decimal
    charges_journal_id: int | None
    remarks: str | None
    entered_by: str | None
    entered_at: UtcDateTime | None
    actions: list[ChequeAction] = Field(description="What the user may do with it now.")


class PdcCreate(InputModel):
    company_id: int = Field(gt=0)
    branch_id: int = Field(gt=0, description="Branch the receipt or payment will be made in.")
    direction: ChequeDirection
    customer_id: int | None = Field(None, gt=0, description="Received: the customer.")
    supplier_id: int | None = Field(None, gt=0, description="Issued: the supplier.")
    cheque_no: str = Field(min_length=1, max_length=40)
    cheque_date: date = Field(description="After today (a post-dated cheque).")
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    bank_name: str | None = Field(None, max_length=100, description="Received: the bank it is drawn on.")
    bank_account_id: int | None = Field(
        None, gt=0, description="Issued: our account it is drawn on (required). Received: where it will go."
    )
    remarks: str | None = Field(None, max_length=300)


class ChequeDeposit(InputModel):
    deposit_date: date
    bank_account_id: int | None = Field(None, gt=0, description="Needed only if the cheque has no account yet.")


class ChequeClear(InputModel):
    clearing_date: date


class ChequeBounce(InputModel):
    bounce_date: date
    reason: str = Field(min_length=3, max_length=200)
    bank_charges: Decimal = Field(
        Decimal(0), ge=0, max_digits=18, decimal_places=2, description="Charged by our bank (Dr Bank charges)."
    )


class ChequeBank(InputModel):
    on: date = Field(description="Receipt / payment date: on or after the cheque date, not in the future.")
    bank_account_id: int | None = Field(None, gt=0, description="Our account (default: the one on the cheque).")


class ChequeCancel(InputModel):
    reason: str = Field(min_length=3, max_length=300)


class ChequePartyQuery(ApiModel):
    company_id: int = Field(gt=0)
    direction: ChequeDirection
    search: str | None = Field(None, max_length=100)


class ChequeParty(ApiModel):
    id: int
    name: str
    code: str | None
