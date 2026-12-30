import { Route } from '@angular/router';
import {
  LoginPage,
  authGuard,
  guestGuard,
  permissionGuard,
} from '@trishul/core-auth';
import {
  AlertsPage,
  ForbiddenPage,
  NotFoundPage,
  Shell,
} from '@trishul/core-layout';
import {
  EMPLOYEE_VIEW_PERMISSIONS,
  FACE_ATTENDANCE_VIEW_PERMISSIONS,
  LEAVE_VIEW_PERMISSIONS,
} from '@trishul/hr-data-access';
import { DashboardPage } from './dashboard.page';
import {
  DATA_FRESHNESS_PERMISSIONS,
  DataFreshnessPage,
} from './data-freshness.page';

export const appRoutes: Route[] = [
  // ?returnUrl=/service/calls brings the user back after signing in.
  {
    path: 'login',
    title: 'Sign in',
    canActivate: [guestGuard],
    component: LoginPage,
  },
  // Printable documents, without the app's menus. Sales first: /print/sales/... is more specific.
  {
    path: 'print/sales',
    canActivate: [authGuard],
    loadChildren: () =>
      import('@trishul/sales-feature').then((m) => m.salesPrintRoutes),
  },
  {
    path: 'print',
    canActivate: [authGuard],
    loadChildren: () =>
      import('@trishul/purchases-feature').then((m) => m.purchasesPrintRoutes),
  },
  {
    path: '',
    component: Shell,
    canActivate: [authGuard],
    children: [
      { path: '', title: 'Dashboard', component: DashboardPage },
      {
        path: 'service',
        loadChildren: () =>
          import('@trishul/service-feature-calls').then((m) => m.serviceRoutes),
      },
      {
        path: 'admin',
        loadChildren: () =>
          import('@trishul/admin-feature-users').then((m) => m.adminRoutes),
      },
      {
        path: 'complaints',
        loadChildren: () =>
          import('@trishul/admin-feature-users').then((m) => m.complaintRoutes),
      },
      {
        path: 'alerts',
        title: 'My alerts',
        canActivate: [permissionGuard('core.alert.view')],
        component: AlertsPage,
      },
      {
        path: 'data-freshness',
        title: 'Pending follow-up',
        canActivate: [permissionGuard(...DATA_FRESHNESS_PERMISSIONS)],
        component: DataFreshnessPage,
      },
      {
        path: 'hr',
        // Leave, face-attendance, and ESS attendance users; every HR screen checks its own permission.
        canActivate: [
          permissionGuard(
            ...EMPLOYEE_VIEW_PERMISSIONS,
            ...LEAVE_VIEW_PERMISSIONS,
            ...FACE_ATTENDANCE_VIEW_PERMISSIONS,
            'hr.attendance.mark',
            'hr.attendance.view.team',
            'hr.performance.self',
            'ess.dashboard.view',
          ),
        ],
        loadChildren: () =>
          import('@trishul/hr-feature-dashboard').then((m) => m.hrRoutes),
      },
      {
        path: 'inventory',
        loadChildren: () =>
          import('@trishul/inventory-feature').then((m) => m.inventoryRoutes),
      },
      {
        path: 'purchases',
        loadChildren: () =>
          import('@trishul/purchases-feature').then((m) => m.purchasesRoutes),
      },
      {
        path: 'sales',
        loadChildren: () =>
          import('@trishul/sales-feature').then((m) => m.salesRoutes),
      },
      {
        path: 'presales',
        loadChildren: () =>
          import('@trishul/presales-feature').then((m) => m.presalesRoutes),
      },
      {
        path: 'compliance',
        loadChildren: () =>
          import('@trishul/compliance-feature').then((m) => m.complianceRoutes),
      },
      {
        path: 'accounts',
        loadChildren: () =>
          import('@trishul/accounts-feature').then((m) => m.accountsRoutes),
      },
      // Phase 1+: presales, integration, reports.
      { path: 'forbidden', title: 'Access denied', component: ForbiddenPage },
      { path: '**', title: 'Not found', component: NotFoundPage },
    ],
  },
];
