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
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ACC_CASH_RECONCILE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  BankAccountItem,
  CashCountItem,
  ListCashCounts$Params,
  listBankAccounts,
  listCashCounts,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { finalize } from 'rxjs';
import {
  CASH_STATUS,
  CashCountDialog,
  CashCountDialogData,
} from './cash-count.dialog';
import { inr } from './ledger.shared';

type Query = Omit<ListCashCounts$Params, 'companyId'>;

/** Accounts › Cash counts: each branch's daily cash count against the books, and differences to approve. */
@Component({
  selector: 'trishul-cash-counts-page',
  imports: [
    DatePipe,
    MatButton,
    MatFormField,
    MatLabel,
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
    .short {
      color: var(--mat-sys-error);
      font-weight: 500;
    }
    .excess {
      color: var(--mat-sys-tertiary);
      font-weight: 500;
    }
    input[type='date'] {
      min-width: 9rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Cash counts"
      subtitle="Each branch's daily cash count against the books; differences need a reason and someone else's approval"
    >
      @if (canCount && ctx.companyId()) {
        <button
          mat-flat-button
          [disabled]="!cashAccounts().length"
          (click)="create()"
        >
          <mat-icon>add</mat-icon>Count cash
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
        <mat-label>Branch</mat-label>
        <mat-select
          [value]="query().branchId ?? null"
          (valueChange)="update({ branchId: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          @for (b of branches(); track b.id) {
            <mat-option [value]="b.id">{{ b.name }}</mat-option>
          }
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
        <mat-label>From</mat-label>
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
    </div>
    @if (ctx.companyId() && loadedAccounts() && !cashAccounts().length) {
      <p class="muted">
        No branch of this company has a cash account yet. Add one in Accounts ›
        Bank & cash accounts.
      </p>
    }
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
              <th>Day</th>
              <th>Branch</th>
              <th class="num">Books</th>
              <th class="num">Counted</th>
              <th class="num">Difference</th>
              <th>Status</th>
              <th>Counted by</th>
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
                <td class="nowrap">{{ c.reconDate | date: 'dd MMM yyyy' }}</td>
                <td>{{ c.branchName }}</td>
                <td class="num">{{ money(c.expectedAmount) }}</td>
                <td class="num">{{ money(c.countedAmount) }}</td>
                <td
                  class="num"
                  [class.short]="+c.differenceAmount < 0"
                  [class.excess]="+c.differenceAmount > 0"
                >
                  {{ money(c.differenceAmount, true) }}
                </td>
                <td>
                  <trishul-status-badge
                    [status]="c.status"
                    [severities]="severity"
                  />
                  @if (c.approvedBy) {
                    <div class="muted">by {{ c.approvedBy }}</div>
                  }
                </td>
                <td>{{ c.countedBy ?? '' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty">
                  {{
                    loading()
                      ? 'Loading…'
                      : 'No cash counts. Count each branch’s cash at the end of the day.'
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
export class CashCountsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canCount =
    inject(AuthStore).hasPermission(ACC_CASH_RECONCILE);
  protected readonly money = inr;
  protected readonly severity = CASH_STATUS;
  protected readonly statuses = [
    'Mismatch',
    'Escalated',
    'Matched',
    'Approved',
  ];

  protected readonly query = signal<Query>({ page: 1, pageSize: 50 });
  protected readonly rows = signal<CashCountItem[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);
  protected readonly cashAccounts = signal<BankAccountItem[]>([]);
  protected readonly loadedAccounts = signal(false);
  protected readonly branches = computed(() =>
    this.cashAccounts()
      .filter((a) => a.branchId)
      .map((a) => ({ id: a.branchId as number, name: a.branchName ?? '' })),
  );

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      const query = this.query();
      untracked(() => this.load(companyId, query));
    });
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.loadAccounts(companyId));
    });
  }

  protected update(change: Partial<ListCashCounts$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  protected create(): void {
    this.openDialog({ cashAccounts: this.cashAccounts() });
  }

  protected open(countId: number): void {
    this.openDialog({ countId });
  }

  private openDialog(data: CashCountDialogData): void {
    const ref = this.dialog.open(CashCountDialog, { data });
    const dialog = ref.componentInstance;
    ref.afterClosed().subscribe(() => {
      if (dialog.changed) {
        if (!data.countId) {
          this.snack.open('Cash count saved.', 'OK', { duration: 3000 });
        }
        this.update({ page: this.query().page });
      }
    });
  }

  private loadAccounts(companyId: number | null): void {
    this.cashAccounts.set([]);
    this.loadedAccounts.set(false);
    if (!companyId) {
      return;
    }
    this.api.call(listBankAccounts, { companyId }).subscribe((accounts) => {
      this.cashAccounts.set(
        accounts.filter((a) => a.accountType === 'Cash' && a.branchId),
      );
      this.loadedAccounts.set(true);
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
      .call(listCashCounts, { ...query, companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
      });
  }
}
