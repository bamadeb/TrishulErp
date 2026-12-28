export type {
  AssetAmcIn,
  AssetAmcOut,
  AssetAssignmentOut,
  AssetCategoryIn,
  AssetCategoryOut,
  AssetDetail,
  AssetFormOptions,
  AssetImportResult,
  AssetImportRow,
  AssetIn,
  AssetListItem,
  AssetMaintenanceIn,
  AssetMaintenanceOut,
  AssetMovementOut,
  AssetReport,
  AssetReportGroup,
  AssetScanResult,
  AssetVerificationDetail,
  AssetVerificationLineOut,
  AssetVerificationOut,
  VerificationCounts,
  AssetUpdate,
  EmployeeAssetOut,
} from '@trishul/core-api';

/** hr.permission codes of the asset register (migration 0094). */
export const ASSET_VIEW_PERMISSIONS = ['hr.asset.view', 'hr.asset.manage'] as const;
export const ASSET_MANAGE_PERMISSION = 'hr.asset.manage';
/** Physical verification (migration 0096): see rounds / run them. */
export const ASSET_VERIFY_VIEW_PERMISSIONS = ['hr.asset.view', 'hr.asset.manage', 'hr.asset.verify'] as const;
export const ASSET_VERIFY_RUN_PERMISSIONS = ['hr.asset.verify', 'hr.asset.manage'] as const;

export type AssetStatus = 'In store' | 'Assigned' | 'Repair' | 'Retired' | 'Lost' | 'Disposed';
export const ASSET_STATUSES: readonly AssetStatus[] = [
  'In store',
  'Assigned',
  'Repair',
  'Retired',
  'Lost',
  'Disposed',
];
export const ASSET_STATUS_SEVERITY: Record<
  AssetStatus,
  'success' | 'info' | 'warn' | 'danger' | 'neutral'
> = {
  'In store': 'info',
  Assigned: 'success',
  Repair: 'warn',
  Retired: 'neutral',
  Lost: 'danger',
  Disposed: 'neutral',
};

export type AssetCondition = 'Good' | 'Fair' | 'Poor' | 'Damaged';
export const ASSET_CONDITIONS: readonly AssetCondition[] = ['Good', 'Fair', 'Poor', 'Damaged'];

export type WarrantyStatus = 'Under warranty' | 'Ending soon' | 'Expired';
export const WARRANTY_SEVERITY: Record<WarrantyStatus, 'success' | 'warn' | 'neutral'> = {
  'Under warranty': 'success',
  'Ending soon': 'warn',
  Expired: 'neutral',
};

/** Filters of the asset register (AssetQuery on the server). */
export interface AssetQuery {
  page: number;
  pageSize: number;
  sort?: string;
  search?: string;
  assetCategoryId?: number;
  branchId?: number;
  departmentId?: number;
  status?: AssetStatus;
  holderEmployeeId?: number;
  warrantyWithinDays?: number;
  replacement?: 'Due' | 'Due soon';
  includeDisposed?: boolean;
}

/** The asset entity in the common document module (invoices, warranty cards, photos). */
export const ASSET_ENTITY = 'hr.asset';

export type AmcStatus = 'Upcoming' | 'Active' | 'Ending soon' | 'Ended';
export const AMC_SEVERITY: Record<AmcStatus, 'info' | 'success' | 'warn' | 'neutral'> = {
  Upcoming: 'info',
  Active: 'success',
  'Ending soon': 'warn',
  Ended: 'neutral',
};

export type MaintenanceType = 'Preventive' | 'Breakdown' | 'AMC visit' | 'Inspection';
export const MAINTENANCE_TYPES: readonly MaintenanceType[] = ['Preventive', 'Breakdown', 'AMC visit', 'Inspection'];

export type VerificationResult = 'Found' | 'Damaged' | 'Not found' | 'Moved';
export const VERIFICATION_SEVERITY: Record<VerificationResult, 'success' | 'warn' | 'danger' | 'info'> = {
  Found: 'success',
  Damaged: 'warn',
  'Not found': 'danger',
  Moved: 'info',
};

/** Which assets to print QR labels for (AssetLabelQuery on the server). */
export interface AssetLabelRequest {
  assetIds?: number[];
  branchId?: number;
  assetCategoryId?: number;
  layout?: 'roll' | 'sheet';
}
