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
import { MatOptgroup } from '@angular/material/core';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import { AuthStore, BranchGroupsPipe } from '@trishul/core-auth';
import {
  ScheduleApi,
  ScheduleFigures,
  ScheduleQuery,
  ScheduleReport,
} from '@trishul/service-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { EMPTY, Subscription, catchError, finalize } from 'rxjs';

type Source = NonNullable<ScheduleQuery['source']>;

/** Scheduled, completed, pending and overdue services of a period: per branch, engineer, source and month. */
@Component({
  selector: 'trishul-schedule-report-page',
  imports: [
    BranchGroupsPipe,
    DatePipe,
    RouterLink,
    MatButton,
    MatFormField,
    MatIcon,
    MatInput,
    MatLabel,
    MatOptgroup,
    MatOption,
    MatProgressBar,
    MatSelect,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      title="Planned services report"
      subtitle="Services by the date they are due"
    >
      <a mat-button routerLink="/service/planned-services">
        <mat-icon>arrow_back</mat-icon>
        Planned services
      </a>
      <button
        mat-stroked-button
        type="button"
        [disabled]="saving() || !report()"
        (click)="download()"
      >
        <mat-icon>download</mat-icon>
        Excel
      </button>
    </trishul-page-header>

    <div class="filters">
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>From</mat-label>
        <input
          matInput
          type="date"
          [value]="from()"
          (change)="setFrom($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          type="date"
          [value]="to()"
          (change)="setTo($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Branch</mat-label>
        <mat-select [value]="branchId()" (valueChange)="setBranch($event)">
          <mat-option [value]="null">All branches</mat-option>
          @for (group of branches() | branchGroups; track group.label) {
            <mat-optgroup [label]="group.label">
              @for (b of group.branches; track b.id) {
                <mat-option [value]="b.id">{{ b.name }}</mat-option>
              }
            </mat-optgroup>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Source</mat-label>
        <mat-select [value]="source()" (valueChange)="setSource($event)">
          <mat-option [value]="null">Warranty and ASC</mat-option>
          <mat-option value="Warranty">Warranty only</mat-option>
          <mat-option value="ASC">ASC only</mat-option>
        </mat-select>
      </mat-form-field>
    </div>
    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>

    @if (problem(); as text) {
      <p class="message" role="alert">{{ text }}</p>
    }
    @if (report(); as r) {
      <div class="tiles" role="group" aria-label="Totals">
        @for (t of totals(); track t.label) {
          <div class="tile" [class]="t.tone">
            <mat-icon aria-hidden="true">{{ t.icon }}</mat-icon>
            <span class="value">{{ t.value }}</span>
            <span class="label">{{ t.label }}</span>
          </div>
        }
      </div>
      <p class="message">
        {{ r.dueFrom | date: 'dd MMM yyyy' }} to
        {{ r.dueTo | date: 'dd MMM yyyy' }}. Pending: still to come, or a call
        was raised. Completed % leaves out skipped services.
        @if (r.withoutDate) {
          {{ r.withoutDate }} open
          {{ r.withoutDate === 1 ? 'service is' : 'services are' }} due by hours
          only and not counted here.
        }
      </p>
      @for (table of tables(); track table.title) {
        <h2>{{ table.title }}</h2>
        <div class="table-card">
          <div class="table-scroll">
            <table [attr.aria-label]="table.title">
              <thead>
                <tr>
                  <th>{{ table.column }}</th>
                  <th class="num">Scheduled</th>
                  <th class="num">Completed</th>
                  <th class="num">Pending</th>
                  <th class="num">Overdue</th>
                  <th class="num">Skipped</th>
                  <th class="num">Completed %</th>
                </tr>
              </thead>
              <tbody>
                @for (row of table.rows; track $index) {
                  <tr>
                    <td>{{ row.name }}</td>
                    <td class="num">{{ row.scheduled }}</td>
                    <td class="num">{{ row.completed }}</td>
                    <td class="num">{{ row.pending }}</td>
                    <td class="num" [class.late]="row.overdue">
                      {{ row.overdue }}
                    </td>
                    <td class="num">{{ row.skipped }}</td>
                    <td class="num">
                      {{
                        row.completedPercent === null
                          ? '—'
                          : row.completedPercent + '%'
                      }}
                    </td>
                  </tr>
                } @empty {
                  <tr>
                    <td colspan="7" class="empty">
                      No services are planned in this period.
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </div>
      }
    }
  `,
  styleUrls: ['./machine-list.page.scss', './asc-list.page.scss'],
  styles: `
    h2 {
      margin: 1.25rem 0 0.5rem;
      font: var(--mat-sys-title-medium);
    }
    .tile {
      cursor: default;
    }
    .message {
      color: var(--mat-sys-on-surface-variant);
    }
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th,
    td {
      padding: 0.6rem 0.9rem;
      text-align: left;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
    th {
      font: var(--mat-sys-label-medium);
      color: var(--mat-sys-on-surface-variant);
    }
    .num {
      text-align: right;
    }
    .late {
      color: var(--mat-sys-error);
      font-weight: 600;
    }
  `,
})
export class ScheduleReportPage {
  private readonly api = inject(ScheduleApi);
  private readonly auth = inject(AuthStore);

  /** This month until changed. */
  protected readonly from = signal(day(0));
  protected readonly to = signal(day(1));
  protected readonly branchId = signal<number | null>(null);
  protected readonly source = signal<Source | null>(null);
  protected readonly report = signal<ScheduleReport | null>(null);
  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly problem = signal('');
  protected readonly branches = computed(
    () => this.auth.user()?.branches ?? [],
  );
  private request: Subscription | undefined;

  protected readonly totals = computed(() => {
    const t = this.report()?.totals;
    if (!t) return [];
    return [
      { label: 'Scheduled', value: t.scheduled, icon: 'event_note', tone: '' },
      {
        label:
          t.completedPercent === null
            ? 'Completed'
            : `Completed (${t.completedPercent}%)`,
        value: t.completed,
        icon: 'task_alt',
        tone: '',
      },
      {
        label: `Pending (${t.callRaised} with a call)`,
        value: t.pending,
        icon: 'event',
        tone: '',
      },
      {
        label: 'Overdue',
        value: t.overdue,
        icon: 'event_busy',
        tone: t.overdue ? 'danger' : '',
      },
      { label: 'Skipped', value: t.skipped, icon: 'block', tone: '' },
    ];
  });

  protected readonly tables = computed(
    (): { title: string; column: string; rows: ScheduleFigures[] }[] => {
      const r = this.report();
      if (!r) return [];
      return [
        { title: 'By branch', column: 'Branch', rows: r.byBranch },
        { title: 'By engineer', column: 'Engineer', rows: r.byEngineer },
        { title: 'By source', column: 'Source', rows: r.bySource },
        ...(r.byMonth.length > 1
          ? [{ title: 'By month', column: 'Month', rows: r.byMonth }]
          : []),
      ];
    },
  );

  constructor() {
    // Load now, and again when the user switches brand.
    effect(() => {
      this.auth.principalId();
      untracked(() => this.load());
    });
  }

  protected setFrom(value: string): void {
    this.from.set(value);
    this.load();
  }

  protected setTo(value: string): void {
    this.to.set(value);
    this.load();
  }

  protected setBranch(value: number | null): void {
    this.branchId.set(value);
    this.load();
  }

  protected setSource(value: Source | null): void {
    this.source.set(value);
    this.load();
  }

  protected download(): void {
    this.saving.set(true);
    this.api
      .saveExcel({ ...this.filters(), status: 'all' })
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe();
  }

  private filters(): Partial<ScheduleQuery> {
    return {
      dueFrom: this.from(),
      dueTo: this.to(),
      branchId: this.branchId() ?? undefined,
      source: this.source() ?? undefined,
    };
  }

  private load(): void {
    this.request?.unsubscribe();
    if (!this.from() || !this.to() || this.to() < this.from()) {
      this.report.set(null);
      this.problem.set('Choose a From date and a To date that is not earlier.');
      return;
    }
    this.problem.set('');
    this.loading.set(true);
    this.request = this.api
      .report(this.filters())
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          this.report.set(null);
          this.problem.set('Could not load the report. Try again.');
          return EMPTY;
        }),
      )
      .subscribe((report) => this.report.set(report));
  }
}

/** First day of this month (0), or its last day (1), as yyyy-mm-dd. */
function day(end: 0 | 1): string {
  const now = new Date();
  return new Date(
    now.getFullYear(),
    now.getMonth() + end,
    end ? 0 : 1,
  ).toLocaleDateString('en-CA');
}
