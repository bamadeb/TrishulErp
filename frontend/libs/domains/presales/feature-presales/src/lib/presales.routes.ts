import { inject } from '@angular/core';
import { Route } from '@angular/router';
import { AuthStore, permissionGuard } from '@trishul/core-auth';
import {
  PRE_ACTIVITY_PERMISSIONS,
  PRE_USER_PERMISSIONS,
  PRE_OPPORTUNITY_PERMISSIONS,
  PRE_SOP_MANAGE,
  PRE_LEAD_ASSIGN,
  PRE_LEAD_MANAGE,
  PRE_LEAD_PERMISSIONS,
  PRE_MASTER_MANAGE,
  PRE_PERFORMANCE_VIEW,
  PRE_RATING_MANAGE,
} from '@trishul/presales-data-access';
import { ActivitiesPage } from './activities.page';
import { PresalesDashboardPage } from './dashboard.page';
import { LeadAssignPage } from './lead-assign.page';
import { LeadDetailPage } from './lead-detail.page';
import { LeadFormPage } from './lead-form.page';
import { LeadImportPage } from './lead-import.page';
import { LeadListPage } from './lead-list.page';
import { LeadTripsPage } from './lead-trips.page';
import { PresalesMastersPage } from './masters.page';
import { OpportunityDetailPage } from './opportunity-detail.page';
import { OpportunityListPage } from './opportunity-list.page';
import { PerformanceHubPage } from './performance-hub.page';
import { PerformancePage } from './performance.page';
import { PipelinePage } from './pipeline.page';
import { RatingCriteriaPage } from './rating-criteria.page';
import { ReportsPage } from './reports.page';
import { SalesPerformancePage } from './sales-performance.page';
import { SopPage } from './sop.page';

const LEADS = permissionGuard(...PRE_LEAD_PERMISSIONS);
const DEALS = permissionGuard(...PRE_OPPORTUNITY_PERMISSIONS);

/** Lazy-loaded under /presales. */
export const presalesRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  {
    path: 'dashboard',
    title: 'Pre-Sales',
    canActivate: [permissionGuard(...PRE_USER_PERMISSIONS)],
    component: PresalesDashboardPage,
  },
  {
    path: 'leads',
    title: 'Leads',
    canActivate: [LEADS],
    component: LeadListPage,
  },
  {
    path: 'leads/import',
    title: 'Import leads',
    canActivate: [permissionGuard(PRE_LEAD_ASSIGN)],
    component: LeadImportPage,
  },
  {
    path: 'leads/assign',
    title: 'Assign leads',
    canActivate: [permissionGuard(PRE_LEAD_ASSIGN)],
    component: LeadAssignPage,
  },
  {
    path: 'leads/new',
    title: 'New lead',
    canActivate: [permissionGuard(PRE_LEAD_MANAGE)],
    component: LeadFormPage,
  },
  {
    path: 'leads/:leadId',
    title: 'Lead',
    canActivate: [LEADS],
    component: LeadDetailPage,
  },
  {
    path: 'leads/:leadId/edit',
    title: 'Edit lead',
    canActivate: [permissionGuard(PRE_LEAD_MANAGE)],
    component: LeadFormPage,
  },
  {
    path: 'leads/:leadId/trips',
    title: 'Lead trips',
    canActivate: [LEADS],
    component: LeadTripsPage,
  },
  {
    path: 'activities',
    title: 'Sales activities',
    canActivate: [permissionGuard(...PRE_ACTIVITY_PERMISSIONS)],
    component: ActivitiesPage,
  },
  {
    path: 'masters',
    title: 'Pre-sales lists',
    canActivate: [permissionGuard(PRE_MASTER_MANAGE)],
    component: PresalesMastersPage,
  },
  {
    path: 'pipeline',
    title: 'Pipeline',
    canActivate: [DEALS],
    component: PipelinePage,
  },
  {
    path: 'opportunities',
    title: 'Deals',
    canActivate: [DEALS],
    component: OpportunityListPage,
  },
  {
    path: 'opportunities/:opportunityId',
    title: 'Deal',
    canActivate: [DEALS],
    component: OpportunityDetailPage,
  },
  {
    path: 'opportunities/:opportunityId/trips',
    title: 'Deal trips',
    canActivate: [DEALS],
    component: LeadTripsPage,
  },
  {
    path: 'sop',
    title: 'Sales SOP',
    canActivate: [permissionGuard(PRE_SOP_MANAGE)],
    component: SopPage,
  },
  {
    path: 'performance',
    title: 'Performance',
    canActivate: [permissionGuard(...PRE_USER_PERMISSIONS)],
    component: PerformanceHubPage,
    children: [
      // Managers open on the ratings; a salesperson, who only sees their own figures, on their work.
      {
        path: '',
        pathMatch: 'full',
        redirectTo: () =>
          inject(AuthStore).hasPermission(PRE_PERFORMANCE_VIEW)
            ? 'ratings'
            : 'work',
      },
      {
        path: 'ratings',
        title: 'Performance: ratings',
        component: SalesPerformancePage,
      },
      {
        path: 'work',
        title: 'Performance: work and results',
        component: PerformancePage,
        data: { section: 'work' },
      },
      {
        path: 'insights',
        title: 'Performance: what leads to results',
        component: PerformancePage,
        data: { section: 'insights' },
      },
    ],
  },
  // The old address of the rating screen.
  {
    path: 'sales-performance',
    pathMatch: 'full',
    redirectTo: 'performance/ratings',
  },
  {
    path: 'rating-criteria',
    title: 'Rating criteria',
    canActivate: [permissionGuard(PRE_RATING_MANAGE)],
    component: RatingCriteriaPage,
  },
  {
    path: 'reports',
    title: 'Pre-sales reports',
    canActivate: [permissionGuard(...PRE_USER_PERMISSIONS)],
    component: ReportsPage,
  },
];
