import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  ACC_SETUP_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  AccountingStatus,
  ApiClient,
  getAccountingStatus,
  startAccounting,
  stopAccounting,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { filter, finalize, switchMap } from 'rxjs';

const ICONS: Record<string, string> = {
  ok: 'check_circle',
  warning: 'warning',
  missing: 'cancel',
};

/** Accounts › Go live: the checklist and the date from which a company's documents post to the ledger. */
@Component({
  selector: 'trishul-go-live-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatHint,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .banner {
      display: flex;
      gap: 12px;
      align-items: center;
      padding: 16px;
      border-radius: 8px;
      margin-bottom: 16px;
    }
    .banner.on {
      background: var(--mat-sys-tertiary-container);
      color: var(--mat-sys-on-tertiary-container);
    }
    .banner.off {
      background: var(--mat-sys-surface-container-high);
    }
    .checks {
      list-style: none;
      margin: 0;
      padding: 8px 16px;
    }
    .checks li {
      display: grid;
      grid-template-columns: 28px 14rem 1fr auto;
      gap: 8px;
      align-items: center;
      padding: 10px 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
    .checks li:last-child {
      border-bottom: none;
    }
    @media (max-width: 700px) {
      .checks li {
        grid-template-columns: 28px 1fr;
      }
    }
    .ok mat-icon {
      color: var(--mat-sys-tertiary);
    }
    .warning mat-icon {
      color: #b26a00;
    }
    .missing mat-icon {
      color: var(--mat-sys-error);
    }
    .start {
      display: flex;
      gap: 12px;
      align-items: flex-start;
      flex-wrap: wrap;
      padding: 16px;
    }
    h2 {
      font-size: 1.05rem;
      margin: 24px 0 8px;
    }
  `,
  template: `
    <trishul-page-header
      title="Go live"
      subtitle="From the start date, the company's invoices, receipts, payments and stock movements post to the ledger"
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
    </div>
    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>

    @if (status(); as st) {
      @if (st.accountingStartDate) {
        <div class="banner on">
          <mat-icon>play_circle</mat-icon>
          <span>
            <strong>{{ st.companyCode }} posts to the ledger</strong> from
            {{ st.accountingStartDate | date: 'dd MMM yyyy' }} ·
            {{ st.journalCount }} journal(s) so far.
            @if (st.journalCount) {
              The start date is now fixed.
            }
          </span>
        </div>
      } @else {
        <div class="banner off">
          <mat-icon>pause_circle</mat-icon>
          <span>
            <strong
              >{{ st.companyCode }} does not post to the ledger yet.</strong
            >
            Its documents work as before; nothing reaches the accounts until a
            start date is set.
          </span>
        </div>
      }

      <h2>Checklist for {{ st.startDateChecked | date: 'dd MMM yyyy' }}</h2>
      <div class="table-card">
        <ul class="checks">
          @for (c of st.checks; track c.code) {
            <li [class]="c.status">
              <mat-icon>{{ icon(c.status) }}</mat-icon>
              <strong>{{ c.label }}</strong>
              <span [class.muted]="c.status === 'ok'">{{ c.detail }}</span>
              @if (c.fixRoute) {
                <a mat-button [routerLink]="c.fixRoute">Set up</a>
              } @else {
                <span></span>
              }
            </li>
          }
        </ul>
      </div>

      @if (canSetup && !st.journalCount) {
        <h2>
          {{
            st.accountingStartDate
              ? 'Change the start date'
              : 'Start accounting'
          }}
        </h2>
        <div class="table-card">
          <div class="start">
            <mat-form-field appearance="outline">
              <mat-label>Start date</mat-label>
              <input
                matInput
                type="date"
                [min]="today"
                [value]="startDate()"
                (change)="pick($any($event.target).value)"
              />
              <mat-hint>Today or later; the 1st of a month is easiest</mat-hint>
            </mat-form-field>
            <button
              mat-flat-button
              [disabled]="busy() || !st.canStart || !startDate()"
              (click)="start(st)"
            >
              <mat-icon>play_arrow</mat-icon>
              {{
                st.accountingStartDate
                  ? 'Change start date'
                  : 'Start accounting'
              }}
            </button>
            @if (st.accountingStartDate) {
              <button mat-stroked-button [disabled]="busy()" (click)="stop(st)">
                <mat-icon>stop</mat-icon>Stop (clear the date)
              </button>
            }
          </div>
          @if (!st.canStart) {
            <p class="muted" style="padding: 0 16px 16px">
              Everything marked with a red cross must be set up first.
            </p>
          }
        </div>
      }
    }
  `,
})
export class GoLivePage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canSetup =
    inject(AuthStore).hasPermission(ACC_SETUP_MANAGE);
  protected readonly today = new Date().toLocaleDateString('en-CA');

  protected readonly status = signal<AccountingStatus | null>(null);
  protected readonly startDate = signal(firstOfNextMonth());
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  protected icon(status: string): string {
    return ICONS[status] ?? 'help';
  }

  protected pick(value: string): void {
    this.startDate.set(value);
    this.load(this.ctx.companyId());
  }

  protected start(st: AccountingStatus): void {
    const startDate = this.startDate();
    const warnings = st.checks
      .filter((c) => c.status === 'warning')
      .map((c) => c.label);
    confirmAction(this.dialog, {
      title: `Start accounting for ${st.companyCode}?`,
      message:
        `From ${startDate}, every invoice, receipt, payment, credit note and stock movement of ` +
        `${st.companyCode} posts to the ledger. Once something has posted, the date can't be changed.` +
        (warnings.length
          ? ` Still open (not blocking): ${warnings.join(', ')}.`
          : ''),
      confirmText: 'Start accounting',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(startAccounting, {
              companyId: st.companyId,
              body: { startDate },
            })
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe((updated) => {
        this.status.set(updated);
        this.snack.open(
          `${st.companyCode} posts to the ledger from ${startDate}.`,
          'OK',
          { duration: 5000 },
        );
      });
  }

  protected stop(st: AccountingStatus): void {
    confirmAction(this.dialog, {
      title: `Stop accounting for ${st.companyCode}?`,
      message:
        'The start date is cleared; documents stop posting. Allowed only while nothing has posted.',
      confirmText: 'Stop',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(stopAccounting, { companyId: st.companyId })
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe((updated) => this.status.set(updated));
  }

  private load(companyId: number | null): void {
    if (!companyId) {
      this.status.set(null);
      return;
    }
    this.loading.set(true);
    this.api
      .call(getAccountingStatus, {
        companyId,
        startDate: this.startDate() || null,
      })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((st) => {
        this.status.set(st);
        if (st.accountingStartDate && !this.startDate()) {
          this.startDate.set(st.accountingStartDate);
        }
      });
  }
}

function firstOfNextMonth(): string {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth() + 1, 1).toLocaleDateString(
    'en-CA',
  );
}
