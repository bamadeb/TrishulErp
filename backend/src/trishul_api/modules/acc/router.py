from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, Response, UploadFile
from pydantic import ValidationError

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE, ApiError
from trishul_api.common.schemas import Page
from trishul_api.modules.acc.bank_schemas import (
    BankAccountCreate,
    BankAccountItem,
    BankAccountQuery,
    BankAccountUpdate,
    BranchCashResult,
)
from trishul_api.modules.acc.bank_service import BankService
from trishul_api.modules.acc.cash_schemas import (
    CashCountCreate,
    CashCountDetail,
    CashCountItem,
    CashCountQuery,
    CashDay,
    CashDayQuery,
    CashDecision,
    CashRecount,
)
from trishul_api.modules.acc.cash_service import CashCountService
from trishul_api.modules.acc.cheque_schemas import (
    ChequeBank,
    ChequeBounce,
    ChequeCancel,
    ChequeClear,
    ChequeDeposit,
    ChequeDetail,
    ChequeListItem,
    ChequeParty,
    ChequePartyQuery,
    ChequeQuery,
    PdcCreate,
)
from trishul_api.modules.acc.cheque_service import ChequeService
from trishul_api.modules.acc.coa_schemas import (
    AccountGroupCreate,
    AccountGroupItem,
    AccountGroupQuery,
    AccountGroupUpdate,
    LedgerCreate,
    LedgerItem,
    LedgerQuery,
    LedgerUpdate,
    TemplateResult,
)
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.common import (
    ACC_USERS,
    BANK_RECONCILE,
    CASH_RECONCILE,
    CHEQUE_MANAGE,
    COA_MANAGE,
    PERIOD_LOCK,
    SETUP_MANAGE,
    VOUCHER_APPROVE,
    VOUCHER_MANAGE,
)
from trishul_api.modules.acc.fiscal_schemas import (
    AccCompany,
    FiscalYearCreate,
    FiscalYearDetail,
    FiscalYearListItem,
    FiscalYearQuery,
)
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.golive_schemas import AccountingStart, AccountingStatus, ReadinessQuery
from trishul_api.modules.acc.golive_service import GoLiveService
from trishul_api.modules.acc.gst_schemas import (
    GstBranchItem,
    GstBranchLink,
    GstBranchQuery,
    GstinCreate,
    GstinItem,
    GstinQuery,
    GstinUpdate,
)
from trishul_api.modules.acc.gst_service import GstService
from trishul_api.modules.acc.opening_schemas import (
    OpeningBillsSave,
    OpeningFile,
    OpeningLedgersSave,
    OpeningPost,
    OpeningSummary,
    OpeningUndo,
)
from trishul_api.modules.acc.opening_service import OpeningService
from trishul_api.modules.acc.reconcile_schemas import (
    AutoMatchRequest,
    AutoMatchResult,
    BankMatchCreate,
    BankMatchDetail,
    BankReconciliationItem,
    BankReconciliationQuery,
    RecoClose,
    RecoEntryPage,
    RecoLinePage,
    RecoQuery,
    RecoReopen,
    RecoSummary,
)
from trishul_api.modules.acc.reconcile_service import ReconcileService
from trishul_api.modules.acc.report_schemas import (
    AccountLedger,
    AccountLedgerQuery,
    JournalDetail,
    JournalListItem,
    JournalQuery,
    TrialBalance,
    TrialBalanceQuery,
)
from trishul_api.modules.acc.report_service import ReportService
from trishul_api.modules.acc.setup_schemas import (
    CategoryLedgerSet,
    CostCentreBranchResult,
    CostCentreCreate,
    CostCentreItem,
    CostCentreOptions,
    CostCentreQuery,
    CostCentreUpdate,
    PostingRoleSet,
    PostingSetup,
    PostingSetupQuery,
    TaxLedgerSet,
)
from trishul_api.modules.acc.setup_service import SetupService
from trishul_api.modules.acc.statement_reader import MAX_BYTES as STATEMENT_MAX_BYTES
from trishul_api.modules.acc.statement_schemas import (
    StatementFormat,
    StatementImportItem,
    StatementImportQuery,
    StatementLinePage,
    StatementLineQuery,
    StatementPreview,
)
from trishul_api.modules.acc.statement_service import StatementService
from trishul_api.modules.acc.template_schemas import (
    VoucherTemplateCreate,
    VoucherTemplateDetail,
    VoucherTemplateFromVoucher,
    VoucherTemplateItem,
    VoucherTemplateUpdate,
)
from trishul_api.modules.acc.template_service import TemplateService
from trishul_api.modules.acc.voucher_schemas import (
    JournalOptions,
    JournalParty,
    JournalPartyQuery,
    JournalVoucherCreate,
    VoucherCancel,
    VoucherCreate,
    VoucherDecision,
    VoucherDetail,
    VoucherListItem,
    VoucherOptions,
    VoucherQuery,
)
from trishul_api.modules.acc.voucher_service import VoucherService

router = APIRouter(prefix="/acc", tags=["accounting-setup"])

CAN_VIEW = Depends(require_permission(*ACC_USERS))
CAN_SETUP = Depends(require_permission(SETUP_MANAGE))
CAN_LOCK = Depends(require_permission(PERIOD_LOCK))
CAN_COA = Depends(require_permission(COA_MANAGE))
CAN_VOUCHER = Depends(require_permission(VOUCHER_MANAGE))
CAN_VOUCHER_OR_SETUP = Depends(require_permission(VOUCHER_MANAGE, SETUP_MANAGE))
CAN_APPROVE_VOUCHER = Depends(require_permission(VOUCHER_APPROVE))
CAN_CHEQUE = Depends(require_permission(CHEQUE_MANAGE))
CAN_RECONCILE = Depends(require_permission(BANK_RECONCILE))
CAN_COUNT_CASH = Depends(require_permission(CASH_RECONCILE))

YearId = Annotated[int, Path(alias="yearId", gt=0)]
PeriodId = Annotated[int, Path(alias="periodId", gt=0)]


def get_fiscal_service(db: DbSession, actor: CurrentUserDep) -> FiscalYearService:
    return FiscalYearService(db, actor)


FiscalYears = Annotated[FiscalYearService, Depends(get_fiscal_service)]


def get_chart_service(db: DbSession, actor: CurrentUserDep) -> ChartService:
    return ChartService(db, actor)


Chart = Annotated[ChartService, Depends(get_chart_service)]


def get_gst_service(db: DbSession, actor: CurrentUserDep) -> GstService:
    return GstService(db, actor)


Gst = Annotated[GstService, Depends(get_gst_service)]
GstinId = Annotated[int, Path(alias="gstinId", gt=0)]


def get_setup_service(db: DbSession, actor: CurrentUserDep) -> SetupService:
    return SetupService(db, actor)


Setup = Annotated[SetupService, Depends(get_setup_service)]
CostCentreId = Annotated[int, Path(alias="costCentreId", gt=0)]


def get_bank_service(db: DbSession, actor: CurrentUserDep) -> BankService:
    return BankService(db, actor)


Banks = Annotated[BankService, Depends(get_bank_service)]
BankAccountId = Annotated[int, Path(alias="bankAccountId", gt=0)]


def get_report_service(db: DbSession, actor: CurrentUserDep) -> ReportService:
    return ReportService(db, actor)


Reports = Annotated[ReportService, Depends(get_report_service)]
JournalId = Annotated[int, Path(alias="journalId", gt=0)]


def get_golive_service(db: DbSession, actor: CurrentUserDep) -> GoLiveService:
    return GoLiveService(db, actor)


GoLive = Annotated[GoLiveService, Depends(get_golive_service)]


def get_voucher_service(db: DbSession, actor: CurrentUserDep) -> VoucherService:
    return VoucherService(db, actor)


Vouchers = Annotated[VoucherService, Depends(get_voucher_service)]
VoucherId = Annotated[int, Path(alias="voucherId", gt=0)]


def get_template_service(db: DbSession, actor: CurrentUserDep) -> TemplateService:
    return TemplateService(db, actor)


Templates = Annotated[TemplateService, Depends(get_template_service)]
TemplateId = Annotated[int, Path(alias="templateId", gt=0)]


def get_cheque_service(db: DbSession, actor: CurrentUserDep) -> ChequeService:
    return ChequeService(db, actor)


Cheques = Annotated[ChequeService, Depends(get_cheque_service)]


def get_cash_count_service(db: DbSession, actor: CurrentUserDep) -> CashCountService:
    return CashCountService(db, actor)


CashCounts = Annotated[CashCountService, Depends(get_cash_count_service)]
CashCountId = Annotated[int, Path(alias="countId", gt=0)]
ChequeId = Annotated[int, Path(alias="chequeId", gt=0)]


def get_statement_service(db: DbSession, actor: CurrentUserDep) -> StatementService:
    return StatementService(db, actor)


Statements = Annotated[StatementService, Depends(get_statement_service)]
StatementImportId = Annotated[int, Path(alias="importId", gt=0)]
StatementFile = Annotated[UploadFile, File(description="The bank statement (.xlsx, .xls or .csv)")]


def get_reconcile_service(db: DbSession, actor: CurrentUserDep) -> ReconcileService:
    return ReconcileService(db, actor)


Reconcile = Annotated[ReconcileService, Depends(get_reconcile_service)]
MatchId = Annotated[int, Path(alias="matchId", gt=0)]
ReconciliationId = Annotated[int, Path(alias="reconciliationId", gt=0)]


def _statement_format(value: str | None) -> StatementFormat | None:
    if not value:
        return None
    try:
        return StatementFormat.model_validate_json(value)
    except ValidationError as exc:
        raise ApiError(
            "The column map is not valid.", errors={"format": [str(e["msg"]) for e in exc.errors()]}
        ) from exc


CompanyId = Annotated[int, Path(alias="companyId", gt=0)]


def get_opening_service(db: DbSession, actor: CurrentUserDep) -> OpeningService:
    return OpeningService(db, actor)


Openings = Annotated[OpeningService, Depends(get_opening_service)]
OpeningUpload = Annotated[UploadFile, File(description="Ledger balances or old bills (.xlsx, .xls or .csv)")]
OPENING_MAX_BYTES = 10 * 1024 * 1024
GroupId = Annotated[int, Path(alias="groupId", gt=0)]
LedgerId = Annotated[int, Path(alias="ledgerId", gt=0)]


@router.get("/companies", summary="Companies the user may do accounting for", dependencies=[CAN_VIEW])
def list_acc_companies(years: FiscalYears) -> list[AccCompany]:
    return years.companies()


@router.get("/fiscal-years", summary="Financial years, newest first per company", dependencies=[CAN_VIEW])
def list_fiscal_years(query: Annotated[FiscalYearQuery, Query()], years: FiscalYears) -> list[FiscalYearListItem]:
    return years.list(query)


@router.get(
    "/fiscal-years/{yearId}",
    summary="One financial year with its months",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_fiscal_year(year_id: YearId, years: FiscalYears) -> FiscalYearDetail:
    return years.get(year_id)


@router.post(
    "/fiscal-years",
    summary="Add a financial year (its twelve months are created with it)",
    status_code=201,
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def create_fiscal_year(data: FiscalYearCreate, years: FiscalYears, response: Response) -> FiscalYearDetail:
    created = years.create(data)
    response.headers["Location"] = f"fiscal-years/{created.id}"
    return created


@router.post(
    "/fiscal-years/{yearId}/periods/{periodId}/lock",
    summary="Lock a month: nothing can be posted dated in it",
    dependencies=[CAN_LOCK],
    responses=NOT_FOUND_RESPONSE,
)
def lock_period(year_id: YearId, period_id: PeriodId, years: FiscalYears) -> FiscalYearDetail:
    return years.lock(year_id, period_id)


@router.post(
    "/fiscal-years/{yearId}/periods/{periodId}/unlock",
    summary="Unlock a month of a year that is not closed",
    dependencies=[CAN_LOCK],
    responses=NOT_FOUND_RESPONSE,
)
def unlock_period(year_id: YearId, period_id: PeriodId, years: FiscalYears) -> FiscalYearDetail:
    return years.unlock(year_id, period_id)


# ---------------------------------------------------------------------- chart of accounts
@router.get("/account-groups", summary="A company's account groups (standard + its own)", dependencies=[CAN_VIEW])
def list_account_groups(query: Annotated[AccountGroupQuery, Query()], chart: Chart) -> list[AccountGroupItem]:
    return chart.groups(query.company_id)


@router.post(
    "/account-groups",
    summary="Add a company group under a standard (or the company's) group",
    status_code=201,
    dependencies=[CAN_COA],
    responses=NOT_FOUND_RESPONSE,
)
def create_account_group(data: AccountGroupCreate, chart: Chart) -> AccountGroupItem:
    return chart.create_group(data)


@router.patch(
    "/account-groups/{groupId}",
    summary="Rename a company group (standard groups are fixed)",
    dependencies=[CAN_COA],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_account_group(
    group_id: GroupId,
    data: AccountGroupUpdate,
    chart: Chart,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> AccountGroupItem:
    return chart.update_group(group_id, row_version, data)


@router.get("/ledgers", summary="A company's ledgers, by code", dependencies=[CAN_VIEW])
def list_ledgers(query: Annotated[LedgerQuery, Query()], chart: Chart) -> list[LedgerItem]:
    return chart.ledgers(query)


@router.get("/ledgers/{ledgerId}", summary="One ledger", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE)
def get_ledger(ledger_id: LedgerId, chart: Chart) -> LedgerItem:
    return chart.get_ledger(ledger_id)


@router.post("/ledgers", summary="Add a ledger", status_code=201, dependencies=[CAN_COA], responses=NOT_FOUND_RESPONSE)
def create_ledger(data: LedgerCreate, chart: Chart, response: Response) -> LedgerItem:
    created = chart.create_ledger(data)
    response.headers["Location"] = f"ledgers/{created.id}"
    return created


@router.patch(
    "/ledgers/{ledgerId}",
    summary="Change a ledger's code, name, group, type or manual-entry setting",
    dependencies=[CAN_COA],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_ledger(
    ledger_id: LedgerId,
    data: LedgerUpdate,
    chart: Chart,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> LedgerItem:
    return chart.update_ledger(ledger_id, row_version, data)


@router.post(
    "/ledgers/{ledgerId}/deactivate",
    summary="Deactivate a ledger that no posting role, GST ledger or bank account uses",
    dependencies=[CAN_COA],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_ledger(ledger_id: LedgerId, chart: Chart) -> LedgerItem:
    return chart.deactivate_ledger(ledger_id)


@router.post(
    "/ledgers/{ledgerId}/activate",
    summary="Activate a ledger again",
    dependencies=[CAN_COA],
    responses=NOT_FOUND_RESPONSE,
)
def activate_ledger(ledger_id: LedgerId, chart: Chart) -> LedgerItem:
    return chart.activate_ledger(ledger_id)


@router.post(
    "/companies/{companyId}/chart-from-template",
    summary="Add the standard ledgers a company is missing and fill empty posting roles and GST ledgers",
    dependencies=[CAN_COA],
    responses=NOT_FOUND_RESPONSE,
)
def apply_chart_template(company_id: CompanyId, chart: Chart) -> TemplateResult:
    return chart.apply_template(company_id)


# ---------------------------------------------------------------------- GST registrations
@router.get("/gstins", summary="A company's GST registrations", dependencies=[CAN_VIEW])
def list_gstins(query: Annotated[GstinQuery, Query()], gst: Gst) -> list[GstinItem]:
    return gst.registrations(query.company_id)


@router.get("/gstins/{gstinId}", summary="One GST registration", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE)
def get_gstin(gstin_id: GstinId, gst: Gst) -> GstinItem:
    return gst.get(gstin_id)


@router.post(
    "/gstins",
    summary="Register a GSTIN for a company (one active per state)",
    status_code=201,
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def create_gstin(data: GstinCreate, gst: Gst, response: Response) -> GstinItem:
    created = gst.create(data)
    response.headers["Location"] = f"gstins/{created.id}"
    return created


@router.patch(
    "/gstins/{gstinId}",
    summary="Change a GST registration's names, type or dates (not the number)",
    dependencies=[CAN_SETUP],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_gstin(
    gstin_id: GstinId,
    data: GstinUpdate,
    gst: Gst,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> GstinItem:
    return gst.update(gstin_id, row_version, data)


@router.post(
    "/gstins/{gstinId}/deactivate",
    summary="Deactivate a GSTIN no branch invoices under",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_gstin(gstin_id: GstinId, gst: Gst) -> GstinItem:
    return gst.deactivate(gstin_id)


@router.post(
    "/gstins/{gstinId}/activate",
    summary="Activate a GSTIN again",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def activate_gstin(gstin_id: GstinId, gst: Gst) -> GstinItem:
    return gst.activate(gstin_id)


@router.get("/gst-branches", summary="A company's branches and the GSTIN each invoices under", dependencies=[CAN_VIEW])
def list_gst_branches(query: Annotated[GstBranchQuery, Query()], gst: Gst) -> list[GstBranchItem]:
    return gst.branches(query.company_id)


@router.post(
    "/gstins/{gstinId}/link-branches",
    summary="Make branches (same company and state) invoice under this GSTIN",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def link_gstin_branches(gstin_id: GstinId, data: GstBranchLink, gst: Gst) -> list[GstBranchItem]:
    return gst.link_branches(gstin_id, data)


@router.post(
    "/gstins/{gstinId}/unlink-branches",
    summary="Take branches off this GSTIN (they then have no GSTIN set)",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def unlink_gstin_branches(gstin_id: GstinId, data: GstBranchLink, gst: Gst) -> list[GstBranchItem]:
    return gst.unlink_branches(gstin_id, data)


# ---------------------------------------------------------------------- posting set-up
@router.get(
    "/posting-setup",
    summary="A company's default ledgers per posting role, GST ledgers and item category ledgers",
    dependencies=[CAN_VIEW],
)
def get_posting_setup(query: Annotated[PostingSetupQuery, Query()], setup: Setup) -> PostingSetup:
    return setup.posting_setup(query.company_id)


@router.post(
    "/companies/{companyId}/set-posting-ledger",
    summary="Set the ledger a company uses for one posting role",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def set_posting_ledger(company_id: CompanyId, data: PostingRoleSet, setup: Setup) -> PostingSetup:
    return setup.set_role(company_id, data)


@router.post(
    "/companies/{companyId}/set-tax-ledger",
    summary="Set (or, for Cess, clear) the ledger for a GST component and direction",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def set_tax_ledger(company_id: CompanyId, data: TaxLedgerSet, setup: Setup) -> PostingSetup:
    return setup.set_tax_ledger(company_id, data)


@router.post(
    "/companies/{companyId}/set-category-ledgers",
    summary="Set an item category's own sales / purchase / stock / COGS ledgers (empty = company default)",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def set_category_ledgers(company_id: CompanyId, data: CategoryLedgerSet, setup: Setup) -> PostingSetup:
    return setup.set_category_ledgers(company_id, data)


# ---------------------------------------------------------------------- cost centres
@router.get("/cost-centres", summary="A company's cost centres", dependencies=[CAN_VIEW])
def list_cost_centres(query: Annotated[CostCentreQuery, Query()], setup: Setup) -> list[CostCentreItem]:
    return setup.cost_centres(query.company_id, query.include_inactive)


@router.get(
    "/cost-centre-options",
    summary="Branches and brands a cost centre can be tied to",
    dependencies=[CAN_VIEW],
)
def get_cost_centre_options(query: Annotated[PostingSetupQuery, Query()], setup: Setup) -> CostCentreOptions:
    return setup.cost_centre_options(query.company_id)


@router.get(
    "/cost-centres/{costCentreId}", summary="One cost centre", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE
)
def get_cost_centre(cost_centre_id: CostCentreId, setup: Setup) -> CostCentreItem:
    return setup.get_cost_centre(cost_centre_id)


@router.post(
    "/cost-centres",
    summary="Add a cost centre",
    status_code=201,
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def create_cost_centre(data: CostCentreCreate, setup: Setup, response: Response) -> CostCentreItem:
    created = setup.create_cost_centre(data)
    response.headers["Location"] = f"cost-centres/{created.id}"
    return created


@router.patch(
    "/cost-centres/{costCentreId}",
    summary="Change a cost centre's name, type, branch or brand",
    dependencies=[CAN_SETUP],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_cost_centre(
    cost_centre_id: CostCentreId,
    data: CostCentreUpdate,
    setup: Setup,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> CostCentreItem:
    return setup.update_cost_centre(cost_centre_id, row_version, data)


@router.post(
    "/cost-centres/{costCentreId}/deactivate",
    summary="Deactivate a cost centre",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_cost_centre(cost_centre_id: CostCentreId, setup: Setup) -> CostCentreItem:
    return setup.set_cost_centre_active(cost_centre_id, False)


@router.post(
    "/cost-centres/{costCentreId}/activate",
    summary="Activate a cost centre again",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def activate_cost_centre(cost_centre_id: CostCentreId, setup: Setup) -> CostCentreItem:
    return setup.set_cost_centre_active(cost_centre_id, True)


@router.post(
    "/companies/{companyId}/cost-centres-from-branches",
    summary="Add one cost centre per active branch that has none",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def create_branch_cost_centres(company_id: CompanyId, setup: Setup) -> CostCentreBranchResult:
    return setup.cost_centres_from_branches(company_id)


# ---------------------------------------------------------------------- bank and cash accounts
@router.get("/bank-accounts", summary="A company's bank and cash accounts (numbers masked)", dependencies=[CAN_VIEW])
def list_bank_accounts(query: Annotated[BankAccountQuery, Query()], banks: Banks) -> list[BankAccountItem]:
    return banks.accounts(query.company_id, query.include_inactive)


@router.get(
    "/bank-accounts/{bankAccountId}",
    summary="One bank or cash account (full number for set-up users)",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_bank_account(bank_account_id: BankAccountId, banks: Banks) -> BankAccountItem:
    return banks.get(bank_account_id)


@router.post(
    "/bank-accounts",
    summary="Add a bank or cash account (with its own ledger unless one is picked)",
    status_code=201,
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def create_bank_account(data: BankAccountCreate, banks: Banks, response: Response) -> BankAccountItem:
    created = banks.create(data)
    response.headers["Location"] = f"bank-accounts/{created.id}"
    return created


@router.patch(
    "/bank-accounts/{bankAccountId}",
    summary="Change a bank account's bank details or branch",
    dependencies=[CAN_SETUP],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_bank_account(
    bank_account_id: BankAccountId,
    data: BankAccountUpdate,
    banks: Banks,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> BankAccountItem:
    return banks.update(bank_account_id, row_version, data)


@router.post(
    "/bank-accounts/{bankAccountId}/deactivate",
    summary="Deactivate a bank or cash account (its ledger stays)",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_bank_account(bank_account_id: BankAccountId, banks: Banks) -> BankAccountItem:
    return banks.set_active(bank_account_id, False)


@router.post(
    "/bank-accounts/{bankAccountId}/activate",
    summary="Activate a bank or cash account again",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def activate_bank_account(bank_account_id: BankAccountId, banks: Banks) -> BankAccountItem:
    return banks.set_active(bank_account_id, True)


@router.post(
    "/companies/{companyId}/branch-cash-accounts",
    summary="Add a cash account (and Cash ledger) for every branch that has none",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def create_branch_cash_accounts(company_id: CompanyId, banks: Banks) -> BranchCashResult:
    return banks.branch_cash_accounts(company_id)


# ---------------------------------------------------------------------- ledger screens
@router.get("/journals", summary="A company's journals, newest first", dependencies=[CAN_VIEW])
def list_journals(query: Annotated[JournalQuery, Query()], reports: Reports) -> Page[JournalListItem]:
    return reports.journals(query)


@router.get(
    "/journals/{journalId}", summary="One journal with its lines", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE
)
def get_journal(journal_id: JournalId, reports: Reports) -> JournalDetail:
    return reports.journal(journal_id)


@router.get(
    "/account-ledger",
    summary="One ledger's entries between two dates with opening, running and closing balance",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_account_ledger(query: Annotated[AccountLedgerQuery, Query()], reports: Reports) -> AccountLedger:
    return reports.ledger(query)


@router.get(
    "/trial-balance", summary="Opening, period debit / credit and closing balance per ledger", dependencies=[CAN_VIEW]
)
def get_trial_balance(query: Annotated[TrialBalanceQuery, Query()], reports: Reports) -> TrialBalance:
    return reports.trial_balance(query)


# ---------------------------------------------------------------------- going live
@router.get(
    "/companies/{companyId}/accounting-status",
    summary="Whether the company posts to the ledger, and the checklist for switching it on",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_accounting_status(
    company_id: CompanyId, query: Annotated[ReadinessQuery, Query()], golive: GoLive
) -> AccountingStatus:
    return golive.status(company_id, query.start_date)


@router.post(
    "/companies/{companyId}/start-accounting",
    summary="Set the accounting start date (today or later) once nothing is missing",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def start_accounting(company_id: CompanyId, data: AccountingStart, golive: GoLive) -> AccountingStatus:
    return golive.start(company_id, data)


@router.post(
    "/companies/{companyId}/stop-accounting",
    summary="Clear the accounting start date (only while nothing has posted)",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def stop_accounting(company_id: CompanyId, golive: GoLive) -> AccountingStatus:
    return golive.stop(company_id)


# ---------------------------------------------------------------------- vouchers
@router.get("/voucher-options", summary="Accounts, ledgers and cost centres for a voucher", dependencies=[CAN_VIEW])
def get_voucher_options(
    company_id: Annotated[int, Query(alias="companyId", gt=0)], vouchers: Vouchers
) -> VoucherOptions:
    return vouchers.options(company_id)


@router.get("/vouchers", summary="Payment, receipt and contra vouchers of a company", dependencies=[CAN_VIEW])
def list_vouchers(query: Annotated[VoucherQuery, Query()], vouchers: Vouchers) -> Page[VoucherListItem]:
    return vouchers.search(query)


@router.get(
    "/vouchers/{voucherId}", summary="One voucher with its lines", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE
)
def get_voucher(voucher_id: VoucherId, vouchers: Vouchers) -> VoucherDetail:
    return vouchers.get(voucher_id)


@router.post(
    "/vouchers",
    status_code=201,
    summary="Enter a voucher: posts at once, or waits for approval above the limit",
    dependencies=[CAN_VOUCHER],
)
def create_voucher(data: VoucherCreate, vouchers: Vouchers) -> VoucherDetail:
    return vouchers.create(data)


@router.get(
    "/journal-voucher-options",
    summary="Ledgers, cost centres and branches for a journal voucher",
    dependencies=[CAN_VIEW],
)
def get_journal_voucher_options(
    company_id: Annotated[int, Query(alias="companyId", gt=0)], vouchers: Vouchers
) -> JournalOptions:
    return vouchers.journal_options(company_id)


@router.get(
    "/journal-voucher-parties",
    summary="Customers or suppliers for a journal line or an old bill",
    dependencies=[CAN_VOUCHER_OR_SETUP],
)
def list_journal_voucher_parties(
    query: Annotated[JournalPartyQuery, Query()], vouchers: Vouchers
) -> list[JournalParty]:
    return vouchers.journal_parties(query)


@router.post(
    "/journal-vouchers",
    status_code=201,
    summary="Enter a journal voucher: posts at once, or waits for approval above the limit",
    dependencies=[CAN_VOUCHER],
)
def create_journal_voucher(data: JournalVoucherCreate, vouchers: Vouchers) -> VoucherDetail:
    return vouchers.create_journal(data)


@router.post(
    "/vouchers/{voucherId}/approve",
    summary="Approve a pending voucher entered by someone else (it posts)",
    dependencies=[CAN_APPROVE_VOUCHER],
    responses=NOT_FOUND_RESPONSE,
)
def approve_voucher(voucher_id: VoucherId, data: VoucherDecision, vouchers: Vouchers) -> VoucherDetail:
    return vouchers.approve(voucher_id, data)


@router.post(
    "/vouchers/{voucherId}/reject",
    summary="Reject a pending voucher, with remarks",
    dependencies=[CAN_APPROVE_VOUCHER],
    responses=NOT_FOUND_RESPONSE,
)
def reject_voucher(voucher_id: VoucherId, data: VoucherDecision, vouchers: Vouchers) -> VoucherDetail:
    return vouchers.reject(voucher_id, data)


@router.post(
    "/vouchers/{voucherId}/cancel",
    summary="Cancel a voucher (a posted one is reversed)",
    dependencies=[CAN_VOUCHER],
    responses=NOT_FOUND_RESPONSE,
)
def cancel_voucher(voucher_id: VoucherId, data: VoucherCancel, vouchers: Vouchers) -> VoucherDetail:
    return vouchers.cancel(voucher_id, data)


# ---------------------------------------------------------------------- quick entries (voucher templates)
@router.get("/voucher-templates", summary="Quick entries (saved vouchers) of a company", dependencies=[CAN_VIEW])
def list_voucher_templates(
    company_id: Annotated[int, Query(alias="companyId", gt=0)], templates: Templates
) -> list[VoucherTemplateItem]:
    return templates.templates(company_id)


@router.get(
    "/voucher-templates/{templateId}",
    summary="One quick entry with its lines",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_voucher_template(template_id: TemplateId, templates: Templates) -> VoucherTemplateDetail:
    return templates.get(template_id)


@router.post("/voucher-templates", status_code=201, summary="Save a quick entry", dependencies=[CAN_VOUCHER])
def create_voucher_template(data: VoucherTemplateCreate, templates: Templates) -> VoucherTemplateDetail:
    return templates.create(data)


@router.put(
    "/voucher-templates/{templateId}",
    summary="Change a quick entry",
    dependencies=[CAN_VOUCHER],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_voucher_template(
    template_id: TemplateId,
    data: VoucherTemplateUpdate,
    templates: Templates,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> VoucherTemplateDetail:
    return templates.update(template_id, row_version, data)


@router.delete(
    "/voucher-templates/{templateId}",
    status_code=204,
    summary="Remove a quick entry",
    dependencies=[CAN_VOUCHER],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def delete_voucher_template(
    template_id: TemplateId,
    templates: Templates,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> Response:
    templates.delete(template_id, row_version)
    return Response(status_code=204)


@router.post(
    "/vouchers/{voucherId}/save-as-template",
    summary="Save a voucher as a quick entry",
    dependencies=[CAN_VOUCHER],
    responses=NOT_FOUND_RESPONSE,
)
def save_voucher_as_template(
    voucher_id: VoucherId, data: VoucherTemplateFromVoucher, templates: Templates
) -> VoucherTemplateDetail:
    return templates.from_voucher(voucher_id, data)


# ---------------------------------------------------------------------- cheques
@router.get("/cheques", summary="Cheque / PDC register of a company", dependencies=[CAN_VIEW])
def list_cheques(query: Annotated[ChequeQuery, Query()], cheques: Cheques) -> Page[ChequeListItem]:
    return cheques.search(query)


@router.get("/cheques/{chequeId}", summary="One cheque", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE)
def get_cheque(cheque_id: ChequeId, cheques: Cheques) -> ChequeDetail:
    return cheques.get(cheque_id)


@router.get("/cheque-parties", summary="Customers or suppliers for a post-dated cheque", dependencies=[CAN_CHEQUE])
def list_cheque_parties(query: Annotated[ChequePartyQuery, Query()], cheques: Cheques) -> list[ChequeParty]:
    return cheques.parties(query)


@router.post("/cheques", status_code=201, summary="Enter a post-dated cheque (no posting)", dependencies=[CAN_CHEQUE])
def create_cheque(data: PdcCreate, cheques: Cheques) -> ChequeDetail:
    return cheques.create_pdc(data)


@router.post(
    "/cheques/{chequeId}/bank",
    summary="Bank a post-dated cheque whose date has come: makes the receipt or supplier payment",
    dependencies=[CAN_CHEQUE],
    responses=NOT_FOUND_RESPONSE,
)
def bank_cheque(cheque_id: ChequeId, data: ChequeBank, cheques: Cheques) -> ChequeDetail:
    return cheques.bank(cheque_id, data)


@router.post(
    "/cheques/{chequeId}/deposit",
    summary="Deposit a received cheque",
    dependencies=[CAN_CHEQUE],
    responses=NOT_FOUND_RESPONSE,
)
def deposit_cheque(cheque_id: ChequeId, data: ChequeDeposit, cheques: Cheques) -> ChequeDetail:
    return cheques.deposit(cheque_id, data)


@router.post(
    "/cheques/{chequeId}/clear",
    summary="Mark a cheque cleared",
    dependencies=[CAN_CHEQUE],
    responses=NOT_FOUND_RESPONSE,
)
def clear_cheque(cheque_id: ChequeId, data: ChequeClear, cheques: Cheques) -> ChequeDetail:
    return cheques.clear(cheque_id, data)


@router.post(
    "/cheques/{chequeId}/bounce",
    summary="A cheque bounced (or ours was stopped): undoes its receipt, payment or voucher",
    dependencies=[CAN_CHEQUE],
    responses=NOT_FOUND_RESPONSE,
)
def bounce_cheque(cheque_id: ChequeId, data: ChequeBounce, cheques: Cheques) -> ChequeDetail:
    return cheques.bounce(cheque_id, data)


@router.post(
    "/cheques/{chequeId}/cancel",
    summary="Cancel a post-dated cheque not yet banked",
    dependencies=[CAN_CHEQUE],
    responses=NOT_FOUND_RESPONSE,
)
def cancel_cheque(cheque_id: ChequeId, data: ChequeCancel, cheques: Cheques) -> ChequeDetail:
    return cheques.cancel(cheque_id, data)


# ---------------------------------------------------------------------- bank statements
@router.post(
    "/bank-accounts/{bankAccountId}/preview-statement",
    summary="Read a statement file with the saved (or guessed, or given) column map; nothing is stored",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def preview_statement(
    bank_account_id: BankAccountId,
    file: StatementFile,
    statements: Statements,
    format: Annotated[str | None, Form(description="StatementFormat as JSON; empty = saved map or a guess")] = None,
) -> StatementPreview:
    raw = file.file.read(STATEMENT_MAX_BYTES + 1)
    return statements.preview(bank_account_id, file.filename or "statement.xlsx", raw, _statement_format(format))


@router.post(
    "/bank-accounts/{bankAccountId}/import-statement",
    summary="Import a statement file with a column map: adds the lines not already imported, saves the map",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def import_statement(
    bank_account_id: BankAccountId,
    file: StatementFile,
    statements: Statements,
    format: Annotated[str, Form(description="StatementFormat as JSON")],
) -> StatementImportItem:
    raw = file.file.read(STATEMENT_MAX_BYTES + 1)
    given = _statement_format(format)
    assert given is not None
    return statements.import_file(bank_account_id, file.filename or "statement.xlsx", raw, given)


@router.get("/statement-imports", summary="Imported bank statements of a company", dependencies=[CAN_VIEW])
def list_statement_imports(
    query: Annotated[StatementImportQuery, Query()], statements: Statements
) -> Page[StatementImportItem]:
    return statements.imports(query)


@router.get(
    "/statement-imports/{importId}",
    summary="One statement import",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_statement_import(import_id: StatementImportId, statements: Statements) -> StatementImportItem:
    return statements.get_import(import_id)


@router.post(
    "/statement-imports/{importId}/remove",
    summary="Remove an imported statement (its lines are deleted) while none of them is reconciled",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def remove_statement_import(import_id: StatementImportId, statements: Statements) -> StatementImportItem:
    return statements.remove(import_id)


@router.get(
    "/statement-lines",
    summary="Bank statement lines of an account",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_statement_lines(query: Annotated[StatementLineQuery, Query()], statements: Statements) -> StatementLinePage:
    return statements.lines(query)


# ---------------------------------------------------------------------- bank reconciliation
@router.get(
    "/bank-accounts/{bankAccountId}/reconciliation",
    summary="Bank reconciliation statement of an account at a date (default: the last statement date)",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_bank_reconciliation(
    bank_account_id: BankAccountId,
    reconcile: Reconcile,
    as_of: Annotated[date | None, Query(alias="asOf")] = None,
) -> RecoSummary:
    return reconcile.summary(bank_account_id, as_of)


@router.get(
    "/reconciliation-lines",
    summary="Statement lines of an account (from the accounting start) with their matches",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_reconciliation_lines(query: Annotated[RecoQuery, Query()], reconcile: Reconcile) -> RecoLinePage:
    return reconcile.lines(query)


@router.get(
    "/reconciliation-entries",
    summary="Ledger entries on an account's bank ledger with their matches",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_reconciliation_entries(query: Annotated[RecoQuery, Query()], reconcile: Reconcile) -> RecoEntryPage:
    return reconcile.entries(query)


@router.post(
    "/bank-accounts/{bankAccountId}/auto-match",
    summary="Match open statement lines with ledger entries on amount + reference or amount + date",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def auto_match_bank_account(
    bank_account_id: BankAccountId, data: AutoMatchRequest, reconcile: Reconcile
) -> AutoMatchResult:
    return reconcile.auto_match(bank_account_id, data)


@router.post(
    "/bank-matches",
    status_code=201,
    summary="Match statement lines with ledger entries by hand (the two sides must come to the same amount)",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def create_bank_match(data: BankMatchCreate, reconcile: Reconcile) -> BankMatchDetail:
    return reconcile.match(data)


@router.get(
    "/bank-matches/{matchId}",
    summary="One match with its statement lines and ledger entries",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_bank_match(match_id: MatchId, reconcile: Reconcile) -> BankMatchDetail:
    return reconcile.get_match(match_id)


@router.post(
    "/bank-matches/{matchId}/undo",
    summary="Undo a match (not inside a closed reconciliation)",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def undo_bank_match(match_id: MatchId, reconcile: Reconcile) -> RecoSummary:
    return reconcile.undo(match_id)


@router.post(
    "/bank-accounts/{bankAccountId}/close-reconciliation",
    summary="Close the reconciliation at a date: all statement lines up to it matched and no difference",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def close_bank_reconciliation(
    bank_account_id: BankAccountId, data: RecoClose, reconcile: Reconcile
) -> BankReconciliationItem:
    return reconcile.close(bank_account_id, data)


@router.get("/bank-reconciliations", summary="Closed reconciliations of an account", dependencies=[CAN_VIEW])
def list_bank_reconciliations(
    query: Annotated[BankReconciliationQuery, Query()], reconcile: Reconcile
) -> Page[BankReconciliationItem]:
    return reconcile.history(query)


@router.post(
    "/bank-reconciliations/{reconciliationId}/reopen",
    summary="Reopen the latest closed reconciliation of an account",
    dependencies=[CAN_RECONCILE],
    responses=NOT_FOUND_RESPONSE,
)
def reopen_bank_reconciliation(
    reconciliation_id: ReconciliationId, data: RecoReopen, reconcile: Reconcile
) -> BankReconciliationItem:
    return reconcile.reopen(reconciliation_id, data)


# ---------------------------------------------------------------------- branch cash counts (step 3.5)
@router.get(
    "/cash-day",
    summary="What the books say for a branch's cash on a day, with the day's cash receipts by collector",
    dependencies=[CAN_COUNT_CASH],
    responses=NOT_FOUND_RESPONSE,
)
def get_cash_day(query: Annotated[CashDayQuery, Query()], counts: CashCounts) -> CashDay:
    return counts.day(query.branch_id, query.recon_date)


@router.get("/cash-counts", summary="Daily branch cash counts of a company", dependencies=[CAN_VIEW])
def list_cash_counts(query: Annotated[CashCountQuery, Query()], counts: CashCounts) -> Page[CashCountItem]:
    return counts.search(query)


@router.get(
    "/cash-counts/{countId}",
    summary="One cash count with the day's book figures",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_cash_count(count_id: CashCountId, counts: CashCounts) -> CashCountDetail:
    return counts.get(count_id)


@router.post(
    "/cash-counts",
    status_code=201,
    summary="Enter a branch's cash count for a day: Matched, or Mismatch (reason required) awaiting approval",
    dependencies=[CAN_COUNT_CASH],
)
def create_cash_count(data: CashCountCreate, counts: CashCounts) -> CashCountDetail:
    return counts.create(data)


@router.post(
    "/cash-counts/{countId}/recount",
    summary="Count again a count that differs from the books (the books are read again)",
    dependencies=[CAN_COUNT_CASH],
    responses=NOT_FOUND_RESPONSE,
)
def recount_cash(count_id: CashCountId, data: CashRecount, counts: CashCounts) -> CashCountDetail:
    return counts.recount(count_id, data)


@router.post(
    "/cash-counts/{countId}/approve",
    summary="Approve a cash difference counted by someone else (it posts to Cash Short / Excess)",
    dependencies=[CAN_COUNT_CASH],
    responses=NOT_FOUND_RESPONSE,
)
def approve_cash_count(count_id: CashCountId, data: CashDecision, counts: CashCounts) -> CashCountDetail:
    return counts.approve(count_id, data)


@router.post(
    "/cash-counts/{countId}/escalate",
    summary="Escalate a cash difference, with a note",
    dependencies=[CAN_COUNT_CASH],
    responses=NOT_FOUND_RESPONSE,
)
def escalate_cash_count(count_id: CashCountId, data: CashDecision, counts: CashCounts) -> CashCountDetail:
    return counts.escalate(count_id, data)


# ---------------------------------------------------------------------- opening balances (step 4.2)
@router.get(
    "/companies/{companyId}/opening-balances",
    summary="Opening balances of a company: ledgers, old bills, automatic figures and totals",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_opening_balances(company_id: CompanyId, openings: Openings) -> OpeningSummary:
    return openings.summary(company_id)


@router.post(
    "/companies/{companyId}/opening-balances/ledgers",
    summary="Save the ledger balances (replaces them all)",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def save_opening_ledgers(company_id: CompanyId, data: OpeningLedgersSave, openings: Openings) -> OpeningSummary:
    return openings.save_ledgers(company_id, data)


@router.post(
    "/companies/{companyId}/opening-balances/bills",
    summary="Save the old customer and supplier bills (replaces them all)",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def save_opening_bills(company_id: CompanyId, data: OpeningBillsSave, openings: Openings) -> OpeningSummary:
    return openings.save_bills(company_id, data)


@router.post(
    "/companies/{companyId}/opening-balances/read-file",
    summary="Read ledger balances or old bills from a file (checked, not saved)",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def read_opening_file(company_id: CompanyId, file: OpeningUpload, openings: Openings) -> OpeningFile:
    raw = file.file.read(OPENING_MAX_BYTES + 1)
    return openings.read_file(company_id, file.filename or "opening.xlsx", raw)


@router.post(
    "/companies/{companyId}/opening-balances/post",
    summary="Post the opening balances as one Opening journal dated the start date",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def post_opening_balances(company_id: CompanyId, data: OpeningPost, openings: Openings) -> OpeningSummary:
    return openings.post(company_id, data)


@router.post(
    "/companies/{companyId}/opening-balances/undo",
    summary="Undo the posted opening balances (the journal is reversed) so they can be changed",
    dependencies=[CAN_SETUP],
    responses=NOT_FOUND_RESPONSE,
)
def undo_opening_balances(company_id: CompanyId, data: OpeningUndo, openings: Openings) -> OpeningSummary:
    return openings.undo(company_id, data)
