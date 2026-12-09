/** Permission codes of the accounting module (backend: modules/acc/common.py). */
export const ACC_SETUP_MANAGE = 'acc.setup.manage';
export const ACC_COA_MANAGE = 'acc.coa.manage';
export const ACC_REPORT_VIEW = 'acc.report.view';
export const ACC_PERIOD_LOCK = 'acc.period.lock';
export const ACC_VOUCHER_MANAGE = 'acc.voucher.manage';
export const ACC_VOUCHER_APPROVE = 'acc.voucher.approve';
export const ACC_CHEQUE_MANAGE = 'acc.cheque.manage';
export const ACC_BANK_RECONCILE = 'acc.bank.reconcile';
export const ACC_CASH_RECONCILE = 'acc.cash.reconcile';

/** Anyone who works in accounting may open the set-up screens. */
export const ACC_USER_PERMISSIONS = [
  ACC_REPORT_VIEW,
  ACC_SETUP_MANAGE,
  ACC_COA_MANAGE,
  ACC_PERIOD_LOCK,
  ACC_VOUCHER_MANAGE,
  ACC_VOUCHER_APPROVE,
  ACC_CHEQUE_MANAGE,
  ACC_BANK_RECONCILE,
  ACC_CASH_RECONCILE,
] as const;
