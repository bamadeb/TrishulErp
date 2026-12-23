import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import { TransferApi, TransferDashboard } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-transfer-dashboard-page',
  imports: [RouterLink, MatButton, MatFormField, MatLabel, MatSelect, MatOption, MatIcon, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './transfer-dashboard.page.html',
  styleUrl: './transfer.scss',
})
export class TransferDashboardPage {
  private readonly api = inject(TransferApi);
  protected readonly loading = signal(false);
  protected readonly data = signal<TransferDashboard | null>(null);
  protected readonly year = signal('');

  constructor() {
    this.load();
  }

  protected load(year?: string): void {
    this.loading.set(true);
    this.api.dashboard(year || undefined).subscribe({
      next: (data) => {
        this.data.set(data);
        this.year.set(data.financialYear);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  protected maxTrend(): number {
    return Math.max(1, ...(this.data()?.trend.map((row) => row.requests) ?? [1]));
  }

  protected typeTotal(): number {
    return Math.max(1, this.data()?.byType.reduce((sum, row) => sum + row.count, 0) ?? 1);
  }

  protected percent(count: number, total: number): number {
    return Math.round((count / Math.max(1, total)) * 100);
  }
}
