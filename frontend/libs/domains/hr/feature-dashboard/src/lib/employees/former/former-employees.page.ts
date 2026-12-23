import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatFormField, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatSort, MatSortHeader, Sort } from '@angular/material/sort';
import { MatTableModule } from '@angular/material/table';
import { Router, RouterLink } from '@angular/router';
import { forkJoin } from 'rxjs';
import { AuthStore } from '@trishul/core-auth';
import {
  DepartmentHod,
  DepartmentOption,
  DesignationChoice,
  EMPLOYEE_MANAGE_PERMISSION,
  EmployeesApi,
  ExitReasonCode,
  FormerEmployeeDetail,
  FormerEmployeeRow,
  FormerEmployeesApi,
  ManagerChoice,
} from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-former-employees-page',
  imports: [
    DatePipe,
    FormsModule,
    RouterLink,
    MatTableModule,
    MatSort,
    MatSortHeader,
    MatPaginator,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatButton,
    MatCheckbox,
    MatIconButton,
    MatIcon,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './former-employees.page.html',
  styleUrl: './former-employees.page.scss',
})
export class FormerEmployeesPage {
  private readonly api = inject(FormerEmployeesApi);
  private readonly employees = inject(EmployeesApi);
  private readonly snack = inject(MatSnackBar);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthStore);

  protected readonly canManage = this.auth.hasPermission(EMPLOYEE_MANAGE_PERMISSION);
  protected readonly columns = [
    'select',
    'fullName',
    'department',
    'designation',
    'dateOfJoining',
    'lastWorkingDate',
    'exitReason',
    'rehireEligible',
    'status',
    'actions',
  ];
  protected readonly loading = signal(false);
  protected readonly rows = signal<FormerEmployeeRow[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(10);
  protected readonly sort = signal('employeeCode');
  protected readonly counts = signal({ total: 0, resigned: 0, terminated: 0, retired: 0 });
  protected readonly departments = signal<{ id: number; name: string }[]>([]);
  protected readonly exitYears = signal<number[]>([]);
  protected readonly search = signal('');
  protected readonly exitReason = signal<ExitReasonCode | ''>('');
  protected readonly departmentId = signal<number | null>(null);
  protected readonly exitYear = signal<number | null>(null);
  protected readonly detail = signal<FormerEmployeeDetail | null>(null);
  protected readonly historyOnly = signal(false);
  protected readonly rehireFor = signal<FormerEmployeeRow | null>(null);
  protected readonly bulkRehire = signal<FormerEmployeeRow[]>([]);
  protected readonly allDepartments = signal<DepartmentOption[]>([]);
  protected readonly designations = signal<DesignationChoice[]>([]);
  protected readonly managers = signal<ManagerChoice[]>([]);
  protected readonly departmentHod = signal<DepartmentHod | null>(null);
  protected readonly saving = signal(false);
  protected readonly selectedIds = signal<number[]>([]);
  private searchTimer: ReturnType<typeof setTimeout> | undefined;
  protected joiningDate = '';
  protected rehireDepartmentId: number | null = null;
  protected rehireDesignationId: number | null = null;
  protected managerId: number | null = null;
  protected annualCtc: number | null = null;
  protected monthlyGross: number | null = null;
  protected designationsForDepartment(): DesignationChoice[] {
    return this.designations().filter((row) => !row.departmentId || row.departmentId === this.rehireDepartmentId);
  }

  protected onRehireDepartment(id: number): void {
    this.rehireDepartmentId = id;
    const stillListed = this.designationsForDepartment().some((row) => row.id === this.rehireDesignationId);
    if (!stillListed) {
      this.rehireDesignationId = this.designationsForDepartment()[0]?.id ?? null;
    }
    this.loadHod(id);
  }

  private loadHod(departmentId: number | null): void {
    this.departmentHod.set(null);
    if (!departmentId) return;
    this.api.departmentHod(departmentId).subscribe({
      next: (hod) => this.departmentHod.set(hod),
      error: () => this.snack.open('Could not identify the department HOD.', 'OK', { duration: 4000 }),
    });
  }

  protected tenure(row: FormerEmployeeRow): string {
    if (!row.dateOfJoining || !row.lastWorkingDate) {
      return '—';
    }
    const start = new Date(`${row.dateOfJoining}T00:00:00`);
    const end = new Date(`${row.lastWorkingDate}T00:00:00`);
    let months = (end.getFullYear() - start.getFullYear()) * 12 + (end.getMonth() - start.getMonth());
    if (end.getDate() < start.getDate()) {
      months -= 1;
    }
    if (months < 0) {
      months = 0;
    }
    const years = Math.floor(months / 12);
    const rest = months % 12;
    const parts: string[] = [];
    if (years) {
      parts.push(`${years} year${years === 1 ? '' : 's'}`);
    }
    if (rest || !years) {
      parts.push(`${rest} month${rest === 1 ? '' : 's'}`);
    }
    return `${this.shortDate(row.dateOfJoining)} – ${this.shortDate(row.lastWorkingDate)} (${parts.join(' ')})`;
  }

  private shortDate(value: string): string {
    const date = new Date(`${value}T00:00:00`);
    return date.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  constructor() {
    this.employees.departments().subscribe((rows) => this.allDepartments.set(rows));
    this.employees.designations().subscribe((rows) => this.designations.set(rows));
    this.api.managers().subscribe((rows) => this.managers.set(rows));
    this.load();
  }

  protected onSearch(value: string): void {
    this.search.set(value);
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
    }
    this.searchTimer = setTimeout(() => this.apply(), 250);
  }

  protected apply(): void {
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
      this.searchTimer = undefined;
    }
    this.page.set(1);
    this.load();
  }

  protected clear(): void {
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
      this.searchTimer = undefined;
    }
    this.search.set('');
    this.exitReason.set('');
    this.departmentId.set(null);
    this.exitYear.set(null);
    this.page.set(1);
    this.load();
  }

  protected onSort(sort: Sort): void {
    this.sort.set(sort.direction ? `${sort.direction === 'desc' ? '-' : ''}${sort.active}` : 'employeeCode');
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
    this.pageSize.set(event.pageSize);
    this.load();
  }

  protected initials(name: string): string {
    return name
      .split(' ')
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? '')
      .join('');
  }

  protected view(row: FormerEmployeeRow): void {
    this.historyOnly.set(false);
    this.api.detail(row.id).subscribe({
      next: (detail) => this.detail.set(detail),
      error: () => this.snack.open('Could not open the former employee.', 'OK', { duration: 4000 }),
    });
  }

  protected openProfile(row: FormerEmployeeRow): void {
    void this.router.navigate(['/hr/employees', row.id]);
  }

  protected showHistory(row: FormerEmployeeRow): void {
    this.historyOnly.set(true);
    this.api.detail(row.id).subscribe({
      next: (detail) => this.detail.set(detail),
      error: () => this.snack.open('Could not load exit history.', 'OK', { duration: 4000 }),
    });
  }

  protected selectedRows(): FormerEmployeeRow[] {
    const ids = new Set(this.selectedIds());
    return this.rows().filter((row) => ids.has(row.id));
  }

  protected allSelected(): boolean {
    return this.rows().length > 0 && this.rows().every((row) => this.selectedIds().includes(row.id));
  }

  protected someSelected(): boolean {
    return this.selectedIds().length > 0 && !this.allSelected();
  }

  protected toggleAll(checked: boolean): void {
    this.selectedIds.set(checked ? this.rows().map((row) => row.id) : []);
  }

  protected toggleRow(id: number, checked: boolean): void {
    const next = new Set(this.selectedIds());
    if (checked) next.add(id);
    else next.delete(id);
    this.selectedIds.set([...next]);
  }

  protected canInitiate(row: FormerEmployeeRow): boolean {
    return row.rehireEligible && !row.rehireRequestId;
  }

  protected eligibleSelectedCount(): number {
    return this.selectedRows().filter((item) => this.canInitiate(item)).length;
  }

  protected viewRehireRequest(row: FormerEmployeeRow): void {
    void this.router.navigate(['/hr/employees/rehire-requests'], { queryParams: { search: row.employeeCode } });
  }

  protected startRehire(row?: FormerEmployeeRow): void {
    if (row) {
      if (row.rehireRequestId) {
        this.viewRehireRequest(row);
        return;
      }
      this.openRehire([row]);
      return;
    }
    if (this.selectedIds().length) {
      const selected = this.selectedRows();
      const eligible = selected.filter((item) => this.canInitiate(item));
      const skipped = selected.length - eligible.length;
      if (!eligible.length) {
        this.snack.open('Selected employees are not eligible for rehire.', 'OK', { duration: 4000 });
        return;
      }
      if (skipped) {
        this.snack.open(
          `${skipped} selected employee${skipped === 1 ? ' is' : 's are'} not eligible for rehire and will be excluded.`,
          'OK',
          { duration: 4500 },
        );
      }
      this.openRehire(eligible);
      return;
    }
    const target = this.rows().find((item) => this.canInitiate(item)) ?? null;
    if (!target) {
      this.snack.open('Select a rehire-eligible former employee.', 'OK', { duration: 4000 });
      return;
    }
    this.openRehire([target]);
  }

  private openRehire(rows: FormerEmployeeRow[]): void {
    const blocked = rows.find((item) => !this.canInitiate(item));
    if (blocked) {
      this.snack.open(
        blocked.rehireRequestId ? 'This employee already has an active rehire request.' : 'This employee is not eligible for rehire.',
        'OK',
        { duration: 4000 },
      );
      return;
    }
    this.joiningDate = '';
    this.managerId = null;
    this.annualCtc = null;
    this.monthlyGross = null;
    if (rows.length === 1) {
      const target = rows[0];
      this.bulkRehire.set([]);
      this.rehireFor.set(target);
      this.rehireDepartmentId = target.departmentId;
      this.rehireDesignationId = target.designationId;
      this.loadHod(target.departmentId);
      return;
    }
    this.rehireFor.set(null);
    this.bulkRehire.set(rows);
  }

  protected submitRehire(): void {
    const bulk = this.bulkRehire();
    const employee = this.rehireFor();
    const targets = bulk.length ? bulk : employee ? [employee] : [];
    if (!targets.length || !this.joiningDate || !this.annualCtc || !this.monthlyGross) {
      this.snack.open('Enter joining date and salary.', 'OK', { duration: 4000 });
      return;
    }
    if (!bulk.length && (!this.rehireDepartmentId || !this.rehireDesignationId || !this.managerId)) {
      this.snack.open('Enter joining date, department, designation, reporting manager, and salary.', 'OK', { duration: 4000 });
      return;
    }
    if (!bulk.length && !this.departmentHod()?.hodEmployeeId) {
      this.snack.open('The selected department has no HOD assigned.', 'OK', { duration: 4000 });
      return;
    }
    const missingRole = bulk.find((row) => !row.departmentId || !row.designationId);
    if (missingRole) {
      this.snack.open('Each selected employee needs a department and designation before rehire.', 'OK', { duration: 4000 });
      return;
    }
    this.saving.set(true);
    forkJoin(
      targets.map((row) =>
        this.api.initiate(row.id, {
          proposedJoiningDate: this.joiningDate,
          departmentId: bulk.length ? (row.departmentId as number) : (this.rehireDepartmentId as number),
          designationId: bulk.length ? (row.designationId as number) : (this.rehireDesignationId as number),
          reportingManagerId: this.managerId,
          annualCtc: this.annualCtc as number,
          monthlyGross: this.monthlyGross as number,
        }),
      ),
    ).subscribe({
      next: () => {
        this.saving.set(false);
        this.rehireFor.set(null);
        this.bulkRehire.set([]);
        this.snack.open(
          targets.length === 1
            ? 'Rehire request submitted for department HOD approval.'
            : `${targets.length} rehire requests submitted for department HOD approval.`,
          'OK',
          { duration: 4000 },
        );
        void this.router.navigate(['/hr/employees/rehire-requests']);
      },
      error: (error: { error?: { detail?: string } }) => {
        this.saving.set(false);
        this.snack.open(error.error?.detail || 'Could not submit the rehire request.', 'OK', { duration: 5000 });
      },
    });
  }

  protected download(row: FormerEmployeeRow): void {
    if (!this.canManage) {
      this.snack.open('You are not authorised to download employee details.', 'OK', { duration: 4000 });
      return;
    }
    this.api.download(row.id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `${row.employeeCode}-details.csv`;
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.snack.open('Could not download employee details.', 'OK', { duration: 4000 }),
    });
  }

  protected exportRows(rows = this.rows(), fileName = 'former-employees.csv'): void {
    const header = 'Employee ID,Employee Name,Department,Designation,Date of Joining,Last Working Date,Exit Reason,Rehire Eligibility,Rehire Status';
    const lines = rows.map((row) =>
      [
        row.employeeCode,
        row.fullName,
        row.department ?? '',
        row.designation ?? '',
        row.dateOfJoining ?? '',
        row.lastWorkingDate ?? '',
        row.exitReason ?? '',
        row.rehireEligible ? 'Yes' : 'No',
        row.rehireStatus,
      ].join(','),
    );
    this.saveBlob(new Blob([[header, ...lines].join('\n')], { type: 'text/csv' }), fileName);
  }

  protected exportSelected(): void {
    const rows = this.selectedRows();
    if (!rows.length) {
      this.snack.open('Select at least one former employee.', 'OK', { duration: 4000 });
      return;
    }
    this.exportRows(rows, 'former-employees-selected.csv');
  }

  protected downloadSelected(): void {
    if (!this.canManage) {
      this.snack.open('You are not authorised to download employee details.', 'OK', { duration: 4000 });
      return;
    }
    const rows = this.selectedRows();
    if (!rows.length) {
      this.snack.open('Select at least one former employee.', 'OK', { duration: 4000 });
      return;
    }
    forkJoin(rows.map((row) => this.api.download(row.id))).subscribe({
      next: async (blobs) => {
        const parts = await Promise.all(blobs.map((blob) => blob.text()));
        const combined = parts
          .map((text, index) => (index === 0 ? text.trim() : text.trim().split('\n').slice(1).join('\n')))
          .filter(Boolean)
          .join('\n');
        this.saveBlob(new Blob([combined], { type: 'text/csv' }), 'former-employees-details.csv');
      },
      error: () => this.snack.open('Could not download employee details.', 'OK', { duration: 4000 }),
    });
  }

  private saveBlob(blob: Blob, fileName: string): void {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    link.click();
    URL.revokeObjectURL(url);
  }

  protected closePanel(): void {
    this.detail.set(null);
    this.rehireFor.set(null);
    this.bulkRehire.set([]);
  }

  private load(): void {
    this.loading.set(true);
    this.api
      .list({
        page: this.page(),
        pageSize: this.pageSize(),
        sort: this.sort(),
        search: this.search().trim() || undefined,
        exitReason: this.exitReason(),
        departmentId: this.departmentId(),
        exitYear: this.exitYear(),
      })
      .subscribe({
        next: (page) => {
          this.rows.set(page.items);
          this.selectedIds.set([]);
          this.total.set(page.total);
          this.counts.set(page.counts);
          this.departments.set(page.departments);
          this.exitYears.set(page.exitYears);
          this.loading.set(false);
        },
        error: () => {
          this.loading.set(false);
          this.snack.open('Could not load former employees.', 'OK', { duration: 4000 });
        },
      });
  }
}
