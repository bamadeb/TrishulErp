import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import {
  ActivityListItem,
  ApiClient,
  LeadListItem,
  OpportunityListItem,
  TrishulApiModulesPresalesReportSchemasOverview as Overview,
  OutstandingQuotation,
  PerformanceRow,
  getPerformanceDashboard,
  getPresalesOverview,
  listFollowUps,
  listLeads,
  listOpportunities,
  listOutstandingQuotations,
  listSalesActivities,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  PRE_LEAD_PERMISSIONS,
  PRE_OPPORTUNITY_PERMISSIONS,
  PRE_ACTIVITY_PERMISSIONS,
} from '@trishul/presales-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { Observable, catchError, of } from 'rxjs';
import { rupees } from './presales.shared';

const SHOWN = 6;

/** What a salesperson or a manager should look at first: the queues that need action, then how the month is going. */
@Component({
  selector: 'trishul-presales-dashboard-page',
  imports: [DatePipe, RouterLink, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .tiles {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr));
      gap: 0.75rem;
      margin-bottom: 1rem;
    }
    .tile {
      padding: 0.75rem 1rem;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
    }
    .tile .v {
      font: var(--mat-sys-headline-small);
      font-weight: 600;
    }
    .tile.bad .v {
      color: var(--trishul-danger);
    }
    .tile.good .v {
      color: var(--trishul-success);
    }
    .queues {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(22rem, 1fr));
      gap: 1rem;
    }
    .queues .card {
      margin-bottom: 0;
    }
    .count {
      font: var(--mat-sys-headline-small);
      font-weight: 600;
    }
    .links {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      margin-bottom: 1rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Pre-Sales"
      subtitle="From enquiry to order: what needs you today"
    />

    <nav class="links" aria-label="Pre-sales areas">
      @if (canLeads()) {
        <a routerLink="/presales/leads">Leads</a>
      }
      @if (canDeals()) {
        <a routerLink="/presales/pipeline">Pipeline</a>
        <a routerLink="/presales/opportunities">Deals</a>
      }
      @if (canActivities()) {
        <a routerLink="/presales/activities">Activities</a>
      }
      <a routerLink="/presales/performance">Performance</a>
      <a routerLink="/presales/reports">Reports</a>
    </nav>

    @if (overview(); as o) {
      <div class="tiles">
        @for (t of o.tiles; track t.label) {
          <div class="tile" [class]="'tile ' + t.tone">
            <div class="muted">{{ t.label }}</div>
            <div class="v">{{ t.value }}</div>
            <div class="muted">{{ t.detail }}</div>
          </div>
        }
      </div>
    }

    <div class="queues">
      @if (canLeads()) {
        <section class="card" aria-label="Leads to qualify">
          <h2>
            Leads to qualify <span class="count">{{ toQualify().total }}</span>
          </h2>
          <table class="plain">
            <tbody>
              @for (l of toQualify().items; track l.id) {
                <tr>
                  <td>
                    <a class="name" [routerLink]="['/presales/leads', l.id]">{{
                      l.leadNo
                    }}</a>
                    <div class="muted">{{ l.prospectName }}</div>
                  </td>
                  <td>{{ l.status }}</td>
                  <td class="muted">{{ l.assignedToName ?? 'Unassigned' }}</td>
                </tr>
              } @empty {
                <tr>
                  <td class="empty">Nothing waiting.</td>
                </tr>
              }
            </tbody>
          </table>
          <a routerLink="/presales/leads">All leads</a>
        </section>
      }

      @if (canActivities()) {
        <section class="card" aria-label="Follow-ups due">
          <h2>
            Follow-ups due <span class="count">{{ followUps().total }}</span>
          </h2>
          <table class="plain">
            <tbody>
              @for (a of followUps().items; track a.id) {
                <tr>
                  <td>
                    {{ a.leadName ?? a.customerName ?? a.title ?? '—' }}
                    <div class="muted">{{ a.activityType }}</div>
                  </td>
                  <td class="nowrap">
                    {{
                      a.nextFollowUpAt
                        ? (a.nextFollowUpAt | date: 'dd MMM, HH:mm')
                        : '—'
                    }}
                  </td>
                  <td class="muted">{{ a.employeeName }}</td>
                </tr>
              } @empty {
                <tr>
                  <td class="empty">No follow-up is due.</td>
                </tr>
              }
            </tbody>
          </table>
          <a routerLink="/presales/activities">All activities</a>
        </section>

        <section class="card" aria-label="Overdue tasks">
          <h2>
            Overdue tasks <span class="count">{{ overdue().total }}</span>
          </h2>
          <table class="plain">
            <tbody>
              @for (a of overdue().items; track a.id) {
                <tr>
                  <td>
                    {{ a.taskTypeName ?? a.title ?? a.activityType }}
                    <div class="muted">
                      {{ a.leadName ?? a.customerName ?? '' }}
                    </div>
                  </td>
                  <td class="nowrap negative">
                    {{
                      a.plannedAt ? (a.plannedAt | date: 'dd MMM, HH:mm') : '—'
                    }}
                  </td>
                  <td class="muted">{{ a.employeeName }}</td>
                </tr>
              } @empty {
                <tr>
                  <td class="empty">Nothing overdue.</td>
                </tr>
              }
            </tbody>
          </table>
        </section>
      }

      @if (canDeals()) {
        <section class="card" aria-label="Deals running late">
          <h2>
            Deals running late <span class="count">{{ late().total }}</span>
          </h2>
          <table class="plain">
            <tbody>
              @for (d of late().items; track d.id) {
                <tr>
                  <td>
                    <a
                      class="name"
                      [routerLink]="['/presales/opportunities', d.id]"
                      >{{ d.opportunityNo }}</a
                    >
                    <div class="muted">{{ d.customerName }}</div>
                  </td>
                  <td>
                    {{ d.stageName ?? '—' }}
                    <div class="negative">{{ d.daysInStage }} d</div>
                  </td>
                  <td class="num">{{ money(d.estimatedValue) }}</td>
                </tr>
              } @empty {
                <tr>
                  <td class="empty">No deal is over its stage allowance.</td>
                </tr>
              }
            </tbody>
          </table>
          <a routerLink="/presales/pipeline">Pipeline</a>
        </section>

        <section class="card" aria-label="Quotations waiting for the customer">
          <h2>
            Quotations waiting
            <span class="count">{{ quotes().length }}</span>
          </h2>
          <table class="plain">
            <tbody>
              @for (q of quotesShown(); track q.id) {
                <tr>
                  <td>
                    <a
                      class="name"
                      [routerLink]="[
                        '/presales/opportunities',
                        q.opportunityId,
                      ]"
                      >{{ q.quotationNo }}</a
                    >
                    <div class="muted">{{ q.customerName }}</div>
                  </td>
                  <td>
                    {{ q.status }}
                    <div [class]="late7(q) ? 'negative' : 'muted'">
                      @if (q.daysLeft !== null && q.daysLeft < 0) {
                        lapsed
                      } @else if (q.daysLeft !== null) {
                        {{ q.daysLeft }} d left
                      }
                    </div>
                  </td>
                  <td class="num">{{ money(q.total) }}</td>
                </tr>
              } @empty {
                <tr>
                  <td class="empty">No quotation is waiting for an answer.</td>
                </tr>
              }
            </tbody>
          </table>
        </section>
      }
    </div>

    @if (mine(); as m) {
      <section class="card" aria-label="This month">
        <h2>
          This month
          <span class="muted"
            >· {{ m.employeeName }} ·
            <a routerLink="/presales/performance">full dashboard</a></span
          >
        </h2>
        <dl class="facts">
          <div>
            <dt>Tasks done</dt>
            <dd>
              {{ m.tasksCompleted }} of {{ m.tasksCreated }}
              {{ m.taskCompletionPct ? '(' + m.taskCompletionPct + '%)' : '' }}
            </dd>
          </div>
          <div>
            <dt>Leads</dt>
            <dd>{{ m.leadsGenerated }} · {{ m.leadsQualified }} qualified</dd>
          </div>
          <div>
            <dt>Deals</dt>
            <dd>
              {{ m.opportunitiesGenerated }} · {{ m.opportunitiesLost }} lost
            </dd>
          </div>
          <div>
            <dt>Orders won</dt>
            <dd>{{ m.ordersWon }} · {{ money(m.actualSalesValue) }}</dd>
          </div>
          <div>
            <dt>Lead to deal</dt>
            <dd>
              {{ m.leadToOpportunityPct ? m.leadToOpportunityPct + '%' : '—' }}
            </dd>
          </div>
        </dl>
      </section>
    }
  `,
})
export class PresalesDashboardPage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  protected readonly money = rupees;

  protected readonly canLeads = computed(() =>
    this.auth.hasAnyPermission([...PRE_LEAD_PERMISSIONS]),
  );
  protected readonly canDeals = computed(() =>
    this.auth.hasAnyPermission([...PRE_OPPORTUNITY_PERMISSIONS]),
  );
  protected readonly canActivities = computed(() =>
    this.auth.hasAnyPermission([...PRE_ACTIVITY_PERMISSIONS]),
  );

  protected readonly overview = signal<Overview | null>(null);
  protected readonly toQualify = signal<Queue<LeadListItem>>(EMPTY_QUEUE);
  protected readonly followUps = signal<Queue<ActivityListItem>>(EMPTY_QUEUE);
  protected readonly overdue = signal<Queue<ActivityListItem>>(EMPTY_QUEUE);
  protected readonly late = signal<Queue<OpportunityListItem>>(EMPTY_QUEUE);
  protected readonly quotes = signal<OutstandingQuotation[]>([]);
  protected readonly quotesShown = computed(() =>
    this.quotes().slice(0, SHOWN),
  );
  protected readonly mine = signal<PerformanceRow | null>(null);

  constructor() {
    const quiet = <T>(call: Observable<T>, fallback: T) =>
      call.pipe(catchError(() => of(fallback)));
    quiet(this.api.call(getPresalesOverview), null).subscribe((o) =>
      this.overview.set(o),
    );
    if (this.canLeads()) {
      quiet(
        this.api.call(listLeads, {
          status: ['New', 'Contacted'],
          pageSize: SHOWN,
          sort: 'createdAt',
        }),
        EMPTY_QUEUE,
      ).subscribe((p) => this.toQualify.set(p));
    }
    if (this.canActivities()) {
      quiet(
        this.api.call(listFollowUps, { pageSize: SHOWN }),
        EMPTY_QUEUE,
      ).subscribe((p) => this.followUps.set(p));
      quiet(
        this.api.call(listSalesActivities, {
          status: ['Overdue'],
          openOnly: true,
          pageSize: SHOWN,
          sort: 'plannedAt',
        }),
        EMPTY_QUEUE,
      ).subscribe((p) => this.overdue.set(p));
    }
    if (this.canDeals()) {
      quiet(
        this.api.call(listOpportunities, {
          overdue: true,
          status: ['Open'],
          pageSize: SHOWN,
        }),
        EMPTY_QUEUE,
      ).subscribe((p) => this.late.set(p));
      quiet(this.api.call(listOutstandingQuotations), []).subscribe((q) =>
        this.quotes.set(q),
      );
    }
    quiet(this.api.call(getPerformanceDashboard, {}), null).subscribe((d) => {
      if (d) this.mine.set(d.rows.length === 1 ? d.rows[0] : d.team);
    });
  }

  /** Lapsing within a week, or already lapsed. */
  protected late7(q: OutstandingQuotation): boolean {
    return q.daysLeft !== null && q.daysLeft <= 7;
  }
}

interface Queue<T> {
  items: T[];
  total: number;
  page?: number;
  pageSize?: number;
}
const EMPTY_QUEUE = { items: [], total: 0, page: 1, pageSize: SHOWN };
