import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { provideNativeDateAdapter } from '@angular/material/core';
import {
  MatDatepicker,
  MatDatepickerInput,
  MatDatepickerToggle,
} from '@angular/material/datepicker';
import {
  MatFormField,
  MatHint,
  MatLabel,
  MatPrefix,
  MatSuffix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router, RouterLink } from '@angular/router';
import {
  AdjustmentListItem,
  ApiClient,
  ListAdjustments$Params,
  ListTransfers$Params,
  TransferListItem,
  getAdjustmentSettings,
  listAdjustments,
  listTransfers,
  updateAdjustmentSettings,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import {
  EMPTY,
  Observable,
  Subject,
  catchError,
  debounceTime,
  distinctUntilChanged,
  finalize,
} from 'rxjs';
import {
  INV_ADJUSTMENT_APPROVE,
  INV_STOCK_ADJUST,
  INV_TRANSFER_MANAGE,
} from '@trishul/inventory-data-access';
import { InventoryLookups, isoDate } from '@trishul/inventory-data-access';

export type DocumentKind = 'transfer' | 'adjustment';
type Row = TransferListItem | AdjustmentListItem;
/** The list filters; status values depend on the kind (see TEXT). */
type Query = Omit<ListAdjustments$Params, 'status'> & {
  status?: string | null;
};

const TEXT: Record<
  DocumentKind,
  {
    title: string;
    subtitle: string;
    add: string;
    search: string;
    permission: string;
    statuses: { value: string; label: string }[];
  }
> = {
  transfer: {
    title: 'Stock transfers',
    subtitle:
      'To another branch, stock is in transit until received there; batches keep their GRN date',
    add: 'New transfer',
    search: 'Transfer no',
    permission: INV_TRANSFER_MANAGE,
    statuses: [
      { value: 'Dispatched', label: 'In transit' },
      { value: 'Received', label: 'Received' },
      { value: 'Cancelled', label: 'Cancelled' },
    ],
  },
  adjustment: {
    title: 'Stock adjustments',
    subtitle:
      'Increases and decreases with a reason; they move stock once approved',
    add: 'New adjustment',
    search: 'Adjustment no',
    permission: INV_STOCK_ADJUST,
    statuses: [
      { value: 'Pending approval', label: 'Waiting for approval' },
      { value: 'Posted', label: 'Posted' },
      { value: 'Rejected', label: 'Rejected' },
    ],
  },
};

/** Transfer or adjustment history (the route's data.kind), newest first. */
@Component({
  selector: 'trishul-document-list-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatIcon,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatSuffix,
    MatInput,
    MatSelect,
    MatOption,
    MatDatepicker,
    MatDatepickerInput,
    MatDatepickerToggle,
    MatPaginator,
    MatProgressBar,
    MatHint,
    PageHeader,
  ],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  template: `
    <trishul-page-header [title]="text().title" [subtitle]="text().subtitle">
      @if (canAdd()) {
        <a mat-flat-button routerLink="new"
          ><mat-icon>add</mat-icon>{{ text().add }}</a
        >
      }
    </trishul-page-header>

    @if (kind() === 'adjustment' && canApprove()) {
      <section class="card approval-limit">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Approval limit (₹)</mat-label>
          <input
            #limit
            matInput
            type="number"
            min="0"
            [value]="approvalLimit()"
          />
          <mat-hint>0 = every adjustment waits</mat-hint>
        </mat-form-field>
        <button
          mat-stroked-button
          type="button"
          [disabled]="savingLimit()"
          (click)="saveLimit(limit.value)"
        >
          Save limit
        </button>
        <span class="muted"
          >Adjustments worth up to this post at once. Bigger ones wait for
          someone who can approve. Your own adjustments always post at
          once.</span
        >
      </section>
    }

    <div class="filters">
      <mat-form-field
        class="search"
        appearance="outline"
        subscriptSizing="dynamic"
      >
        <mat-icon matPrefix>search</mat-icon>
        <input
          matInput
          type="search"
          [placeholder]="text().search"
          aria-label="Search"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Branch / warehouse</mat-label>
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
          @for (st of text().statuses; track st.value) {
            <mat-option [value]="st.value">{{ st.label }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>From</mat-label>
        <input
          matInput
          [matDatepicker]="fromPicker"
          (dateChange)="
            update({ fromDate: $event.value ? iso($event.value) : null })
          "
        />
        <mat-datepicker-toggle matSuffix [for]="fromPicker" />
        <mat-datepicker #fromPicker />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          [matDatepicker]="toPicker"
          (dateChange)="
            update({ toDate: $event.value ? iso($event.value) : null })
          "
        />
        <mat-datepicker-toggle matSuffix [for]="toPicker" />
        <mat-datepicker #toPicker />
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
          @switch (kind()) {
            @case ('transfer') {
              <thead>
                <tr>
                  <th>Transfer no</th>
                  <th>Date</th>
                  <th>From</th>
                  <th>To</th>
                  <th class="num">Lines</th>
                  <th class="num">Qty</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                @for (t of transfers(); track t.id) {
                  <tr>
                    <td>
                      <a class="name" [routerLink]="[t.id]">{{
                        t.transferNo
                      }}</a>
                    </td>
                    <td class="nowrap">
                      {{ t.transferDate | date: 'dd MMM yyyy' }}
                    </td>
                    <td>
                      {{ t.fromBranchName }}
                      <div class="muted">{{ t.fromLocationName }}</div>
                    </td>
                    <td>
                      {{ t.toBranchName }}
                      <div class="muted">{{ t.toLocationName }}</div>
                    </td>
                    <td class="num">{{ t.lineCount }}</td>
                    <td class="num">{{ t.totalQty | number: '1.0-3' }}</td>
                    <td>
                      <span
                        class="status"
                        [class.pending]="t.status === 'Dispatched'"
                        [class.rejected]="t.status === 'Cancelled'"
                        >{{
                          t.status === 'Dispatched' ? 'In transit' : t.status
                        }}</span
                      >
                    </td>
                  </tr>
                } @empty {
                  <tr>
                    <td colspan="7" class="empty">
                      {{ loading() ? 'Loading…' : 'No transfers match.' }}
                    </td>
                  </tr>
                }
              </tbody>
            }
            @case ('adjustment') {
              <thead>
                <tr>
                  <th>Adjustment no</th>
                  <th>Date</th>
                  <th>Location</th>
                  <th>Reason</th>
                  <th class="num">Added</th>
                  <th class="num">Removed</th>
                  <th>Status</th>
                  <th>Requested by</th>
                  <th>Posted by</th>
                </tr>
              </thead>
              <tbody>
                @for (a of adjustments(); track a.id) {
                  <tr>
                    <td>
                      <a class="name" [routerLink]="[a.id]">{{
                        a.adjustmentNo
                      }}</a>
                    </td>
                    <td class="nowrap">
                      {{ a.adjustmentDate | date: 'dd MMM yyyy' }}
                    </td>
                    <td>
                      {{ a.branchName }}
                      <div class="muted">{{ a.locationName }}</div>
                    </td>
                    <td>{{ a.reason }}</td>
                    <td class="num positive">
                      {{ a.qtyIn | number: '1.0-3' }}
                    </td>
                    <td class="num negative">
                      {{ a.qtyOut | number: '1.0-3' }}
                    </td>
                    <td>
                      <span
                        class="status"
                        [class.pending]="a.status === 'Pending approval'"
                        [class.rejected]="a.status === 'Rejected'"
                        >{{
                          a.status === 'Pending approval'
                            ? 'Waiting for approval'
                            : a.status
                        }}</span
                      >
                    </td>
                    <td>{{ a.requestedBy ?? '—' }}</td>
                    <td>
                      {{ a.postedBy ?? '—' }}
                      <div class="muted">
                        {{ a.postedAt | date: 'dd MMM, HH:mm' }}
                      </div>
                    </td>
                  </tr>
                } @empty {
                  <tr>
                    <td colspan="9" class="empty">
                      {{ loading() ? 'Loading…' : 'No adjustments match.' }}
                    </td>
                  </tr>
                }
              </tbody>
            }
          }
        </table>
      </div>
      <mat-paginator
        [length]="total()"
        [pageIndex]="(query().page ?? 1) - 1"
        [pageSize]="query().pageSize"
        [pageSizeOptions]="[20, 50, 100]"
        aria-label="Pages"
        (page)="onPage($event)"
      />
    </div>
  `,
})
export class DocumentListPage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  private readonly lookups = inject(InventoryLookups);
  protected readonly router = inject(Router);

  /** From the route's data. */
  readonly kind = input.required<DocumentKind>();

  protected readonly text = computed(() => TEXT[this.kind()]);
  protected readonly canAdd = computed(() =>
    this.auth.hasPermission(TEXT[this.kind()].permission),
  );
  protected readonly branches = toSignal(this.lookups.branches(), {
    initialValue: [],
  });
  protected readonly canApprove = computed(() =>
    this.auth.hasPermission(INV_ADJUSTMENT_APPROVE),
  );
  protected readonly approvalLimit = signal<string | number>('');
  protected readonly savingLimit = signal(false);
  protected readonly query = signal<Query>({
    page: 1,
    pageSize: 20,
  });
  protected readonly search$ = new Subject<string>();
  protected readonly iso = isoDate;

  private readonly rows = signal<Row[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);
  protected readonly transfers = computed(
    () => this.rows() as TransferListItem[],
  );
  protected readonly adjustments = computed(
    () => this.rows() as AdjustmentListItem[],
  );

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
    queueMicrotask(() => {
      this.load();
      if (this.kind() === 'adjustment' && this.canApprove()) {
        this.api
          .call(getAdjustmentSettings)
          .pipe(catchError(() => EMPTY))
          .subscribe((s) => this.approvalLimit.set(s.approvalLimit));
      }
    });
  }

  protected saveLimit(value: string): void {
    const limit = Number(value);
    if (!Number.isFinite(limit) || limit < 0 || this.savingLimit()) return;
    this.savingLimit.set(true);
    this.api
      .call(updateAdjustmentSettings, { body: { approvalLimit: limit } })
      .pipe(
        finalize(() => this.savingLimit.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((s) => this.approvalLimit.set(s.approvalLimit));
  }

  protected update(change: Partial<Query>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  private load(): void {
    const q = this.query();
    const request: Observable<{ items: Row[]; total: number }> =
      this.kind() === 'transfer'
        ? this.api.call(listTransfers, q as ListTransfers$Params)
        : this.api.call(listAdjustments, q as ListAdjustments$Params);
    this.loading.set(true);
    request.subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
