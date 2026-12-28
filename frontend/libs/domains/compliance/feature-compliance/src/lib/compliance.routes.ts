import { Routes } from '@angular/router';
import {
  ASSET_MANAGE_PERMISSION,
  ASSET_VERIFY_VIEW_PERMISSIONS,
  ASSET_VIEW_PERMISSIONS,
  COMPANY_DOCUMENT_VIEW_PERMISSIONS,
  COMPLIANCE_VIEW_PERMISSIONS,
} from '@trishul/compliance-data-access';
import { permissionGuard } from '@trishul/core-auth';
import { AssetCategoriesPage } from './asset-categories.page';
import { AssetDetailPage } from './asset-detail.page';
import { AssetImportPage } from './asset-import.page';
import { AssetListPage } from './asset-list.page';
import { AssetReportsPage } from './asset-reports.page';
import { AssetVerificationPage } from './asset-verification.page';
import { AssetVerificationsPage } from './asset-verifications.page';
import { CompanyDocumentDetailPage } from './company-document-detail.page';
import { CompanyDocumentListPage } from './company-document-list.page';
import { ComplianceDashboardPage } from './compliance-dashboard.page';
import { DocumentRulesPage } from './document-rules.page';
import { DocumentTypesPage } from './document-types.page';
import { MissingDocumentsPage } from './missing-documents.page';

/** Assets & Compliance (/compliance): company documents (phase 1), document compliance (phase 2), asset register (phase 3), asset life cycle and reports (phase 4), QR labels and verification (phase 5). */
export const complianceRoutes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  {
    path: 'dashboard',
    title: 'Compliance dashboard',
    canActivate: [permissionGuard(...COMPLIANCE_VIEW_PERMISSIONS)],
    component: ComplianceDashboardPage,
  },
  {
    path: 'missing',
    title: 'Missing documents',
    canActivate: [permissionGuard(...COMPLIANCE_VIEW_PERMISSIONS)],
    component: MissingDocumentsPage,
  },
  {
    path: 'rules',
    title: 'Document rules',
    canActivate: [permissionGuard(...COMPLIANCE_VIEW_PERMISSIONS)],
    component: DocumentRulesPage,
  },
  {
    path: 'documents',
    title: 'Company documents',
    canActivate: [permissionGuard(...COMPANY_DOCUMENT_VIEW_PERMISSIONS)],
    component: CompanyDocumentListPage,
  },
  {
    path: 'documents/:documentId',
    title: 'Company document',
    canActivate: [permissionGuard(...COMPANY_DOCUMENT_VIEW_PERMISSIONS)],
    component: CompanyDocumentDetailPage,
  },
  {
    path: 'document-types',
    title: 'Document types',
    canActivate: [permissionGuard(...COMPANY_DOCUMENT_VIEW_PERMISSIONS)],
    component: DocumentTypesPage,
  },
  {
    path: 'assets',
    title: 'Asset register',
    canActivate: [permissionGuard(...ASSET_VIEW_PERMISSIONS)],
    component: AssetListPage,
  },
  {
    path: 'assets/:assetId',
    title: 'Asset',
    canActivate: [permissionGuard(...ASSET_VIEW_PERMISSIONS)],
    component: AssetDetailPage,
  },
  {
    path: 'asset-categories',
    title: 'Asset categories',
    canActivate: [permissionGuard(...ASSET_VIEW_PERMISSIONS)],
    component: AssetCategoriesPage,
  },
  {
    path: 'asset-import',
    title: 'Load asset list',
    canActivate: [permissionGuard(ASSET_MANAGE_PERMISSION)],
    component: AssetImportPage,
  },
  {
    path: 'asset-reports',
    title: 'Asset reports',
    canActivate: [permissionGuard(...ASSET_VIEW_PERMISSIONS)],
    component: AssetReportsPage,
  },
  {
    path: 'asset-verification',
    title: 'Asset verification',
    canActivate: [permissionGuard(...ASSET_VERIFY_VIEW_PERMISSIONS)],
    component: AssetVerificationsPage,
  },
  {
    path: 'asset-verification/:verificationId',
    title: 'Asset verification',
    canActivate: [permissionGuard(...ASSET_VERIFY_VIEW_PERMISSIONS)],
    component: AssetVerificationPage,
  },
];
