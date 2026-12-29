export type {
  CompanyDocumentBranchOption,
  CompanyDocumentDetail,
  CompanyDocumentEmployeeOption,
  CompanyDocumentFormOptions,
  CompanyDocumentIn,
  CompanyDocumentListItem,
  CompanyDocumentOption,
  CompanyDocumentRenewal,
  CompanyDocumentUpdate,
  DocumentTypeIn,
  DocumentTypeOut,
  DocumentVersion,
} from '@trishul/core-api';

/** core.permission codes of company documents (migration 0100). */
export const COMPANY_DOCUMENT_VIEW_PERMISSIONS = [
  'core.company_document.view',
  'core.company_document.manage',
] as const;
export const COMPANY_DOCUMENT_MANAGE_PERMISSION = 'core.company_document.manage';
export const COMPANY_DOCUMENT_CONFIDENTIAL_PERMISSION =
  'core.company_document.confidential';

/** The entity type of company documents in the common document module (their files). */
export const COMPANY_DOCUMENT_ENTITY = 'core.company_document';

export type CompanyDocumentStatus =
  | 'Active'
  | 'Due for renewal'
  | 'Expired'
  | 'Upcoming'
  | 'Superseded';

export const COMPANY_DOCUMENT_STATUSES: readonly CompanyDocumentStatus[] = [
  'Active',
  'Due for renewal',
  'Expired',
  'Upcoming',
  'Superseded',
];

/** The colour of each status (the severities of the shared status badge). */
export const COMPANY_DOCUMENT_STATUS_SEVERITY: Record<
  CompanyDocumentStatus,
  'success' | 'info' | 'warn' | 'danger' | 'neutral'
> = {
  Active: 'success',
  'Due for renewal': 'warn',
  Expired: 'danger',
  Upcoming: 'info',
  Superseded: 'neutral',
};

export type DocumentGroup =
  | 'Legal'
  | 'Statutory'
  | 'Licence'
  | 'Property'
  | 'Dealership'
  | 'Insurance'
  | 'Bank'
  | 'Vehicle'
  | 'Other';

export const DOCUMENT_GROUPS: readonly DocumentGroup[] = [
  'Legal',
  'Statutory',
  'Licence',
  'Property',
  'Dealership',
  'Insurance',
  'Bank',
  'Vehicle',
  'Other',
];

export type DocumentAppliesTo =
  | 'Company'
  | 'Region'
  | 'Branch'
  | 'Principal'
  | 'Asset';

/** What a document of each kind belongs to, in words for the form. */
export const DOCUMENT_APPLIES_TO: readonly {
  value: DocumentAppliesTo;
  label: string;
}[] = [
  { value: 'Company', label: 'The company' },
  { value: 'Region', label: 'A region' },
  { value: 'Branch', label: 'A branch or warehouse' },
  { value: 'Principal', label: 'A brand (dealership)' },
  { value: 'Asset', label: 'An asset (vehicle, machinery)' },
];

/** Filters of the company document register (CompanyDocumentQuery on the server). */
export interface CompanyDocumentQuery {
  page: number;
  pageSize: number;
  sort?: string;
  search?: string;
  documentTypeId?: number;
  documentGroup?: DocumentGroup;
  companyId?: number;
  regionId?: number;
  branchId?: number;
  principalId?: number;
  status?: CompanyDocumentStatus;
  expiresWithinDays?: number;
  includeSuperseded?: boolean;
}
