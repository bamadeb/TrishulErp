import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, HostListener, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { PayrollRunsApi, PayrollWorkflow, PayslipCompany, PayslipDocument, PayslipListItem } from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { Observable, concatMap, from, map, of } from 'rxjs';
import { inr } from '../payroll.format';
import { PayrollMonthStore } from '../workflow/payroll-month.store';
import { PayrollWorkflowTracker } from '../workflow/payroll-workflow.tracker';

const PRINT_CSS = `
  body { font-family: Arial, sans-serif; color: #172033; margin: 16px; }
  table { width: 100%; border-collapse: collapse; }
  th, td { border: 1px solid #1f2937; padding: 6px 8px; font-size: 12px; }
  .sheet-head { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 8px; margin-bottom: 16px; padding-bottom: 12px; border-bottom: 2px solid #c8102e; }
  .sheet-logo { height: 72px; width: auto; max-width: 100%; object-fit: contain; }
  h2, h3 { margin: 0; }
  h3 { margin-top: 4px; }
  .muted { color: #475569; font-size: 12px; margin: 2px 0; }
  .net { display: flex; justify-content: space-between; font-weight: 700; border: 1px solid #1f2937; padding: 8px; }
  .sheet-note { text-align: center; font-style: italic; margin-top: 24px; }
`;

/** Payslip generation for a reconciled payroll month. Company branding comes from each employee. */
@Component({
  selector: 'trishul-payslips-page',
  imports: [
    DatePipe,
    DecimalPipe,
    FormsModule,
    MatButton,
    MatFormField,
    MatIcon,
    MatIconButton,
    MatInput,
    MatLabel,
    MatOption,
    MatSelect,
    PageHeader,
    PayrollWorkflowTracker,
    RouterLink,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payslips.page.html',
  styleUrls: ['../payroll.shared.scss', './payslips.page.scss'],
})
export class PayslipsPage {
  protected readonly month = inject(PayrollMonthStore);
  private readonly api = inject(PayrollRunsApi);
  private readonly snackBar = inject(MatSnackBar);
  private readonly auth = inject(AuthStore);
  protected readonly canManage = this.auth.hasAnyPermission(['hr.salary_component.manage', 'core.employee.manage']);
  protected readonly inr = inr;
  protected readonly brandLogo = new URL('logo.png', document.baseURI).href;
  protected readonly rows = signal<PayslipListItem[]>([]);
  protected readonly progress = signal<PayrollWorkflow | null>(null);
  protected readonly loaded = signal(false);
  protected readonly working = signal(false);
  protected readonly query = signal('');
  protected readonly department = signal('all');
  protected readonly status = signal('all');
  protected readonly tab = signal<'slips' | 'history'>('slips');
  protected readonly page = signal(0);
  protected readonly pageSize = signal(10);
  protected readonly preview = signal<PayslipDocument | null>(null);

  protected readonly departments = computed(() => [...new Set(this.rows().map((row) => row.department).filter((name): name is string => !!name))].sort());
  protected readonly filtered = computed(() => {
    const term = this.query().trim().toLowerCase();
    return this.rows().filter((row) => {
      const matchesTerm = !term || row.employeeName.toLowerCase().includes(term) || row.employeeCode.toLowerCase().includes(term);
      const matchesDepartment = this.department() === 'all' || row.department === this.department();
      const matchesStatus = this.status() === 'all' || (this.status() === 'generated' ? row.generated : !row.generated);
      const matchesTab = this.tab() === 'slips' || row.generated;
      return matchesTerm && matchesDepartment && matchesStatus && matchesTab;
    });
  });
  protected readonly pageRows = computed(() => {
    const start = this.page() * this.pageSize();
    return this.filtered().slice(start, start + this.pageSize());
  });
  protected readonly pageStart = computed(() => (this.filtered().length ? this.page() * this.pageSize() + 1 : 0));
  protected readonly pageEnd = computed(() => this.page() * this.pageSize() + this.pageRows().length);
  protected readonly pageCount = computed(() => Math.max(1, Math.ceil(this.filtered().length / this.pageSize())));
  protected readonly counts = computed(() => {
    const rows = this.rows();
    const eligible = rows.filter((row) => row.eligible).length;
    const generated = rows.filter((row) => row.generated).length;
    return { total: rows.length, eligible, generated, pending: Math.max(eligible - generated, 0), failed: 0 };
  });

  constructor() {
    effect(() => {
      const month = this.month.month();
      queueMicrotask(() => this.load(month));
    });
  }

  protected place(company: PayslipCompany): string {
    return [company.address, company.city, company.state, company.pinCode, company.country].filter((part): part is string => !!part).join(', ');
  }

  protected slipRows(document: PayslipDocument): { earning?: PayslipDocument['earnings'][number]; deduction?: PayslipDocument['deductions'][number] }[] {
    const length = Math.max(document.earnings.length, document.deductions.length, 1);
    return Array.from({ length }, (_, index) => ({ earning: document.earnings[index], deduction: document.deductions[index] }));
  }

  protected setSearch(value: string): void {
    this.query.set(value);
    this.page.set(0);
  }

  protected setDepartment(value: string): void {
    this.department.set(value);
    this.page.set(0);
  }

  protected setStatus(value: string): void {
    this.status.set(value);
    this.page.set(0);
  }

  protected showTab(tab: 'slips' | 'history'): void {
    this.tab.set(tab);
    this.page.set(0);
  }

  protected generate(employeeIds: number[] = []): void {
    if (!this.canManage || this.working()) return;
    this.working.set(true);
    this.api.generatePayslips(`${this.month.month()}-01`, employeeIds).subscribe({
      next: (flow) => {
        this.progress.set(flow);
        this.working.set(false);
        this.month.touch();
        this.snackBar.open(`${flow.payslipGenerated} of ${flow.payslipRequired} generated`, 'OK', { duration: 4000 });
        this.load(this.month.month());
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The payslip could not be generated.', 'OK', { duration: 4000 });
      },
    });
  }

  protected openPreview(row: PayslipListItem): void {
    this.api.payslipDocument(`${this.month.month()}-01`, row.employeeId).subscribe({
      next: (document) => this.preview.set(document),
      error: (error: { error?: { detail?: string } }) => this.snackBar.open(error.error?.detail || 'The payslip could not be opened.', 'OK', { duration: 4000 }),
    });
  }

  protected closePreview(): void {
    this.preview.set(null);
  }

  @HostListener('document:keydown.escape')
  protected closeOnEscape(): void {
    if (this.preview()) this.closePreview();
  }

  protected download(row: PayslipListItem): void {
    const month = `${this.month.month()}-01`;
    const fetchPdf = () => {
      this.api.payslipPdf(month, row.employeeId).subscribe({
        next: (blob) => this.savePdf(blob, row.employeeCode),
        error: () => this.snackBar.open('The payslip PDF could not be downloaded.', 'OK', { duration: 4000 }),
      });
    };
    if (!row.generated && this.canManage) {
      this.working.set(true);
      this.api.generatePayslips(month, [row.employeeId]).subscribe({
        next: (flow) => {
          this.progress.set(flow);
          this.working.set(false);
          this.month.touch();
          this.load(this.month.month());
          fetchPdf();
        },
        error: (error: { error?: { detail?: string } }) => {
          this.working.set(false);
          this.snackBar.open(error.error?.detail || 'The payslip could not be generated.', 'OK', { duration: 4000 });
        },
      });
      return;
    }
    fetchPdf();
  }

  protected downloadAll(): void {
    const month = `${this.month.month()}-01`;
    const pending = this.filtered().filter((row) => !row.generated).map((row) => row.employeeId);
    const ready: Observable<PayrollWorkflow | null> = pending.length && this.canManage ? this.api.generatePayslips(month, pending) : of(null);
    this.working.set(true);
    ready.subscribe({
      next: () => {
        if (pending.length) {
          this.month.touch();
          this.load(this.month.month());
        }
        from(this.filtered())
          .pipe(concatMap((row) => this.api.payslipPdf(month, row.employeeId).pipe(map((blob) => ({ blob, code: row.employeeCode })))))
          .subscribe({
            next: ({ blob, code }) => this.savePdf(blob, code),
            error: () => this.working.set(false),
            complete: () => this.working.set(false),
          });
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The payslips could not be downloaded.', 'OK', { duration: 4000 });
      },
    });
  }

  protected rowFor(slip: PayslipDocument): PayslipListItem {
    return (
      this.rows().find((row) => row.employeeId === slip.employeeId) ?? {
        employeeId: slip.employeeId,
        employeeCode: slip.employeeCode,
        employeeName: slip.employeeName,
        companyId: slip.company.companyId,
        companyName: slip.company.name,
        department: slip.department,
        designation: slip.designation,
        paidDays: slip.paidDays,
        lopDays: slip.lopDays,
        gross: slip.totalEarnings,
        deductions: slip.totalDeductions,
        netPay: slip.netPay,
        generated: slip.generated,
        generatedAt: slip.generatedAt,
        eligible: true,
      }
    );
  }

  protected print(): void {
    const sheet = document.getElementById('payslip-sheet');
    if (!sheet) return;
    const win = window.open('', '_blank', 'noopener,noreferrer');
    if (!win) return;
    win.document.write(`<!doctype html><html><head><title>Payslip</title><style>${PRINT_CSS}</style></head><body>${sheet.outerHTML}</body></html>`);
    win.document.close();
    win.focus();
    setTimeout(() => win.print(), 250);
  }

  private load(month: string): void {
    this.loaded.set(false);
    this.api.workflow(`${month}-01`).subscribe({
      next: (flow) => {
        if (this.month.month() !== month) return;
        this.progress.set(flow);
        if (flow.runStatus !== 'Paid' && flow.runStatus !== 'Locked') {
          this.rows.set([]);
          this.preview.set(null);
          this.loaded.set(true);
          return;
        }
        this.api.payslips(`${month}-01`).subscribe({
          next: (rows) => {
            if (this.month.month() !== month) return;
            this.rows.set(rows);
            this.loaded.set(true);
          },
          error: () => this.loaded.set(true),
        });
      },
      error: () => this.loaded.set(true),
    });
  }

  private savePdf(blob: Blob, code: string): void {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `payslip-${code}.pdf`;
    link.click();
    URL.revokeObjectURL(url);
  }
}
