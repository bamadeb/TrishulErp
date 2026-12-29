import { Injectable, inject } from '@angular/core';
import { Observable, Subscription } from 'rxjs';
import {
  ApiClient,
  AssetAmcIn,
  AssetAmcOut,
  AssetAssign,
  AssetCategoryIn,
  AssetCategoryOut,
  AssetDetail,
  AssetDispose,
  AssetFormOptions,
  AssetImportResult,
  AssetIn,
  AssetMaintenanceIn,
  AssetMaintenanceOut,
  AssetRepair,
  AssetReport,
  AssetReturn,
  AssetScan,
  AssetScanResult,
  AssetVerificationClose,
  AssetVerificationDetail,
  AssetVerificationLineOut,
  AssetVerificationMark,
  AssetVerificationStart,
  PageAssetVerificationOut,
  AssetTransfer,
  AssetUpdate,
  EmployeeAssetOut,
  PageAssetListItem,
  addAssetAmc,
  addAssetMaintenance,
  assignAsset,
  closeAssetVerification,
  createAssetVerification,
  getAssetLabels,
  getAssetVerification,
  listAssetVerifications,
  markAssetVerificationLine,
  scanAsset,
  createAsset,
  createAssetCategory,
  disposeAsset,
  getAsset,
  getAssetFormOptions,
  getAssetRegisterExport,
  getAssetReport,
  getAssetImportTemplate,
  importAssetList,
  listAssetCategories,
  listAssets,
  listEmployeeAssets,
  previewAssetImport,
  removeAssetAmc,
  removeAssetMaintenance,
  repairAsset,
  returnAsset,
  transferAsset,
  updateAsset,
  updateAssetAmc,
  updateAssetCategory,
  updateAssetMaintenance,
  withRowVersion,
} from '@trishul/core-api';
import { AssetLabelRequest, AssetQuery } from './assets.models';

/** /hr/assets: the asset register, its categories, the asset list import and what employees hold. */
@Injectable({ providedIn: 'root' })
export class AssetApi {
  private readonly api = inject(ApiClient);

  list(query: AssetQuery): Observable<PageAssetListItem> {
    return this.api.call(listAssets, query);
  }

  get(assetId: number): Observable<AssetDetail> {
    return this.api.call(getAsset, { assetId });
  }

  options(): Observable<AssetFormOptions> {
    return this.api.call(getAssetFormOptions);
  }

  create(body: AssetIn): Observable<AssetDetail> {
    return this.api.call(createAsset, { body });
  }

  update(asset: AssetDetail, body: AssetUpdate): Observable<AssetDetail> {
    return this.api.call(updateAsset, { assetId: asset.id, body }, withRowVersion(asset.rowVersion));
  }

  assign(assetId: number, body: AssetAssign): Observable<AssetDetail> {
    return this.api.call(assignAsset, { assetId, body });
  }

  takeBack(assetId: number, body: AssetReturn): Observable<AssetDetail> {
    return this.api.call(returnAsset, { assetId, body });
  }

  transfer(assetId: number, body: AssetTransfer): Observable<AssetDetail> {
    return this.api.call(transferAsset, { assetId, body });
  }

  repair(assetId: number, body: AssetRepair): Observable<AssetDetail> {
    return this.api.call(repairAsset, { assetId, body });
  }

  dispose(assetId: number, body: AssetDispose): Observable<AssetDetail> {
    return this.api.call(disposeAsset, { assetId, body });
  }

  employeeAssets(employeeId: number): Observable<EmployeeAssetOut[]> {
    return this.api.call(listEmployeeAssets, { employeeId });
  }

  categories(includeInactive = false): Observable<AssetCategoryOut[]> {
    return this.api.call(listAssetCategories, { includeInactive });
  }

  createCategory(body: AssetCategoryIn): Observable<AssetCategoryOut> {
    return this.api.call(createAssetCategory, { body });
  }

  updateCategory(category: AssetCategoryOut, body: AssetCategoryIn): Observable<AssetCategoryOut> {
    return this.api.call(
      updateAssetCategory,
      { assetCategoryId: category.id, body },
      withRowVersion(category.rowVersion),
    );
  }

  /** Check an asset list; nothing is saved. */
  previewImport(file: File): Observable<AssetImportResult> {
    return this.api.call(previewAssetImport, { body: { file: file as unknown as string } });
  }

  /** Load an asset list: every row, or none when any row has an error. */
  importList(file: File): Observable<AssetImportResult> {
    return this.api.call(importAssetList, { body: { file: file as unknown as string } });
  }

  addAmc(assetId: number, body: AssetAmcIn): Observable<AssetDetail> {
    return this.api.call(addAssetAmc, { assetId, body });
  }

  updateAmc(amc: AssetAmcOut, body: AssetAmcIn): Observable<AssetDetail> {
    return this.api.call(updateAssetAmc, { amcId: amc.id, body }, withRowVersion(amc.rowVersion));
  }

  removeAmc(amcId: number): Observable<AssetDetail> {
    return this.api.call(removeAssetAmc, { amcId });
  }

  addMaintenance(assetId: number, body: AssetMaintenanceIn): Observable<AssetDetail> {
    return this.api.call(addAssetMaintenance, { assetId, body });
  }

  updateMaintenance(record: AssetMaintenanceOut, body: AssetMaintenanceIn): Observable<AssetDetail> {
    return this.api.call(
      updateAssetMaintenance,
      { maintenanceId: record.id, body },
      withRowVersion(record.rowVersion),
    );
  }

  removeMaintenance(maintenanceId: number): Observable<AssetDetail> {
    return this.api.call(removeAssetMaintenance, { maintenanceId });
  }

  report(): Observable<AssetReport> {
    return this.api.call(getAssetReport);
  }

  downloadTemplate(): Subscription {
    return this.save(this.api.call(getAssetImportTemplate) as Observable<Blob>, 'asset-list-template.xlsx');
  }

  downloadRegister(): Subscription {
    return this.save(this.api.call(getAssetRegisterExport) as Observable<Blob>, 'asset-register.xlsx');
  }

  /** QR labels as a PDF, opened in a new tab to print. */
  printLabels(request: AssetLabelRequest): Subscription {
    return (this.api.call(getAssetLabels, request) as Observable<Blob>).subscribe((blob) => {
      const url = URL.createObjectURL(blob);
      window.open(url, '_blank', 'noopener');
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    });
  }

  verifications(query: {
    page: number;
    pageSize: number;
    branchId?: number;
    status?: 'Open' | 'Closed';
  }): Observable<PageAssetVerificationOut> {
    return this.api.call(listAssetVerifications, query);
  }

  verification(verificationId: number): Observable<AssetVerificationDetail> {
    return this.api.call(getAssetVerification, { verificationId });
  }

  startVerification(body: AssetVerificationStart): Observable<AssetVerificationDetail> {
    return this.api.call(createAssetVerification, { body });
  }

  scan(verificationId: number, body: AssetScan): Observable<AssetScanResult> {
    return this.api.call(scanAsset, { verificationId, body });
  }

  markLine(lineId: number, body: AssetVerificationMark): Observable<AssetVerificationLineOut> {
    return this.api.call(markAssetVerificationLine, { lineId, body });
  }

  closeVerification(verificationId: number, body: AssetVerificationClose): Observable<AssetVerificationDetail> {
    return this.api.call(closeAssetVerification, { verificationId, body });
  }

  // The requests are authenticated, so a plain link cannot be used: fetch the bytes and save them.
  private save(request: Observable<Blob>, fileName: string): Subscription {
    return request.subscribe((blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = fileName;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    });
  }
}
