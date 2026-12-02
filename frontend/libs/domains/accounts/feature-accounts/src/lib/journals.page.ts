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
import { AccountsContext } from '@trishul/accounts-data-access';
import {
  ApiClient,
  JournalListItem,
  ListJournals$Params,
  listJournals,
} from '@trishul/core-api';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged, finalize } from 'rxjs';
import { JournalDialog } from './journal.dialog';
import { inr, sourceName, yearToDate } from './ledger.shared';

type JournalType = JournalListItem['journalType'];
const TYPES: JournalType[] = [
  'Sales',
  'Purchase',
  'Receipt',
  'Payment',
  'Stock',
  'Manual',
  'Opening',
  'Contra',
  'Payroll',
];

/** Accounts › Journals: every journal of a company, newest first; open one to see its lines. */
@Component({
  selector: 'trishul-journals-page',
  imports: [
    DatePipe,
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
    input[type='date'] {
      min-width: 9rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Journals"
      subtitle="Every posting to the ledger, newest first; open one to see its lines and its document"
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
          [value]="query().journalType ?? null"
          (valueChange)="update({ journalType: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          @for (t of types; track t) {
            <mat-option [value]="t">{{ t }}</mat-option>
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
          placeholder="Journal no or narration"
          aria-label="Search journals"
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
              <th>Journal</th>
              <th>Source</th>
              <th>Narration</th>
              <th class="num">Amount</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            @for (j of rows(); track j.id) {
              <tr
                class="row"
                tabindex="0"
                (click)="open(j)"
                (keydown.enter)="open(j)"
              >
                <td class="nowrap">
                  {{ j.journalDate | date: 'dd MMM yyyy' }}
                </td>
                <td class="no">
                  {{ j.journalNo }}
                  <div class="muted">{{ j.journalType }}</div>
                </td>
                <td>
                  {{ name(j.sourceDocumentType) }}
                  @if (j.branchName) {
                    <div class="muted">{{ j.branchName }}</div>
                  }
                </td>
                <td>{{ j.narration }}</td>
                <td class="num">{{ money(j.total) }}</td>
                <td>
                  <trishul-status-badge
                    [status]="j.status"
                    [severities]="statusSeverity"
                  />
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">
                  {{
                    loading()
                      ? 'Loading…'
                      : 'No journals. Documents post here once the company has an accounting start date.'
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
export class JournalsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  protected readonly ctx = inject(AccountsContext);
  protected readonly types = TYPES;
  protected readonly money = inr;
  protected readonly name = sourceName;
  protected readonly statusSeverity: Record<string, StatusSeverity> = {
    Posted: 'success',
    Reversed: 'contrast',
    Draft: 'neutral',
  };

  private readonly range = yearToDate();
  protected readonly query = signal<Omit<ListJournals$Params, 'companyId'>>({
    dateFrom: this.range.from,
    dateTo: this.range.to,
    page: 1,
    pageSize: 50,
  });
  protected readonly rows = signal<JournalListItem[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);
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

  protected update(change: Partial<ListJournals$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  protected open(j: JournalListItem): void {
    this.dialog.open(JournalDialog, { data: { journalId: j.id } });
  }

  private load(
    companyId: number | null,
    query: Omit<ListJournals$Params, 'companyId'>,
  ): void {
    this.rows.set([]);
    this.total.set(0);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    this.api
      .call(listJournals, { ...query, companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
      });
  }
}
