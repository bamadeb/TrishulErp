import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import { ApiClient, listStockIssues } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  INV_STOCK_ISSUE,
  InventoryLookups,
  locationLabel,
  pagedList,
} from '@trishul/inventory-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { Subject, debounceTime } from 'rxjs';

type IssueStatus = 'Issued' | 'Dispatched' | 'Delivered' | 'Cancelled';
type IssueType = 'Service' | 'Internal' | 'Sample';

/** Parts issued to engineers, service calls and internal use. */
@Component({
  selector: 'trishul-stock-issues-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatIcon,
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
      width: 14rem;
    }
    .status.Issued {
      color: var(--mat-sys-primary);
      font-weight: 500;
    }
    .status.Dispatched {
      color: var(--mat-sys-tertiary);
      font-weight: 500;
    }
    .status.Cancelled {
      color: var(--mat-sys-on-surface-variant);
    }
  `,
  template: `
    <trishul-page-header
      title="Stock issues"
      subtitle="Parts issued to engineers and service calls, their dispatch and delivery to site"
    >
      @if (canIssue) {
        <a mat-flat-button routerLink="new"
          ><mat-icon>outbox</mat-icon>Issue parts</a
        >
      }
    </trishul-page-header>

    <section class="card">
      <div class="bar">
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
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Type</mat-label>
          <mat-select
            [value]="issueType()"
            (valueChange)="issueType.set($event); page.set(1)"
          >
            <mat-option [value]="null">All</mat-option>
            @for (t of types; track t) {
              <mat-option [value]="t">{{ t }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Location</mat-label>
          <mat-select
            [value]="locationId()"
            (valueChange)="locationId.set($event); page.set(1)"
          >
            <mat-option [value]="null">All</mat-option>
            @for (l of locations(); track l.id) {
              <mat-option [value]="l.id">{{ label(l) }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Search</mat-label>
          <input
            matInput
            placeholder="Issue no, call no or customer"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
      </div>
      <div class="table-wrap">
        <table class="plain">
          <thead>
            <tr>
              <th>Issue</th>
              <th>Date</th>
              <th>Type</th>
              <th>From</th>
              <th>Call</th>
              <th>Issued to</th>
              <th class="num">Lines</th>
              <th class="num">Qty</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            @for (i of list.items(); track i.id) {
              <tr>
                <td>
                  <a [routerLink]="[i.id]">{{ i.issueNo }}</a>
                </td>
                <td>{{ i.issueDate | date: 'dd MMM yyyy' }}</td>
                <td>{{ i.issueType }}</td>
                <td>{{ i.branchName }} · {{ i.fromLocationName }}</td>
                <td>
                  {{ i.callNo }}
                  <div class="muted">{{ i.customerName }}</div>
                </td>
                <td>{{ i.issuedToName }}</td>
                <td class="num">{{ i.lineCount }}</td>
                <td class="num">{{ i.totalQty | number: '1.0-3' }}</td>
                <td>
                  <span class="status" [class]="i.status">{{ i.status }}</span>
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="9" class="empty">
                  {{ list.loading() ? 'Loading…' : 'No stock issues.' }}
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
  `,
})
export class StockIssuesPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(InventoryLookups);
  protected readonly canIssue =
    inject(AuthStore).hasPermission(INV_STOCK_ISSUE);
  protected readonly label = locationLabel;
  protected readonly statuses: IssueStatus[] = [
    'Issued',
    'Dispatched',
    'Delivered',
    'Cancelled',
  ];
  protected readonly types: IssueType[] = ['Service', 'Internal', 'Sample'];
  protected readonly locations = toSignal(this.lookups.locations(), {
    initialValue: [],
  });

  protected readonly status = signal<IssueStatus | null>(null);
  protected readonly issueType = signal<IssueType | null>(null);
  protected readonly locationId = signal<number | null>(null);
  protected readonly searchText = signal<string | null>(null);
  protected readonly page = signal(1);
  protected readonly search$ = new Subject<string>();
  private readonly query = signal({
    page: 1,
    status: null as IssueStatus | null,
    issueType: null as IssueType | null,
    locationId: null as number | null,
    search: null as string | null,
  });
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listStockIssues, { ...q, pageSize: 20 }),
  );

  constructor() {
    effect(() => {
      const q = {
        page: this.page(),
        status: this.status(),
        issueType: this.issueType(),
        locationId: this.locationId(),
        search: this.searchText(),
      };
      untracked(() => this.query.set(q));
    });
    this.search$.pipe(debounceTime(300)).subscribe((text) => {
      this.searchText.set(text.trim() || null);
      this.page.set(1);
    });
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
  }
}
