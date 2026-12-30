import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { MatButton } from '@angular/material/button';
import { MatProgressBar } from '@angular/material/progress-bar';
import { AuthStore } from '@trishul/core-auth';
import { PerformanceApi } from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';

interface Row {
  [key: string]: unknown;
}

const STATUS_MAP: Record<string, StatusSeverity> = {
  Confirmed: 'success',
  Submitted: 'success',
  'Pending Confirmation': 'warn',
  Draft: 'neutral',
  SELF: 'warn',
  MANAGER: 'warn',
  CLOSED: 'success',
};

/** ESS — signed-in employee appraisal history from GET /hr/performance/mine/history. */
@Component({
  selector: 'trishul-my-history-page',
  imports: [MatButton, MatProgressBar, PageHeader, RouterLink, StatusBadge],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './my-history.page.html',
  styleUrl: './my-history.page.scss',
})
export class MyHistoryPage implements OnInit {
  private readonly api = inject(PerformanceApi);
  private readonly auth = inject(AuthStore);

  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly rows = signal<Row[]>([]);
  protected readonly statusMap = STATUS_MAP;

  ngOnInit(): void {
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.get('/mine/history').subscribe({
      next: (data) => {
        const sessionId = this.auth.user()?.employeeId ?? null;
        const payloadId = Number(data['employeeId'] || 0);
        if (sessionId && payloadId && payloadId !== sessionId) {
          this.rows.set([]);
          this.error.set('You can view only your own performance history.');
          this.loading.set(false);
          return;
        }
        this.rows.set((data['items'] as Row[]) || []);
        this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(err?.error?.detail || 'Your performance history could not be loaded.');
      },
    });
  }

  protected dateText(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    return match ? `${match[3]}/${match[2]}/${match[1]}` : '—';
  }
}
