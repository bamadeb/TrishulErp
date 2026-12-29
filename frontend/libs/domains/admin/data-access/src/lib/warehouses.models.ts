export type {
  BranchPremises,
  WarehouseBranch,
  RegionBranch,
  RegionOut,
  WarehouseBranchCreate,
  WarehouseCompany,
  WarehouseMap,
  WarehouseOut,
} from '@trishul/core-api';

/** Open the Warehouses screen / change warehouses and branch mapping. The API checks the same codes. */
export const WAREHOUSE_VIEW_PERMISSIONS = [
  'core.warehouse.view',
  'core.warehouse.manage',
] as const;
export const WAREHOUSE_MANAGE_PERMISSION = 'core.warehouse.manage';

/** Whether the premises of a warehouse or branch are owned or rented (the compliance checks ask for a rental
 * agreement where they are rented). */
export type PremisesTenure = 'Owned' | 'Rented' | 'Leased' | 'Shared';
export const PREMISES_TENURES: readonly PremisesTenure[] = [
  'Owned',
  'Rented',
  'Leased',
  'Shared',
];
