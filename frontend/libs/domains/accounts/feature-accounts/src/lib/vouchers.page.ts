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
import { MatDialog } from '@angular/material/dialog';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  ACC_VOUCHER_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  ListVouchers$Params,
  VoucherDetail,
  VoucherListItem,
  VoucherTemplateItem,
  getJournalVoucherOptions,
  getVoucherOptions,
  listVoucherTemplates,
  listVouchers,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged, finalize } from 'rxjs';
import { inr, yearToDate } from './ledger.shared';
import { VOUCHER_STATUS, VoucherDialog } from './voucher.dialog';
import { JournalFormDialog } from './journal-form.dialog';
import { VoucherFormDialog } from './voucher-form.dialog';
import { useQuickEntry } from './quick-entry.open';

type Query = Omit<ListVouchers$Params, 'companyId'>;

/** Accounts › Vouchers: payments, receipts, contras and journals not tied to a customer or supplier document. */
@Component({
  selector: 'trishul-vouchers-page',
  imports: [
    DatePipe,
    MatButton,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatIcon,
    MatInput,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    RouterLink,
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
    input[type='date'] {
      min-width: 9rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Vouchers"
      subtitle="Expenses paid, other income received, money moved between bank and cash, and journals"
    >
      @if (canManage && ctx.companyId()) {
        <button
          mat-stroked-button
          [disabled]="opening()"
          [matMenuTriggerFor]="quick"
          (menuOpened)="loadTemplates()"
        >
          <mat-icon>bookmarks</mat-icon>Quick entry
        </button>
        <mat-menu #quick="matMenu">
          @for (t of templates(); track t.id) {
            <button mat-menu-item (click)="useTemplate(t)">
              <mat-icon>{{
                t.voucherType === 'Journal'
                  ? 'swap_horiz'
                  : t.voucherType === 'Contra'
                    ? 'sync_alt'
                    : t.voucherType === 'Receipt'
                      ? 'call_received'
                      : 'call_made'
              }}</mat-icon>
              <span>{{ t.name }}</span>
            </button>
          } @empty {
            <button mat-menu-item disabled>
              {{ templates() ? 'No quick entries yet' : 'Loading…' }}
            </button>
          }
          <a mat-menu-item routerLink="/accounts/quick-entries">
            <mat-icon>settings</mat-icon>Manage quick entries
          </a>
        </mat-menu>
        <button
          mat-stroked-button
          [disabled]="opening()"
          (click)="createJournal()"
        >
          <mat-icon>add</mat-icon>New journal
        </button>
        <button mat-flat-button [disabled]="opening()" (click)="create()">
          <mat-icon>add</mat-icon>New voucher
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
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Type</mat-label>
        <mat-select
          [value]="query().voucherType ?? null"
          (valueChange)="update({ voucherType: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          <mat-option value="Payment">Payment</mat-option>
          <mat-option value="Receipt">Receipt</mat-option>
          <mat-option value="Contra">Contra</mat-option>
          <mat-option value="Journal">Journal</mat-option>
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
      <mat-form-field
        class="search"
        appearance="outline"
        subscriptSizing="dynamic"
      >
        <mat-icon matPrefix>search</mat-icon>
        <input
          matInput
          type="search"
          placeholder="Number, party, reference"
          aria-label="Search vouchers"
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
              <th>Date</th>
              <th>Voucher</th>
              <th>Account</th>
              <th>Party</th>
              <th class="num">Amount</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            @for (v of rows(); track v.id) {
              <tr
                class="row"
                tabindex="0"
                (click)="open(v.id)"
                (keydown.enter)="open(v.id)"
              >
                <td class="nowrap">
                  {{ v.voucherDate | date: 'dd MMM yyyy' }}
                </td>
                <td class="no">
                  {{ v.voucherNo }}
                  <div class="muted">{{ v.voucherType }}</div>
                </td>
                <td>
                  {{ v.account ?? '—' }}
                  @if (v.toAccount) {
                    <div class="muted">→ {{ v.toAccount }}</div>
                  }
                </td>
                <td>
                  {{ v.partyName ?? '' }}
                  <div class="muted">{{ v.enteredBy ?? '' }}</div>
                </td>
                <td class="num">
                  {{ money(v.amount) }}
                  @if (Number(v.tdsAmount)) {
                    <div class="muted">TDS {{ money(v.tdsAmount) }}</div>
                  }
                </td>
                <td>
                  <trishul-status-badge
                    [status]="v.status"
                    [severities]="severity"
                  />
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">
                  {{
                    loading()
                      ? 'Loading…'
                      : 'No vouchers. Vouchers can be entered once the company has an accounting start date.'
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
export class VouchersPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canManage =
    inject(AuthStore).hasPermission(ACC_VOUCHER_MANAGE);
  protected readonly money = inr;
  protected readonly severity = VOUCHER_STATUS;
  protected readonly statuses = Object.keys(VOUCHER_STATUS);
  protected readonly Number = Number;

  private readonly range = yearToDate();
  protected readonly query = signal<Query>({
    dateFrom: this.range.from,
    dateTo: this.range.to,
    page: 1,
    pageSize: 50,
  });
  protected readonly rows = signal<VoucherListItem[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);
  protected readonly opening = signal(false);
  protected readonly search$ = new Subject<string>();
  protected readonly templates = signal<VoucherTemplateItem[] | null>(null);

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

  protected update(change: Partial<ListVouchers$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  protected create(): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.opening.set(true);
    this.api
      .call(getVoucherOptions, { companyId })
      .pipe(finalize(() => this.opening.set(false)))
      .subscribe((options) => {
        this.dialog
          .open<VoucherFormDialog, unknown, VoucherDetail>(VoucherFormDialog, {
            data: { companyId, options },
            maxWidth: '95vw',
          })
          .afterClosed()
          .subscribe((saved) => this.saved(saved));
      });
  }

  private saved(saved: VoucherDetail | undefined): void {
    if (!saved) {
      return;
    }
    this.snack.open(
      saved.status === 'Posted'
        ? `${saved.voucherNo} posted.`
        : `${saved.voucherNo} sent for approval.`,
      'OK',
      { duration: 3000 },
    );
    this.update({});
  }

  protected createJournal(): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.opening.set(true);
    this.api
      .call(getJournalVoucherOptions, { companyId })
      .pipe(finalize(() => this.opening.set(false)))
      .subscribe((options) => {
        this.dialog
          .open<JournalFormDialog, unknown, VoucherDetail>(JournalFormDialog, {
            data: { companyId, options },
            maxWidth: '95vw',
          })
          .afterClosed()
          .subscribe((saved) => this.saved(saved));
      });
  }

  protected loadTemplates(): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.templates.set(null);
    this.api
      .call(listVoucherTemplates, { companyId })
      .subscribe((list) => this.templates.set(list));
  }

  protected useTemplate(t: VoucherTemplateItem): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.opening.set(true);
    useQuickEntry(this.dialog, this.api, companyId, t.id)
      .pipe(finalize(() => this.opening.set(false)))
      .subscribe((saved) => this.saved(saved));
  }

  protected open(voucherId: number): void {
    const ref = this.dialog.open(VoucherDialog, { data: { voucherId } });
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
      .call(listVouchers, { ...query, companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
      });
  }
}
