/** Where a journal's source document opens in the app (null when it has no screen of its own). */
export function sourceLink(
  type: string | null | undefined,
  id: number | null | undefined,
): string[] | null {
  if (!type || !id) {
    return null;
  }
  const routes: Record<string, string> = {
    SALES_INVOICE: '/sales/invoices',
    'STOCK:SALES_INVOICE': '/sales/invoices',
    CUSTOMER_RECEIPT: '/sales/receipts',
    SALES_CREDIT_NOTE: '/sales/credit-notes',
    'STOCK:SALES_CREDIT_NOTE': '/sales/credit-notes',
    'STOCK:DELIVERY_NOTE': '/sales/deliveries',
    SUPPLIER_INVOICE: '/purchases/invoices',
    SUPPLIER_PAYMENT: '/purchases/payments',
    SUPPLIER_CREDIT_NOTE: '/purchases/credit-notes',
    'STOCK:GRN': '/purchases/grns',
    'STOCK:STOCK_ADJUSTMENT': '/inventory/adjustments',
    'STOCK:STOCK_ISSUE': '/inventory/stock-issues',
  };
  if (type === 'VOUCHER') {
    return ['/accounts/vouchers'];
  }
  if (type === 'CHEQUE_CHARGES') {
    return ['/accounts/cheques'];
  }
  const base = routes[type];
  return base ? [base, String(id)] : null;
}

/** A short name for a journal's source, e.g. "Sales invoice" or "Stock: GRN". */
export function sourceName(type: string | null | undefined): string {
  if (!type) {
    return 'Manual';
  }
  const names: Record<string, string> = {
    SALES_INVOICE: 'Sales invoice',
    CUSTOMER_RECEIPT: 'Receipt',
    CUSTOMER_ALLOCATION: 'Advance used',
    SALES_CREDIT_NOTE: 'Sales credit note',
    SUPPLIER_INVOICE: 'Supplier invoice',
    SUPPLIER_PAYMENT: 'Supplier payment',
    SUPPLIER_CREDIT_NOTE: 'Supplier credit note',
    'STOCK:GRN': 'Stock: GRN',
    'STOCK:DELIVERY_NOTE': 'Stock: delivery',
    'STOCK:SALES_INVOICE': 'Stock: direct invoice',
    'STOCK:SALES_CREDIT_NOTE': 'Stock: sales return',
    'STOCK:STOCK_ADJUSTMENT': 'Stock: adjustment',
    'STOCK:STOCK_ISSUE': 'Stock: issue',
    VOUCHER: 'Voucher',
    CHEQUE_CHARGES: 'Bounced cheque charges',
  };
  return names[type] ?? type;
}

const INR = new Intl.NumberFormat('en-IN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** 1,23,456.00 ; empty for zero when blankZero. */
export function inr(
  value: number | string | null | undefined,
  blankZero = false,
): string {
  const n = Number(value ?? 0);
  return blankZero && n === 0 ? '' : INR.format(n);
}

/** A debit-positive balance as "1,200.00 Dr" / "1,200.00 Cr". */
export function drCr(value: number | string | null | undefined): string {
  const n = Number(value ?? 0);
  if (n === 0) {
    return '0.00';
  }
  return `${INR.format(Math.abs(n))} ${n > 0 ? 'Dr' : 'Cr'}`;
}

function iso(d: Date): string {
  return d.toLocaleDateString('en-CA');
}

/** The current financial year to date: from its first day (startMonth, 4 = April) to today. */
export function yearToDate(startMonth = 4): { from: string; to: string } {
  const today = new Date();
  const year =
    today.getMonth() + 1 >= startMonth
      ? today.getFullYear()
      : today.getFullYear() - 1;
  return { from: iso(new Date(year, startMonth - 1, 1)), to: iso(today) };
}

/** Download rows as a CSV file. */
export function downloadCsv(
  name: string,
  header: string[],
  rows: (string | number | null)[][],
): void {
  const cell = (v: string | number | null) => {
    const text = v == null ? '' : String(v);
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const csv = [header, ...rows].map((r) => r.map(cell).join(',')).join('\r\n');
  const url = URL.createObjectURL(
    new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }),
  );
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
