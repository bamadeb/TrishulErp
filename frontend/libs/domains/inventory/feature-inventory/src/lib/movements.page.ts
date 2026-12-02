import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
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
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  ListMovements$Params,
  MovementRow,
  listMovementTypes,
  listMovements,
} from '@trishul/core-api';
import { PageHeader } from '@trishul/shared-ui';
import {
  Subject,
  catchError,
  debounceTime,
  distinctUntilChanged,
  of,
} from 'rxjs';
import { InventoryLookups } from '@trishul/inventory-data-access';

/** Where each kind of source document opens. */
const DOCUMENT_LINKS: Record<string, string> = {
  GRN: '/purchases/grns',
  STOCK_TRANSFER: '/inventory/transfers',
  STOCK_TRANSFER_CANCEL: '/inventory/transfers',
  STOCK_ADJUSTMENT: '/inventory/adjustments',
  STOCK_ISSUE: '/inventory/stock-issues',
  STOCK_ISSUE_CANCEL: '/inventory/stock-issues',
  DELIVERY_NOTE: '/sales/deliveries',
  DELIVERY_NOTE_CANCEL: '/sales/deliveries',
  SALES_INVOICE: '/sales/invoices',
  SALES_INVOICE_CANCEL: '/sales/invoices',
  SALES_CREDIT_NOTE: '/sales/credit-notes',
  SUPPLIER_CREDIT_NOTE: '/purchases/credit-notes',
};

/** Every stock movement of every item (the ledger), newest first, with the document behind it. */
@Component({
  selector: 'trishul-movements-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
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
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  template: `
    <trishul-page-header
      title="Movement register"
      subtitle="Every stock movement of every item, newest first, with its batch, cost and document"
    />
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
          placeholder="Item, document no or GRN"
          aria-label="Search"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Movement</mat-label>
        <mat-select
          [value]="query().movementCode ?? null"
          (valueChange)="update({ movementCode: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          @for (t of types(); track t.code) {
            <mat-option [value]="t.code">{{ t.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>In / out</mat-label>
        <mat-select
          [value]="query().direction ?? null"
          (valueChange)="update({ direction: $event })"
        >
          <mat-option [value]="null">Both</mat-option>
          <mat-option value="In">In</mat-option>
          <mat-option value="Out">Out</mat-option>
        </mat-select>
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
        <mat-label>From</mat-label>
        <input
          matInput
          type="date"
          (change)="update({ fromDate: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          type="date"
          (change)="update({ toDate: $any($event.target).value || null })"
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
              <th>When</th>
              <th>Movement</th>
              <th>Item</th>
              <th>Where</th>
              <th>Batch</th>
              <th class="num">Qty</th>
              <th class="num">Value (₹)</th>
              <th>Document</th>
              <th>By</th>
            </tr>
          </thead>
          <tbody>
            @for (m of rows(); track m.id) {
              <tr>
                <td class="nowrap">
                  {{ m.moveAt | date: 'dd MMM yyyy, HH:mm' }}
                </td>
                <td>{{ m.movementName }}</td>
                <td>
                  <a
                    class="name"
                    [routerLink]="['/inventory/items', m.itemId]"
                    >{{ m.itemCode }}</a
                  >
                  <div class="muted">{{ m.itemDescription }}</div>
                </td>
                <td>
                  {{ m.branchName }}
                  <div class="muted">
                    {{ m.locationName }}{{ m.binCode ? ' · ' + m.binCode : '' }}
                  </div>
                </td>
                <td>
                  {{ m.grnNo ?? '—' }}
                  <div class="muted">{{ m.grnDate | date: 'dd MMM yyyy' }}</div>
                </td>
                <td
                  class="num"
                  [class.positive]="+m.quantity > 0"
                  [class.negative]="+m.quantity < 0"
                >
                  {{ +m.quantity > 0 ? '+' : ''
                  }}{{ m.quantity | number: '1.0-3' }}
                </td>
                <td class="num">{{ m.value | number: '1.2-2' }}</td>
                <td>
                  @if (link(m); as to) {
                    <a [routerLink]="to">{{
                      m.reference ?? '#' + m.sourceDocumentId
                    }}</a>
                  } @else {
                    {{ m.reference ?? '—' }}
                  }
                </td>
                <td>{{ m.performedBy ?? '—' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="9" class="empty">
                  {{ loading() ? 'Loading…' : 'No movements match.' }}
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
export class MovementsPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(InventoryLookups);

  protected readonly branches = toSignal(this.lookups.branches(), {
    initialValue: [],
  });
  protected readonly types = toSignal(
    this.api.call(listMovementTypes).pipe(catchError(() => of([]))),
    { initialValue: [] },
  );
  protected readonly query = signal<ListMovements$Params>({
    page: 1,
    pageSize: 50,
  });
  protected readonly rows = signal<MovementRow[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
    queueMicrotask(() => this.load());
  }

  protected update(change: Partial<ListMovements$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  /** The source document's page, when there is one (opening stock and rack moves have none). */
  protected link(m: MovementRow): unknown[] | null {
    const base = DOCUMENT_LINKS[m.sourceDocumentType];
    return base && m.sourceDocumentId ? [base, m.sourceDocumentId] : null;
  }

  private load(): void {
    this.loading.set(true);
    this.api.call(listMovements, this.query()).subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
