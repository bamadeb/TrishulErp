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
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  AccountingPeriodOut,
  ApiClient,
  FiscalYearDetail,
  FiscalYearListItem,
  createFiscalYear,
  getFiscalYear,
  listFiscalYears,
  lockPeriod,
  unlockPeriod,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  ACC_PERIOD_LOCK,
  ACC_SETUP_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  PageHeader,
  StatusBadge,
  StatusSeverity,
  confirmAction,
} from '@trishul/shared-ui';
import { filter, finalize, switchMap } from 'rxjs';

const MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

/** Accounts › Setup › Financial years: each company's years and the months locked against postings. */
@Component({
  selector: 'trishul-fiscal-years-page',
  imports: [
    DatePipe,
    MatButton,
    MatIcon,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .layout {
      display: grid;
      grid-template-columns: minmax(0, 22rem) minmax(0, 1fr);
      gap: 16px;
      align-items: start;
    }
    @media (max-width: 900px) {
      .layout {
        grid-template-columns: minmax(0, 1fr);
      }
    }
    tr.year {
      cursor: pointer;
    }
    tr.year.selected td {
      background: var(--mat-sys-secondary-container);
    }
    .months {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(10.5rem, 1fr));
      gap: 12px;
      padding: 16px;
    }
    .month {
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: 8px;
      padding: 12px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .month.locked {
      background: var(--mat-sys-surface-container-high);
    }
    .month-name {
      font-weight: 600;
    }
    .month button {
      align-self: flex-start;
    }
    .year-head {
      padding: 16px 16px 0;
      display: flex;
      gap: 12px;
      align-items: baseline;
      flex-wrap: wrap;
    }
    .year-head h2 {
      margin: 0;
      font-size: 1.1rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Financial years"
      subtitle="Each company's years and months; a locked month takes no postings dated in it"
    />
    <div class="filters">
      @if ((ctx.companies() ?? []).length > 1) {
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Company</mat-label>
          <mat-select
            [value]="ctx.companyId()"
            (valueChange)="ctx.pick($event)"
          >
            @for (c of ctx.companies(); track c.id) {
              <mat-option [value]="c.id"
                >{{ c.code }} · {{ c.legalName }}</mat-option
              >
            }
          </mat-select>
        </mat-form-field>
      }
      @if (canSetup && ctx.companyId()) {
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>New year starting</mat-label>
          <mat-select [value]="newYear()" (valueChange)="newYear.set($event)">
            @for (y of yearChoices(); track y.start) {
              <mat-option [value]="y.start" [disabled]="y.exists">
                {{ y.label }}{{ y.exists ? ' (added)' : '' }}
              </mat-option>
            }
          </mat-select>
        </mat-form-field>
        <button
          mat-flat-button
          [disabled]="busy() || !canAdd()"
          (click)="add()"
        >
          <mat-icon>add</mat-icon>Add financial year
        </button>
      }
    </div>

    @if (ctx.companies() !== null && !ctx.companyId()) {
      <div class="table-card">
        <p class="empty">No company is available to you for accounting.</p>
      </div>
    } @else {
      <div class="layout">
        <div class="table-card">
          <div class="progress">
            @if (loading()) {
              <mat-progress-bar mode="indeterminate" />
            }
          </div>
          <table class="plain">
            <thead>
              <tr>
                <th>Year</th>
                <th>Months locked</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              @for (y of years(); track y.id) {
                <tr
                  class="year"
                  [class.selected]="y.id === selectedId()"
                  tabindex="0"
                  (click)="selectedId.set(y.id)"
                  (keydown.enter)="selectedId.set(y.id)"
                >
                  <td>
                    <span class="name">{{ y.code }}</span>
                    <div class="muted">
                      {{ y.startDate | date: 'dd MMM yyyy' }} –
                      {{ y.endDate | date: 'dd MMM yyyy' }}
                    </div>
                  </td>
                  <td>{{ y.lockedMonths }} / {{ y.monthCount }}</td>
                  <td>
                    <trishul-status-badge
                      [status]="y.isClosed ? 'Closed' : 'Open'"
                      [severities]="yearStatus"
                    />
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="3" class="empty">
                    {{
                      loading()
                        ? 'Loading…'
                        : 'No financial year yet.' +
                          (canSetup ? ' Add one above.' : '')
                    }}
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>

        <div class="table-card">
          @if (detail(); as year) {
            <div class="year-head">
              <h2>{{ year.code }} · {{ year.companyCode }}</h2>
              <span class="muted"
                >{{ year.lockedMonths }} of {{ year.monthCount }} months
                locked</span
              >
            </div>
            <div class="months">
              @for (p of year.periods; track p.id) {
                <div class="month" [class.locked]="p.isLocked">
                  <span class="month-name">{{ monthName(p) }}</span>
                  <trishul-status-badge
                    [status]="p.isLocked ? 'Locked' : 'Open'"
                    [severities]="monthStatus"
                  />
                  @if (p.isLocked && p.lockedBy) {
                    <span class="muted"
                      >{{ p.lockedBy }} ·
                      {{ p.lockedAt | date: 'dd MMM yyyy' }}</span
                    >
                  }
                  @if (canLock) {
                    @if (p.isLocked) {
                      <button
                        mat-button
                        [disabled]="busy() || year.isClosed"
                        (click)="unlock(year, p)"
                      >
                        <mat-icon>lock_open</mat-icon>Unlock
                      </button>
                    } @else {
                      <button
                        mat-button
                        [disabled]="busy()"
                        (click)="lock(year, p)"
                      >
                        <mat-icon>lock</mat-icon>Lock
                      </button>
                    }
                  }
                </div>
              }
            </div>
          } @else {
            <p class="empty">
              {{
                years().length
                  ? 'Pick a year to see its months.'
                  : 'Months appear here once a year is added.'
              }}
            </p>
          }
        </div>
      </div>
    }
  `,
})
export class FiscalYearsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  private readonly auth = inject(AuthStore);
  protected readonly ctx = inject(AccountsContext);

  protected readonly canSetup = this.auth.hasPermission(ACC_SETUP_MANAGE);
  protected readonly canLock = this.auth.hasPermission(ACC_PERIOD_LOCK);
  protected readonly yearStatus: Record<string, StatusSeverity> = {
    Open: 'success',
    Closed: 'contrast',
  };
  protected readonly monthStatus: Record<string, StatusSeverity> = {
    Open: 'success',
    Locked: 'warn',
  };

  protected readonly years = signal<FiscalYearListItem[]>([]);
  protected readonly detail = signal<FiscalYearDetail | null>(null);
  protected readonly selectedId = signal<number | null>(null);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly newYear = signal<number | null>(null);

  /** Starting years to offer: two back, this one and the next, for the company's start month. */
  protected readonly yearChoices = computed(() => {
    const month = this.ctx.company()?.fiscalYearStartMonth ?? 4;
    const today = new Date();
    const current =
      today.getMonth() + 1 >= month
        ? today.getFullYear()
        : today.getFullYear() - 1;
    const taken = new Set(
      this.years().map((y) => Number(y.startDate.slice(0, 4))),
    );
    return [current - 2, current - 1, current, current + 1].map((start) => ({
      start,
      label: yearLabel(start, month),
      exists: taken.has(start),
    }));
  });

  protected readonly canAdd = computed(() => {
    const pick = this.newYear();
    return (
      pick !== null &&
      !this.yearChoices().some((y) => y.start === pick && y.exists)
    );
  });

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.loadYears(companyId));
    });
    effect(() => {
      const id = this.selectedId();
      untracked(() => this.loadDetail(id));
    });
    // Offer this financial year by default (or the next one once this one exists).
    effect(() => {
      const choices = this.yearChoices();
      if (
        this.newYear() === null ||
        choices.find((y) => y.start === this.newYear())?.exists
      ) {
        const next =
          choices.slice(2).find((y) => !y.exists) ??
          choices.find((y) => !y.exists);
        untracked(() => this.newYear.set(next?.start ?? null));
      }
    });
  }

  protected monthName(p: AccountingPeriodOut): string {
    const [year, month] = p.periodMonth.split('-').map(Number);
    return `${MONTHS[month - 1]} ${year}`;
  }

  protected add(): void {
    const companyId = this.ctx.companyId();
    const startYear = this.newYear();
    if (!companyId || startYear === null) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(createFiscalYear, { body: { companyId, startYear } })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((year) => {
        this.snack.open(`${year.code} added with its 12 months.`, 'OK', {
          duration: 4000,
        });
        this.loadYears(companyId, year.id);
      });
  }

  protected lock(year: FiscalYearDetail, p: AccountingPeriodOut): void {
    confirmAction(this.dialog, {
      title: `Lock ${this.monthName(p)}?`,
      message:
        'Nothing can be posted dated in this month until it is unlocked. Lock a month once its ' +
        'entries are final (for example after the GST return is filed).',
      confirmText: 'Lock month',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(lockPeriod, { yearId: year.id, periodId: p.id })
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe((updated) => this.applied(updated));
  }

  protected unlock(year: FiscalYearDetail, p: AccountingPeriodOut): void {
    confirmAction(this.dialog, {
      title: `Unlock ${this.monthName(p)}?`,
      message:
        'Back-dated entries can be posted in this month again. Unlock only to correct a mistake, ' +
        'and lock it again afterwards.',
      confirmText: 'Unlock month',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(unlockPeriod, { yearId: year.id, periodId: p.id })
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe((updated) => this.applied(updated));
  }

  private applied(updated: FiscalYearDetail): void {
    this.detail.set(updated);
    this.years.update((list) =>
      list.map((y) =>
        y.id === updated.id ? { ...y, lockedMonths: updated.lockedMonths } : y,
      ),
    );
  }

  private loadYears(companyId: number | null, select?: number): void {
    this.years.set([]);
    this.detail.set(null);
    if (!companyId) {
      this.selectedId.set(null);
      return;
    }
    this.loading.set(true);
    this.api
      .call(listFiscalYears, { companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((list) => {
        this.years.set(list);
        const keep = select ?? this.selectedId();
        const next = list.find((y) => y.id === keep)?.id ?? list[0]?.id ?? null;
        if (next === this.selectedId()) {
          this.loadDetail(next);
        } else {
          this.selectedId.set(next);
        }
      });
  }

  private loadDetail(id: number | null): void {
    if (!id) {
      this.detail.set(null);
      return;
    }
    this.api.call(getFiscalYear, { yearId: id }).subscribe((year) => {
      if (this.selectedId() === year.id) {
        this.detail.set(year);
      }
    });
  }
}

function yearLabel(start: number, month: number): string {
  if (month === 1) {
    return `FY${start} (Jan–Dec ${start})`;
  }
  const end = start + 1;
  return `FY${start}-${String(end % 100).padStart(2, '0')} (${MONTHS[month - 1]} ${start} – ${MONTHS[(month + 10) % 12]} ${end})`;
}
