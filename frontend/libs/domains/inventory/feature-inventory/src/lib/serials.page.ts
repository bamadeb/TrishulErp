import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  ApiClient,
  SerialDetail,
  SerialOut,
  getSerial,
  listSerials,
} from '@trishul/core-api';
import { pagedList } from '@trishul/inventory-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { EMPTY, Subject, catchError, debounceTime } from 'rxjs';

type SerialStatus =
  'In stock' | 'Reserved' | 'Issued' | 'Sold' | 'Returned' | 'Scrapped';

/** Every unit of a serialized item: where it is, which GRN batch it came in, and where it went. */
@Component({
  selector: 'trishul-serials-page',
  imports: [
    DatePipe,
    DecimalPipe,
    MatButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatPaginator,
    MatSelect,
    MatOption,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  styles: `
    .bar {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      align-items: center;
      margin-bottom: 0.75rem;
    }
    .bar mat-form-field {
      width: 16rem;
    }
    tr.picked td {
      background: var(--mat-sys-secondary-container);
    }
  `,
  template: `
    <trishul-page-header
      title="Serial numbers"
      subtitle="Each unit of a serialized item: where it is now, its GRN batch, and every move it made"
    />

    <section class="card">
      <div class="bar">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Search</mat-label>
          <input
            matInput
            placeholder="Serial number or item code"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Status</mat-label>
          <mat-select
            [value]="status()"
            (valueChange)="status.set($event); page.set(1)"
          >
            <mat-option [value]="null">All</mat-option>
            @for (s of statuses; track s) {
              <mat-option [value]="s">{{ s }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
      </div>
      <div class="table-wrap">
        <table class="plain">
          <thead>
            <tr>
              <th>Serial number</th>
              <th>Item</th>
              <th>Status</th>
              <th>Where</th>
              <th>Batch</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (s of list.items(); track s.id) {
              <tr [class.picked]="detail()?.id === s.id">
                <td>
                  <strong>{{ s.serialNo }}</strong>
                </td>
                <td>{{ s.itemCode }} · {{ s.itemDescription }}</td>
                <td>{{ s.status }}</td>
                <td>{{ s.locationName ?? '' }}</td>
                <td>
                  {{ s.lotNo ?? '' }}
                  @if (s.grnNo) {
                    <div class="muted">
                      {{ s.grnNo }} · {{ s.grnDate | date: 'dd MMM yyyy' }}
                    </div>
                  }
                </td>
                <td>
                  <button mat-button type="button" (click)="open(s)">
                    History
                  </button>
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">
                  {{ list.loading() ? 'Loading…' : 'No serial numbers found.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="list.total()"
        [pageIndex]="page() - 1"
        [pageSize]="20"
        [hidePageSize]="true"
        (page)="onPage($event)"
      />
    </section>

    @if (detail(); as d) {
      <section class="card">
        <h2>{{ d.serialNo }} · {{ d.itemCode }}</h2>
        <table class="plain">
          <thead>
            <tr>
              <th>When</th>
              <th>Movement</th>
              <th class="num">Qty</th>
              <th>Location</th>
              <th>Document</th>
              <th>By</th>
            </tr>
          </thead>
          <tbody>
            @for (m of d.movements; track $index) {
              <tr>
                <td>{{ m.moveAt | date: 'dd MMM yyyy HH:mm' }}</td>
                <td>{{ m.movement }}</td>
                <td class="num">{{ m.quantity | number: '1.0-3' }}</td>
                <td>
                  {{ m.locationName }}{{ m.binCode ? ' · ' + m.binCode : '' }}
                </td>
                <td>{{ m.reference ?? m.documentType }}</td>
                <td>{{ m.performedBy ?? '' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">No movements recorded.</td>
              </tr>
            }
          </tbody>
        </table>
      </section>
    }
  `,
})
export class SerialsPage {
  private readonly api = inject(ApiClient);
  protected readonly statuses: SerialStatus[] = [
    'In stock',
    'Issued',
    'Sold',
    'Returned',
    'Scrapped',
  ];
  protected readonly status = signal<SerialStatus | null>(null);
  protected readonly searchText = signal<string | null>(null);
  protected readonly page = signal(1);
  protected readonly search$ = new Subject<string>();
  protected readonly detail = signal<SerialDetail | null>(null);
  private readonly query = signal({
    page: 1,
    status: null as SerialStatus | null,
    search: null as string | null,
  });
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listSerials, { ...q, pageSize: 20 }),
  );

  constructor() {
    effect(() => {
      const q = {
        page: this.page(),
        status: this.status(),
        search: this.searchText(),
      };
      untracked(() => this.query.set(q));
    });
    this.search$.pipe(debounceTime(300)).subscribe((text) => {
      this.searchText.set(text.trim() || null);
      this.page.set(1);
    });
  }

  protected open(serial: SerialOut): void {
    this.api
      .call(getSerial, { serialId: serial.id })
      .pipe(catchError(() => EMPTY))
      .subscribe((detail) => this.detail.set(detail));
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
  }
}
