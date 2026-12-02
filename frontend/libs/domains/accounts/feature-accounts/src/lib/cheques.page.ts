import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ACC_CHEQUE_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  ChequeDetail,
  ChequeListItem,
  ListCheques$Params,
  getCostCentreOptions,
  listBankAccounts,
  listCheques,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import {
  Subject,
  debounceTime,
  distinctUntilChanged,
  finalize,
  forkJoin,
} from 'rxjs';
import { CHEQUE_STATUS, ChequeDialog } from './cheque.dialog';
import { inr } from './ledger.shared';
import { PdcDialog } from './pdc.dialog';

type Query = Omit<ListCheques$Params, 'companyId'>;

/** Accounts › Cheques: every cheque received or issued, post-dated ones due to bank, and their status. */
@Component({
  selector: 'trishul-cheques-page',
  imports: [
    DatePipe,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatPaginator,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    tr.row {
      cursor: pointer;
    }
    tr.row:hover td {
      background: var(--mat-sys-surface-container-low);
    }
    .no {
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }
    .due {
      color: var(--mat-sys-error);
      font-weight: 500;
    }
    input[type='date'] {
      min-width: 9rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Cheques"
      subtitle="Cheques received and issued, post-dated cheques to bank, deposits, clearing and bounces"
    >
      @if (canManage && ctx.companyId()) {
        <button mat-flat-button [disabled]="opening()" (click)="create()">
          <mat-icon>add</mat-icon>Post-dated cheque
        </button>
      }
    </trishul-page-header>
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
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Direction</mat-label>
        <mat-select
          [value]="query().direction ?? null"
          (valueChange)="update({ direction: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          <mat-option value="Received">Received</mat-option>
          <mat-option value="Issued">Issued</mat-option>
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Status</mat-label>
        <mat-select
          [value]="query().status ?? null"
          (valueChange)="update({ status: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          @for (s of statuses; track s) {
            <mat-option [value]="s">{{ s }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Cheque date from</mat-label>
        <input
          matInput
          type="date"
          [value]="query().dateFrom"
          (change)="update({ dateFrom: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          type="date"
          [value]="query().dateTo"
          (change)="update({ dateTo: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-checkbox
        [checked]="!!query().dueOnly"
        (change)="update({ dueOnly: $event.checked })"
        >PDCs due to bank</mat-checkbox
      >
      <mat-form-field
        class="search"
        appearance="outline"
        subscriptSizing="dynamic"
      >
        <mat-icon matPrefix>search</mat-icon>
        <input
          matInput
          type="search"
          placeholder="Cheque no, party, bank, document"
          aria-label="Search cheques"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
    </div>
    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table class="plain wide">
          <thead>
            <tr>
              <th>Cheque date</th>
              <th>Cheque</th>
              <th>Party</th>
              <th>Our account</th>
              <th>Document</th>
              <th class="num">Amount</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            @for (c of rows(); track c.id) {
              <tr
                class="row"
                tabindex="0"
                (click)="open(c.id)"
                (keydown.enter)="open(c.id)"
              >
                <td class="nowrap" [class.due]="c.isDue">
                  {{ c.chequeDate | date: 'dd MMM yyyy' }}
                  @if (c.isDue) {
                    <div>due</div>
                  }
                </td>
                <td class="no">
                  {{ c.chequeNo }}
                  <div class="muted">
                    {{ c.direction }}{{ c.bankName ? ' · ' + c.bankName : '' }}
                  </div>
                </td>
                <td>
                  {{ c.party ?? '' }}
                  <div class="muted">{{ c.branchName ?? '' }}</div>
                </td>
                <td>{{ c.account ?? '' }}</td>
                <td class="no">{{ c.sourceNo ?? '' }}</td>
                <td class="num">{{ money(c.amount) }}</td>
                <td>
                  <trishul-status-badge
                    [status]="c.status"
                    [severities]="severity"
                  />
                  <div class="muted">{{ when(c) }}</div>
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty">
                  {{
                    loading()
                      ? 'Loading…'
                      : 'No cheques. Receipts, payments and vouchers paid by cheque appear here, with post-dated cheques you enter.'
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="total()"
        [pageIndex]="(query().page ?? 1) - 1"
        [pageSize]="query().pageSize"
        [pageSizeOptions]="[50, 100, 200]"
        aria-label="Pages"
        (page)="onPage($event)"
      />
    </div>
  `,
})
export class ChequesPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canManage =
    inject(AuthStore).hasPermission(ACC_CHEQUE_MANAGE);
  protected readonly money = inr;
  protected readonly severity = CHEQUE_STATUS;
  protected readonly statuses = Object.keys(CHEQUE_STATUS);

  protected readonly query = signal<Query>({ page: 1, pageSize: 50 });
  protected readonly rows = signal<ChequeListItem[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);
  protected readonly opening = signal(false);
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
    effect(() => {
      const companyId = this.ctx.companyId();
      const query = this.query();
      untracked(() => this.load(companyId, query));
    });
  }

  protected update(change: Partial<ListCheques$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  protected when(c: ChequeListItem): string {
    const d = c.bounceDate ?? c.clearingDate ?? c.depositDate;
    return d
      ? new Date(d).toLocaleDateString('en-IN', {
          day: '2-digit',
          month: 'short',
        })
      : '';
  }

  protected create(): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.opening.set(true);
    forkJoin({
      options: this.api.call(getCostCentreOptions, { companyId }),
      banks: this.api.call(listBankAccounts, { companyId }),
    })
      .pipe(finalize(() => this.opening.set(false)))
      .subscribe(({ options, banks }) => {
        this.dialog
          .open<PdcDialog, unknown, ChequeDetail>(PdcDialog, {
            data: {
              companyId,
              branches: options.branches,
              banks: banks.filter((b) => b.accountType !== 'Cash'),
            },
          })
          .afterClosed()
          .subscribe((saved) => {
            if (saved) {
              this.snack.open(
                `Cheque ${saved.chequeNo} saved as post-dated.`,
                'OK',
                { duration: 3000 },
              );
              this.update({});
            }
          });
      });
  }

  protected open(chequeId: number): void {
    const ref = this.dialog.open(ChequeDialog, { data: { chequeId } });
    const dialog = ref.componentInstance;
    ref.afterClosed().subscribe(() => {
      if (dialog.changed) {
        this.update({ page: this.query().page });
      }
    });
  }

  private load(companyId: number | null, query: Query): void {
    this.rows.set([]);
    this.total.set(0);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    this.api
      .call(listCheques, { ...query, companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
      });
  }
}
