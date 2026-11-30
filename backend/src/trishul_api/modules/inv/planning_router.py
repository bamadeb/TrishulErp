"""Movement classes (/inv/movement-classes, /inv/movement-analysis) and reorder (/inv/reorder)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.inv.common import ITEM_MANAGE, STOCK_USERS
from trishul_api.modules.inv.planning_schemas import (
    ClassificationCreate,
    ClassificationResult,
    MovementAnalysisQuery,
    MovementAnalysisRow,
    MovementClassOut,
    MovementClassUpdate,
    ReorderOrderCreate,
    ReorderOrderOut,
    ReorderQuery,
    ReorderRow,
)
from trishul_api.modules.inv.planning_service import PlanningService

router = APIRouter(prefix="/inv", tags=["stock-planning"])

CAN_READ = Depends(require_permission(*STOCK_USERS, ITEM_MANAGE, "pur.po.manage"))
CAN_CLASSIFY = Depends(require_permission(ITEM_MANAGE))
CAN_ORDER = Depends(require_permission("pur.po.manage"))


def _service(db: DbSession, actor: CurrentUserDep) -> PlanningService:
    return PlanningService(db, actor)


Planning = Annotated[PlanningService, Depends(_service)]


@router.get(
    "/movement-classes",
    summary="Movement classes (fast, slow, non-moving) with their thresholds and item counts",
    dependencies=[CAN_READ],
)
def list_movement_classes(planning: Planning) -> list[MovementClassOut]:
    return planning.classes()


@router.put(
    "/movement-classes/{classId}",
    summary="Change a movement class's threshold (issues in 12 months)",
    dependencies=[CAN_CLASSIFY],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_movement_class(
    class_id: Annotated[int, Path(alias="classId", gt=0)],
    data: MovementClassUpdate,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
    planning: Planning,
) -> MovementClassOut:
    return planning.update_class(class_id, row_version, data)


@router.post(
    "/movement-classifications",
    summary="Classify every stock item by its sales and issues in the last 12 months",
    status_code=201,
    dependencies=[CAN_CLASSIFY],
)
def create_movement_classification(data: ClassificationCreate, planning: Planning) -> ClassificationResult:
    return planning.classify(data)


@router.get(
    "/movement-analysis",
    summary="Stock items with their class, sales and issues in 12 months, and stock held",
    dependencies=[CAN_READ],
)
def list_movement_analysis(
    query: Annotated[MovementAnalysisQuery, Query()], planning: Planning
) -> Page[MovementAnalysisRow]:
    return planning.movement(query)


@router.get(
    "/reorder",
    summary="Items at or below their reorder level, counting reserved stock and open purchase orders",
    dependencies=[CAN_READ],
)
def list_reorder(query: Annotated[ReorderQuery, Query()], planning: Planning) -> Page[ReorderRow]:
    return planning.reorder(query)


@router.post(
    "/reorder-orders",
    summary="Put items to reorder on a new draft purchase order for one supplier",
    status_code=201,
    dependencies=[CAN_ORDER],
)
def create_reorder_order(data: ReorderOrderCreate, planning: Planning) -> ReorderOrderOut:
    return planning.order(data)
