import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import { EMPTY, catchError, finalize } from 'rxjs';
import {
  ApiClient,
  LagFigures,
  ProblemCall,
  ServiceManagerView,
  getServiceManager,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';

type Problem = ProblemCall['problems'][number];

/** Which calls the problem list shows: everything, or one branch / engineer / problem picked on the page. */
interface ListFilter {
  branchId: number | null;
  engineerId: number | null;
  problem: Problem | 'Machine down' | null;
  label: string;
}

interface Tile {
  label: string;
  value: string;
  hint: string;
  tone: 'bad' | 'warn' | 'ok' | 'plain';
  problem?: Problem | 'Machine down';
}

const NO_FILTER: ListFilter = { branchId: null, engineerId: null, problem: null, label: '' };
const PROBLEM_TONE: Record<Problem, string> = {
  'SLA breached': 'bad',
  'Not assigned': 'warn',
  'Visit overdue': 'warn',
  'Not progressing': 'plain',
};

/**
 * Service manager view (client points 11 and 13): where service is lagging, by branch and by engineer, worst
 * first. The calls follow the user's call visibility and the selected branch and brand, so the service head,
 * a branch manager and a team lead each see their own part. Picking a branch, engineer or figure lists the
 * calls behind it.
 */
@Component({
  selector: 'trishul-service-manager-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatIconButton,
    MatIcon,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatProgressBar,
    MatTooltip,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './service-manager.page.html',
  styleUrls: ['./machine-list.page.scss', './service-manager.page.scss'],
})
export class ServiceManagerPage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);

  protected readonly months = lastMonths(6);
  protected readonly month = signal(this.months[0].value);
  protected readonly data = signal<ServiceManagerView | null>(null);
  protected readonly loading = signal(false);
  protected readonly failed = signal(false);
  protected readonly filter = signal<ListFilter>(NO_FILTER);
  protected readonly problemTone = PROBLEM_TONE;

  protected readonly tiles = computed((): Tile[] => {
    const t = this.data()?.totals;
    if (!t) return [];
    return [
      { label: 'Open calls', value: String(t.openCalls), hint: 'Calls not yet completed or closed.', tone: 'plain' },
      {
        label: 'Calls with a problem',
        value: String(t.problemCalls),
        hint: 'Open calls with at least one of the problems below.',
        tone: t.problemCalls ? 'bad' : 'ok',
      },
      tile('SLA breached', t.slaBreached, 'Open calls past their SLA due time.', 'bad'),
      tile('Not assigned', t.notAssigned, 'No engineer some hours after logging.', 'warn'),
      tile('Visit overdue', t.visitOverdue, 'Planned visit day passed, visit not started.', 'warn'),
      tile('Not progressing', t.notProgressing, 'No status change or edit for a while.', 'warn'),
      tile('Machine down', t.machineDown, 'Open calls with the machine not working.', 'bad'),
    ];
  });

  protected readonly monthTiles = computed((): Tile[] => {
    const t = this.data()?.totals;
    if (!t) return [];
    return [
      { label: 'Completed', value: String(t.completed), hint: 'Calls completed or closed in the month.', tone: 'plain' },
      {
        label: 'Within SLA',
        value: t.slaMetPercent == null ? '—' : `${t.slaMetPercent}%`,
        hint: `${t.completedInSla} of ${t.completedWithSla} calls with an SLA due time were finished by it.`,
        tone: slaTone(t),
      },
      {
        label: 'Average time to complete',
        value: t.averageCloseHours == null ? '—' : hoursText(t.averageCloseHours),
        hint: 'From logging to completion.',
        tone: 'plain',
      },
      { label: 'Reopened', value: String(t.reopened), hint: 'Calls reopened in the month.', tone: t.reopened ? 'warn' : 'ok' },
    ];
  });

  protected readonly problems = computed((): ProblemCall[] => {
    const all = this.data()?.problems ?? [];
    const f = this.filter();
    return all.filter(
      (p) =>
        (f.branchId == null || p.branchId === f.branchId) &&
        (f.engineerId == null || p.engineerId === f.engineerId) &&
        (f.problem == null ||
          (f.problem === 'Machine down' ? p.isMachineDown : p.problems.includes(f.problem))),
    );
  });

  constructor() {
    // Load now, and again when the user switches branch or brand.
    effect(() => {
      this.auth.branchId();
      this.auth.principalId();
      untracked(() => this.load());
    });
  }

  protected load(): void {
    this.loading.set(true);
    this.failed.set(false);
    this.api
      .call(getServiceManager, { month: this.month() })
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          this.failed.set(true);
          return EMPTY;
        }),
      )
      .subscribe((view) => {
        this.data.set(view);
        this.filter.set(NO_FILTER);
      });
  }

  protected setMonth(value: string): void {
    this.month.set(value);
    this.load();
  }

  protected pickTile(tile: Tile): void {
    if (!tile.problem) return;
    this.toggle({ ...NO_FILTER, problem: tile.problem, label: tile.label });
  }

  protected pickBranch(branchId: number, name: string): void {
    this.toggle({ ...NO_FILTER, branchId, label: name });
  }

  protected pickEngineer(engineerId: number, name: string): void {
    this.toggle({ ...NO_FILTER, engineerId, label: name });
  }

  protected clearFilter(): void {
    this.filter.set(NO_FILTER);
  }

  protected isPicked(kind: 'branch' | 'engineer', id: number): boolean {
    const f = this.filter();
    return kind === 'branch' ? f.branchId === id : f.engineerId === id;
  }

  protected slaText(figures: LagFigures): string {
    return figures.slaMetPercent == null ? '—' : `${figures.slaMetPercent}%`;
  }

  protected slaClass(figures: LagFigures): string {
    return slaTone(figures);
  }

  protected hours(value: number | null): string {
    return value == null ? '—' : hoursText(value);
  }

  private toggle(next: ListFilter): void {
    const current = this.filter();
    const same =
      current.branchId === next.branchId &&
      current.engineerId === next.engineerId &&
      current.problem === next.problem;
    this.filter.set(same ? NO_FILTER : next);
  }
}

function tile(label: Problem | 'Machine down', count: number, hint: string, tone: 'bad' | 'warn'): Tile {
  return { label, value: String(count), hint, tone: count ? tone : 'ok', problem: label };
}

function slaTone(figures: LagFigures): 'bad' | 'warn' | 'ok' | 'plain' {
  const pct = figures.slaMetPercent;
  if (pct == null) return 'plain';
  if (pct >= 90) return 'ok';
  return pct >= 75 ? 'warn' : 'bad';
}

function hoursText(hours: number): string {
  return hours >= 48 ? `${Math.round((hours / 24) * 10) / 10} days` : `${Math.round(hours * 10) / 10} h`;
}

/** This month and the ones before it, newest first, as YYYY-MM with a readable label. */
function lastMonths(count: number): { value: string; label: string }[] {
  const now = new Date();
  return Array.from({ length: count }, (_, i) => {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
    const value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
    return { value, label: d.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }) };
  });
}
