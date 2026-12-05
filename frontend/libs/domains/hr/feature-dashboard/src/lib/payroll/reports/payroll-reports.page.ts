import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatFormField, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  PayrollPaymentRow,
  PayrollRegister,
  PayrollRunsApi,
  StatutoryApi,
  StatutoryContribution,
  StatutoryScheme,
} from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { forkJoin, map, Observable, of, switchMap } from 'rxjs';
import { PayrollMonthStore } from '../workflow/payroll-month.store';

type ReportType = 'Monthly' | 'Payment' | 'Statutory' | 'Tax' | 'Exceptions';
type ExportFormat = 'csv' | 'xlsx';
type ReportKind = 'register' | 'summary' | 'department' | 'employee' | 'reconciliation' | 'bank' | 'payslip' | 'failed' | 'statutory' | 'tds' | 'closure';

interface PayrollReport {
  id: string;
  name: string;
  description: string;
  type: ReportType;
  icon: string;
  tone: string;
  route: string;
  kind: ReportKind;
}

interface ReportSheet {
  headers: string[];
  rows: (string | number)[][];
}

/** Reports that already have a screen and an API. Counts are derived from this list. */
const REPORTS: PayrollReport[] = [
  {
    id: 'register',
    name: 'Payroll Register',
    description: 'Employee payroll lines for the paid or locked month.',
    type: 'Monthly',
    icon: 'table_chart',
    tone: 'blue',
    route: '/hr/payroll/register',
    kind: 'register',
  },
  {
    id: 'summary',
    name: 'Payroll Summary Report',
    description: 'Month totals for employees, gross, deductions, TA/DA and net payable.',
    type: 'Monthly',
    icon: 'summarize',
    tone: 'blue',
    route: '/hr/payroll/register',
    kind: 'summary',
  },
  {
    id: 'department',
    name: 'Department-wise Payroll',
    description: 'Register totals grouped by department.',
    type: 'Monthly',
    icon: 'apartment',
    tone: 'violet',
    route: '/hr/payroll/register',
    kind: 'department',
  },
  {
    id: 'employee',
    name: 'Employee-wise Salary Report',
    description: 'Gross, deductions, TA/DA and net pay for each employee.',
    type: 'Monthly',
    icon: 'badge',
    tone: 'green',
    route: '/hr/payroll/register',
    kind: 'employee',
  },
  {
    id: 'reconciliation',
    name: 'Payment Reconciliation Report',
    description: 'Approved net, bank paid amount and the difference for the month.',
    type: 'Payment',
    icon: 'account_balance',
    tone: 'orange',
    route: '/hr/payroll/register',
    kind: 'reconciliation',
  },
  {
    id: 'bank',
    name: 'Bank Advice / Payment File Report',
    description: 'Bank payment rows for the month. The payment file is downloaded from Bank Payment.',
    type: 'Payment',
    icon: 'account_balance_wallet',
    tone: 'blue',
    route: '/hr/payroll/payments',
    kind: 'bank',
  },
  {
    id: 'payslip',
    name: 'Payslip Generation Report',
    description: 'Employees whose payslips are generated or still pending.',
    type: 'Payment',
    icon: 'receipt_long',
    tone: 'green',
    route: '/hr/payroll/payslips',
    kind: 'payslip',
  },
  {
    id: 'failed',
    name: 'Pending / Failed Payment Report',
    description: 'Failed and returned bank payments for the payroll month.',
    type: 'Exceptions',
    icon: 'error',
    tone: 'red',
    route: '/hr/payroll/payments',
    kind: 'failed',
  },
  {
    id: 'statutory',
    name: 'Statutory Deductions Report (PF / ESI / PT)',
    description: 'Employee and employer contributions for PF, ESI and professional tax.',
    type: 'Statutory',
    icon: 'gavel',
    tone: 'violet',
    route: '/hr/payroll/compliance',
    kind: 'statutory',
  },
  {
    id: 'tds',
    name: 'Income Tax (TDS) Report',
    description: 'TDS wages and contributions calculated for the payroll month.',
    type: 'Tax',
    icon: 'request_quote',
    tone: 'amber',
    route: '/hr/payroll/compliance',
    kind: 'tds',
  },
  {
    id: 'closure',
    name: 'Payroll Closure Report',
    description: 'Months that have been closed and locked.',
    type: 'Monthly',
    icon: 'lock',
    tone: 'green',
    route: '/hr/payroll/closure',
    kind: 'closure',
  },
];

const QUICK_LINKS = [
  { label: 'Payroll Register', route: '/hr/payroll/register' },
  { label: 'Bank Payment', route: '/hr/payroll/payments' },
  { label: 'Payslips', route: '/hr/payroll/payslips' },
  { label: 'Statutory Compliance', route: '/hr/payroll/compliance' },
  { label: 'Payroll Closure', route: '/hr/payroll/closure' },
];

const TYPES = ['Monthly', 'Payment', 'Statutory', 'Tax', 'Exceptions'] as const;

/** Payroll report library. Open uses existing screens. Export reads the existing payroll APIs. */
@Component({
  selector: 'trishul-payroll-reports-page',
  imports: [FormsModule, MatFormField, MatIcon, MatInput, MatMenu, MatMenuItem, MatMenuTrigger, MatPrefix, PageHeader, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-reports.page.html',
  styleUrl: './payroll-reports.page.scss',
})
export class PayrollReportsPage {
  private readonly runs = inject(PayrollRunsApi);
  private readonly statutoryApi = inject(StatutoryApi);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly month = inject(PayrollMonthStore);
  protected readonly reports = REPORTS;
  protected readonly quickLinks = QUICK_LINKS;
  protected readonly exporting = signal(false);
  protected readonly reportTab = signal<ReportType | 'All'>('All');
  protected readonly reportSearch = signal('');
  protected readonly reportTabs = computed(() => {
    const counts = { All: REPORTS.length, Monthly: 0, Payment: 0, Statutory: 0, Tax: 0, Exceptions: 0 };
    for (const report of REPORTS) counts[report.type] += 1;
    return (['All', ...TYPES] as const).map((id) => ({
      id,
      label: id === 'All' ? 'All Reports' : id,
      count: counts[id],
    }));
  });
  protected readonly visibleReports = computed(() => {
    const tab = this.reportTab();
    const query = this.reportSearch().trim().toLowerCase();
    return REPORTS.filter((report) => {
      if (tab !== 'All' && report.type !== tab) return false;
      if (!query) return true;
      return `${report.name} ${report.description}`.toLowerCase().includes(query);
    });
  });

  protected monthText(): string {
    const [year, month] = this.month.month().split('-').map(Number);
    return new Date(year, month - 1, 1).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' });
  }

  protected shiftMonth(delta: number): void {
    const [year, month] = this.month.month().split('-').map(Number);
    const next = new Date(year, month - 1 + delta, 1);
    this.month.select(`${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}`);
  }

  protected exportReport(report: PayrollReport, format: ExportFormat): void {
    if (this.exporting()) return;
    this.exporting.set(true);
    const month = this.month.month();
    this.sheet(report.kind, month).subscribe({
      next: (sheet) => {
        this.exporting.set(false);
        downloadSheet(`${report.id}-${month}`, sheet, format);
      },
      error: () => {
        this.exporting.set(false);
        this.snackBar.open('The report could not be exported.', 'OK', { duration: 4000 });
      },
    });
  }

  private sheet(kind: ReportKind, month: string): Observable<ReportSheet> {
    const stamp = `${month}-01`;
    if (kind === 'payslip') {
      return this.runs.payslips(stamp).pipe(
        map((rows) => ({
          headers: ['Employee ID', 'Employee Name', 'Department', 'Designation', 'Gross', 'Deductions', 'Net', 'Payslip'],
          rows: rows.map((row) => [row.employeeCode, row.employeeName, row.department ?? '', row.designation ?? '', row.gross, row.deductions, row.netPay, row.generated ? 'Generated' : 'Pending']),
        })),
      );
    }
    if (kind === 'bank' || kind === 'failed') {
      return this.paymentRows(stamp, kind === 'failed' ? 'failed' : 'processing').pipe(
        map((rows) => ({
          headers: ['Employee ID', 'Employee Name', 'Department', 'Net Pay', 'Status', 'Reference'],
          rows: rows.map((row) => [row.employeeCode, row.fullName, row.department ?? '', row.netPay, row.statusLabel || row.status, row.reference ?? '']),
        })),
      );
    }
    if (kind === 'statutory' || kind === 'tds') {
      const schemes: StatutoryScheme[] = kind === 'tds' ? ['TDS'] : ['PF', 'ESI', 'PT'];
      return forkJoin(schemes.map((scheme) => this.contributions(stamp, scheme))).pipe(
        map((groups) => ({
          headers: ['Scheme', 'Employee ID', 'Employee Name', 'Department', 'Wages', 'Employee', 'Employer', 'Total', 'Status'],
          rows: groups.flatMap((group) =>
            group.rows.map((row) => [
              group.scheme,
              row.employeeCode,
              row.fullName,
              row.department ?? '',
              row.applicableWages ?? '',
              row.employeeContribution ?? '',
              row.employerContribution ?? '',
              row.totalContribution ?? '',
              row.calculationStatus,
            ]),
          ),
        })),
      );
    }
    return this.runs.register(stamp).pipe(map((book) => registerSheet(kind, book)));
  }

  private paymentRows(month: string, tab: 'processing' | 'failed'): Observable<PayrollPaymentRow[]> {
    const query = { page: 1, pageSize: 100, search: '', department: '', status: '', tab, sort: 'employeeCode', direction: 'asc' as const };
    return this.runs.payments(month, query).pipe(
      switchMap((first) => {
        const pages = Math.max(1, Math.ceil(first.total / Math.max(first.pageSize, 1)));
        if (pages <= 1) return of(first.items);
        const rest = Array.from({ length: pages - 1 }, (_, index) => this.runs.payments(month, { ...query, page: index + 2 }));
        return forkJoin(rest).pipe(map((extra) => [...first.items, ...extra.flatMap((page) => page.items)]));
      }),
    );
  }

  private contributions(month: string, scheme: StatutoryScheme): Observable<{ scheme: StatutoryScheme; rows: StatutoryContribution[] }> {
    return this.statutoryApi
      .contributions({ month, scheme, search: '', departmentId: null, stateId: null, page: 1, pageSize: 1000 })
      .pipe(
        switchMap((first) => {
          if (first.items.length >= first.total) return of(first.items);
          const pages = Math.max(1, Math.ceil(first.total / Math.max(first.pageSize, 1)));
          const rest = Array.from({ length: pages - 1 }, (_, index) =>
            this.statutoryApi.contributions({ month, scheme, search: '', departmentId: null, stateId: null, page: index + 2, pageSize: first.pageSize }),
          );
          return forkJoin(rest).pipe(map((extra) => [...first.items, ...extra.flatMap((page) => page.items)]));
        }),
        map((rows) => ({ scheme, rows })),
      );
  }
}

function registerSheet(kind: ReportKind, book: PayrollRegister): ReportSheet {
  const summary = book.summary;
  if (kind === 'summary' || kind === 'reconciliation') {
    return {
      headers: ['Payroll Month', 'Employees', 'Gross', 'Deductions', 'TA/DA', 'Net Payable', 'Approved Net', 'Bank Paid', 'Difference', 'Payslips Generated', 'Payslips Pending', 'Exceptions'],
      rows: [[
        book.periodMonth,
        summary.employees,
        summary.gross,
        summary.deductions,
        summary.tada,
        summary.netPayable,
        summary.approvedNet,
        summary.bankPaid,
        summary.difference,
        summary.payslipsGenerated,
        summary.payslipsPending,
        summary.exceptions,
      ]],
    };
  }
  if (kind === 'department') {
    const buckets = new Map<string, { employees: number; gross: number; deductions: number; tada: number; net: number }>();
    for (const row of book.rows) {
      const name = row.department || 'Unassigned';
      const current = buckets.get(name) ?? { employees: 0, gross: 0, deductions: 0, tada: 0, net: 0 };
      current.employees += 1;
      current.gross += Number(row.gross);
      current.deductions += Number(row.deductions);
      current.tada += Number(row.tada);
      current.net += Number(row.netPay);
      buckets.set(name, current);
    }
    return {
      headers: ['Department', 'Employees', 'Gross', 'Deductions', 'TA/DA', 'Net'],
      rows: [...buckets.entries()].sort(([left], [right]) => left.localeCompare(right)).map(([name, row]) => [name, row.employees, row.gross, row.deductions, row.tada, row.net]),
    };
  }
  if (kind === 'closure') {
    const records = [...(book.previous ? [book.previous] : []), ...book.history];
    return {
      headers: ['Payroll Month', 'Cycle Start', 'Cycle End', 'Locked At', 'Locked By'],
      rows: records.map((row) => [row.periodMonth, row.periodStart, row.periodEnd, row.lockedAt ?? '', row.lockedBy ?? '']),
    };
  }
  return {
    headers: ['Employee ID', 'Employee Name', 'Department', 'Designation', 'Paid Days', 'LOP Days', 'Gross', 'Deductions', 'TA/DA', 'Net', 'Approval', 'Payment', 'Payslip'],
    rows: book.rows.map((row) => [row.employeeCode, row.employeeName, row.department ?? '', row.designation ?? '', row.paidDays, row.lopDays, row.gross, row.deductions, row.tada, row.netPay, row.approvalStatus, row.paymentStatus, row.payslipStatus]),
  };
}

function downloadSheet(basename: string, sheet: ReportSheet, format: ExportFormat): void {
  if (format === 'xlsx') {
    saveBlob(buildXlsx(sheet), `${basename}.xlsx`);
    return;
  }
  const lines = [sheet.headers, ...sheet.rows].map((line) => line.map((value) => csvCell(value)).join(','));
  saveBlob(new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' }), `${basename}.csv`);
}

function csvCell(value: string | number): string {
  const text = String(value ?? '');
  return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

function saveBlob(blob: Blob, name: string): void {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

function buildXlsx(sheet: ReportSheet): Blob {
  const files: Record<string, string> = {
    '[Content_Types].xml': `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>`,
    '_rels/.rels': `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>`,
    'xl/workbook.xml': `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Report" sheetId="1" r:id="rId1"/></sheets>
</workbook>`,
    'xl/_rels/workbook.xml.rels': `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>`,
    'xl/worksheets/sheet1.xml': worksheetXml(sheet),
  };
  const bytes = zipStored(files);
  const buffer = new ArrayBuffer(bytes.byteLength);
  new Uint8Array(buffer).set(bytes);
  return new Blob([buffer], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
}

function worksheetXml(sheet: ReportSheet): string {
  const rows = [sheet.headers, ...sheet.rows]
    .map((cells, rowIndex) => {
      const cols = cells
        .map((cell, colIndex) => {
          const ref = `${columnName(colIndex)}${rowIndex + 1}`;
          if (typeof cell === 'number' && Number.isFinite(cell)) return `<c r="${ref}"><v>${cell}</v></c>`;
          return `<c r="${ref}" t="inlineStr"><is><t>${xmlEscape(String(cell ?? ''))}</t></is></c>`;
        })
        .join('');
      return `<row r="${rowIndex + 1}">${cols}</row>`;
    })
    .join('');
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>${rows}</sheetData></worksheet>`;
}

function columnName(index: number): string {
  let n = index + 1;
  let name = '';
  while (n > 0) {
    const rem = (n - 1) % 26;
    name = String.fromCharCode(65 + rem) + name;
    n = Math.floor((n - 1) / 26);
  }
  return name;
}

function xmlEscape(value: string): string {
  return value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
}

function zipStored(files: Record<string, string>): Uint8Array {
  const encoder = new TextEncoder();
  const locals: Uint8Array[] = [];
  const central: Uint8Array[] = [];
  let offset = 0;
  for (const [name, content] of Object.entries(files)) {
    const nameBytes = encoder.encode(name);
    const data = encoder.encode(content);
    const crc = crc32(data);
    const local = new Uint8Array(30 + nameBytes.length + data.length);
    const view = new DataView(local.buffer);
    view.setUint32(0, 0x04034b50, true);
    view.setUint16(4, 20, true);
    view.setUint32(14, crc, true);
    view.setUint32(18, data.length, true);
    view.setUint32(22, data.length, true);
    view.setUint16(26, nameBytes.length, true);
    local.set(nameBytes, 30);
    local.set(data, 30 + nameBytes.length);
    locals.push(local);
    const dir = new Uint8Array(46 + nameBytes.length);
    const dirView = new DataView(dir.buffer);
    dirView.setUint32(0, 0x02014b50, true);
    dirView.setUint16(4, 20, true);
    dirView.setUint16(6, 20, true);
    dirView.setUint32(16, crc, true);
    dirView.setUint32(20, data.length, true);
    dirView.setUint32(24, data.length, true);
    dirView.setUint16(28, nameBytes.length, true);
    dirView.setUint32(42, offset, true);
    dir.set(nameBytes, 46);
    central.push(dir);
    offset += local.length;
  }
  const centralSize = central.reduce((sum, part) => sum + part.length, 0);
  const end = new Uint8Array(22);
  const endView = new DataView(end.buffer);
  endView.setUint32(0, 0x06054b50, true);
  endView.setUint16(8, central.length, true);
  endView.setUint16(10, central.length, true);
  endView.setUint32(12, centralSize, true);
  endView.setUint32(16, offset, true);
  const out = new Uint8Array(offset + centralSize + end.length);
  let cursor = 0;
  for (const part of [...locals, ...central, end]) {
    out.set(part, cursor);
    cursor += part.length;
  }
  return out;
}

const CRC_TABLE = new Uint32Array(256).map((_, index) => {
  let crc = index;
  for (let bit = 0; bit < 8; bit += 1) crc = crc & 1 ? 0xedb88320 ^ (crc >>> 1) : crc >>> 1;
  return crc >>> 0;
});

function crc32(data: Uint8Array): number {
  let crc = 0xffffffff;
  for (const byte of data) crc = CRC_TABLE[(crc ^ byte) & 0xff]! ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}
