"""The asset register (Assets & Compliance > Asset register, Asset categories, Load asset list)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Path, Query, Response, UploadFile

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE, problem_response
from trishul_api.common.schemas import Page
from trishul_api.modules.hr.assets import documents  # noqa: F401  (registers the document target)
from trishul_api.modules.hr.assets.imports import MAX_BYTES, AssetImporter, template
from trishul_api.modules.hr.assets.labels import asset_labels
from trishul_api.modules.hr.assets.reports import AssetReports
from trishul_api.modules.hr.assets.schemas import (
    AssetAmcIn,
    AssetAssign,
    AssetCategoryIn,
    AssetCategoryOut,
    AssetDetail,
    AssetDispose,
    AssetFormOptions,
    AssetImportResult,
    AssetIn,
    AssetLabelQuery,
    AssetListItem,
    AssetMaintenanceIn,
    AssetQuery,
    AssetRepair,
    AssetReport,
    AssetReturn,
    AssetScan,
    AssetScanResult,
    AssetTransfer,
    AssetUpdate,
    AssetVerificationClose,
    AssetVerificationDetail,
    AssetVerificationLineOut,
    AssetVerificationMark,
    AssetVerificationOut,
    AssetVerificationQuery,
    AssetVerificationStart,
    EmployeeAssetOut,
)
from trishul_api.modules.hr.assets.service import MANAGE, VIEW, AssetService
from trishul_api.modules.hr.assets.verification import RUN as VERIFY_RUN
from trishul_api.modules.hr.assets.verification import VIEW as VERIFY_VIEW
from trishul_api.modules.hr.assets.verification import AssetVerificationService

router = APIRouter(prefix="/hr", tags=["assets"])

CAN_VIEW = Depends(require_permission(*VIEW))
CAN_MANAGE = Depends(require_permission(MANAGE))
# The employee screen shows what an employee holds; HR users who manage employees see it too.
CAN_SEE_HOLDINGS = Depends(require_permission(*VIEW, "core.employee.view", "core.employee.manage"))

AssetId = Annotated[int, Path(alias="assetId", gt=0)]
CategoryId = Annotated[int, Path(alias="assetCategoryId", gt=0)]
EmployeeId = Annotated[int, Path(alias="employeeId", gt=0)]
AmcId = Annotated[int, Path(alias="amcId", gt=0)]
MaintenanceId = Annotated[int, Path(alias="maintenanceId", gt=0)]
VerificationId = Annotated[int, Path(alias="verificationId", gt=0)]
LineId = Annotated[int, Path(alias="lineId", gt=0)]
CAN_SEE_ROUNDS = Depends(require_permission(*VERIFY_VIEW))
CAN_RUN_ROUNDS = Depends(require_permission(*VERIFY_RUN))
_PDF: dict[int | str, dict[str, Any]] = {200: {"content": {"application/pdf": {}}}}
Match = Annotated[bytes, Depends(if_match_row_version)]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_XLSX_RESPONSE: dict[int | str, dict[str, Any]] = {200: {"content": {XLSX: {}}}}
_BAD_FILE: dict[int | str, dict[str, Any]] = {
    400: problem_response("The file cannot be used (type, size or headings).")
}


def get_service(db: DbSession, user: CurrentUserDep) -> AssetService:
    return AssetService(db, user)


Service = Annotated[AssetService, Depends(get_service)]


# ---------------------------------------------------------------- categories
@router.get("/asset-categories", summary="Kinds of asset", dependencies=[CAN_VIEW])
def list_asset_categories(
    service: Service, include_inactive: Annotated[bool, Query(alias="includeInactive")] = False
) -> list[AssetCategoryOut]:
    return service.categories(include_inactive)


@router.post("/asset-categories", summary="Add a kind of asset", status_code=201, dependencies=[CAN_MANAGE])
def create_asset_category(data: AssetCategoryIn, service: Service, response: Response) -> AssetCategoryOut:
    created = service.create_category(data)
    response.headers["Location"] = f"asset-categories/{created.id}"
    return created


@router.put(
    "/asset-categories/{assetCategoryId}",
    summary="Change a kind of asset, or stop using it",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_asset_category(
    category_id: CategoryId, data: AssetCategoryIn, service: Service, row_version: Match
) -> AssetCategoryOut:
    return service.update_category(category_id, row_version, data)


# ---------------------------------------------------------------- import
@router.get(
    "/asset-imports/template",
    summary="The asset list workbook (.xlsx) to fill in, with the valid categories and branches",
    dependencies=[CAN_MANAGE],
    response_class=Response,
    responses=_XLSX_RESPONSE,
)
def get_asset_import_template(db: DbSession) -> Response:
    return Response(
        content=template(db),
        media_type=XLSX,
        headers={
            "Content-Disposition": 'attachment; filename="asset-list-template.xlsx"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post(
    "/asset-imports/preview",
    summary="Check an asset list row by row; nothing is saved",
    dependencies=[CAN_MANAGE],
    responses=_BAD_FILE,
)
def preview_asset_import(
    db: DbSession, user: CurrentUserDep, file: Annotated[UploadFile, File(description="The asset list (.xlsx)")]
) -> AssetImportResult:
    return AssetImporter(db, user).check(file.file.read(MAX_BYTES + 1))


@router.post(
    "/asset-imports",
    summary="Load an asset list: every asset is created, or none when any row has an error",
    status_code=201,
    dependencies=[CAN_MANAGE],
    responses=_BAD_FILE,
)
def import_asset_list(
    db: DbSession, user: CurrentUserDep, file: Annotated[UploadFile, File(description="The asset list (.xlsx)")]
) -> AssetImportResult:
    return AssetImporter(db, user).apply(file.file.read(MAX_BYTES + 1))


# ---------------------------------------------------------------- assets
@router.get(
    "/assets", summary="The asset register: filtered, with age, warranty and replacement", dependencies=[CAN_VIEW]
)
def list_assets(query: Annotated[AssetQuery, Query()], service: Service) -> Page[AssetListItem]:
    return service.search(query)


# Declared before /assets/{assetId} so "form-options" is not parsed as an id.
@router.get("/assets/form-options", summary="Dropdown values for the asset register and form", dependencies=[CAN_VIEW])
def get_asset_form_options(service: Service) -> AssetFormOptions:
    return service.form_options()


@router.get(
    "/assets/{assetId}",
    summary="One asset with its holders and moves",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_asset(asset_id: AssetId, service: Service) -> AssetDetail:
    return service.get(asset_id)


@router.post("/assets", summary="Add an asset (in the store at its branch)", status_code=201, dependencies=[CAN_MANAGE])
def create_asset(data: AssetIn, service: Service, response: Response) -> AssetDetail:
    created = service.create(data)
    response.headers["Location"] = f"assets/{created.id}"
    return created


@router.put(
    "/assets/{assetId}",
    summary="Correct an asset's details",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_asset(asset_id: AssetId, data: AssetUpdate, service: Service, row_version: Match) -> AssetDetail:
    return service.update(asset_id, row_version, data)


@router.post(
    "/assets/{assetId}/assign",
    summary="Give an asset in the store to an employee",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def assign_asset(asset_id: AssetId, data: AssetAssign, service: Service) -> AssetDetail:
    return service.assign(asset_id, data)


@router.post(
    "/assets/{assetId}/return",
    summary="Take an asset back from its holder, into the store or for repair",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def return_asset(asset_id: AssetId, data: AssetReturn, service: Service) -> AssetDetail:
    return service.take_back(asset_id, data)


@router.post(
    "/assets/{assetId}/transfer",
    summary="Move an asset to another branch, place or department",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def transfer_asset(asset_id: AssetId, data: AssetTransfer, service: Service) -> AssetDetail:
    return service.transfer(asset_id, data)


@router.post(
    "/assets/{assetId}/repair",
    summary="Send an asset in the store for repair, or bring it back",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def repair_asset(asset_id: AssetId, data: AssetRepair, service: Service) -> AssetDetail:
    return service.repair(asset_id, data)


@router.post(
    "/assets/{assetId}/dispose",
    summary="Retire, write off as lost, or dispose of an asset",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def dispose_asset(asset_id: AssetId, data: AssetDispose, service: Service) -> AssetDetail:
    return service.dispose(asset_id, data)


@router.get(
    "/employees/{employeeId}/assets",
    summary="Assets an employee holds now, and held before",
    dependencies=[CAN_SEE_HOLDINGS],
    responses=NOT_FOUND_RESPONSE,
)
def list_employee_assets(employee_id: EmployeeId, service: Service) -> list[EmployeeAssetOut]:
    return service.employee_assets(employee_id)


# ---------------------------------------------------------------- maintenance contracts and services
@router.post(
    "/assets/{assetId}/amc",
    summary="Add a maintenance contract to an asset (a renewal is a new contract)",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def add_asset_amc(asset_id: AssetId, data: AssetAmcIn, service: Service) -> AssetDetail:
    return service.add_amc(asset_id, data)


@router.put(
    "/asset-amcs/{amcId}",
    summary="Correct a maintenance contract",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_asset_amc(amc_id: AmcId, data: AssetAmcIn, service: Service, row_version: Match) -> AssetDetail:
    return service.update_amc(amc_id, row_version, data)


@router.post(
    "/asset-amcs/{amcId}/remove",
    summary="Remove a maintenance contract entered by mistake",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def remove_asset_amc(amc_id: AmcId, service: Service) -> AssetDetail:
    return service.remove_amc(amc_id)


@router.post(
    "/assets/{assetId}/maintenance",
    summary="Record a service or repair of an asset",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def add_asset_maintenance(asset_id: AssetId, data: AssetMaintenanceIn, service: Service) -> AssetDetail:
    return service.add_maintenance(asset_id, data)


@router.put(
    "/asset-maintenance/{maintenanceId}",
    summary="Correct a service record",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_asset_maintenance(
    maintenance_id: MaintenanceId, data: AssetMaintenanceIn, service: Service, row_version: Match
) -> AssetDetail:
    return service.update_maintenance(maintenance_id, row_version, data)


@router.post(
    "/asset-maintenance/{maintenanceId}/remove",
    summary="Remove a service record entered by mistake",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def remove_asset_maintenance(maintenance_id: MaintenanceId, service: Service) -> AssetDetail:
    return service.remove_maintenance(maintenance_id)


# ---------------------------------------------------------------- reports
@router.get(
    "/asset-reports/summary",
    summary="Assets by category, branch and age, and the costliest to keep running",
    dependencies=[CAN_VIEW],
)
def get_asset_report(db: DbSession, user: CurrentUserDep) -> AssetReport:
    return AssetReports(db, user).summary()


@router.get(
    "/asset-reports/register-export",
    summary="The asset register as an Excel workbook",
    dependencies=[CAN_VIEW],
    response_class=Response,
    responses=_XLSX_RESPONSE,
)
def get_asset_register_export(db: DbSession, user: CurrentUserDep) -> Response:
    return Response(
        content=AssetReports(db, user).register_workbook(),
        media_type=XLSX,
        headers={
            "Content-Disposition": 'attachment; filename="asset-register.xlsx"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ---------------------------------------------------------------- QR labels and physical verification
@router.get(
    "/asset-labels",
    summary="QR labels (PDF) for the chosen assets, or those of a branch or category",
    dependencies=[CAN_SEE_ROUNDS],
    response_class=Response,
    responses=_PDF,
)
def get_asset_labels(query: Annotated[AssetLabelQuery, Query()], db: DbSession, user: CurrentUserDep) -> Response:
    return Response(
        content=asset_labels(db, user, query),
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'inline; filename="asset-labels.pdf"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


def get_verification_service(db: DbSession, user: CurrentUserDep) -> AssetVerificationService:
    return AssetVerificationService(db, user)


Rounds = Annotated[AssetVerificationService, Depends(get_verification_service)]


@router.get("/asset-verifications", summary="Physical verification rounds, latest first", dependencies=[CAN_SEE_ROUNDS])
def list_asset_verifications(
    query: Annotated[AssetVerificationQuery, Query()], rounds: Rounds
) -> Page[AssetVerificationOut]:
    return rounds.search(query)


@router.post(
    "/asset-verifications",
    summary="Start verifying a branch: every asset in use there is listed to be checked",
    status_code=201,
    dependencies=[CAN_RUN_ROUNDS],
)
def create_asset_verification(
    data: AssetVerificationStart, rounds: Rounds, response: Response
) -> AssetVerificationDetail:
    created = rounds.start(data)
    response.headers["Location"] = f"asset-verifications/{created.id}"
    return created


@router.get(
    "/asset-verifications/{verificationId}",
    summary="A verification round with every asset and what was found",
    dependencies=[CAN_SEE_ROUNDS],
    responses=NOT_FOUND_RESPONSE,
)
def get_asset_verification(verification_id: VerificationId, rounds: Rounds) -> AssetVerificationDetail:
    return rounds.get(verification_id)


@router.post(
    "/asset-verifications/{verificationId}/scan",
    summary="Check an asset by its scanned or typed QR code",
    dependencies=[CAN_RUN_ROUNDS],
    responses=NOT_FOUND_RESPONSE,
)
def scan_asset(verification_id: VerificationId, data: AssetScan, rounds: Rounds) -> AssetScanResult:
    return rounds.scan(verification_id, data)


@router.post(
    "/asset-verifications/{verificationId}/close",
    summary="Close a round: assets still unchecked become Not found",
    dependencies=[CAN_RUN_ROUNDS],
    responses=NOT_FOUND_RESPONSE,
)
def close_asset_verification(
    verification_id: VerificationId, data: AssetVerificationClose, rounds: Rounds
) -> AssetVerificationDetail:
    return rounds.close(verification_id, data)


@router.post(
    "/asset-verification-lines/{lineId}/mark",
    summary="Set a line of an open round by hand (e.g. Not found after a search)",
    dependencies=[CAN_RUN_ROUNDS],
    responses=NOT_FOUND_RESPONSE,
)
def mark_asset_verification_line(
    line_id: LineId, data: AssetVerificationMark, rounds: Rounds
) -> AssetVerificationLineOut:
    return rounds.mark(line_id, data)
