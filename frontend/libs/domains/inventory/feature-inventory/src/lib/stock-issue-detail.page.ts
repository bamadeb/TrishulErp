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
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  IssueSite,
  IssueDetail,
  cancelStockIssue,
  deliverStockIssue,
  dispatchStockIssue,
  getIssueContext,
  getStockIssue,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { INV_STOCK_ISSUE } from '@trishul/inventory-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

type Mode = 'Engineer carry' | 'Hand delivery' | 'Courier' | 'Transport';

/** One stock issue: its parts and serial numbers, then dispatch, delivery to site or cancellation. */
@Component({
  selector: 'trishul-stock-issue-detail-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  styles: `
    dl {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr));
      gap: 0.5rem 1.5rem;
      margin: 0;
    }
    dt {
      font-size: 0.8rem;
      color: var(--mat-sys-on-surface-variant);
    }
    dd {
      margin: 0;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr));
      gap: 0.75rem;
      align-items: start;
    }
    .serials {
      font-size: 0.85rem;
      color: var(--mat-sys-on-surface-variant);
    }
  `,
  template: `
    @if (issue(); as i) {
      <trishul-page-header
        [title]="'Stock issue ' + i.issueNo"
        [subtitle]="i.issueType + ' · ' + i.status"
      >
        <a mat-button routerLink="..">Back to issues</a>
      </trishul-page-header>

      <section class="card">
        <dl>
          <div>
            <dt>Date</dt>
            <dd>{{ i.issueDate | date: 'dd MMM yyyy' }}</dd>
          </div>
          <div>
            <dt>From</dt>
            <dd>{{ i.branchName }} · {{ i.fromLocationName }}</dd>
          </div>
          <div>
            <dt>Service call</dt>
            <dd>{{ i.callNo ?? '—' }} {{ i.customerName ?? '' }}</dd>
          </div>
          <div>
            <dt>Issued to</dt>
            <dd>{{ i.issuedToName ?? '—' }}</dd>
          </div>
          <div>
            <dt>Value</dt>
            <dd>₹ {{ i.totalValue | number: '1.2-2' }}</dd>
          </div>
          <div>
            <dt>Dispatch</dt>
            <dd>
              @if (i.dispatchedAt) {
                {{ i.dispatchMode }} {{ i.courierName ?? '' }}
                {{ i.docketNo ? '· ' + i.docketNo : '' }} ·
                {{ i.dispatchedAt | date: 'dd MMM yyyy HH:mm' }}
              } @else {
                —
              }
            </dd>
          </div>
          <div>
            <dt>Delivered</dt>
            <dd>
              @if (i.deliveredAt) {
                {{ i.deliveredToSiteName ?? '' }}
                {{ i.receivedByName ? 'to ' + i.receivedByName : '' }} ·
                {{ i.deliveredAt | date: 'dd MMM yyyy HH:mm' }}
              } @else {
                —
              }
            </dd>
          </div>
          @if (i.cancelledAt) {
            <div>
              <dt>Cancelled</dt>
              <dd>
                {{ i.cancelledAt | date: 'dd MMM yyyy HH:mm' }} ·
                {{ i.cancelReason }}
              </dd>
            </div>
          }
          <div>
            <dt>Remarks</dt>
            <dd>{{ i.remarks ?? '—' }}</dd>
          </div>
          <div>
            <dt>Created by</dt>
            <dd>{{ i.createdBy }}</dd>
          </div>
        </dl>
      </section>

      <section class="card">
        <h2>Parts</h2>
        <table class="plain">
          <thead>
            <tr>
              <th>Item</th>
              <th class="num">Qty</th>
              <th>Rack</th>
              <th class="num">Cost (₹)</th>
              <th>Part request</th>
              <th>Remarks</th>
            </tr>
          </thead>
          <tbody>
            @for (l of i.lines; track l.id) {
              <tr>
                <td>
                  <strong>{{ l.itemCode }}</strong> · {{ l.itemDescription }}
                  @if (l.serialNumbers.length) {
                    <div class="serials">
                      S/N: {{ l.serialNumbers.join(', ') }}
                    </div>
                  }
                </td>
                <td class="num">
                  {{ l.quantity | number: '1.0-3' }} {{ l.uomCode }}
                </td>
                <td>{{ l.binCode ?? '' }}</td>
                <td class="num">{{ l.unitCost | number: '1.2-2' }}</td>
                <td>{{ l.servicePartRequestId ?? '' }}</td>
                <td>{{ l.remarks ?? '' }}</td>
              </tr>
            }
          </tbody>
        </table>
      </section>

      @if (canIssue && (i.status === 'Issued' || i.status === 'Dispatched')) {
        @if (i.status === 'Issued') {
          <section class="card">
            <h2>Dispatch</h2>
            <div class="grid">
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>How</mat-label>
                <mat-select [value]="mode()" (valueChange)="mode.set($event)">
                  @for (m of modes; track m) {
                    <mat-option [value]="m">{{ m }}</mat-option>
                  }
                </mat-select>
              </mat-form-field>
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Courier / transporter</mat-label>
                <input
                  matInput
                  maxlength="100"
                  [value]="courier()"
                  (input)="courier.set($any($event.target).value)"
                />
              </mat-form-field>
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Docket / LR no</mat-label>
                <input
                  matInput
                  maxlength="40"
                  [value]="docket()"
                  (input)="docket.set($any($event.target).value)"
                />
              </mat-form-field>
            </div>
            <button
              mat-flat-button
              type="button"
              [disabled]="busy()"
              (click)="dispatch()"
            >
              <mat-icon>local_shipping</mat-icon>Mark dispatched
            </button>
          </section>
        }
        <section class="card">
          <h2>Delivered to site</h2>
          <div class="grid">
            @if (sites().length) {
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Site</mat-label>
                <mat-select
                  [value]="siteId()"
                  (valueChange)="siteId.set($event)"
                >
                  <mat-option [value]="null">—</mat-option>
                  @for (s of sites(); track s.id) {
                    <mat-option [value]="s.id">{{ s.siteName }}</mat-option>
                  }
                </mat-select>
              </mat-form-field>
            }
            <mat-form-field appearance="outline" subscriptSizing="dynamic">
              <mat-label>Received by</mat-label>
              <input
                matInput
                maxlength="100"
                [value]="receivedBy()"
                (input)="receivedBy.set($any($event.target).value)"
              />
            </mat-form-field>
          </div>
          <button
            mat-flat-button
            type="button"
            [disabled]="busy()"
            (click)="deliver()"
          >
            <mat-icon>where_to_vote</mat-icon>Mark delivered
          </button>
        </section>
        <section class="card">
          <h2>Cancel</h2>
          <p class="muted">
            The parts go back to the same batches and racks they were taken
            from.
          </p>
          <div class="grid">
            <mat-form-field appearance="outline" subscriptSizing="dynamic">
              <mat-label>Reason</mat-label>
              <input
                matInput
                maxlength="200"
                [value]="reason()"
                (input)="reason.set($any($event.target).value)"
              />
            </mat-form-field>
          </div>
          <button
            mat-stroked-button
            type="button"
            [disabled]="busy() || reason().trim().length < 3"
            (click)="cancel()"
          >
            <mat-icon>undo</mat-icon>Cancel issue
          </button>
        </section>
      }
    }
  `,
})
export class StockIssueDetailPage {
  private readonly api = inject(ApiClient);
  protected readonly canIssue =
    inject(AuthStore).hasPermission(INV_STOCK_ISSUE);
  /** Route parameter. */
  readonly issueId = input.required<string>();

  protected readonly modes: Mode[] = [
    'Engineer carry',
    'Hand delivery',
    'Courier',
    'Transport',
  ];
  protected readonly issue = signal<IssueDetail | null>(null);
  protected readonly sites = signal<IssueSite[]>([]);
  protected readonly mode = signal<Mode>('Engineer carry');
  protected readonly courier = signal('');
  protected readonly docket = signal('');
  protected readonly siteId = signal<number | null>(null);
  protected readonly receivedBy = signal('');
  protected readonly reason = signal('');
  protected readonly busy = signal(false);

  constructor() {
    effect(() => {
      const id = Number(this.issueId());
      untracked(() => this.load(id));
    });
  }

  protected dispatch(): void {
    const issue = this.issue();
    if (!issue) return;
    this.run(
      this.api.call(dispatchStockIssue, {
        issueId: issue.id,
        body: {
          dispatchMode: this.mode(),
          courierName: this.courier().trim() || null,
          docketNo: this.docket().trim() || null,
        },
      }),
    );
  }

  protected deliver(): void {
    const issue = this.issue();
    if (!issue) return;
    this.run(
      this.api.call(deliverStockIssue, {
        issueId: issue.id,
        body: {
          deliveredToSiteId: this.siteId(),
          receivedByName: this.receivedBy().trim() || null,
        },
      }),
    );
  }

  protected cancel(): void {
    const issue = this.issue();
    if (!issue) return;
    this.run(
      this.api.call(cancelStockIssue, {
        issueId: issue.id,
        body: { reason: this.reason().trim() },
      }),
    );
  }

  private run(call: Observable<IssueDetail>): void {
    this.busy.set(true);
    call
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((issue) => this.issue.set(issue));
  }

  private load(id: number): void {
    this.api
      .call(getStockIssue, { issueId: id })
      .pipe(catchError(() => EMPTY))
      .subscribe((issue) => {
        this.issue.set(issue);
        if (issue.serviceCallId) {
          this.api
            .call(getIssueContext, { serviceCallId: issue.serviceCallId })
            .pipe(catchError(() => EMPTY))
            .subscribe((context) => this.sites.set(context.sites));
        }
      });
  }
}
