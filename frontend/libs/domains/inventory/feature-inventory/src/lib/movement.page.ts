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
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  ApiClient,
  ClassificationResult,
  MovementClassOut,
  createMovementClassification,
  listMovementAnalysis,
  listMovementClasses,
  updateMovementClass,
  withRowVersion,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { INV_ITEM_MANAGE, pagedList } from '@trishul/inventory-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { EMPTY, Subject, catchError, debounceTime, finalize, of } from 'rxjs';

/** Fast / slow / non-moving items, by sales and issues in the last 12 months. */
@Component({
  selector: 'trishul-movement-page',
  imports: [
    DatePipe,
    DecimalPipe,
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
    .classes {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr));
      gap: 1rem;
    }
    .klass {
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      padding: 0.9rem 1rem;
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      background: var(--mat-sys-surface-container-low);
    }
    .total {
      display: flex;
      align-items: baseline;
      gap: 0.4rem;
    }
    .count {
      font: var(--mat-sys-headline-medium);
      font-weight: 600;
    }
    /* The threshold (or the rule's text) sits at the foot of every card. */
    .rule {
      display: flex;
      align-items: center;
      min-height: 3.5rem;
      margin-top: auto;
    }
    .rule mat-form-field {
      width: 100%;
    }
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
    .F {
      color: var(--mat-sys-primary);
      font-weight: 500;
    }
    .N {
      color: var(--mat-sys-error);
      font-weight: 500;
    }
  `,
  template: `
    <trishul-page-header
      title="Movement analysis"
      subtitle="Fast, slow and non-moving items, by how often they were sold or issued in the last 12 months"
    >
      @if (canManage) {
        <button
          mat-flat-button
          type="button"
          [disabled]="busy()"
          (click)="classify()"
        >
          <mat-icon>autorenew</mat-icon>Recalculate classes
        </button>
      }
    </trishul-page-header>

    <section class="card">
      <div class="classes">
        @for (c of classes(); track c.id) {
          <div class="klass">
            <div [class]="c.code">{{ c.code }} · {{ c.name }}</div>
            <div class="total">
              <span class="count">{{ c.itemCount }}</span>
              <span class="muted">{{
                c.itemCount === 1 ? 'item' : 'items'
              }}</span>
            </div>
            <div class="rule">
              @if (canManage && c.code !== 'N') {
                <mat-form-field appearance="outline" subscriptSizing="dynamic">
                  <mat-label>Min issues / year</mat-label>
                  <input
                    matInput
                    type="number"
                    min="0"
                    [value]="c.minIssuesPerYear"
                    (change)="saveThreshold(c, $any($event.target).value)"
                  />
                </mat-form-field>
              } @else {
                <div class="muted">{{ c.criteria }}</div>
              }
            </div>
          </div>
        }
      </div>
      @if (result(); as r) {
        <p class="muted">
          {{ r.items }} items classified
          {{ r.classifiedAt | date: 'dd MMM yyyy HH:mm' }}.
        </p>
      }
    </section>

    <section class="card">
      <div class="bar">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Class</mat-label>
          <mat-select
            [value]="classCode()"
            (valueChange)="classCode.set($event); page.set(1)"
          >
            <mat-option [value]="null">All</mat-option>
            @for (c of classes(); track c.id) {
              <mat-option [value]="c.code">{{ c.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Search</mat-label>
          <input
            matInput
            placeholder="Item code or description"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
      </div>
      <div class="table-wrap">
        <table class="plain">
          <thead>
            <tr>
              <th>Item</th>
              <th>Category</th>
              <th>Class</th>
              <th class="num">Sales + issues (12 m)</th>
              <th class="num">Qty out (12 m)</th>
              <th>Last out</th>
              <th class="num">On hand</th>
              <th class="num">Stock value (₹)</th>
            </tr>
          </thead>
          <tbody>
            @for (r of list.items(); track r.itemId) {
              <tr>
                <td>
                  <strong>{{ r.itemCode }}</strong>
                  <div class="muted">{{ r.itemDescription }}</div>
                </td>
                <td>{{ r.categoryName ?? '' }}</td>
                <td>
                  <span [class]="r.classCode ?? ''">{{
                    r.className ?? 'Not classified'
                  }}</span>
                </td>
                <td class="num">{{ r.issueCount }}</td>
                <td class="num">
                  {{ r.qtyOut | number: '1.0-3' }} {{ r.uomCode }}
                </td>
                <td>{{ r.lastOutAt | date: 'dd MMM yyyy' }}</td>
                <td class="num">{{ r.qtyOnHand | number: '1.0-3' }}</td>
                <td class="num">{{ r.stockValue | number: '1.2-2' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="8" class="empty">
                  {{ list.loading() ? 'Loading…' : 'No items.' }}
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
export class MovementPage {
  private readonly api = inject(ApiClient);
  protected readonly canManage =
    inject(AuthStore).hasPermission(INV_ITEM_MANAGE);
  protected readonly classes = signal<MovementClassOut[]>([]);
  protected readonly result = signal<ClassificationResult | null>(null);
  protected readonly busy = signal(false);
  protected readonly classCode = signal<string | null>(null);
  protected readonly searchText = signal<string | null>(null);
  protected readonly page = signal(1);
  protected readonly search$ = new Subject<string>();
  private readonly query = signal({
    page: 1,
    classCode: null as string | null,
    search: null as string | null,
  });
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listMovementAnalysis, { ...q, pageSize: 20 }),
  );

  constructor() {
    this.loadClasses();
    effect(() => {
      const q = {
        page: this.page(),
        classCode: this.classCode(),
        search: this.searchText(),
      };
      untracked(() => this.query.set(q));
    });
    this.search$.pipe(debounceTime(300)).subscribe((text) => {
      this.searchText.set(text.trim() || null);
      this.page.set(1);
    });
  }

  protected classify(): void {
    this.busy.set(true);
    this.api
      .call(createMovementClassification, { body: {} })
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((result) => {
        this.result.set(result);
        this.loadClasses();
        this.list.reload();
      });
  }

  protected saveThreshold(klass: MovementClassOut, value: string): void {
    const minimum = Number(value);
    if (!Number.isInteger(minimum) || minimum === klass.minIssuesPerYear)
      return;
    this.api
      .call(
        updateMovementClass,
        { classId: klass.id, body: { minIssuesPerYear: minimum } },
        withRowVersion(klass.rowVersion),
      )
      .pipe(catchError(() => EMPTY))
      .subscribe(() => this.loadClasses());
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
  }

  private loadClasses(): void {
    this.api
      .call(listMovementClasses)
      .pipe(catchError(() => of([] as MovementClassOut[])))
      .subscribe((classes) => this.classes.set(classes));
  }
}
