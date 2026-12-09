import { Route } from '@angular/router';
import { permissionGuard } from '@trishul/core-auth';
import {
  PRE_ACTIVITY_PERMISSIONS,
  PRE_USER_PERMISSIONS,
  PRE_OPPORTUNITY_PERMISSIONS,
  PRE_SOP_MANAGE,
  PRE_LEAD_MANAGE,
  PRE_LEAD_PERMISSIONS,
  PRE_MASTER_MANAGE,
  PRE_RATING_MANAGE,
} from '@trishul/presales-data-access';
import { ActivitiesPage } from './activities.page';
import { PresalesDashboardPage } from './dashboard.page';
import { LeadDetailPage } from './lead-detail.page';
import { LeadFormPage } from './lead-form.page';
import { LeadListPage } from './lead-list.page';
import { PresalesMastersPage } from './masters.page';
import { OpportunityDetailPage } from './opportunity-detail.page';
import { LeadTripsPage } from './lead-trips.page';
import { OpportunityListPage } from './opportunity-list.page';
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
    path: 'activities',
    title: 'Sales activities',
  {
    path: 'leads/:leadId/trips',
    title: 'Lead trips',
    canActivate: [LEADS],
    component: LeadTripsPage,
  },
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
    path: 'sop',
    title: 'Sales SOP',
  {
    path: 'opportunities/:opportunityId/trips',
    title: 'Deal trips',
    canActivate: [DEALS],
    component: LeadTripsPage,
  },
    canActivate: [permissionGuard(PRE_SOP_MANAGE)],
    component: SopPage,
  },
  {
    path: 'performance',
    title: 'Sales performance',
    canActivate: [permissionGuard(...PRE_USER_PERMISSIONS)],
    component: PerformancePage,
  },
  {
    path: 'sales-performance',
    title: 'Sales performance rating',
    canActivate: [permissionGuard(...PRE_USER_PERMISSIONS)],
    component: SalesPerformancePage,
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
