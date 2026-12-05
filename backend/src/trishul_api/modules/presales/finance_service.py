"""Financers (banks and NBFCs) and the loan applications of a deal.

    Docs pending --submit--> Submitted --sanction--> Sanctioned --disburse--> Disbursed
                                 \\--reject--> Rejected        (Docs pending can also be rejected)

An application belongs to a deal and a financer; a financer has one live application per deal (a rejected one may be
followed by a new one). Money from the financer reaches the books through the ordinary receipt
(sal.receipt.financer_id), not here: this records what was applied for, sanctioned and disbursed.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.common.numbering import next_document_no
from trishul_api.db.models import AppUser, Branch, FinanceApplication, Financer, Opportunity, StatusHistory
from trishul_api.modules.presales.common import (
    FINANCE_MANAGE,
    MASTER_MANAGE,
    err,
    now,
    require,
    visible_opportunities,
)
from trishul_api.modules.presales.finance_schemas import (
    FinanceApplicationIn,
    FinanceApplicationOut,
    FinanceDisbursement,
    FinanceHistoryItem,
    FinanceNote,
    FinancerIn,
    FinancerOut,
    FinanceSanction,
)

ENTITY = "pre.finance_application"


class FinanceService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ financers

    def financers(self, include_inactive: bool = False) -> list[FinancerOut]:
        statement = select(Financer).order_by(Financer.name)
        if not include_inactive:
            statement = statement.where(Financer.is_active)
        return [FinancerOut.model_validate(f) for f in self._db.scalars(statement)]

    def create_financer(self, data: FinancerIn) -> FinancerOut:
        require(self._actor, MASTER_MANAGE, "Managing financers needs the pre-sales master permission.")
        code = data.code.upper()
        if self._db.scalar(select(Financer.id).where(Financer.code == code)) is not None:
            raise err("code", "A financer with this code already exists.")
        row = Financer(created_by_user_id=self._actor.id)
        self._fill_financer(row, data, code)
        self._db.add(row)
        self._flush("The financer could not be saved.")
        self._db.refresh(row)
        return FinancerOut.model_validate(row)

    def update_financer(self, financer_id: int, expected: bytes, data: FinancerIn) -> FinancerOut:
        require(self._actor, MASTER_MANAGE, "Managing financers needs the pre-sales master permission.")
        row = self._db.get(Financer, financer_id)
        if row is None:
            raise NotFound("No such financer.")
        check_row_version(row.row_version, expected)
        code = data.code.upper()
        if self._db.scalar(select(Financer.id).where(Financer.code == code, Financer.id != row.id)) is not None:
            raise err("code", "A financer with this code already exists.")
        self._fill_financer(row, data, code)
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._flush("The financer could not be saved.")
        self._db.refresh(row)
        return FinancerOut.model_validate(row)

    @staticmethod
    def _fill_financer(row: Financer, data: FinancerIn, code: str) -> None:
        row.code, row.name, row.financer_type = code, data.name, data.financer_type
        row.contact_person, row.phone, row.email = data.contact_person, data.phone, data.email
        row.branch_address, row.is_empanelled, row.is_active = data.branch_address, data.is_empanelled, data.is_active

    # ------------------------------------------------------------------ applications

    def applications(self, opportunity_id: int) -> list[FinanceApplicationOut]:
        opp = self._deal(opportunity_id)
        rows = self._db.scalars(
            select(FinanceApplication)
            .where(FinanceApplication.opportunity_id == opp.id)
            .order_by(FinanceApplication.id)
        )
        return [self._out(r) for r in rows]

    def create(self, opportunity_id: int, data: FinanceApplicationIn) -> FinanceApplicationOut:
        require(self._actor, FINANCE_MANAGE, "Recording a loan application needs the finance permission.")
        opp = self._deal(opportunity_id)
        if opp.status not in ("Open", "On hold"):
            raise Conflict(f"Deal {opp.opportunity_no} is {opp.status.lower()}, so a loan can't be applied for.")
        if opp.finance_mode == "Cash":
            raise Conflict("This deal is marked as a cash sale. Change its payment mode to Financed first.")
        financer = self._financer(data.financer_id)
        self._check_amounts(opp, data.loan_amount)
        branch = self._db.get(Branch, opp.branch_id)
        assert branch is not None
        live = self._db.scalar(
            select(FinanceApplication.application_no).where(
                FinanceApplication.opportunity_id == opp.id,
                FinanceApplication.financer_id == financer.id,
                FinanceApplication.status != "Rejected",
            )
        )
        if live is not None:
            raise Conflict(f"Application {live} to {financer.name} is already open for this deal.")
        app = FinanceApplication(
            application_no=next_document_no(
                self._db, company_id=branch.company_id, document_type="FINANCE_APPLICATION", branch_id=branch.id
            ),
            opportunity_id=opp.id,
            customer_id=opp.customer_id,
            financer_id=financer.id,
            status="Docs pending",
            created_by_user_id=self._actor.id,
        )
        self._fill(app, data)
        self._db.add(app)
        if opp.finance_mode is None:
            opp.finance_mode = "Financed"
            opp.updated_at, opp.updated_by_user_id = now(), self._actor.id
        self._db.flush()
        self._log(app, None, "Docs pending", "Application started")
        self._flush("The application could not be saved; it may clash with another one.")
        return self._out(app)

    def update(self, application_id: int, expected: bytes, data: FinanceApplicationIn) -> FinanceApplicationOut:
        app = self._manageable(application_id)
        check_row_version(app.row_version, expected)
        self._expect(app, ("Docs pending", "Submitted"), "changed")
        opp = self._db.get(Opportunity, app.opportunity_id)
        assert opp is not None
        if data.financer_id != app.financer_id:
            raise err("financerId", "To use another financer, reject this application and start a new one.")
        self._check_amounts(opp, data.loan_amount)
        self._fill(app, data)
        self._touch(app)
        self._flush("The application could not be saved.")
        return self._out(app)

    def submit(self, application_id: int, data: FinanceNote) -> FinanceApplicationOut:
        app = self._manageable(application_id)
        self._expect(app, ("Docs pending",), "submitted")
        app.applied_on = date.today()
        return self._move(app, "Submitted", data.note)

    def sanction(self, application_id: int, data: FinanceSanction) -> FinanceApplicationOut:
        app = self._manageable(application_id)
        self._expect(app, ("Submitted",), "sanctioned")
        if data.sanctioned_amount > app.loan_amount:
            raise err("sanctionedAmount", "The sanctioned amount can't be more than the loan applied for.")
        app.sanctioned_amount = data.sanctioned_amount
        app.sanctioned_on = data.sanctioned_on or date.today()
        if data.interest_rate is not None:
            app.interest_rate = data.interest_rate
        if data.tenure_months is not None:
            app.tenure_months = data.tenure_months
        if data.financer_reference:
            app.financer_reference = data.financer_reference
        return self._move(app, "Sanctioned", f"Sanctioned Rs {data.sanctioned_amount}")

    def reject(self, application_id: int, data: FinanceNote) -> FinanceApplicationOut:
        app = self._manageable(application_id)
        self._expect(app, ("Docs pending", "Submitted"), "rejected")
        if not data.note:
            raise err("note", "Say why the application was rejected.")
        return self._move(app, "Rejected", data.note)

    def disburse(self, application_id: int, data: FinanceDisbursement) -> FinanceApplicationOut:
        app = self._manageable(application_id)
        self._expect(app, ("Sanctioned",), "marked as disbursed")
        if app.sanctioned_amount is not None and data.disbursed_amount > app.sanctioned_amount:
            raise err("disbursedAmount", "The disbursed amount can't be more than the sanctioned amount.")
        app.disbursed_amount = data.disbursed_amount
        app.disbursed_on = data.disbursed_on or date.today()
        return self._move(app, "Disbursed", f"Disbursed Rs {data.disbursed_amount}")

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _check_amounts(opp: Opportunity, loan: Decimal) -> None:
        if opp.estimated_value is not None and loan > opp.estimated_value:
            raise err("loanAmount", "The loan can't be more than the value of the deal.")

    @staticmethod
    def _fill(app: FinanceApplication, data: FinanceApplicationIn) -> None:
        app.loan_amount, app.down_payment = data.loan_amount, data.down_payment
        app.tenure_months, app.interest_rate = data.tenure_months, data.interest_rate
        app.financer_reference = data.financer_reference

    def _move(self, app: FinanceApplication, status: str, remarks: str | None) -> FinanceApplicationOut:
        previous = app.status
        app.status = status  # type: ignore[assignment]
        self._touch(app)
        self._log(app, previous, status, remarks)
        self._flush("The application could not be saved.")
        return self._out(app)

    def _log(self, app: FinanceApplication, from_status: str | None, to_status: str, remarks: str | None) -> None:
        self._db.add(
            StatusHistory(
                entity_type=ENTITY, entity_id=app.id, from_status=from_status, to_status=to_status,
                changed_by_user_id=self._actor.id, changed_at=now(), remarks=remarks,
            )
        )  # fmt: skip

    def _out(self, app: FinanceApplication) -> FinanceApplicationOut:
        financer = self._db.get(Financer, app.financer_id)
        assert financer is not None
        who = aliased(AppUser)
        history = self._db.execute(
            select(StatusHistory.from_status, StatusHistory.to_status, StatusHistory.changed_at, who.username,
                   StatusHistory.remarks)
            .outerjoin(who, who.id == StatusHistory.changed_by_user_id)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == app.id)
            .order_by(StatusHistory.changed_at, StatusHistory.id)
        ).all()  # fmt: skip
        return FinanceApplicationOut(
            id=app.id, application_no=app.application_no, opportunity_id=app.opportunity_id,
            financer_id=financer.id, financer_name=financer.name, financer_type=financer.financer_type,
            loan_amount=app.loan_amount, down_payment=app.down_payment, tenure_months=app.tenure_months,
            interest_rate=app.interest_rate, applied_on=app.applied_on, status=app.status,
            sanctioned_amount=app.sanctioned_amount, sanctioned_on=app.sanctioned_on,
            disbursed_amount=app.disbursed_amount, disbursed_on=app.disbursed_on,
            financer_reference=app.financer_reference,
            history=[FinanceHistoryItem(from_status=a, to_status=b, changed_at=c, changed_by=d, remarks=e)
                     for a, b, c, d, e in history],
            row_version=app.row_version,
        )  # fmt: skip

    def _financer(self, financer_id: int) -> Financer:
        financer = self._db.get(Financer, financer_id)
        if financer is None or not financer.is_active:
            raise err("financerId", "Choose an active financer.")
        return financer

    def _deal(self, opportunity_id: int) -> Opportunity:
        opp = self._db.scalar(
            select(Opportunity).where(Opportunity.id == opportunity_id, *visible_opportunities(self._actor))
        )
        if opp is None:
            raise NotFound("No such deal, or you may not see it.")
        return opp

    def _manageable(self, application_id: int) -> FinanceApplication:
        require(self._actor, FINANCE_MANAGE, "Changing a loan application needs the finance permission.")
        app = self._db.get(FinanceApplication, application_id)
        if app is None:
            raise NotFound("No such application.")
        self._deal(app.opportunity_id)  # the deal must be visible
        return app

    @staticmethod
    def _expect(app: FinanceApplication, statuses: tuple[str, ...], action: str) -> None:
        if app.status not in statuses:
            raise Conflict(f"Application {app.application_no} is {app.status.lower()}, so it can't be {action}.")

    def _touch(self, app: FinanceApplication) -> None:
        app.updated_at, app.updated_by_user_id = now(), self._actor.id

    def _flush(self, message: str) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError(message) from error
