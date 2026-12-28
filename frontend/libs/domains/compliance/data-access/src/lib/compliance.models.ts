export type {
  ComplianceBranchRow,
  ComplianceCounts,
  ComplianceGap,
  ComplianceGroupRow,
  ComplianceSummary,
  ComplianceTask,
  DocumentRequirementIn,
  DocumentRequirementOut,
  ExemptionOut,
  ExemptionRequest,
} from '@trishul/core-api';

/** core.permission codes of document compliance (migration 0093). */
export const COMPLIANCE_VIEW_PERMISSIONS = [
  'core.compliance.view',
  'core.compliance.configure',
] as const;
export const COMPLIANCE_CONFIGURE_PERMISSION = 'core.compliance.configure';

export type GapState = 'Missing' | 'Expired' | 'Not yet valid';
export const GAP_STATES: readonly GapState[] = ['Missing', 'Expired', 'Not yet valid'];
export const GAP_STATE_SEVERITY: Record<GapState, 'danger' | 'warn' | 'info'> = {
  Missing: 'danger',
  Expired: 'warn',
  'Not yet valid': 'info',
};

export type ExemptionStatus = 'Pending' | 'Approved' | 'Rejected' | 'Withdrawn';
export const EXEMPTION_STATUSES: readonly ExemptionStatus[] = [
  'Pending',
  'Approved',
  'Rejected',
  'Withdrawn',
];
export const EXEMPTION_STATUS_SEVERITY: Record<
  ExemptionStatus,
  'warn' | 'success' | 'danger' | 'neutral'
> = {
  Pending: 'warn',
  Approved: 'success',
  Rejected: 'danger',
  Withdrawn: 'neutral',
};

export type BranchType = 'Head office' | 'Warehouse' | 'Branch' | 'Service point';
export const BRANCH_TYPES: readonly BranchType[] = [
  'Head office',
  'Warehouse',
  'Branch',
  'Service point',
];

/** Filters of the missing-documents list (ComplianceGapQuery on the server). */
export interface ComplianceGapQuery {
  page: number;
  pageSize: number;
  search?: string;
  state?: GapState;
  documentTypeId?: number;
  documentRequirementId?: number;
  branchId?: number;
  mine?: boolean;
}

export interface ExemptionQuery {
  page: number;
  pageSize: number;
  status?: ExemptionStatus;
  documentRequirementId?: number;
}
