import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import {
  TransferApi,
  TransferEmployee,
  TransferLookups,
  TransferType,
  TransferWrite,
} from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-transfer-initiate-page',
  imports: [
    DatePipe,
    FormsModule,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './transfer-initiate.page.html',
  styleUrl: './transfer.scss',
})
export class TransferInitiatePage {
  private readonly api = inject(TransferApi);
  private readonly snack = inject(MatSnackBar);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly lookups = signal<TransferLookups | null>(null);
  protected readonly transferId = signal<number | null>(null);
  protected readonly employeeId = signal<number | null>(null);
  protected readonly transferType = signal<TransferType>('Inter-Department');
  protected readonly toCompanyId = signal<number | null>(null);
  protected readonly toBranchId = signal<number | null>(null);
  protected readonly toDepartmentId = signal<number | null>(null);
  protected readonly toDesignationId = signal<number | null>(null);
  protected readonly toManagerId = signal<number | null>(null);
  protected readonly effectiveDate = signal('');
  protected readonly reason = signal('');
  protected readonly remarks = signal('');

  protected readonly employee = computed(() =>
    this.lookups()?.employees.find((row) => row.id === this.employeeId()) ?? null,
  );

  constructor() {
    this.loading.set(true);
    this.api.lookups().subscribe({
      next: (lookups) => {
        this.lookups.set(lookups);
        const id = Number(this.route.snapshot.queryParamMap.get('transferId'));
        if (id) this.loadDraft(id);
        else this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  protected initials(name: string): string {
    return name.split(' ').filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  }

  protected onEmployee(id: number): void {
    this.employeeId.set(id);
    const employee = this.lookups()?.employees.find((row) => row.id === id);
    if (!employee) return;
    this.toCompanyId.set(employee.companyId);
    this.toBranchId.set(employee.branchId);
    this.toDepartmentId.set(employee.departmentId);
    this.toDesignationId.set(employee.designationId);
    this.toManagerId.set(employee.reportingManagerId);
  }

  protected save(submit: boolean): void {
    const body = this.body(submit);
    if (!body) return;
    this.saving.set(true);
    const request = this.transferId() ? this.api.save(this.transferId()!, body) : this.api.create(body);
    request.subscribe({
      next: (detail) => {
        this.saving.set(false);
        this.snack.open(submit ? 'Transfer submitted for approval.' : 'Draft saved.', 'Close', { duration: 3000 });
        void this.router.navigate(submit ? ['/hr/transfers/requests'] : ['/hr/transfers/initiate'], {
          queryParams: submit ? {} : { transferId: detail.id },
        });
        this.transferId.set(detail.id);
      },
      error: () => this.saving.set(false),
    });
  }

  private loadDraft(id: number): void {
    this.api.get(id).subscribe({
      next: (detail) => {
        this.transferId.set(detail.id);
        this.employeeId.set(detail.employeeId);
        this.transferType.set(detail.transferType);
        this.toCompanyId.set(detail.toCompanyId);
        this.toBranchId.set(detail.toBranchId);
        this.toDepartmentId.set(detail.toDepartmentId);
        this.toDesignationId.set(detail.toDesignationId);
        this.toManagerId.set(detail.toManagerId);
        this.effectiveDate.set(detail.effectiveDate);
        this.reason.set(detail.reason ?? '');
        this.remarks.set(detail.remarks ?? '');
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  private body(submit: boolean): TransferWrite | null {
    if (!this.employeeId() || !this.effectiveDate()) {
      this.snack.open('Select an employee and an effective date.', 'Close', { duration: 3000 });
      return null;
    }
    return {
      employeeId: this.employeeId()!,
      transferType: this.transferType(),
      toCompanyId: this.toCompanyId(),
      toBranchId: this.toBranchId(),
      toDepartmentId: this.toDepartmentId(),
      toDesignationId: this.toDesignationId(),
      toManagerId: this.toManagerId(),
      effectiveDate: this.effectiveDate(),
      reason: this.reason() || null,
      remarks: this.remarks() || null,
      submit,
    };
  }

  protected trackEmployee(_index: number, row: TransferEmployee): number {
    return row.id;
  }
}
