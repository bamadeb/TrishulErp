import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, HostListener, computed, inject, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import { TadaDecisionHistoryItem, TadaEmployeeItem } from '@trishul/core-api';
import { PayrollEmployeeDetail, PayrollRunsApi, PayrollValidation, TadaApi } from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { forkJoin, of } from 'rxjs';
import { catchError, map } from 'rxjs/operators';
import { PAYROLL_STATUS, inr } from '../payroll.format';
import { PayrollPagerBar } from '../payroll-pager.bar';
import { payrollPager } from '../payroll.pager';
import { PayrollProcessConfirm } from './payroll-process.dialog';

interface SettledTada {
  employeeName: string;
  employeeCode: string;
  designation: string | null;
  trips: number;
  amount: number;
  date: string;
  mode: string;
  batchId: number;
  reference: string;
  remarks: string;
  payroll: boolean;
}

interface PayRow {
  employeeId: number;
  employeeCode: string;
  fullName: string;
  designation: string | null;
  department: string | null;
  paidDays: number;
  lopDays: number;
  earnings: number;
  deductions: number;
  tada: number;
  netPay: number;
  lines: PayrollEmployeeDetail['lines'];
}

type PaySort = 'employeeCode' | 'fullName' | 'designation' | 'paidDays' | 'lopDays' | 'earnings' | 'deductions' | 'tada' | 'netPay';
type TabId = 'employees' | 'summary' | 'deductions' | 'tada' | 'validation';
type DrawerTab = 'salary' | 'attendance' | 'deductions' | 'history';

const STAGES = [
  { id: 1, label: 'Attendance Processed', icon: 'fact_check' },
  { id: 2, label: 'Attendance Finalized & Locked', icon: 'lock' },
  { id: 3, label: 'Payroll Processing', icon: 'calculate' },
  { id: 4, label: 'Payroll Approval', icon: 'person' },
  { id: 5, label: 'Bank Payment', icon: 'account_balance' },
  { id: 6, label: 'Payslip Generation', icon: 'receipt_long' },
] as const;

const DEDUCTION_CODES = new Set(['PF', 'ESI', 'PT', 'IT', 'LOAN', 'SAL_ADV', 'OTH_DED']);
const CLOSED = new Set(['Processed', 'Approved', 'Paid', 'Locked']);

/** Payroll processing for one selected month. Figures come from the payroll APIs. */
@Component({
  selector: 'trishul-payroll-processing-page',
  imports: [DatePipe, DecimalPipe, MatButton, MatIconButton, MatFormField, MatPrefix, MatIcon, MatInput, MatProgressBar, PageHeader, RouterLink, StatusBadge, PayrollPagerBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-processing.page.html',
  styleUrls: ['../payroll.shared.scss', './payroll-processing.page.scss'],
})
export class PayrollProcessingPage {
  private readonly runsApi = inject(PayrollRunsApi);
  private readonly tada = inject(TadaApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly stages = STAGES;
  protected readonly status: Record<string, StatusSeverity> = { ...PAYROLL_STATUS, Locked: 'neutral', 'Not Processed': 'warn' };
  protected readonly inr = inr;
  protected readonly actionLabel: Record<string, string> = {
    salary: 'Set Salary Structure',
    bank: 'Verify Bank Details',
    attendance: 'View Attendance',
  };
  protected readonly actionRoute: Record<string, string> = {
    salary: '/hr/payroll/salary-structure',
    bank: '/hr/payroll/bank-details',
    attendance: '/hr/attendance/finalization',
  };
  protected readonly checks = signal<PayrollValidation | null>(null);
  protected readonly month = signal(new Date().toISOString().slice(0, 7));
  protected readonly tab = signal<TabId>('employees');
  protected readonly checking = signal(false);
  protected readonly processing = signal(false);
  protected readonly loading = signal(false);
  protected readonly settled = signal<SettledTada[]>([]);
  protected readonly selected = signal<PayRow | null>(null);
  protected readonly drawerTab = signal<DrawerTab>('salary');
  protected readonly sortKey = signal<PaySort>('employeeCode');
  protected readonly sortDir = signal<'asc' | 'desc'>('asc');
  private readonly savedMonths = signal<string[]>([]);
  private readonly employees = signal<PayrollEmployeeDetail[]>([]);

  protected readonly cycles = computed(() => {
    const months = new Set(['2026-11', '2026-12', ...this.savedMonths()]);
    return [...months].sort();
  });
  protected readonly payrollRows = computed(() => this.settled().filter((row) => row.payroll));
  protected readonly outsideRows = computed(() => this.settled().filter((row) => !row.payroll));
  protected readonly payRows = computed<PayRow[]>(() => {
    const settled = new Map(this.payrollRows().map((row) => [row.employeeCode, row.amount]));
    return this.employees().map((row) => {
      const lineTada = row.lines.filter((line) => line.code === 'TADA').reduce((sum, line) => sum + Number(line.amount), 0);
      const tada = lineTada || settled.get(row.employeeCode) || 0;
      return {
        employeeId: row.employeeId,
        employeeCode: row.employeeCode,
        fullName: row.fullName,
        designation: row.designation,
        department: row.department,
        paidDays: Number(row.paidDays),
        lopDays: Number(row.lopDays),
        earnings: Math.round((Number(row.gross) - tada) * 100) / 100,
        deductions: Number(row.deductions),
        tada,
        netPay: Number(row.netPay),
        lines: row.lines,
      };
    });
  });
  protected readonly sortedRows = computed(() => {
    const key = this.sortKey();
    const dir = this.sortDir() === 'asc' ? 1 : -1;
    return [...this.payRows()].sort((left, right) => {
      const a = left[key] ?? '';
      const b = right[key] ?? '';
      if (typeof a === 'number' && typeof b === 'number') return (a - b) * dir;
      return String(a).localeCompare(String(b)) * dir;
    });
  });
  protected readonly list = payrollPager(this.sortedRows, (row) => `${row.employeeCode} ${row.fullName} ${row.designation ?? ''}`);
  protected readonly totals = computed(() => this.payRows().reduce(
    (sum, row) => ({
      earnings: sum.earnings + row.earnings,
      deductions: sum.deductions + row.deductions,
      tada: sum.tada + row.tada,
      net: sum.net + row.netPay,
    }),
    { earnings: 0, deductions: 0, tada: 0, net: 0 },
  ));
  protected readonly deductionRows = computed(() => {
    const totals = new Map<string, { name: string; amount: number; employees: number }>();
    for (const row of this.payRows()) {
      const seen = new Set<string>();
      for (const line of row.lines) {
        if (!DEDUCTION_CODES.has(line.code) || !Number(line.amount)) continue;
        const current = totals.get(line.code) ?? { name: line.name, amount: 0, employees: 0 };
        current.amount += Number(line.amount);
        if (!seen.has(line.code)) current.employees += 1;
        seen.add(line.code);
        totals.set(line.code, current);
      }
    }
    return [...totals.entries()].map(([code, value]) => ({ code, ...value }));
  });
  protected readonly banner = computed(() => {
    const checks = this.checks();
    const label = this.monthText();
    if (!checks) return { tone: 'info', text: `Checking ${label} payroll.` };
    if (checks.canProceed) {
      return { tone: 'ok', text: `${label} payroll is ready to process. Attendance is locked and the mandatory checks have passed.` };
    }
    if (CLOSED.has(checks.runStatus)) {
      return { tone: 'info', text: `${label} payroll is ${checks.runStatus}. It is available for the next workflow stage. Processing it again would create a duplicate run.` };
    }
    return { tone: 'warn', text: checks.blockedReasons[0] ?? `${label} payroll cannot be processed yet.` };
  });

  constructor() {
    this.loadRuns();
    this.loadValidation();
    this.loadSettled();
  }

  protected monthText(month = this.month()): string {
    const [year, mon] = month.split('-').map(Number);
    return new Date(year, (mon || 1) - 1, 1).toLocaleString('en-IN', { month: 'short', year: 'numeric' });
  }

  protected periodText(value: string | undefined): string {
    if (!value) return '';
    const [year, mon, day] = value.slice(0, 10).split('-').map(Number);
    return new Date(year, (mon || 1) - 1, day || 1).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  protected onMonth(value: string): void {
    if (!value || value === this.month()) return;
    this.month.set(value);
    this.tab.set('employees');
    this.selected.set(null);
    this.employees.set([]);
    this.list.onSearch('');
    this.loadValidation();
    this.loadSettled();
  }

  protected stageState(id: number): 'done' | 'current' | 'warning' | 'upcoming' {
    const checks = this.checks();
    if (!checks) return 'upcoming';
    const done = [
      checks.attendanceProcessed || checks.attendanceFinalized || checks.processed,
      checks.attendanceFinalized,
      CLOSED.has(checks.runStatus),
      ['Approved', 'Paid', 'Locked'].includes(checks.runStatus),
      ['Paid', 'Locked'].includes(checks.runStatus),
      false,
    ];
    if (done[id - 1]) return 'done';
    if (id === 2 && checks.processed && !checks.attendanceFinalized) return 'warning';
    if (id === checks.workflowStage) return 'current';
    return 'upcoming';
  }

  protected sort(key: PaySort): void {
    if (this.sortKey() === key) {
      this.sortDir.set(this.sortDir() === 'asc' ? 'desc' : 'asc');
      return;
    }
    this.sortKey.set(key);
    this.sortDir.set('asc');
  }

  protected openEmployee(row: PayRow): void {
    this.selected.set(row);
    this.drawerTab.set('salary');
  }

  protected closeEmployee(): void {
    this.selected.set(null);
  }

  @HostListener('document:keydown.escape')
  protected closeOnEscape(): void {
    this.closeEmployee();
  }

  protected initials(name: string): string {
    const parts = name.trim().split(/\s+/).slice(0, 2);
    return parts.map((part) => part.charAt(0).toUpperCase()).join('') || '—';
  }

  protected earningLines(row: PayRow): PayRow['lines'] {
    return row.lines.filter((line) => line.code !== 'TADA' && !DEDUCTION_CODES.has(line.code) && Number(line.amount));
  }

  protected deductionLines(row: PayRow): PayRow['lines'] {
    return row.lines.filter((line) => DEDUCTION_CODES.has(line.code) && Number(line.amount));
  }

  protected lineParts(source: string): { type: string; basis: string } {
    const match = /^(?:Salary structure \d+\.\s*)?([^,]+?)(?:,\s*basis\s+(.+))?$/.exec(source.trim());
    if (!match) return { type: source || '—', basis: '—' };
    return { type: match[1].trim() || '—', basis: match[2]?.trim() || '—' };
  }

  protected issueTone(issue: string): string {
    if (issue === 'Missing Salary Structure') return 'bad';
    if (issue === 'Bank Details Not Verified' || issue === 'Attendance Not Finalized') return 'warn';
    return 'muted';
  }

  protected blockTitle(): string {
    return this.checks()?.blockedReasons.join(' ') ?? '';
  }

  protected processPayroll(): void {
    const checks = this.checks();
    if (!checks?.canProceed || this.processing()) return;
    this.dialog
      .open<PayrollProcessConfirm, unknown, boolean>(PayrollProcessConfirm, {
        data: {
          monthLabel: this.monthText(),
          employees: checks.eligibleForPayroll,
          gross: inr(+checks.amountForPayroll, 2),
          tada: inr(+checks.payrollTada, 2),
        },
        width: '32rem',
      })
      .afterClosed()
      .subscribe((confirmed) => {
        if (!confirmed) return;
        this.processing.set(true);
        this.runsApi.process(`${this.month()}-01`).subscribe({
          next: (rows) => {
            this.processing.set(false);
            const count = rows.reduce((sum, row) => sum + row.employees, 0);
            this.snackBar.open(`${this.monthText()} payroll processed for ${count} employees. Status is Processed. No payment was sent.`, 'OK', { duration: 5000 });
            this.loadRuns();
            this.loadValidation();
          },
          error: (error: { error?: { detail?: string } }) => {
            this.processing.set(false);
            this.snackBar.open(this.detail(error, 'Payroll could not be processed.'), 'OK', { duration: 5000 });
          },
        });
      });
  }

  protected exportEmployees(): void {
    const header = ['Employee ID', 'Employee Name', 'Designation', 'Paid Days', 'LOP Days', 'Gross Salary', 'Deductions', 'TA/DA', 'Net Payable'];
    const body = this.list.filtered().map((row) => [
      row.employeeCode,
      row.fullName,
      row.designation ?? '',
      row.paidDays,
      row.lopDays,
      row.earnings.toFixed(2),
      row.deductions.toFixed(2),
      row.tada.toFixed(2),
      row.netPay.toFixed(2),
    ]);
    const csv = [header, ...body].map((line) => line.map((cell) => `"${String(cell).replaceAll('"', '""')}"`).join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `payroll-${this.month()}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  private loadRuns(): void {
    this.runsApi.list().subscribe({
      next: (rows) => this.savedMonths.set(rows.map((row) => row.periodMonth.slice(0, 7))),
      error: () => this.snackBar.open('Payroll months could not be loaded.', 'OK', { duration: 4000 }),
    });
  }

  private loadValidation(): void {
    const month = this.month();
    this.checking.set(true);
    this.runsApi.validation(`${month}-01`).subscribe({
      next: (checks) => {
        if (this.month() !== month) return;
        this.checks.set(checks);
        this.checking.set(false);
        this.loadEmployees(checks.runId, month);
      },
      error: () => {
        this.checking.set(false);
        this.snackBar.open('Payroll checks could not be loaded.', 'OK', { duration: 4000 });
      },
    });
  }

  private loadEmployees(runId: number | null, month: string): void {
    if (!runId) {
      this.employees.set([]);
      return;
    }
    this.runsApi.details(runId).subscribe({
      next: (rows) => {
        if (this.month() === month) this.employees.set(rows);
      },
      error: () => this.snackBar.open('Employee payroll could not be loaded.', 'OK', { duration: 4000 }),
    });
  }

  private loadSettled(): void {
    const month = this.month();
    this.loading.set(true);
    this.tada.employees({ month, page: 1, pageSize: 200 }).subscribe({
      next: (report) => {
        const paid = report.items.filter((row) => row.settlementStatus === 'Paid');
        if (!paid.length) {
          if (this.month() === month) this.settled.set([]);
          this.loading.set(false);
          return;
        }
        forkJoin(paid.map((row) => this.tada.history(row.employeeId, month).pipe(
          map((items) => this.toSettled(row, items)),
          catchError(() => of(null)),
        ))).subscribe({
          next: (rows) => {
            if (this.month() !== month) return;
            this.settled.set(rows.filter((row): row is SettledTada => row != null));
            this.loading.set(false);
          },
          error: () => this.loading.set(false),
        });
      },
      error: () => {
        this.settled.set([]);
        this.loading.set(false);
      },
    });
  }

  private toSettled(employee: TadaEmployeeItem, items: TadaDecisionHistoryItem[]): SettledTada | null {
    const payment = items.find((item) => item.tripId == null && item.toStatus === 'Paid' && item.remarks);
    if (!payment?.remarks) return null;
    const read = (label: string) => {
      const part = payment.remarks?.split(' | ').find((piece) => piece.startsWith(`${label}: `));
      return part ? part.slice(label.length + 2).trim() : '';
    };
    const amount = Number((read('Paid amount').match(/[0-9][0-9,]*(?:\.\d+)?/)?.[0] ?? '').replaceAll(',', ''));
    if (!Number.isFinite(amount)) return null;
    const mode = read('Payment mode') || 'Payroll';
    return {
      employeeName: employee.employeeName,
      employeeCode: employee.employeeCode,
      designation: employee.designation,
      trips: employee.approvedTrips ?? employee.totalTrips,
      amount,
      date: read('Payment date'),
      mode,
      batchId: payment.id,
      reference: read('Payment reference'),
      remarks: payment.remarks.split(' | ').filter((part) => !part.includes(': ')).join(' '),
      payroll: mode === 'Payroll',
    };
  }

  private detail(error: { error?: { detail?: string } }, fallback: string): string {
    const detail = error.error?.detail;
    return typeof detail === 'string' && detail ? detail : fallback;
  }
}
