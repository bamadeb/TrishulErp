import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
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
  CustomerCreditNoteDetail,
  CustomerCreditNoteListItem,
  ListCustomerCreditNotes$Params,
  getCustomerCreditNote,
  listCustomerCreditNotes,
} from '@trishul/core-api';
import { PageHeader } from '@trishul/shared-ui';
import {
  EMPTY,
  Subject,
  catchError,
  debounceTime,
  distinctUntilChanged,
} from 'rxjs';
import { rupees } from './sales.shared';

/** Customer credit notes, newest first. New ones start from an invoice ("Credit note / return"). */
@Component({
  selector: 'trishul-credit-notes-page',
  imports: [
    DatePipe,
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
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  template: `
    <trishul-page-header
      title="Credit notes"
      subtitle="Sales returns, price adjustments and discounts. To make one, open the invoice and choose Credit note / return"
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
          placeholder="Credit note, invoice or customer"
          aria-label="Search"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Type</mat-label>
        <mat-select
          [value]="query().noteType ?? null"
          (valueChange)="update({ noteType: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          <mat-option value="Sales return">Sales return</mat-option>
          <mat-option value="Price adjustment">Price adjustment</mat-option>
          <mat-option value="Discount">Discount</mat-option>
        </mat-select>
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
              <th>Credit note</th>
              <th>Date</th>
              <th>Type</th>
              <th>Customer</th>
              <th>Invoice</th>
              <th class="num">Total</th>
            </tr>
          </thead>
          <tbody>
            @for (n of rows(); track n.id) {
              <tr>
                <td>
                  <a class="name" [routerLink]="[n.id]">{{ n.creditNoteNo }}</a>
                </td>
                <td class="nowrap">{{ n.noteDate | date: 'dd MMM yyyy' }}</td>
                <td>{{ n.noteType }}</td>
                <td>{{ n.customerName }}</td>
                <td>
                  @if (n.salesInvoiceId) {
                    <a [routerLink]="['/sales/invoices', n.salesInvoiceId]">{{
                      n.invoiceNo
                    }}</a>
                  }
                </td>
                <td class="num">{{ money(n.total) }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">
                  {{ loading() ? 'Loading…' : 'No credit notes match.' }}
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
        [pageSizeOptions]="[20, 50, 100]"
        aria-label="Pages"
        (page)="onPage($event)"
      />
    </div>
  `,
})
export class CreditNotesPage {
  private readonly api = inject(ApiClient);
  protected readonly money = rupees;
  protected readonly query = signal<ListCustomerCreditNotes$Params>({
    page: 1,
    pageSize: 20,
  });
  protected readonly rows = signal<CustomerCreditNoteListItem[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
    queueMicrotask(() => this.load());
  }

  protected update(change: Partial<ListCustomerCreditNotes$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  private load(): void {
    this.loading.set(true);
    this.api.call(listCustomerCreditNotes, this.query()).subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}

/** One credit note: its lines, where returned goods went and the serial numbers that came back. */
@Component({
  selector: 'trishul-credit-note-detail-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatIcon,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  template: `
    @if (note(); as n) {
      <trishul-page-header
        [title]="'Credit note ' + n.creditNoteNo"
        [subtitle]="n.noteType + ' · ' + n.customerName"
      >
        <a mat-stroked-button routerLink="/sales/credit-notes"
          ><mat-icon>arrow_back</mat-icon>Credit notes</a
        >
      </trishul-page-header>
      <section class="card">
        <dl class="facts">
          <div>
            <dt>Date</dt>
            <dd>{{ n.noteDate | date: 'dd MMM yyyy' }}</dd>
          </div>
          <div>
            <dt>Against invoice</dt>
            <dd>
              @if (n.salesInvoiceId) {
                <a [routerLink]="['/sales/invoices', n.salesInvoiceId]">{{
                  n.invoiceNo
                }}</a>
              }
            </dd>
          </div>
          <div>
            <dt>Total</dt>
            <dd>
              {{ money(n.total) }}
              <div class="muted">
                taxable {{ money(n.taxableValue) }} + GST
                {{ money(n.taxAmount) }}
              </div>
            </dd>
          </div>
          <div>
            <dt>Set against the invoice</dt>
            <dd>{{ money(n.adjusted) }}</dd>
          </div>
          @if (n.reason) {
            <div>
              <dt>Reason</dt>
              <dd>{{ n.reason }}</dd>
            </div>
          }
          <div>
            <dt>By</dt>
            <dd>
              {{ n.createdBy ?? '—' }} ·
              {{ n.createdAt | date: 'dd MMM yyyy, HH:mm' }}
            </dd>
          </div>
          @if (n.remarks) {
            <div>
              <dt>Remarks</dt>
              <dd>{{ n.remarks }}</dd>
            </div>
          }
        </dl>
      </section>
      <section class="card">
        <h2>Lines</h2>
        <table class="plain">
          <thead>
            <tr>
              <th>Item</th>
              <th class="num">Qty</th>
              <th class="num">Per unit</th>
              <th class="num">GST</th>
              <th class="num">Total</th>
              @if (n.noteType === 'Sales return') {
                <th>Back into</th>
              }
            </tr>
          </thead>
          <tbody>
            @for (l of n.lines; track l.id) {
              <tr>
                <td>
                  {{ l.itemCode ?? '' }}
                  <div class="muted">{{ l.description }}</div>
                  @if (l.serials.length) {
                    <div class="muted">{{ l.serials.join(', ') }}</div>
                  }
                </td>
                <td class="num">{{ l.quantity | number: '1.0-3' }}</td>
                <td class="num">{{ l.unitPrice | number: '1.2-2' }}</td>
                <td class="num">{{ money(l.taxAmount) }}</td>
                <td class="num">{{ money(l.lineTotal) }}</td>
                @if (n.noteType === 'Sales return') {
                  <td>
                    {{ l.locationName ?? 'Not a stock item'
                    }}{{ l.binCode ? ' · ' + l.binCode : '' }}
                  </td>
                }
              </tr>
            }
          </tbody>
        </table>
      </section>
    } @else {
      <mat-progress-bar mode="indeterminate" />
    }
  `,
})
export class CreditNoteDetailPage {
  private readonly api = inject(ApiClient);
  readonly creditNoteId = input.required<string>();
  protected readonly money = rupees;
  protected readonly note = signal<CustomerCreditNoteDetail | null>(null);

  constructor() {
    effect(() => {
      const id = Number(this.creditNoteId());
      untracked(() =>
        this.api
          .call(getCustomerCreditNote, { creditNoteId: id })
          .pipe(catchError(() => EMPTY))
          .subscribe((n) => this.note.set(n)),
      );
    });
  }
}
