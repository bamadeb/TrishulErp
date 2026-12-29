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
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import {
  MatFormField,
  MatLabel,
  MatSuffix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  DataFreshness,
  FeedStatus,
  FreshnessCheck,
  StaleRecord,
  getDataFreshness,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { EMPTY, catchError, finalize } from 'rxjs';

/**
 * Who may open Pending follow-up: the same codes the server uses to decide which sections to run
 * (GET /rpt/data-freshness). Anyone else would only see empty sections.
 */
export const DATA_FRESHNESS_PERMISSIONS = [
  'svc.call.view',
  'svc.call.view.team',
  'svc.call.view.assigned',
  'pre.lead.view',
  'pre.lead.view.team',
  'pre.opportunity.view',
  'pre.opportunity.view.team',
  'pre.activity.view.assigned',
  'pre.activity.view.team',
  'core.alert.rule.view',
  'core.alert.rule.manage',
  'hr.biometric.view',
  'hr.biometric.manage',
  'trk.trip.view.team',
  'trk.trip.adjust',
] as const;

const HEALTH_SEVERITY: Record<string, StatusSeverity> = {
  OK: 'success',
  Late: 'warn',
  Silent: 'danger',
  Never: 'danger',
  Off: 'neutral',
  Unknown: 'neutral',
};

const NOT_ASSIGNED = '__none__';

/**
 * Pending follow-up (/data-freshness): which data is not getting updated, since when, who touched it last and who is
 * responsible. Stale service calls, leads, deals and follow-ups (the rules are listed on the
 * tiles), and data feeds that have gone quiet. Sections follow the user's permissions and the
 * selected branch and brand.
 */
@Component({
  selector: 'trishul-data-freshness-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatSuffix,
    MatIcon,
    MatInput,
    MatOption,
    MatSelect,
    MatProgressBar,
    MatTooltip,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './data-freshness.page.html',
  styleUrl: './data-freshness.page.scss',
})
export class DataFreshnessPage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);

  protected readonly data = signal<DataFreshness | null>(null);
  protected readonly loading = signal(false);
  protected readonly failed = signal(false);
  protected readonly healthSeverity = HEALTH_SEVERITY;
  protected readonly notAssigned = NOT_ASSIGNED;

  // Filters on the stale-record list.
  protected readonly check = signal<string>('');
  protected readonly responsible = signal<string>('');
  protected readonly onlyUnowned = signal(false);
  protected readonly search = signal('');

  protected readonly subtitle = computed(() => {
    const branch = this.auth.currentBranch()?.name;
    const about =
      'Work nobody has updated for too long, and who should act on it';
    return branch ? `${about} · ${branch}` : about;
  });

  protected readonly empty = computed(() => {
    const d = this.data();
    return !!d && !d.service && !d.presales && !d.feeds;
  });

  protected readonly groups = computed(() => [
    { title: 'Service', icon: 'build', checks: this.checksOf('Service') },
    {
      title: 'Pre-sales',
      icon: 'trending_up',
      checks: this.checksOf('Pre-sales'),
    },
  ]);

  private readonly checkLabels = computed(
    () => new Map((this.data()?.checks ?? []).map((c) => [c.code, c.label])),
  );

  /** People responsible for at least one stale record, most records first. */
  protected readonly people = computed(() => {
    const counts = new Map<string, number>();
    for (const r of this.data()?.records ?? []) {
      const key = r.responsibleName ?? NOT_ASSIGNED;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return [...counts.entries()]
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  });

  protected readonly records = computed(() => {
    const check = this.check();
    const responsible = this.responsible();
    const unowned = this.onlyUnowned();
    const term = this.search().trim().toLowerCase();
    return (this.data()?.records ?? []).filter((r) => {
      if (check && r.check !== check) return false;
      if (unowned && r.responsibleName) return false;
      if (responsible === NOT_ASSIGNED && r.responsibleName) return false;
      if (
        responsible &&
        responsible !== NOT_ASSIGNED &&
        r.responsibleName !== responsible
      ) {
        return false;
      }
      if (!term) return true;
      return [
        r.recordNo,
        r.subject,
        r.responsibleName,
        r.lastUpdatedBy,
        r.status,
      ].some((v) => v?.toLowerCase().includes(term));
    });
  });

  protected readonly feedProblems = computed(
    () =>
      (this.data()?.feeds ?? []).filter(
        (f) => f.health !== 'OK' && f.health !== 'Off',
      ).length,
  );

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
      .call(getDataFreshness)
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          this.failed.set(true);
          return EMPTY;
        }),
      )
      .subscribe((data) => this.data.set(data));
  }

  /** A tile narrows the list to its check; clicking it again shows every check. */
  protected toggleCheck(code: string): void {
    this.check.update((current) => (current === code ? '' : code));
  }

  protected clearFilters(): void {
    this.check.set('');
    this.responsible.set('');
    this.onlyUnowned.set(false);
    this.search.set('');
  }

  protected checkLabel(code: string): string {
    return this.checkLabels().get(code) ?? code;
  }

  protected idle(hours: number): string {
    if (hours < 48) return `${hours} h`;
    return `${Math.floor(hours / 24)} d`;
  }

  /** Idle a week or more is flagged amber, a month or more red. */
  protected idleTone(record: StaleRecord): string {
    if (record.idleHours >= 24 * 30) return 'danger';
    if (record.idleHours >= 24 * 7) return 'warn';
    return '';
  }

  protected link(record: StaleRecord): unknown[] {
    switch (record.recordType) {
      case 'Service call':
        return ['/service/calls', record.recordId];
      case 'Lead':
        return ['/presales/leads', record.recordId];
      case 'Deal':
        return ['/presales/opportunities', record.recordId];
      default:
        return ['/presales/activities'];
    }
  }

  protected feedIcon(feed: FeedStatus): string {
    switch (feed.source) {
      case 'Jobs service':
        return 'schedule';
      case 'Biometric device':
        return 'fingerprint';
      default:
        return 'gps_fixed';
    }
  }

  private checksOf(module: string): FreshnessCheck[] {
    return (this.data()?.checks ?? []).filter((c) => c.module === module);
  }
}
