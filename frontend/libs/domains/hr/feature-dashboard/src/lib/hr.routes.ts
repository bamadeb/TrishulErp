import { inject } from '@angular/core';
import { Route } from '@angular/router';
import { AuthStore, permissionGuard } from '@trishul/core-auth';
import {
  EMPLOYEE_MANAGE_PERMISSION,
  EMPLOYEE_VIEW_PERMISSIONS,
  HR_MANAGEMENT_VIEW,
  ORGANIZATION_VIEW_PERMISSIONS,
  RECRUITMENT_ACCESS,
} from '@trishul/hr-data-access';
import { HrDashboardPage } from './dashboard/hr-dashboard.page';
import { OrganizationPage } from './organization/organization.page';
import { ReportingStructurePage } from './reporting/reporting-structure.page';
import { AttendanceDailyPage } from './attendance/attendance-daily.page';
import { AttendanceDashboardPage } from './attendance/attendance-dashboard.page';
import { AttendanceExceptionsPage } from './attendance/attendance-exceptions.page';
import { AttendanceFinalizationPage } from './attendance/attendance-finalization.page';
import { AttendanceHolidayWorkPage } from './attendance/attendance-holiday-work.page';
import { AttendanceCalendarPage } from './attendance/attendance-calendar.page';
import { AttendanceMinePage } from './attendance/attendance-mine.page';

import { AttendanceMyRegularizationPage } from './attendance/attendance-my-regularization.page';

import { AttendanceMusterPage } from './attendance/attendance-muster.page';
import { AttendanceRegularizationApprovalsPage } from './attendance/attendance-regularization-approvals.page';
import { AttendanceReportsPage } from './attendance/attendance-reports.page';
import { AttendanceRulesPage } from './attendance/attendance-rules.page';
import { biometricRoutes } from './biometric/biometric.routes';
import { faceAttendanceRoutes } from './face-attendance/face-attendance.routes';
import { leaveRoutes } from './leave/leave.routes';
import { recruitmentRoutes } from './recruitment/recruitment.routes';
import { payrollRoutes } from './payroll/payroll.routes';
import { FaPunchesPage } from './face-attendance/fa-punches.page';
import { MyBankPage } from './payroll/bank/my-bank.page';
import { ClaimsPage } from './payroll/claims/claims.page';
import { LoansPage } from './payroll/loans/loans.page';
import { RewardsPage } from './rewards/rewards.page';
import { EmployeeFormPage } from './employees/form/employee-form.page';
import { EmployeeListPage } from './employees/list/employee-list.page';

const hrMenu = permissionGuard(HR_MANAGEMENT_VIEW);
const hrManage = { canActivate: [hrMenu, permissionGuard(EMPLOYEE_MANAGE_PERMISSION)] };
const employeeView = { canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)] };
const organizationView = { canActivate: [hrMenu, permissionGuard(...ORGANIZATION_VIEW_PERMISSIONS)] };

/** Admin/HR → org dashboard; reporting managers → approvals; employees → My Attendance. */
function attendanceHomeRedirect(): string {
  const auth = inject(AuthStore);
  if (auth.hasPermission(EMPLOYEE_MANAGE_PERMISSION)) return 'dashboard';
  if (auth.hasPermission('hr.attendance.view.team')) return 'regularization';
  return 'mine';
}

/** Lazy-loaded under /hr. */
export const hrRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  {
    path: 'dashboard',
    title: 'HR Dashboard',
    ...employeeView,
    component: HrDashboardPage,
  },
  {
    path: 'reimbursements/mine',
    title: 'My Reimbursements',
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark', 'hr.attendance.view.team')],
    data: { audience: 'mine' },
    component: ClaimsPage,
  },
  {
    path: 'reimbursements/team',
    title: 'Team Reimbursements',
    canActivate: [permissionGuard('hr.attendance.view.team', ...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'team' },
    component: ClaimsPage,
  },
  {
    path: 'loans/mine',
    title: 'Loan & Salary Advances',
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark', 'hr.attendance.view.team')],
    data: { audience: 'mine' },
    component: LoansPage,
  },
  {
    path: 'loans/team',
    title: 'Loan & Salary Advances',
    canActivate: [permissionGuard('hr.attendance.view.team', ...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'team' },
    component: LoansPage,
  },
  {
    path: 'loans/committee',
    title: 'Loan Committee',
    ...hrManage,
    data: { audience: 'committee' },
    component: LoansPage,
  },
  {
    path: 'loans/disburse',
    title: 'Loan Disbursement',
    canActivate: [hrMenu, permissionGuard('hr.salary_component.manage', EMPLOYEE_MANAGE_PERMISSION)],
    data: { audience: 'finance' },
    component: LoansPage,
  },
  {
    path: 'me/bank',
    title: 'My Bank Details',
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark', 'hr.attendance.view.team')],
    component: MyBankPage,
  },
  {
    path: 'employees',
    title: 'Employees',
    ...employeeView,
    component: EmployeeListPage,
  },
  {
    path: 'employees/new',
    title: 'Add employee',
    ...hrManage,
    component: EmployeeFormPage,
  },
  {
    path: 'employees/:employeeId',
    title: 'Employee',
    ...employeeView,
    component: EmployeeFormPage,
  },
  {
    path: 'organization',
    title: 'Organization Management',
    data: { screenTitle: 'Organization Management' },
    ...organizationView,
    component: OrganizationPage,
  },
  {
    path: 'reporting',
    title: 'Reporting Structure',
    ...organizationView,
    component: ReportingStructurePage,
  },
  {
    path: 'attendance',
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.view.team', 'hr.attendance.mark')],
    children: [
      { path: '', pathMatch: 'full', redirectTo: attendanceHomeRedirect },
      {
        path: 'dashboard',
        title: 'Attendance Dashboard',
        ...hrManage,
        component: AttendanceDashboardPage,
      },
      {
        path: 'mine',
        title: 'My Attendance',
        canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark')],
        component: AttendanceMinePage,
      },
      {
        path: 'calendar',
        title: 'My Attendance Calendar',
        canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark')],
        component: AttendanceCalendarPage,
      },
      {
        path: 'punch-logs',
        title: 'My Punch Logs',
        data: { ownLogs: true },
        canActivate: [permissionGuard('hr.attendance.mark', 'hr.attendance.view.team', EMPLOYEE_MANAGE_PERMISSION)],
        component: FaPunchesPage,
      },
      {
        path: 'my-regularization',
        title: 'My Regularization',
        canActivate: [permissionGuard('hr.attendance.mark', 'hr.attendance.view.team', EMPLOYEE_MANAGE_PERMISSION)],
        component: AttendanceMyRegularizationPage,
      },
      {
        path: 'holiday-work',
        title: 'Holiday Work',
        canActivate: [permissionGuard('hr.attendance.mark', 'hr.attendance.view.team', EMPLOYEE_MANAGE_PERMISSION)],
        component: AttendanceHolidayWorkPage,
      },
      {
        path: 'daily',
        title: 'Daily Attendance',
        ...hrManage,
        component: AttendanceDailyPage,
      },
      {
        path: 'monthly-muster',
        title: 'Monthly Muster',
        ...hrManage,
        component: AttendanceMusterPage,
      },
      {
        path: 'muster',
        pathMatch: 'full',
        redirectTo: 'monthly-muster',
      },
      {
        path: 'exceptions',
        title: 'Attendance Exceptions',
        ...hrManage,
        component: AttendanceExceptionsPage,
      },
      {
        path: 'regularization',
        title: 'Attendance Regularization',
        data: { screenTitle: 'Attendance Regularization' },
        canActivate: [permissionGuard('hr.attendance.view.team', EMPLOYEE_MANAGE_PERMISSION)],
        component: AttendanceRegularizationApprovalsPage,
      },
      {
        path: 'regularization-approvals',
        pathMatch: 'full',
        redirectTo: 'regularization',
      },
      {
        path: 'rules',
        title: 'Shift & Attendance Rules',
        ...hrManage,
        component: AttendanceRulesPage,
      },
      {
        path: 'finalization',
        title: 'Attendance Finalization',
        ...hrManage,
        component: AttendanceFinalizationPage,
      },
      {
        path: 'reports',
        title: 'Attendance Reports',
        ...hrManage,
        component: AttendanceReportsPage,
      },
    ],
  },
  {
    path: 'biometric',
    children: biometricRoutes,
  },
  {
    path: 'face-attendance',
    children: faceAttendanceRoutes,
  },
  {
    path: 'leave',
    children: leaveRoutes,
  },
  {
    path: 'recruitment',
    canActivate: [hrMenu, permissionGuard(...RECRUITMENT_ACCESS)],
    children: recruitmentRoutes,
  },
  {
    path: 'rewards',
    pathMatch: 'full',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Dashboard' },
  },
  {
    path: 'rewards/nominations',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Nominations' },
  },
  {
    path: 'rewards/reviews',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Pending Reviews' },
  },
  {
    path: 'rewards/committee',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'committee', tab: 'Pending Reviews' },
  },
  {
    path: 'rewards/winners',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Award Winners' },
  },
  {
    path: 'rewards/certificates',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Certificates' },
  },
  {
    path: 'rewards/notices',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Notice Board' },
  },
  {
    path: 'rewards/newsletter',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Newsletter' },
  },
  {
    path: 'rewards/reports',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Reports' },
  },
  {
    path: 'rewards/history',
    component: RewardsPage,
    canActivate: [hrMenu, permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr', tab: 'Nominations' },
  },
  {
    path: 'rewards/configuration',
    component: RewardsPage,
    ...hrManage,
    data: { audience: 'hr', tab: 'Configuration' },
  },
  {
    path: 'rewards/hod',
    component: RewardsPage,
    canActivate: [permissionGuard('hr.attendance.view.team', ...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hod', tab: 'Pending Reviews' },
  },
  {
    path: 'rewards/team',
    pathMatch: 'full',
    component: RewardsPage,
    canActivate: [permissionGuard('hr.attendance.view.team', ...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'team', tab: 'Team Nominations' },
  },
  {
    path: 'rewards/team/pending',
    component: RewardsPage,
    canActivate: [permissionGuard('hr.attendance.view.team', ...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'team', tab: 'Pending Team Reviews' },
  },
  {
    path: 'rewards/team/approved',
    component: RewardsPage,
    canActivate: [permissionGuard('hr.attendance.view.team', ...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'team', tab: 'Approved Nominations' },
  },
  {
    path: 'rewards/team/history',
    component: RewardsPage,
    canActivate: [permissionGuard('hr.attendance.view.team', ...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'team', tab: 'Team Award History' },
  },
  {
    path: 'rewards/mine',
    pathMatch: 'full',
    component: RewardsPage,
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark', 'hr.attendance.view.team')],
    data: { audience: 'mine', tab: 'My Awards' },
  },
  {
    path: 'rewards/mine/certificates',
    component: RewardsPage,
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark', 'hr.attendance.view.team')],
    data: { audience: 'mine', tab: 'My Certificates' },
  },
  {
    path: 'rewards/mine/winners',
    component: RewardsPage,
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark', 'hr.attendance.view.team')],
    data: { audience: 'mine', tab: 'Company Award Winners' },
  },
  {
    path: 'rewards/mine/notices',
    component: RewardsPage,
    canActivate: [permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark', 'hr.attendance.view.team')],
    data: { audience: 'mine', tab: 'Recognition Notice Board' },
  },
  {
    path: 'payroll',
    children: payrollRoutes,
  },
];
