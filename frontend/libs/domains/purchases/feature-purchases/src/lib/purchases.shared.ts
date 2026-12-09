import { SupplierOpenItems } from '@trishul/core-api';
import { StatusSeverity } from '@trishul/shared-ui';
import { num } from '@trishul/inventory-data-access';

export const PO_STATUS: Record<string, StatusSeverity> = {
  Draft: 'neutral',
  'Pending approval': 'warn',
  Approved: 'info',
  Sent: 'info',
  'Part received': 'warn',
  Received: 'success',
  Closed: 'contrast',
  Cancelled: 'contrast',
};

export const INVOICE_STATE: Record<string, StatusSeverity> = {
  Unpaid: 'info',
  'Partially paid': 'warn',
  Paid: 'success',
  Overdue: 'danger',
  Cancelled: 'contrast',
};

export const PO_STATUSES = [
  'Draft',
  'Pending approval',
  'Approved',
  'Part received',
  'Received',
  'Closed',
  'Cancelled',
] as const;

/** ₹1,23,456.78 (Indian grouping); a dash when empty. */
export function rupees(
  value: string | number | null | undefined,
  digits = 2,
): string {
  const amount = num(value);
  if (amount === null) return '—';
  return `₹${amount.toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

/** Line amounts as the server computes them: taxable after discount, GST on it. */
export function lineAmounts(
  quantity: number | null,
  unitPrice: number | null,
  discountPct: number | null,
  gstPct: number | null,
): { taxable: number; tax: number; total: number } {
  const round = (v: number) => Math.round(v * 100) / 100;
  const taxable = round(
    (quantity ?? 0) * (unitPrice ?? 0) * (1 - (discountPct ?? 0) / 100),
  );
  const tax = round((taxable * (gstPct ?? 0)) / 100);
  return { taxable, tax, total: round(taxable + tax) };
}

/** A row a payment or credit can be set against: a Trishul invoice or an old-system bill (opening balances). */
export interface DueRow {
  key: string;
  invoiceId: number | null;
  oldBillId: number | null;
  no: string;
  theirNo: string;
  dueDate: string | null;
  overdueDays: number;
  outstanding: string;
}

/** Old bills first, then invoices (each already oldest first). */
export function supplierDues(items: SupplierOpenItems | null): DueRow[] {
  if (!items) return [];
  return [
    ...items.oldBills.map((b) => ({
      key: 'o' + b.openingBalanceId,
      invoiceId: null,
      oldBillId: b.openingBalanceId,
      no: b.billNo,
      theirNo: ['old bill', b.companyCode, b.branchName]
        .filter(Boolean)
        .join(' · '),
      dueDate: b.dueDate,
      overdueDays: b.overdueDays,
      outstanding: b.outstanding,
    })),
    ...items.invoices.map((i) => ({
      key: 'i' + i.id,
      invoiceId: i.id,
      oldBillId: null,
      no: i.invoiceNo,
      theirNo: i.supplierInvoiceNo,
      dueDate: i.dueDate,
      overdueDays: i.overdueDays,
      outstanding: i.outstanding,
    })),
  ];
}

/** The allocation lines from amounts keyed by DueRow.key. */
export function dueAllocations(
  rows: DueRow[],
  amounts: Record<string, number>,
) {
  return rows
    .filter((d) => (amounts[d.key] ?? 0) > 0)
    .map((d) => ({
      supplierInvoiceId: d.invoiceId,
      openingBalanceId: d.oldBillId,
      amount: amounts[d.key],
    }));
}
