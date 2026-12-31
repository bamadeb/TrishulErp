import { Route } from '@angular/router';
import { permissionGuard } from '@trishul/core-auth';
import { PERFORMANCE_ACCESS } from '@trishul/hr-data-access';
import { GoalTemplatePage } from './goal-template.page';
import { KraPage } from './kra.page';
import { MyGoalsPage } from './my-goals.page';
import { MyHistoryPage } from './my-history.page';
import { MySelfPage } from './my-self.page';
import { PerformancePage } from './performance.page';

const PERFORMANCE_HR_ACCESS = PERFORMANCE_ACCESS.filter((code) => code !== 'hr.performance.self');
const open = permissionGuard(...PERFORMANCE_ACCESS);
const hr = permissionGuard(...PERFORMANCE_HR_ACCESS);
const mine = permissionGuard(...PERFORMANCE_ACCESS, 'ess.dashboard.view');

export const performanceRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  { path: 'mine', title: 'My Goals', canActivate: [mine], component: MyGoalsPage },
  { path: 'mine/self', title: 'My Self Assessment', canActivate: [mine], component: MySelfPage },
  { path: 'mine/history', title: 'My Performance History', canActivate: [mine], component: MyHistoryPage },
  { path: 'dashboard', title: 'Performance Dashboard', canActivate: [hr], data: { section: 'dashboard' }, component: PerformancePage },
  { path: 'cycles', title: 'Appraisal Cycles', canActivate: [hr], data: { section: 'cycles' }, component: PerformancePage },
  { path: 'goals', title: 'Goals Management', canActivate: [hr], data: { section: 'goals' }, component: PerformancePage },
  { path: 'kpis', title: 'KPI Management', canActivate: [hr], data: { section: 'kpis' }, component: PerformancePage },
  { path: 'kras', title: 'KRA Master', canActivate: [hr], component: KraPage },
  { path: 'goal-templates', title: 'Goal Templates', canActivate: [hr], component: GoalTemplatePage },
  { path: 'scorecard', title: 'Balanced Scorecard', canActivate: [hr], data: { section: 'scorecard' }, component: PerformancePage },
  { path: 'employees', title: 'Employee Performance', canActivate: [hr], data: { section: 'employees' }, component: PerformancePage },
  { path: 'self', title: 'My Self Assessment', canActivate: [open], data: { section: 'self' }, component: PerformancePage },
  { path: 'manager', title: 'Manager Reviews', canActivate: [hr], data: { section: 'manager' }, component: PerformancePage },
  { path: 'hod', title: 'HOD Reviews', canActivate: [hr], data: { section: 'hod' }, component: PerformancePage },
  { path: 'calibration', title: 'Rating Calibration', canActivate: [hr], data: { section: 'calibration' }, component: PerformancePage },
  { path: 'approval', title: 'Final Approval', canActivate: [hr], data: { section: 'approval' }, component: PerformancePage },
  { path: 'letters', title: 'Appraisal Letters', canActivate: [hr], data: { section: 'letters' }, component: PerformancePage },
  { path: 'development', title: 'Training & Development', canActivate: [hr], data: { section: 'development' }, component: PerformancePage },
  { path: 'reports', title: 'Performance Reports', canActivate: [hr], data: { section: 'reports' }, component: PerformancePage },
  { path: 'settings', title: 'Performance Settings', canActivate: [hr], data: { section: 'settings' }, component: PerformancePage },
];
