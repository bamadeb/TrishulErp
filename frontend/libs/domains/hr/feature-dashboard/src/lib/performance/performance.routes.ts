import { Route } from '@angular/router';
import { permissionGuard } from '@trishul/core-auth';
import { PERFORMANCE_ACCESS } from '@trishul/hr-data-access';
import { PerformancePage } from './performance.page';

const open = permissionGuard(...PERFORMANCE_ACCESS);

export const performanceRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  { path: 'dashboard', title: 'Performance Dashboard', canActivate: [open], data: { section: 'dashboard' }, component: PerformancePage },
  { path: 'cycles', title: 'Appraisal Cycles', canActivate: [open], data: { section: 'cycles' }, component: PerformancePage },
  { path: 'goals', title: 'Goals & KPIs', canActivate: [open], data: { section: 'goals' }, component: PerformancePage },
  { path: 'employees', title: 'Employee Performance', canActivate: [open], data: { section: 'employees' }, component: PerformancePage },
  { path: 'self', title: 'My Self Assessment', canActivate: [open], data: { section: 'self' }, component: PerformancePage },
  { path: 'manager', title: 'Manager Reviews', canActivate: [open], data: { section: 'manager' }, component: PerformancePage },
  { path: 'hod', title: 'HOD Reviews', canActivate: [open], data: { section: 'hod' }, component: PerformancePage },
  { path: 'calibration', title: 'Rating Calibration', canActivate: [open], data: { section: 'calibration' }, component: PerformancePage },
  { path: 'approval', title: 'Final Approval', canActivate: [open], data: { section: 'approval' }, component: PerformancePage },
  { path: 'letters', title: 'Appraisal Letters', canActivate: [open], data: { section: 'letters' }, component: PerformancePage },
  { path: 'development', title: 'Training & Development', canActivate: [open], data: { section: 'development' }, component: PerformancePage },
  { path: 'reports', title: 'Performance Reports', canActivate: [open], data: { section: 'reports' }, component: PerformancePage },
  { path: 'settings', title: 'Performance Settings', canActivate: [open], data: { section: 'settings' }, component: PerformancePage },
];
