from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE, problem_response
from trishul_api.common.schemas import Page
from trishul_api.modules.inv.common import (
    ADJUSTMENT_APPROVE,
    GRN_MANAGE,
    STOCK_ADJUST,
    STOCK_USERS,
    STOCK_VIEW,
    TRANSFER_MANAGE,
    adjustment_approval_limit,
    set_adjustment_approval_limit,
)
from trishul_api.modules.inv.doc_schemas import (
    AdjustmentCreate,
    AdjustmentDecision,
    AdjustmentDetail,
    AdjustmentListItem,
    AdjustmentQuery,
    AdjustmentSettings,
    AdjustmentSettingsUpdate,
    DeliveryChallan,
    LotListItem,
    LotQuery,
    OpeningStockCreate,
    TransferCancel,
    TransferCreate,
    TransferDetail,
    TransferListItem,
    TransferQuery,
    TransferReceive,
)
from trishul_api.modules.inv.doc_service import DocumentService
from trishul_api.modules.inv.item_status_schemas import ItemStatus
from trishul_api.modules.inv.item_status_service import ItemStatusService
from trishul_api.modules.inv.report_schemas import (
    ItemSalesQuery,
    ItemSalesReport,
    PurchasesQuery,
    PurchasesReport,
)
from trishul_api.modules.inv.report_service import ReportService
from trishul_api.modules.inv.stock_schemas import (
    AgeingQuery,
    AgeingReport,
    MovementQuery,
    MovementRow,
    MovementTypeOut,
    RackHistoryOut,
    RackHistoryQuery,
    StockQuery,
    StockRow,
    StockSummaryQuery,
    StockSummaryReport,
)
from trishul_api.modules.inv.stock_service import StockService

router = APIRouter(prefix="/inv", tags=["stock"])

# Anyone who moves stock may also look at it (to pick a batch or check what is there).
CAN_VIEW_STOCK = Depends(require_permission(*STOCK_USERS))
CAN_REPORT = Depends(require_permission(STOCK_VIEW))
CAN_RECEIVE = Depends(require_permission(GRN_MANAGE))
CAN_TRANSFER = Depends(require_permission(TRANSFER_MANAGE))
CAN_SEE_TRANSFERS = Depends(require_permission(TRANSFER_MANAGE, STOCK_VIEW))
CAN_ADJUST = Depends(require_permission(STOCK_ADJUST))
CAN_SEE_ADJUSTMENTS = Depends(require_permission(STOCK_ADJUST, STOCK_VIEW, ADJUSTMENT_APPROVE))
CAN_APPROVE_ADJUSTMENTS = Depends(require_permission(ADJUSTMENT_APPROVE))

POSTING_RESPONSES: dict[int | str, dict[str, Any]] = {
    409: problem_response("Stock changed while the document was being saved; try again.")
}


def _documents(db: DbSession, actor: CurrentUserDep) -> DocumentService:
    return DocumentService(db, actor)


def _stock(db: DbSession, actor: CurrentUserDep) -> StockService:
    return StockService(db, actor)


def _item_status(db: DbSession, actor: CurrentUserDep) -> ItemStatusService:
    return ItemStatusService(db, actor)


Documents = Annotated[DocumentService, Depends(_documents)]


def _reports(db: DbSession, actor: CurrentUserDep) -> ReportService:
    return ReportService(db, actor)


Reports = Annotated[ReportService, Depends(_reports)]
Stock = Annotated[StockService, Depends(_stock)]
ItemStatuses = Annotated[ItemStatusService, Depends(_item_status)]
ItemId = Annotated[int, Path(alias="itemId", gt=0)]


# ---------------------------------------------------------------- stock and reports


@router.get("/stock", summary="Stock on hand by GRN batch, location and rack", dependencies=[CAN_VIEW_STOCK])
def list_stock(query: Annotated[StockQuery, Query()], scope: ScopeDep, stock: Stock) -> Page[StockRow]:
    return stock.stock(scope, query)


@router.get(
    "/items/{itemId}/status",
    summary="An item's stock by branch and location, with what is on order, in transit and wanted",
    dependencies=[CAN_VIEW_STOCK],
    responses=NOT_FOUND_RESPONSE,
)
def get_item_status(item_id: ItemId, scope: ScopeDep, statuses: ItemStatuses) -> ItemStatus:
    return statuses.status(item_id, scope)


@router.get(
    "/reports/ageing",
    summary="Inventory ageing from GRN dates, in 0-30 / 31-60 / 61-90 / 91-180 / 180+ day buckets",
    dependencies=[CAN_REPORT],
)
def get_ageing_report(query: Annotated[AgeingQuery, Query()], scope: ScopeDep, stock: Stock) -> AgeingReport:
    return stock.ageing(scope, query)


@router.get(
    "/reports/stock-summary",
    summary="Stock summary for a period (opening, in, out, transfers, closing) or, without fromDate, the stock "
    "valuation as on toDate; at each batch's actual cost",
    dependencies=[CAN_REPORT],
)
def get_stock_summary(
    query: Annotated[StockSummaryQuery, Query()], scope: ScopeDep, stock: Stock
) -> StockSummaryReport:
    return stock.summary(scope, query)


@router.get(
    "/reports/item-sales",
    summary="Item sales for a period by item or customer: quantity, sales, cost and margin, net of credit notes",
    dependencies=[CAN_REPORT],
)
def get_item_sales_report(
    query: Annotated[ItemSalesQuery, Query()], scope: ScopeDep, reports: Reports
) -> ItemSalesReport:
    return reports.item_sales(scope, query)


@router.get(
    "/reports/purchases",
    summary="Goods received (GRN valuation) for a period by item, supplier or GRN, at price and at landed cost",
    dependencies=[CAN_REPORT],
)
def get_purchases_report(
    query: Annotated[PurchasesQuery, Query()], scope: ScopeDep, reports: Reports
) -> PurchasesReport:
    return reports.purchases(scope, query)


@router.get(
    "/items/{itemId}/rack-history",
    summary="The racks an item has been in at a location, with what is there now (for picking a rack)",
    dependencies=[CAN_VIEW_STOCK],
    responses=NOT_FOUND_RESPONSE,
)
def list_item_rack_history(
    item_id: ItemId, query: Annotated[RackHistoryQuery, Query()], stock: Stock
) -> list[RackHistoryOut]:
    return stock.rack_history(item_id, query.location_id)


@router.get("/movements", summary="Stock movements (the ledger), newest first", dependencies=[CAN_REPORT])
def list_movements(query: Annotated[MovementQuery, Query()], stock: Stock) -> Page[MovementRow]:
    return stock.movements(query)


@router.get("/movement-types", summary="Kinds of stock movement, for the movement register filter",
            dependencies=[CAN_REPORT])  # fmt: skip
def list_movement_types(stock: Stock) -> list[MovementTypeOut]:
    return stock.movement_types()


@router.get("/lots", summary="GRN batches: received quantity, GRN date and what is left", dependencies=[CAN_VIEW_STOCK])
def list_lots(query: Annotated[LotQuery, Query()], documents: Documents) -> Page[LotListItem]:
    return documents.lots(query)


# ---------------------------------------------------------------- opening stock


@router.post(
    "/opening-stock",
    summary="Enter stock on hand at go-live with its original GRN number and date",
    status_code=201,
    dependencies=[CAN_RECEIVE],
    responses=POSTING_RESPONSES,
)
def create_opening_stock(data: OpeningStockCreate, documents: Documents) -> list[LotListItem]:
    return documents.create_opening(data)


# ---------------------------------------------------------------- transfers


@router.get("/transfers", summary="Stock transfers, newest first", dependencies=[CAN_SEE_TRANSFERS])
def list_transfers(query: Annotated[TransferQuery, Query()], documents: Documents) -> Page[TransferListItem]:
    return documents.transfers(query)


@router.get(
    "/transfers/{transferId}",
    summary="One transfer with the GRN batches it moved",
    dependencies=[CAN_SEE_TRANSFERS],
    responses=NOT_FOUND_RESPONSE,
)
def get_transfer(transfer_id: Annotated[int, Path(alias="transferId", gt=0)], documents: Documents) -> TransferDetail:
    return documents.transfer(transfer_id)


@router.get(
    "/transfers/{transferId}/challan",
    summary="The delivery challan of a transfer between branches, for printing",
    dependencies=[CAN_SEE_TRANSFERS],
    responses=NOT_FOUND_RESPONSE,
)
def get_transfer_challan(
    transfer_id: Annotated[int, Path(alias="transferId", gt=0)], documents: Documents
) -> DeliveryChallan:
    return documents.challan(transfer_id)


@router.post(
    "/transfers",
    summary="Transfer stock (GRN dates are kept): within a branch it moves at once; to another branch it is "
    "dispatched and in transit until received there",
    status_code=201,
    dependencies=[CAN_TRANSFER],
    responses=POSTING_RESPONSES,
)
def create_transfer(data: TransferCreate, documents: Documents, response: Response) -> TransferDetail:
    created = documents.create_transfer(data)
    response.headers["Location"] = f"transfers/{created.id}"
    return created


@router.post(
    "/transfers/{transferId}/receive",
    summary="Record what arrived of a transfer in transit (every line); less than sent is a shortage",
    dependencies=[CAN_TRANSFER],
    responses={**NOT_FOUND_RESPONSE, **POSTING_RESPONSES},
)
def receive_transfer(
    transfer_id: Annotated[int, Path(alias="transferId", gt=0)], data: TransferReceive, documents: Documents
) -> TransferDetail:
    return documents.receive_transfer(transfer_id, data)


@router.post(
    "/transfers/{transferId}/cancel",
    summary="Call back a transfer in transit: the same batches go back where they were taken from",
    dependencies=[CAN_TRANSFER],
    responses={**NOT_FOUND_RESPONSE, **POSTING_RESPONSES},
)
def cancel_transfer(
    transfer_id: Annotated[int, Path(alias="transferId", gt=0)], data: TransferCancel, documents: Documents
) -> TransferDetail:
    return documents.cancel_transfer(transfer_id, data)


# ---------------------------------------------------------------- adjustments


@router.get("/adjustments", summary="Stock adjustments, newest first", dependencies=[CAN_SEE_ADJUSTMENTS])
def list_adjustments(query: Annotated[AdjustmentQuery, Query()], documents: Documents) -> Page[AdjustmentListItem]:
    return documents.adjustments(query)


@router.get(
    "/adjustment-settings",
    summary="The approval limit: adjustments worth no more than this post without approval",
    dependencies=[CAN_SEE_ADJUSTMENTS],
)
def get_adjustment_settings(db: DbSession) -> AdjustmentSettings:
    return AdjustmentSettings(approval_limit=adjustment_approval_limit(db))


@router.put(
    "/adjustment-settings",
    summary="Change the approval limit (0 = every adjustment by a user who can't approve waits)",
    dependencies=[CAN_APPROVE_ADJUSTMENTS],
    responses=CONCURRENCY_RESPONSES,
)
def update_adjustment_settings(
    data: AdjustmentSettingsUpdate, db: DbSession, actor: CurrentUserDep
) -> AdjustmentSettings:
    return AdjustmentSettings(approval_limit=set_adjustment_approval_limit(db, data.approval_limit, actor.id))


@router.get(
    "/adjustments/{adjustmentId}",
    summary="One adjustment with the GRN batches it changed",
    dependencies=[CAN_SEE_ADJUSTMENTS],
    responses=NOT_FOUND_RESPONSE,
)
def get_adjustment(
    adjustment_id: Annotated[int, Path(alias="adjustmentId", gt=0)], documents: Documents
) -> AdjustmentDetail:
    return documents.adjustment(adjustment_id)


@router.post(
    "/adjustments",
    summary="Increase or decrease stock with a reason; waits for approval unless the user may approve or it is "
    "within the approval limit",
    status_code=201,
    dependencies=[CAN_ADJUST],
    responses=POSTING_RESPONSES,
)
def create_adjustment(data: AdjustmentCreate, documents: Documents, response: Response) -> AdjustmentDetail:
    created = documents.create_adjustment(data)
    response.headers["Location"] = f"adjustments/{created.id}"
    return created


@router.post(
    "/adjustments/{adjustmentId}/approve",
    summary="Approve a waiting adjustment: the stock moves now (checked again)",
    dependencies=[CAN_APPROVE_ADJUSTMENTS],
    responses={**NOT_FOUND_RESPONSE, **POSTING_RESPONSES},
)
def approve_adjustment(
    adjustment_id: Annotated[int, Path(alias="adjustmentId", gt=0)], data: AdjustmentDecision, documents: Documents
) -> AdjustmentDetail:
    return documents.approve_adjustment(adjustment_id, data)


@router.post(
    "/adjustments/{adjustmentId}/reject",
    summary="Reject a waiting adjustment (a reason is required); no stock moves",
    dependencies=[CAN_APPROVE_ADJUSTMENTS],
    responses={**NOT_FOUND_RESPONSE, **POSTING_RESPONSES},
)
def reject_adjustment(
    adjustment_id: Annotated[int, Path(alias="adjustmentId", gt=0)], data: AdjustmentDecision, documents: Documents
) -> AdjustmentDetail:
    return documents.reject_adjustment(adjustment_id, data)
