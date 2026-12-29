import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import { TransferApi, TransferLookups, TransferReport } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-transfer-reports-page',
  imports: [DatePipe, FormsModule, RouterLink, MatButton, MatFormField, MatLabel, MatIcon, MatSelect, MatOption, MatInput, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './transfer-reports.page.html',
  styleUrl: './transfer.scss',
})
export class TransferReportsPage {
  private readonly api = inject(TransferApi);
  protected readonly loading = signal(false);
  protected readonly report = signal<TransferReport | null>(null);
  protected readonly lookups = signal<TransferLookups | null>(null);
  protected readonly transferType = signal('');
  protected readonly status = signal('');
  protected readonly departmentId = signal<number | null>(null);
  protected readonly fromDate = signal('');
  protected readonly toDate = signal('');

  constructor() {
    this.api.lookups().subscribe((lookups) => this.lookups.set(lookups));
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.api
      .report({
        transferType: this.transferType(),
        status: this.status(),
        departmentId: this.departmentId(),
        fromDate: this.fromDate(),
        toDate: this.toDate(),
      })
      .subscribe({
        next: (report) => {
          this.report.set(report);
          this.loading.set(false);
        },
        error: () => this.loading.set(false),
      });
  }
}
