import {
  GetServiceContractCounts$Params,
  ListServiceContracts$Params,
  MachineAsc,
  ServiceContractCounts,
} from '@trishul/core-api';
import { allOf } from '@trishul/shared-util';

// API types come from the generated client; permission codes, filters and labels are added here.
export type {
  AscCallVisit,
  AscCallVisitSet,
  AscImportResult,
  AscImportRow,
  AscImportSummary,
  AscVisitDay,
  AscVisitEngineer,
  ContractEngineerOption,
  ContractFormOptions,
  ContractPlanCreate,
  ContractPlanItem,
  ContractPlanUpdate,
  MachineAsc,
  ServiceContractCounts,
  ServiceContractCreate,
  ServiceContractDetail,
  ServiceContractListItem,
  ServiceContractRenew,
  ServiceContractUpdate,
} from '@trishul/core-api';

export type AscState = MachineAsc['state'];
export type AscStatusFilter = NonNullable<
  ListServiceContracts$Params['status']
>;

/** Query of the ASC list; page and page size are always set. */
export type AscQuery = ListServiceContracts$Params &
  Required<Pick<ListServiceContracts$Params, 'page' | 'pageSize'>>;

/** Filters of the count tiles: search and branch, the same as the list. */
export type AscCountQuery = GetServiceContractCounts$Params;

export const ASC_STATUS_FILTERS = allOf<AscStatusFilter>()([
  'live',
  'expiring_7',
  'expiring_15',
  'expiring',
  'expired',
  'expired_30',
  'cancelled',
  'inactive',
  'all',
]);

export const ASC_STATUS_LABELS: Record<AscStatusFilter, string> = {
  live: 'Live',
  expiring_7: 'Expiring in 7 days',
  expiring_15: 'Expiring in 15 days',
  expiring: 'Expiring in 30 days',
  expired: 'Expired – renewal due',
  expired_30: 'Expired in last 30 days',
  cancelled: 'Cancelled',
  inactive: 'Inactive (expired or cancelled)',
  all: 'All',
};

/** A count tile above the ASC list: clicking it shows those contracts (sets the list's status filter). */
export interface AscCountTile {
  count: keyof ServiceContractCounts;
  status: AscStatusFilter;
  label: string;
  icon: string;
  tone?: 'danger' | 'warn';
}

export const ASC_COUNT_TILES: readonly AscCountTile[] = [
  { count: 'all', status: 'all', label: 'All', icon: 'description' },
  {
    count: 'expiring7',
    status: 'expiring_7',
    label: 'Expiring in 7 days',
    icon: 'running_with_errors',
    tone: 'danger',
  },
  {
    count: 'expiring15',
    status: 'expiring_15',
    label: 'Expiring in 15 days',
    icon: 'schedule',
    tone: 'warn',
  },
  {
    count: 'expiring30',
    status: 'expiring',
    label: 'Expiring in 30 days',
    icon: 'event',
    tone: 'warn',
  },
  {
    count: 'expired30',
    status: 'expired_30',
    label: 'Expired in last 30 days',
    icon: 'event_busy',
    tone: 'danger',
  },
  { count: 'inactive', status: 'inactive', label: 'Inactive', icon: 'block' },
];

/**
 * Who may open the ASC screens / change contracts / change plans and prices / upload the register / count visits
 * from service calls. The API checks the same codes:
 * backend/src/trishul_api/modules/service/contracts/router.py.
 */
export const ASC_VIEW_PERMISSIONS = [
  'svc.contract.view',
  'svc.contract.manage',
] as const;
export const ASC_MANAGE_PERMISSION = 'svc.contract.manage';
export const ASC_PLAN_MANAGE_PERMISSION = 'svc.contract.plan.manage';
export const ASC_IMPORT_PERMISSION = 'svc.contract.import';
export const ASC_VISIT_PERMISSION = 'svc.contract.visit';
