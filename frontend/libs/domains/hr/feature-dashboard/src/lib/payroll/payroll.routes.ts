import { Route } from '@angular/router';
import { permissionGuard } from '@trishul/core-auth';
import { EMPLOYEE_VIEW_PERMISSIONS, HR_MANAGEMENT_VIEW } from '@trishul/hr-data-access';
import { PayrollApprovalsPage } from './approvals/payroll-approvals.page';
import { PayrollPaymentsPage } from './payments/payroll-payments.page';
import { ClaimsPage } from './claims/claims.page';
import { SalaryComponentsPage } from './components/salary-components.page';
import { SalaryTemplatesPage } from './salary-templates.page';
import { StatutoryPage } from './compliance/statutory.page';
import { PayrollDashboardPage } from './dashboard/payroll-dashboard.page';
import { PayslipsPage } from './payslips/payslips.page';
import { PayrollProcessingPage } from './processing/payroll-processing.page';
import { PayrollClosurePage } from './closure/payroll-closure.page';
import { PayrollRegisterPage } from './register/payroll-register.page';
import { PayrollReportsPage } from './reports/payroll-reports.page';
import { BankDetailsPage } from './bank/bank-details.page';
import { SalaryStructurePage } from './salary-structure/salary-structure.page';
import { PayrollSettingsPage } from './settings/payroll-settings.page';
import { TadaImportPage } from './tada-import/tada-import.page';
import { TadaReportPage } from './tada/tada-report.page';

/** Payroll screens under /hr/payroll. The dashboard reads live counts. */
export const payrollRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  {
    path: 'dashboard',
    title: 'Payroll Dashboard',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS, 'hr.payroll.view')],
    component: PayrollDashboardPage,
  },
  {
    path: 'salary-structure',
    title: 'Employee Salary Structure',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: SalaryStructurePage,
  },
  {
    path: 'components',
    title: 'Salary Components',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: SalaryComponentsPage,
  },
  {
    path: 'templates',
    title: 'Salary Templates',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: SalaryTemplatesPage,
  },
  {
    path: 'bank-details',
    title: 'Employee Bank Details',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: BankDetailsPage,
  },
  {
    path: 'salary-approvals',
    title: 'Salary Structure Approvals',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { queue: 'pending' },
    component: SalaryStructurePage,
  },
  {
    path: 'processing',
    title: 'Payroll Processing',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: PayrollProcessingPage,
  },
  {
    path: 'approvals',
    title: 'Payroll Approvals',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: PayrollApprovalsPage,
  },
  {
    path: 'payments',
    title: 'Bank Payment',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: PayrollPaymentsPage,
  },
  {
    path: 'payslips',
    title: 'Payslips',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: PayslipsPage,
  },
  {
    path: 'claims/payments',
    title: 'Reimbursement payments',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'finance' },
    component: ClaimsPage,
  },
  {
    path: 'claims',
    title: 'Reimbursements and claims',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    data: { audience: 'hr' },
    component: ClaimsPage,
  },
  {
    path: 'tada',
    title: 'Service Engineer TA/DA Management',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: TadaReportPage,
  },
  {
    path: 'tada-import',
    title: 'TA/DA Import',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: TadaImportPage,
  },
  {
    path: 'compliance',
    title: 'Statutory Compliance',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: StatutoryPage,
  },
  {
    path: 'register',
    title: 'Payroll Register & Reconciliation',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: PayrollRegisterPage,
  },
  {
    path: 'closure',
    title: 'Payroll Closure & Lock',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: PayrollClosurePage,
  },
  {
    path: 'reports',
    title: 'Payroll Reports',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(...EMPLOYEE_VIEW_PERMISSIONS)],
    component: PayrollReportsPage,
  },
  {
    path: 'settings',
    title: 'Payroll Settings',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard('hr.salary_component.manage', 'hr.payroll.settings.manage', 'core.employee.manage')],
    component: PayrollSettingsPage,
  },
];
