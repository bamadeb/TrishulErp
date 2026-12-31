import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { AuthStore } from '@trishul/core-auth';
import { PerformanceApi } from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { PerformanceConfirmationDialog } from './performance.ui';

const STATUS_MAP: Record<string, StatusSeverity> = {
  Confirmed: 'success',
  'Pending Confirmation': 'warn',
  'Revision Requested': 'danger',
};

interface Row {
  [key: string]: unknown;
}

/** ESS — signed-in employee goals from GET /hr/performance/mine. */
@Component({
  selector: 'trishul-my-goals-page',
  imports: [
    FormsModule,
    MatButton,
    MatFormField,
    MatInput,
    MatLabel,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './my-goals.page.html',
  styleUrl: './my-goals.page.scss',
})
export class MyGoalsPage implements OnInit {
  private readonly api = inject(PerformanceApi);
  private readonly auth = inject(AuthStore);
  private readonly dialog = inject(MatDialog);

  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly error = signal('');
  protected readonly message = signal('');
  protected readonly board = signal<Row | null>(null);
  protected readonly kras = signal<Row[]>([]);
  protected revisionComments = '';
  protected readonly statusMap = STATUS_MAP;

  ngOnInit(): void {
    this.reload();
  }

  protected employeeId(): number | null {
    return this.auth.user()?.employeeId ?? null;
  }

  protected goals(): Row[] {
    return ((this.board()?.['goals'] as Row[]) || []);
  }

  protected kpis(goal: Row): Row[] {
    return ((goal['kpis'] as Row[]) || []);
  }

  protected kraKpis(kra: Row): Row[] {
    return ((kra['kpis'] as Row[]) || []);
  }

  protected kraKpas(kra: Row): Row[] {
    return ((kra['kpas'] as Row[]) || []);
  }

  protected status(): string {
    return String(this.board()?.['goalStatus'] || '');
  }

  protected canConfirm(): boolean {
    return this.board()?.['canConfirm'] === true;
  }

  protected dateText(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    return match ? `${match[3]}/${match[2]}/${match[1]}` : '—';
  }

  protected subtitle(): string {
    const board = this.board();
    if (!board?.['cycleName']) return 'Review the goals published for your appraisal cycle.';
    return `${board['employeeCode'] || ''} · ${board['employeeName'] || ''} · ${board['cycleName']}`;
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.get('/mine').subscribe({
      next: (data) => {
        const sessionId = this.employeeId();
        const payloadId = Number(data['employeeId'] || 0);
        if (sessionId && payloadId && payloadId !== sessionId) {
          this.board.set(null);
          this.error.set('You can view only your own goals.');
          this.loading.set(false);
          return;
        }
        this.board.set(data);
        this.loading.set(false);
        this.api.get('/kras/mine').subscribe({
          next: (assigned) => this.kras.set((assigned['items'] as Row[]) || []),
          error: () => this.kras.set([]),
        });
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(err?.error?.detail || 'Your goals could not be loaded.');
      },
    });
  }

  protected confirm(accept: boolean): void {
    const memberId = Number(this.board()?.['memberId'] || 0);
    if (!memberId || !this.canConfirm()) {
      this.error.set('Goals can be confirmed only after HR publishes them.');
      return;
    }
    if (!accept && !this.revisionComments.trim()) {
      this.error.set('Enter comments before requesting a revision.');
      return;
    }
    PerformanceConfirmationDialog.open(this.dialog, {
      title: accept ? 'Confirm goals' : 'Request revision',
      message: accept
        ? 'Confirm these published goals? After confirmation you can continue to self assessment.'
        : 'Send these goals back to HR for revision?',
      confirmText: accept ? 'Confirm Goal' : 'Request Revision',
    }).subscribe((confirmed) => {
      if (!confirmed) return;
      this.busy.set(true);
      this.error.set('');
      this.api.post(`/employees/${memberId}/confirm`, {
        accept,
        comments: this.revisionComments.trim(),
      }).subscribe({
        next: () => {
          this.busy.set(false);
          this.message.set(accept ? 'Goals confirmed.' : 'Revision requested.');
          this.revisionComments = '';
          this.reload();
        },
        error: (err) => {
          this.busy.set(false);
          this.error.set(err?.error?.detail || 'The goals were not confirmed.');
        },
      });
    });
  }
}
