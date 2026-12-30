import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatProgressBar } from '@angular/material/progress-bar';
import { ActivatedRoute } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { PerformanceApi } from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { PerformanceConfirmationDialog } from './performance.ui';

interface Row {
  [key: string]: unknown;
}

const STATUS_MAP: Record<string, StatusSeverity> = {
  Confirmed: 'success',
  Submitted: 'success',
  Draft: 'neutral',
  SELF: 'warn',
};

/** ESS — signed-in employee self assessment from GET /hr/performance/mine/self. */
@Component({
  selector: 'trishul-my-self-page',
  imports: [
    FormsModule,
    MatButton,
    MatFormField,
    MatIcon,
    MatInput,
    MatLabel,
    MatOption,
    MatProgressBar,
    MatSelect,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './my-self.page.html',
  styleUrl: './my-self.page.scss',
})
export class MySelfPage implements OnInit {
  private readonly api = inject(PerformanceApi);
  private readonly auth = inject(AuthStore);
  private readonly dialog = inject(MatDialog);
  private readonly route = inject(ActivatedRoute);

  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly error = signal('');
  protected readonly message = signal('');
  protected readonly board = signal<Row | null>(null);
  protected readonly cycleId = signal<number | ''>('');
  protected readonly statusMap = STATUS_MAP;
  protected goals: Row[] = [];
  protected comments = '';
  protected achievements = '';
  protected challenges = '';

  ngOnInit(): void {
    const cycleId = Number(this.route.snapshot.queryParamMap.get('cycleId') || 0);
    if (cycleId) this.cycleId.set(cycleId);
    this.reload();
  }

  protected cycles(): Row[] {
    return ((this.board()?.['cycles'] as Row[]) || []);
  }

  protected kpis(goal: Row): Row[] {
    return ((goal['kpis'] as Row[]) || []);
  }

  protected canEdit(): boolean {
    return this.board()?.['canEdit'] === true;
  }

  protected status(): string {
    if (this.board()?.['submitted'] === true) return 'Submitted';
    return String(this.board()?.['goalStatus'] || this.board()?.['stage'] || '');
  }

  protected subtitle(): string {
    const board = this.board();
    if (!board?.['cycleName']) return 'Complete the self assessment for your confirmed goals.';
    return `${board['employeeCode'] || ''} · ${board['employeeName'] || ''} · ${board['cycleName']}`;
  }

  protected managerName(): string {
    return String(this.board()?.['reportingManagerName'] || '—');
  }

  protected managerLabel(): string {
    const code = String(this.board()?.['reportingManagerCode'] || '').trim();
    const name = this.managerName();
    return code && name !== '—' ? `${name} · ${code}` : name;
  }

  protected evidenceName(kpi: Row): string {
    const value = String(kpi['evidence'] || '');
    if (value.startsWith('file:') && value.includes('|')) return value.split('|').slice(1).join('|');
    return value;
  }

  protected chooseCycle(cycleId: number | ''): void {
    this.cycleId.set(cycleId);
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    const filters = this.cycleId() ? { cycleId: this.cycleId() } : {};
    this.api.get('/mine/self', filters).subscribe({
      next: (data) => {
        const sessionId = this.auth.user()?.employeeId ?? null;
        const payloadId = Number(data['employeeId'] || 0);
        if (sessionId && payloadId && payloadId !== sessionId) {
          this.board.set(null);
          this.goals = [];
          this.error.set('You can view only your own self assessment.');
          this.loading.set(false);
          return;
        }
        this.board.set(data);
        this.cycleId.set(Number(data['cycleId'] || 0) || '');
        this.goals = ((data['goals'] as Row[]) || []).map((goal) => ({
          ...goal,
          kpis: ((goal['kpis'] as Row[]) || []).map((kpi) => ({ ...kpi })),
        }));
        const review = (data['selfReview'] as Row) || {};
        this.comments = String(review['overallComments'] || review['goalsComment'] || '');
        this.achievements = String(review['achievements'] || '');
        this.challenges = String(review['challenges'] || '');
        if (data['message']) this.message.set(String(data['message']));
        else this.message.set('');
        this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(err?.error?.detail || 'Your self assessment could not be loaded.');
      },
    });
  }

  protected upload(kpi: Row, event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file || !this.canEdit()) return;
    this.busy.set(true);
    this.api.upload(`/mine/kpis/${kpi['id']}/evidence`, file).subscribe({
      next: (data) => {
        kpi['evidence'] = data['evidence'];
        this.busy.set(false);
        this.message.set('Evidence uploaded.');
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(err?.error?.detail || 'The evidence file was not uploaded.');
      },
    });
  }

  protected download(kpi: Row): void {
    this.api.file(`/mine/kpis/${kpi['id']}/evidence`).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = this.evidenceName(kpi) || 'evidence';
        link.click();
        URL.revokeObjectURL(url);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The evidence file could not be downloaded.'),
    });
  }

  protected save(submit: boolean): void {
    if (!this.canEdit()) {
      this.error.set(String(this.board()?.['message'] || 'Self assessment is available only after you confirm your goals.'));
      return;
    }
    const send = () => {
      this.busy.set(true);
      this.error.set('');
      this.api.post('/mine/self', {
        cycleId: this.cycleId() || this.board()?.['cycleId'],
        submit,
        overallComments: this.comments,
        goalsComment: this.comments,
        achievements: this.achievements,
        challenges: this.challenges,
        goals: this.goals.map((goal) => ({
          id: goal['id'],
          actualValue: goal['actualValue'],
          selfRating: goal['selfRating'],
          kpis: this.kpis(goal).map((kpi) => ({
            id: kpi['id'],
            actualValue: kpi['actualValue'],
            selfComment: kpi['selfComment'],
            evidence: kpi['evidence'],
          })),
        })),
      }).subscribe({
        next: () => {
          this.busy.set(false);
          this.message.set(
            submit
              ? `Self assessment submitted to ${this.managerName() === '—' ? 'your reporting manager' : this.managerName()}.`
              : 'Draft saved.',
          );
          this.reload();
        },
        error: (err) => {
          this.busy.set(false);
          this.error.set(err?.error?.detail || 'The self assessment was not saved.');
        },
      });
    };
    if (!submit) {
      send();
      return;
    }
    PerformanceConfirmationDialog.open(this.dialog, {
      title: 'Submit assessment',
      message: `Submit this self assessment to ${this.managerName() === '—' ? 'your reporting manager' : this.managerName()}?`,
      confirmText: 'Submit Assessment',
    }).subscribe((confirmed) => {
      if (confirmed) send();
    });
  }
}
