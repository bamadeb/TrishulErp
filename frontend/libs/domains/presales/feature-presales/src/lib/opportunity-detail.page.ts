import { DatePipe } from '@angular/common';
import { RatingCard } from './rating-card.component';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';
import {
  ActivityListItem,
  ApiClient,
  ChecklistView,
  CustomerAccountDetail,
  DealAvailability,
  DealQuotation,
  DocumentOut,
  OpportunityDetail,
  OpportunityUpdate,
  TimelineEvent,
  advanceOpportunityStage,
  backOpportunityStage,
  getOpportunity,
  getOpportunityAvailability,
  getOpportunityCustomerAccount,
  getOpportunityTimeline,
  holdOpportunity,
  linkOpportunityQuotation,
  listDocuments,
  listOpportunityQuotations,
  listQuotations,
  listSalesActivities,
  loseOpportunity,
  resumeOpportunity,
  setOpportunityTask,
  unlinkOpportunityQuotation,
  updateOpportunity,
  withRowVersion,
  withoutErrorToast,
} from '@trishul/core-api';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import { DocumentPanel } from '@trishul/core-documents';
import {
  PRE_ACTIVITY_MANAGE,
  PRE_OPPORTUNITY_MANAGE,
  PRE_OPPORTUNITY_OVERRIDE,
} from '@trishul/presales-data-access';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { Observable, catchError, of } from 'rxjs';
import { PlanActivityDialog } from './activity.dialogs';
import { DealAdvancesCard, DealFinanceCard } from './deal-finance.cards';
import { DealOrderCard, WinData, WinDealDialog } from './deal-order.card';
import {
  EditDealDialog,
  LoseDealDialog,
  LoseDealResult,
  ReasonData,
  ReasonDialog,
} from './opportunity-dialogs';
import { PickDialog } from './lead-dialogs';
import { OPPORTUNITY_STATUS, rupees } from './presales.shared';

const ENTITY = 'pre.opportunity';

/** One deal: where it is in the SOP, what is left to do in this stage, its documents and what happened so far. */
@Component({
  selector: 'trishul-opportunity-detail-page',
  imports: [
    RatingCard,
    DatePipe,
    RouterLink,
    MatButton,
    MatCheckbox,
    MatIcon,
    MatProgressBar,
    MatSelect,
    MatOption,
    HasPermission,
    DocumentPanel,
    DealAdvancesCard,
    DealFinanceCard,
    DealOrderCard,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .steps {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      margin-bottom: 1rem;
    }
    .step {
      padding: 0.25rem 0.75rem;
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: 999px;
      font: var(--mat-sys-label-medium);
      color: var(--mat-sys-on-surface-variant);
    }
    .step.Done {
      color: var(--trishul-success);
      background: var(--trishul-success-container);
    }
    .step.Current {
      color: var(--mat-sys-on-primary);
      background: var(--mat-sys-primary);
      border-color: var(--mat-sys-primary);
    }
    .task {
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 0.25rem 1rem;
      align-items: center;
      padding: 0.25rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
    .task .meta {
      grid-column: 1 / -1;
      margin-left: 2.5rem;
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .doc-pick {
      min-width: 14rem;
    }
    .tl {
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .tl li {
      padding: 0.375rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
  `,
  template: `
    @if (deal(); as d) {
      <trishul-page-header
        [title]="d.opportunityNo + ' · ' + d.customerName"
        [subtitle]="
          d.principalName +
          ' · ' +
          d.branchName +
          (d.leadNo ? ' · from ' + d.leadNo : '')
        "
      >
        <trishul-status-badge [status]="d.status" [severities]="severity" />
        <a mat-stroked-button routerLink="trips"
          ><mat-icon>route</mat-icon>Trip history</a
        >
        @if (d.status === 'Open' || d.status === 'On hold') {
          <button
            mat-stroked-button
            *trishulHasPermission="manage"
            (click)="edit(d)"
          >
            <mat-icon>edit</mat-icon>Edit
          </button>
        }
        @if (d.status === 'Open') {
          <button
            mat-stroked-button
            *trishulHasPermission="activity"
            (click)="plan(d)"
          >
            <mat-icon>event</mat-icon>Plan activity
          </button>
          <button
            mat-stroked-button
            *trishulHasPermission="manage"
            (click)="back(d)"
          >
            <mat-icon>undo</mat-icon>Back a stage
          </button>
          @if (atLastStage(d)) {
            <span class="muted"
              >Last stage: add a quotation, then win the deal.</span
            >
          } @else if (d.canAdvance) {
            <button
              mat-flat-button
              *trishulHasPermission="manage"
              (click)="advance(d, false)"
            >
              <mat-icon>arrow_forward</mat-icon>Next stage
            </button>
          } @else {
            <button
              mat-stroked-button
              *trishulHasPermission="override"
              (click)="advance(d, true)"
            >
              Move on anyway
            </button>
          }
          @if (quotations().length) {
            <button
              mat-flat-button
              *trishulHasPermission="manage"
              (click)="win(d)"
            >
              <mat-icon>emoji_events</mat-icon>Win: make the order
            </button>
          }
          <button
            mat-stroked-button
            *trishulHasPermission="manage"
            (click)="hold(d)"
          >
            <mat-icon>pause</mat-icon>Hold
          </button>
          <button
            mat-stroked-button
            *trishulHasPermission="manage"
            (click)="lose(d)"
          >
            <mat-icon>thumb_down</mat-icon>Lost
          </button>
        }
        @if (d.status === 'On hold') {
          <button
            mat-flat-button
            *trishulHasPermission="manage"
            (click)="resume(d)"
          >
            <mat-icon>play_arrow</mat-icon>Resume
          </button>
        }
      </trishul-page-header>

      <div class="steps" role="list" aria-label="SOP stages">
        @for (s of d.stages; track s.id) {
          <span class="step" [class]="'step ' + s.state" role="listitem">
            {{ s.sequence }}. {{ s.name }}
          </span>
        }
      </div>

      @if (d.status === 'Open' && currentStage(); as stage) {
        <div class="card">
          <h2>
            {{ stage.name }}
            @if (d.daysInStage !== null) {
              <span [class]="d.isOverdue ? 'negative' : 'muted'">
                · {{ d.daysInStage }} day(s) here{{
                  d.expectedDays !== null
                    ? ' of ' + d.expectedDays + ' allowed'
                    : ''
                }}
              </span>
            }
          </h2>
          @for (t of stage.items; track t.itemId) {
            <div class="task">
              <mat-checkbox
                [checked]="t.isDone"
                [disabled]="busy()"
                (change)="toggle(d, t, $event.checked)"
              >
                {{ t.itemText }}
                @if (t.isMandatory) {
                  <span class="muted"> (required)</span>
                }
              </mat-checkbox>
              @if (t.requiresAttachment) {
                <mat-select
                  class="doc-pick"
                  placeholder="Choose the document"
                  aria-label="Document for this task"
                  [value]="t.attachmentId"
                  (valueChange)="attach(d, t, $event)"
                >
                  @for (doc of documents(); track doc.id) {
                    <mat-option [value]="doc.id">{{ doc.fileName }}</mat-option>
                  } @empty {
                    <mat-option [value]="null" disabled
                      >Upload a document below first</mat-option
                    >
                  }
                </mat-select>
              }
              @if (t.isDone && t.doneBy) {
                <div class="meta">
                  Done by {{ t.doneBy }} ·
                  {{ t.doneAt | date: 'dd MMM, HH:mm' }}
                </div>
              }
            </div>
          }
          @if (!d.canAdvance) {
            <p class="muted" role="status">
              Still to do: {{ d.openTasks.join('; ') }}
            </p>
          }
        </div>
      }

      <trishul-deal-order [deal]="d" (changed)="refresh()" />

      <div class="card">
        <h2>Deal</h2>
        <dl class="facts">
          <div>
            <dt>Customer</dt>
            <dd>
              <a [routerLink]="['/sales/customers', d.customerId]">{{
                d.customerName
              }}</a>
            </dd>
          </div>
          <div>
            <dt>Contact</dt>
            <dd>
              {{ d.contactName ?? '—'
              }}{{ d.contactPhone ? ' · ' + d.contactPhone : '' }}
            </dd>
          </div>
          <div>
            <dt>Machine</dt>
            <dd>
              @for (i of d.items; track i.id) {
                <div>
                  {{ i.machineModelName
                  }}{{ i.quantity > 1 ? ' × ' + i.quantity : ''
                  }}{{
                    i.expectedUnitPrice
                      ? ' @ ' + money(i.expectedUnitPrice)
                      : ''
                  }}
                </div>
              } @empty {
                —
              }
            </dd>
          </div>
          <div>
            <dt>Value</dt>
            <dd>
              {{ money(d.estimatedValue)
              }}{{
                d.probabilityPct ? ' · ' + d.probabilityPct + '% chance' : ''
              }}
            </dd>
          </div>
          <div>
            <dt>Expected close</dt>
            <dd>
              {{
                d.expectedCloseDate
                  ? (d.expectedCloseDate | date: 'dd MMM yyyy')
                  : '—'
              }}
            </dd>
          </div>
          <div>
            <dt>Payment</dt>
            <dd>
              {{ d.financeMode ?? 'Not decided'
              }}{{ d.isExchangeOffered ? ' · exchange offered' : '' }}
            </dd>
          </div>
          <div>
            <dt>Competitor</dt>
            <dd>
              {{ d.competitorName ?? '—'
              }}{{ d.competitorPrice ? ' at ' + money(d.competitorPrice) : '' }}
            </dd>
          </div>
          <div>
            <dt>Owner</dt>
            <dd>{{ d.salespersonName }}</dd>
          </div>
          @if (d.lostReason) {
            <div>
              <dt>Lost because</dt>
              <dd>
                {{ d.lostReason
                }}{{
                  d.lostToCompetitorName
                    ? ' (to ' + d.lostToCompetitorName + ')'
                    : ''
                }}
              </dd>
            </div>
          }
        </dl>
      </div>

      <div class="card">
        <h2>
          Quotations ({{ quotations().length }})
          <span class="head-actions">
            @if (d.status === 'Open' || d.status === 'On hold') {
              <button
                mat-button
                *trishulHasPermission="manage"
                (click)="linkQuotation(d)"
              >
                Link existing
              </button>
              <button
                mat-flat-button
                *trishulHasPermission="manage"
                (click)="newQuotation(d)"
              >
                <mat-icon>request_quote</mat-icon>New quotation
              </button>
            }
          </span>
        </h2>
        <table class="plain">
          <thead>
            <tr>
              <th>Quotation</th>
              <th>Date</th>
              <th>Valid until</th>
              <th>Status</th>
              <th class="num">Total</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (q of quotations(); track q.id) {
              <tr>
                <td>
                  <a class="name" [routerLink]="['/sales/quotations', q.id]">{{
                    q.quotationNo
                  }}</a>
                  <div class="muted">
                    v{{ q.currentVersion }} · {{ q.quotationType }}
                  </div>
                </td>
                <td class="nowrap">
                  {{ q.quotationDate | date: 'dd MMM yyyy' }}
                </td>
                <td class="nowrap">
                  {{
                    q.validUntil ? (q.validUntil | date: 'dd MMM yyyy') : '—'
                  }}
                </td>
                <td>
                  {{ q.state }}
                  @if (q.sentAt) {
                    <div class="muted">
                      Sent {{ q.sentAt | date: 'dd MMM' }} · {{ q.sentVia }}
                    </div>
                  }
                  @if (q.acceptedOn) {
                    <div class="muted">
                      Accepted {{ q.acceptedOn | date: 'dd MMM' }}
                      {{ q.acceptanceMode ? '· ' + q.acceptanceMode : '' }}
                      {{
                        q.customerReference ? '· ' + q.customerReference : ''
                      }}
                    </div>
                  }
                </td>
                <td class="num">{{ money(q.total) }}</td>
                <td class="actions">
                  <div
                    style="display: flex; gap: 4px; justify-content: flex-end; white-space: nowrap"
                  >
                    @if (d.status === 'Open' || d.status === 'On hold') {
                      <button
                        mat-button
                        *trishulHasPermission="manage"
                        (click)="useAsValue(d, q)"
                      >
                        Use as deal value
                      </button>
                      <button
                        mat-button
                        *trishulHasPermission="manage"
                        (click)="unlink(d, q)"
                      >
                        Unlink
                      </button>
                    }
                  </div>
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">No quotation yet.</td>
              </tr>
            }
          </tbody>
        </table>
      </div>

      <trishul-deal-finance [deal]="d" />
      <trishul-deal-advances [deal]="d" />

      @if (availability(); as av) {
        <div class="card">
          <h2>Stock and price</h2>
          @for (a of av.lines; track $index) {
            <h3 class="muted">
              {{ a.machineModelName ?? 'No machine chosen' }} ×
              {{ a.quantityNeeded }}
            </h3>
            @if (a.items.length) {
              <p [class]="a.isEnough ? 'muted' : 'negative'" role="status">
                {{ a.totalOnHand }} in stock for {{ a.quantityNeeded }} needed{{
                  a.isEnough ? '' : ': not enough'
                }}.
              </p>
              <table class="plain">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th class="num">Price</th>
                    <th class="num">GST</th>
                    <th>Stock by location</th>
                  </tr>
                </thead>
                <tbody>
                  @for (i of a.items; track i.itemId) {
                    <tr>
                      <td>
                        {{ i.itemCode }}
                        <div class="muted">{{ i.description }}</div>
                      </td>
                      <td class="num">
                        {{ i.price ? money(i.price) : '—' }}
                        <div class="muted">{{ i.priceList ?? '' }}</div>
                      </td>
                      <td class="num">{{ i.gstPct ? i.gstPct + '%' : '—' }}</td>
                      <td>
                        @for (s of i.stock; track s.locationId) {
                          <div>
                            {{ s.locationName }} ({{ s.branchName }}):
                            {{ s.qtyOnHand }} {{ i.uomCode }}
                          </div>
                        } @empty {
                          <span class="muted">None in stock</span>
                        }
                      </td>
                    </tr>
                  }
                </tbody>
              </table>
            }
            @if (a.note) {
              <p class="muted" role="status">{{ a.note }}</p>
            }
          }
        </div>
      }

      @if (account(); as c) {
        <div class="card">
          <h2>Customer account</h2>
          <dl class="facts">
            <div>
              <dt>Outstanding</dt>
              <dd>{{ money(c.balance) }}</dd>
            </div>
            <div>
              <dt>Credit limit</dt>
              <dd>{{ c.creditLimit ? money(c.creditLimit) : 'No limit' }}</dd>
            </div>
            <div>
              <dt>Credit left</dt>
              <dd>{{ c.availableCredit ? money(c.availableCredit) : '—' }}</dd>
            </div>
            <div>
              <dt>Overdue</dt>
              <dd [class]="+c.overdue > 0 ? 'negative' : ''">
                {{ money(c.overdue) }}
              </dd>
            </div>
            <div>
              <dt>Advances held</dt>
              <dd>{{ money(c.unallocated) }}</dd>
            </div>
            <div>
              <dt>Open orders</dt>
              <dd>{{ c.openOrders }}</dd>
            </div>
          </dl>
          @if (creditWarning(d, c); as warning) {
            <p class="negative" role="alert">{{ warning }}</p>
          }
        </div>
      }

      <div class="card">
        <h2>Activities ({{ activities().length }})</h2>
        <table class="plain">
          <thead>
            <tr>
              <th>Type</th>
              <th>When</th>
              <th>Who</th>
              <th>Outcome</th>
              <th>Notes</th>
            </tr>
          </thead>
          <tbody>
            @for (a of activities(); track a.id) {
              <tr>
                <td>{{ a.activityType }}</td>
                <td class="nowrap">
                  {{ a.endedAt ?? a.plannedAt | date: 'dd MMM, HH:mm' }}
                </td>
                <td>{{ a.employeeName }}</td>
                <td>{{ a.outcome ?? (a.endedAt ? '—' : 'Planned') }}</td>
                <td>{{ a.notes ?? '' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="5" class="empty">No activities yet.</td>
              </tr>
            }
          </tbody>
        </table>
      </div>

      <section class="card" aria-label="Rating">
        <trishul-rating-card subject="Opportunity" [entityId]="d.id" />
      </section>

      <section class="card" aria-label="Documents">
        <trishul-document-panel
          title="Documents"
          [entityType]="entity"
          [entityId]="d.id"
          [readonly]="!(d.status === 'Open' || d.status === 'On hold')"
        />
      </section>

      <div class="card">
        <h2>History</h2>
        <ul class="tl">
          @for (e of timeline(); track e.at + e.title) {
            <li>
              <strong>{{ e.title }}</strong>
              <span class="muted">
                · {{ e.at | date: 'dd MMM yyyy, HH:mm'
                }}{{ e.by ? ' · ' + e.by : '' }}</span
              >
              @if (e.detail) {
                <div class="muted">{{ e.detail }}</div>
              }
            </li>
          }
        </ul>
      </div>
    } @else {
      <mat-progress-bar mode="indeterminate" />
    }
  `,
})
export class OpportunityDetailPage implements OnInit {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  /** Route parameter `opportunityId`. */
  readonly opportunityId = input.required<number, string | number>({
    transform: Number,
  });
  protected readonly entity = ENTITY;
  protected readonly manage = PRE_OPPORTUNITY_MANAGE;
  protected readonly override = PRE_OPPORTUNITY_OVERRIDE;
  protected readonly activity = PRE_ACTIVITY_MANAGE;
  protected readonly severity = OPPORTUNITY_STATUS;
  protected readonly money = rupees;
  protected readonly deal = signal<OpportunityDetail | null>(null);
  protected readonly timeline = signal<TimelineEvent[]>([]);
  protected readonly activities = signal<ActivityListItem[]>([]);
  protected readonly documents = signal<DocumentOut[]>([]);
  protected readonly quotations = signal<DealQuotation[]>([]);
  protected readonly availability = signal<DealAvailability | null>(null);
  protected readonly account = signal<CustomerAccountDetail | null>(null);
  protected readonly busy = signal(false);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthStore);
  private readonly canSeeAccount = this.auth.hasAnyPermission([
    'sal.customer.view',
    'sal.customer.manage',
    'sal.account.view',
    'sal.invoice.manage',
    'sal.receipt.manage',
  ]);
  protected readonly currentStage = computed(
    () => this.deal()?.stages.find((s) => s.state === 'Current') ?? null,
  );

  ngOnInit(): void {
    this.load();
  }

  private load(): void {
    const id = this.opportunityId();
    this.api
      .call(getOpportunity, { opportunityId: id })
      .subscribe((d) => this.deal.set(d));
    this.refresh();
  }

  /** Everything except the deal itself, which the action that changed it already returned. */
  protected refresh(): void {
    const id = this.opportunityId();
    this.api
      .call(getOpportunityTimeline, { opportunityId: id })
      .subscribe((t) => this.timeline.set(t));
    this.api
      .call(listSalesActivities, { opportunityId: id, pageSize: 100 })
      .subscribe((p) => this.activities.set(p.items));
    this.api
      .call(listDocuments, { entityType: ENTITY, entityId: id })
      .subscribe((docs) => this.documents.set(docs));
    this.api
      .call(listOpportunityQuotations, { opportunityId: id })
      .subscribe((q) => this.quotations.set(q));
    this.api
      .call(getOpportunityAvailability, { opportunityId: id })
      .subscribe((a) => this.availability.set(a));
    if (this.canSeeAccount) {
      this.api
        .call(
          getOpportunityCustomerAccount,
          { opportunityId: id },
          withoutErrorToast(),
        )
        .pipe(catchError(() => of(null)))
        .subscribe((c) => this.account.set(c));
    }
  }

  private run(request: Observable<OpportunityDetail>, message: string): void {
    this.busy.set(true);
    request.subscribe({
      next: (d) => {
        this.deal.set(d);
        this.busy.set(false);
        this.refresh();
        if (message) this.snack.open(message, 'OK', { duration: 3000 });
      },
      error: () => this.busy.set(false),
    });
  }

  private ask(data: ReasonData): Observable<string | undefined> {
    return this.dialog
      .open<ReasonDialog, ReasonData, string>(ReasonDialog, { data })
      .afterClosed();
  }

  protected toggle(
    d: OpportunityDetail,
    t: ChecklistView,
    done: boolean,
  ): void {
    if (done && t.requiresAttachment && t.attachmentId === null) {
      this.snack.open(
        'Upload the document below, then choose it for this task.',
        'OK',
        { duration: 6000 },
      );
      this.deal.set({ ...d }); // put the checkbox back
      return;
    }
    this.run(
      this.api.call(setOpportunityTask, {
        opportunityId: d.id,
        itemId: t.itemId,
        body: {
          isDone: done,
          attachmentId: t.attachmentId,
          remarks: t.remarks,
        },
      }),
      '',
    );
  }

  protected attach(
    d: OpportunityDetail,
    t: ChecklistView,
    attachmentId: number | null,
  ): void {
    if (attachmentId === null) return;
    this.run(
      this.api.call(setOpportunityTask, {
        opportunityId: d.id,
        itemId: t.itemId,
        body: { isDone: t.isDone, attachmentId, remarks: t.remarks },
      }),
      'Document linked to the task',
    );
  }

  protected advance(d: OpportunityDetail, override: boolean): void {
    if (!override) {
      this.run(
        this.api.call(advanceOpportunityStage, {
          opportunityId: d.id,
          body: {},
        }),
        'Moved to the next stage',
      );
      return;
    }
    this.ask({
      title: 'Move on with open tasks',
      label: 'Why are the open tasks skipped?',
      confirmText: 'Move on',
      required: true,
      hint: d.openTasks.join('; '),
    }).subscribe((remarks) => {
      if (remarks) {
        this.run(
          this.api.call(advanceOpportunityStage, {
            opportunityId: d.id,
            body: { override: true, remarks },
          }),
          'Moved to the next stage',
        );
      }
    });
  }

  protected back(d: OpportunityDetail): void {
    this.ask({
      title: 'Back to the previous stage',
      label: 'Why?',
      confirmText: 'Move back',
      required: true,
    }).subscribe((remarks) => {
      if (remarks) {
        this.run(
          this.api.call(backOpportunityStage, {
            opportunityId: d.id,
            body: { remarks },
          }),
          'Moved back',
        );
      }
    });
  }

  protected hold(d: OpportunityDetail): void {
    this.ask({
      title: 'Put the deal on hold',
      label: 'Reason',
      confirmText: 'Hold',
      required: false,
    }).subscribe((note) => {
      if (note !== undefined) {
        this.run(
          this.api.call(holdOpportunity, {
            opportunityId: d.id,
            body: { note: note || null },
          }),
          'On hold',
        );
      }
    });
  }

  protected resume(d: OpportunityDetail): void {
    this.run(
      this.api.call(resumeOpportunity, { opportunityId: d.id, body: {} }),
      'Deal resumed',
    );
  }

  protected lose(d: OpportunityDetail): void {
    this.dialog
      .open<LoseDealDialog, unknown, LoseDealResult>(LoseDealDialog)
      .afterClosed()
      .subscribe((r) => {
        if (r) {
          this.run(
            this.api.call(loseOpportunity, {
              opportunityId: d.id,
              body: {
                reasonLookupId: r.reasonLookupId,
                lostToCompetitorId: r.lostToCompetitorId,
                note: r.note,
              },
            }),
            'Deal marked as lost',
          );
        }
      });
  }

  protected edit(d: OpportunityDetail): void {
    this.dialog
      .open<EditDealDialog, OpportunityDetail, OpportunityDetail>(
        EditDealDialog,
        { data: d },
      )
      .afterClosed()
      .subscribe((updated) => {
        if (updated) {
          this.deal.set(updated);
          this.refresh();
        }
      });
  }

  protected newQuotation(d: OpportunityDetail): void {
    void this.router.navigate(['/sales/quotations/new'], {
      queryParams: {
        customerId: d.customerId,
        opportunityId: d.id,
        brandId: d.principalId,
      },
    });
  }

  protected linkQuotation(d: OpportunityDetail): void {
    this.api
      .call(listQuotations, { customerId: d.customerId, pageSize: 50 })
      .subscribe((page) => {
        const linked = new Set(this.quotations().map((q) => q.id));
        const options = page.items
          .filter((q) => !linked.has(q.id))
          .map((q) => ({
            id: q.id,
            name: `${q.quotationNo} · ${q.state} · ${this.money(q.total)}`,
          }));
        if (!options.length) {
          this.snack.open(
            'This customer has no other quotation to link.',
            'OK',
            { duration: 5000 },
          );
          return;
        }
        this.dialog
          .open<PickDialog, unknown, number>(PickDialog, {
            data: {
              title: 'Link a quotation',
              label: 'Quotation',
              confirmText: 'Link',
              options,
            },
          })
          .afterClosed()
          .subscribe((quotationId) => {
            if (quotationId) {
              this.api
                .call(linkOpportunityQuotation, {
                  opportunityId: d.id,
                  quotationId,
                })
                .subscribe((q) => this.quotations.set(q));
            }
          });
      });
  }

  protected unlink(d: OpportunityDetail, q: DealQuotation): void {
    this.api
      .call(unlinkOpportunityQuotation, {
        opportunityId: d.id,
        quotationId: q.id,
      })
      .subscribe((list) => this.quotations.set(list));
  }

  /** Copies the quotation's total to the deal's estimated value. */
  protected useAsValue(d: OpportunityDetail, q: DealQuotation): void {
    const body: OpportunityUpdate = {
      contactId: d.contactId,
      items: d.items.map((i) => ({
        machineModelId: i.machineModelId,
        quantity: i.quantity,
        expectedUnitPrice: i.expectedUnitPrice,
        remarks: i.remarks,
      })),
      estimatedValue: q.total,
      probabilityPct: d.probabilityPct,
      expectedCloseDate: d.expectedCloseDate,
      financeMode: d.financeMode,
      isExchangeOffered: d.isExchangeOffered,
      competitorId: d.competitorId,
      competitorPrice: d.competitorPrice,
      salespersonEmployeeId: d.salespersonEmployeeId,
    };
    this.run(
      this.api.call(
        updateOpportunity,
        { opportunityId: d.id, body },
        withRowVersion(d.rowVersion),
      ),
      'Deal value updated',
    );
  }

  /** The customer's account against what this deal is worth: shown, never blocking (the order approval enforces credit). */
  protected creditWarning(
    d: OpportunityDetail,
    c: CustomerAccountDetail,
  ): string | null {
    if (c.creditLimit === null || d.estimatedValue === null) return null;
    const after = Number(c.balance) + Number(d.estimatedValue);
    if (after > Number(c.creditLimit)) {
      return `With this deal the customer would owe ${this.money(after)}, over the credit limit of ${this.money(c.creditLimit)}. The order will need credit approval.`;
    }
    return null;
  }

  /** The deal is at its last SOP stage: it is won by making the sales order, not by moving on. */
  protected atLastStage(d: OpportunityDetail): boolean {
    const current = d.stages.findIndex((s) => s.state === 'Current');
    return current >= 0 && current === d.stages.length - 1;
  }

  protected win(d: OpportunityDetail): void {
    this.dialog
      .open<WinDealDialog, WinData, unknown>(WinDealDialog, {
        data: { deal: d, quotations: this.quotations() },
      })
      .afterClosed()
      .subscribe((order) => {
        if (order) {
          this.snack.open(
            'The deal is won and the sales order is ready in Sales.',
            'OK',
            { duration: 6000 },
          );
          this.load();
        }
      });
  }

  protected plan(d: OpportunityDetail): void {
    this.dialog
      .open<PlanActivityDialog, unknown, ActivityListItem>(PlanActivityDialog, {
        data: {
          opportunityId: d.id,
          customerId: d.customerId,
          subject: d.customerName,
        },
      })
      .afterClosed()
      .subscribe((a) => a && this.refresh());
  }
}
