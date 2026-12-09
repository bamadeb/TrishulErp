import { Route } from '@angular/router';
import { ACC_USER_PERMISSIONS } from '@trishul/accounts-data-access';
import { permissionGuard } from '@trishul/core-auth';
import { AccountLedgerPage } from './account-ledger.page';
import { ChequesPage } from './cheques.page';
import { BankAccountsPage } from './bank-accounts.page';
import { BankReconciliationPage } from './bank-reconciliation.page';
import { CashCountsPage } from './cash-counts.page';
import { BankStatementsPage } from './bank-statements.page';
import { ChartOfAccountsPage } from './chart-of-accounts.page';
import { CostCentresPage } from './cost-centres.page';
import { FiscalYearsPage } from './fiscal-years.page';
import { GoLivePage } from './go-live.page';
import { OpeningBalancesPage } from './opening-balances.page';
import { QuickEntriesPage } from './quick-entries.page';
import { GstRegistrationsPage } from './gst-registrations.page';
import { JournalsPage } from './journals.page';
import { PostingSetupPage } from './posting-setup.page';
import { TrialBalancePage } from './trial-balance.page';
import { VouchersPage } from './vouchers.page';

const ACC_USERS = permissionGuard(...ACC_USER_PERMISSIONS);

/** Lazy-loaded under /accounts. */
export const accountsRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'setup/fiscal-years' },
  {
    path: 'setup/fiscal-years',
    title: 'Financial years',
    canActivate: [ACC_USERS],
    component: FiscalYearsPage,
  },
  {
    path: 'chart',
    title: 'Chart of accounts',
    canActivate: [ACC_USERS],
    component: ChartOfAccountsPage,
  },
  {
    path: 'setup/gst',
    title: 'GST registrations',
    canActivate: [ACC_USERS],
    component: GstRegistrationsPage,
  },
  {
    path: 'setup/posting',
    title: 'Posting set-up',
    canActivate: [ACC_USERS],
    component: PostingSetupPage,
  },
  {
    path: 'setup/cost-centres',
    title: 'Cost centres',
    canActivate: [ACC_USERS],
    component: CostCentresPage,
  },
  {
    path: 'setup/bank-accounts',
    title: 'Bank and cash accounts',
    canActivate: [ACC_USERS],
    component: BankAccountsPage,
  },
  {
    path: 'vouchers',
    title: 'Vouchers',
    canActivate: [ACC_USERS],
    component: VouchersPage,
  },
  {
    path: 'quick-entries',
    title: 'Quick entries',
    canActivate: [ACC_USERS],
    component: QuickEntriesPage,
  },
  {
    path: 'cheques',
    title: 'Cheques',
    canActivate: [ACC_USERS],
    component: ChequesPage,
  },
  {
    path: 'bank-statements',
    title: 'Bank statements',
    canActivate: [ACC_USERS],
    component: BankStatementsPage,
  },
  {
    path: 'bank-reconciliation',
    title: 'Bank reconciliation',
    canActivate: [ACC_USERS],
    component: BankReconciliationPage,
  },
  {
    path: 'cash-counts',
    title: 'Cash counts',
    canActivate: [ACC_USERS],
    component: CashCountsPage,
  },
  {
    path: 'journals',
    title: 'Journals',
    canActivate: [ACC_USERS],
    component: JournalsPage,
  },
  {
    path: 'ledger',
    title: 'Account ledger',
    canActivate: [ACC_USERS],
    component: AccountLedgerPage,
  },
  {
    path: 'trial-balance',
    title: 'Trial balance',
    canActivate: [ACC_USERS],
    component: TrialBalancePage,
  },
  {
    path: 'setup/go-live',
    title: 'Go live',
    canActivate: [ACC_USERS],
    component: GoLivePage,
  },
  {
    path: 'setup/opening-balances',
    title: 'Opening balances',
    canActivate: [ACC_USERS],
    component: OpeningBalancesPage,
  },
];
