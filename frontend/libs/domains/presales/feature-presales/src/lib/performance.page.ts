import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  DrillResult,
  PerformanceDashboard,
  PerformanceRow,
  RatingAnalysis,
  TaskTypeOut,
  drillPerformance,
  getPerformanceDashboard,
  getRatingAnalysis,
  listTaskTypes,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  NO_PRESALES_OPTIONS,
  PRE_ACTIVITY_VIEW_TEAM,
  PRE_OPPORTUNITY_VIEW_TEAM,
  PRE_TRACKING_VIEW_TEAM,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { rupees } from './presales.shared';
import { starsText } from './rating-card.component';

type Kind = DrillResult['kind'];

const KIND_LABEL: Record<Kind, string> = {
  tasks: 'Tasks',
  leads: 'Leads',
  opportunities: 'Opportunities',
  quotations: 'Quotations',
  orders: 'Orders',
};
const KINDS = Object.keys(KIND_LABEL) as Kind[];
const ACTIVITY_TYPES = [
  'Call',
  'Visit',
  'Demo',
  'Meeting',
  'WhatsApp',
  'Email',
  'Task',
] as const;
const STAR_CHOICES = [5, 4, 3, 2, 1];

interface DrillSpec {
  kind: Kind;
  employeeId?: number;
  status?: string;
  activityType?: string;
  result?: 'Won' | 'Lost' | 'Pending';
  label?: string;
}

const iso = (d: Date): string => d.toISOString().slice(0, 10);

/** What each salesperson put in, got out and how good it was; with the rating analysis and a way down to the records. */
@Component({
  selector: 'trishul-performance-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .insights {
      display: grid;
      gap: 0.5rem;
      margin-bottom: 1rem;
    }
    .insight {
      padding: 0.5rem 0.75rem;
      background: var(--mat-sys-surface-container);
      border-radius: var(--mat-sys-corner-medium);
    }
    .insight.bad {
      background: var(--trishul-warn-container);
    }
    .team td {
      font-weight: 600;
    }
    .bar {
      height: 0.625rem;
      min-width: 2px;
      background: var(--mat-sys-primary);
      border-radius: 999px;
    }
    .barcell {
      width: 25%;
    }
    .stars {
      color: var(--trishul-warn);
      white-space: nowrap;
    }
    .pick {
      cursor: pointer;
      background: none;
      border: 0;
      padding: 0;
      font: inherit;
      color: var(--mat-sys-primary);
    }
  `,
  template: `
    <div class="filters">
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>From</mat-label>
        <input
          matInput
          type="date"
          [value]="from()"
          (change)="from.set($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          type="date"
          [value]="to()"
          (change)="to.set($any($event.target).value)"
        />
      </mat-form-field>
      @if (team()) {
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Salesperson</mat-label>
          <mat-select
            [value]="employeeId()"
            (valueChange)="employeeId.set($event)"
          >
            <mat-option [value]="null">Everyone</mat-option>
            @for (e of options().owners; track e.id) {
              <mat-option [value]="e.id">{{ e.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
      }
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Branch</mat-label>
        <mat-select [value]="branchId()" (valueChange)="branchId.set($event)">
          <mat-option [value]="null">All</mat-option>
          @for (b of options().branches; track b.id) {
            <mat-option [value]="b.id">{{ b.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Region</mat-label>
        <mat-select [value]="regionId()" (valueChange)="regionId.set($event)">
          <mat-option [value]="null">All</mat-option>
          @for (r of options().regions; track r.id) {
            <mat-option [value]="r.id">{{ r.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Lead source</mat-label>
        <mat-select [value]="sourceId()" (valueChange)="sourceId.set($event)">
          <mat-option [value]="null">All</mat-option>
          @for (s of options().sources; track s.id) {
            <mat-option [value]="s.id">{{ s.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Activity type</mat-label>
        <mat-select
          [value]="activityType()"
          (valueChange)="activityType.set($event)"
        >
          <mat-option [value]="null">All</mat-option>
          @for (t of activityTypes; track t) {
            <mat-option [value]="t">{{ t }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Task type</mat-label>
        <mat-select
          [value]="taskTypeId()"
          (valueChange)="taskTypeId.set($event)"
        >
          <mat-option [value]="null">All</mat-option>
          @for (t of taskTypes(); track t.id) {
            <mat-option [value]="t.id">{{ t.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Lead rating</mat-label>
        <mat-select [value]="leadStars()" (valueChange)="leadStars.set($event)">
          <mat-option [value]="null">Any</mat-option>
          @for (n of starChoices; track n) {
            <mat-option [value]="n">{{ stars(n) }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Deal rating</mat-label>
        <mat-select [value]="dealStars()" (valueChange)="dealStars.set($event)">
          <mat-option [value]="null">Any</mat-option>
          @for (n of starChoices; track n) {
            <mat-option [value]="n">{{ stars(n) }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Stage</mat-label>
        <mat-select [value]="stageId()" (valueChange)="stageId.set($event)">
          <mat-option [value]="null">All</mat-option>
          @for (s of options().stages; track s.id) {
            <mat-option [value]="s.id">{{ s.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Result</mat-label>
        <mat-select [value]="result()" (valueChange)="result.set($event)">
          <mat-option [value]="null">All</mat-option>
          <mat-option value="Won">Won</mat-option>
          <mat-option value="Lost">Lost</mat-option>
          <mat-option value="Pending">Pending</mat-option>
        </mat-select>
      </mat-form-field>
    </div>
    @if (loading()) {
      <mat-progress-bar mode="indeterminate" />
    }

    @if (section() === 'work' && dashboard(); as d) {
      @if (d.insights.length) {
        <div class="insights">
          @for (i of d.insights; track i.text) {
            <div
              class="insight"
              [class.bad]="
                i.kind === 'Needs improvement' ||
                i.kind === 'Effort without results'
              "
            >
              <strong>{{ i.kind }}.</strong> {{ i.text }}
            </div>
          }
        </div>
      }

      <div class="card">
        <h2>Input — the work put in</h2>
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Salesperson</th>
                <th class="num">Tasks created</th>
                <th class="num">Done</th>
                <th class="num">Pending</th>
                <th class="num">Overdue</th>
                <th class="num">Completed</th>
                <th class="num">Lead generation</th>
                <th class="num">Opportunity development</th>
                <th class="num">Calls</th>
                <th class="num">Meetings</th>
                <th class="num">Follow-ups</th>
              </tr>
            </thead>
            <tbody>
              @for (r of rows(); track r.employeeId) {
                <tr [class.team]="r === d.team">
                  <td>
                    @if (r === d.team || !team()) {
                      {{ r.employeeName }}
                    } @else {
                      <button
                        class="pick"
                        (click)="employeeId.set(r.employeeId)"
                      >
                        {{ r.employeeName }}
                      </button>
                    }
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'tasks')">
                      {{ r.tasksCreated }}
                    </button>
                  </td>
                  <td class="num">
                    <button
                      class="pick"
                      (click)="show(r, 'tasks', { status: 'Completed' })"
                    >
                      {{ r.tasksCompleted }}
                    </button>
                  </td>
                  <td class="num">
                    <button
                      class="pick"
                      (click)="show(r, 'tasks', { status: 'Open' })"
                    >
                      {{ r.tasksPending }}
                    </button>
                  </td>
                  <td class="num" [class.negative]="r.tasksOverdue > 0">
                    <button
                      class="pick"
                      (click)="show(r, 'tasks', { status: 'Overdue' })"
                    >
                      {{ r.tasksOverdue }}
                    </button>
                  </td>
                  <td class="num">{{ pct(r.taskCompletionPct) }}</td>
                  <td class="num">{{ r.leadGenerationTasks }}</td>
                  <td class="num">{{ r.opportunityDevelopmentTasks }}</td>
                  <td class="num">
                    <button
                      class="pick"
                      (click)="show(r, 'tasks', { activityType: 'Call' })"
                    >
                      {{ r.calls }}
                    </button>
                  </td>
                  <td class="num">
                    <button
                      class="pick"
                      (click)="show(r, 'tasks', { activityType: 'Meeting' })"
                    >
                      {{ r.meetings }}
                    </button>
                  </td>
                  <td class="num">{{ r.followUps }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h2>Output — what the work produced</h2>
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Salesperson</th>
                <th class="num">Leads</th>
                <th class="num">Qualified</th>
                <th class="num">Deals</th>
                <th class="num">Moved on</th>
                <th class="num">Lost</th>
                <th class="num">Quotations</th>
                <th class="num">Orders won</th>
                <th class="num">Estimated value</th>
                <th class="num">Sales value</th>
              </tr>
            </thead>
            <tbody>
              @for (r of rows(); track r.employeeId) {
                <tr [class.team]="r === d.team">
                  <td>{{ r.employeeName }}</td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'leads')">
                      {{ r.leadsGenerated }}
                    </button>
                  </td>
                  <td class="num">
                    <button
                      class="pick"
                      (click)="show(r, 'leads', { status: 'Qualified' })"
                    >
                      {{ r.leadsQualified }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'opportunities')">
                      {{ r.opportunitiesGenerated }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'opportunities')">
                      {{ r.opportunitiesProgressed }}
                    </button>
                  </td>
                  <td class="num">
                    <button
                      class="pick"
                      (click)="show(r, 'opportunities', { result: 'Lost' })"
                    >
                      {{ r.opportunitiesLost }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'quotations')">
                      {{ r.quotationsSubmitted }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'orders')">
                      {{ r.ordersWon }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'opportunities')">
                      {{ money(r.estimatedValue) }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'orders')">
                      {{ money(r.actualSalesValue) }}
                    </button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h2>Quality — how good the work was</h2>
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Salesperson</th>
                <th class="num">Activity rating</th>
                <th class="num">Avg lead rating</th>
                <th class="num">Avg deal rating</th>
                <th class="num">Lead to deal</th>
                <th class="num">Deal to order</th>
                <th class="num">Tasks per deal</th>
                <th>Weakest stage</th>
              </tr>
            </thead>
            <tbody>
              @for (r of rows(); track r.employeeId) {
                <tr [class.team]="r === d.team">
                  <td>{{ r.employeeName }}</td>
                  <td class="num stars">
                    <button class="pick" (click)="show(r, 'tasks')">
                      {{ stars(r.activityRating) }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'leads')">
                      {{ r.averageLeadRating ?? '—' }}
                    </button>
                  </td>
                  <td class="num">
                    <button class="pick" (click)="show(r, 'opportunities')">
                      {{ r.averageOpportunityRating ?? '—' }}
                    </button>
                  </td>
                  <td class="num">{{ pct(r.leadToOpportunityPct) }}</td>
                  <td class="num">{{ pct(r.opportunityToOrderPct) }}</td>
                  <td class="num">{{ r.tasksPerOpportunity ?? '—' }}</td>
                  <td>{{ r.weakestStage ?? '—' }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
        <p class="muted">
          The activity rating needs at least three tasks in the month. Ratings
          are 1 to 5 stars.
        </p>
      </div>
    }

    @if (section() === 'insights' && analysis(); as a) {
      <div class="card">
        <h2>Does a better rating bring more business?</h2>
        <p>{{ a.answer }}</p>
        <div class="table-scroll">
          <table class="plain">
            <thead>
              <tr>
                <th>Lead rating</th>
                <th class="num">Leads</th>
                <th class="num">Qualified</th>
                <th class="num">Became deals</th>
                <th class="num">Won</th>
                <th class="barcell">Won</th>
              </tr>
            </thead>
            <tbody>
              @for (s of a.leadsByRating; track s.stars) {
                <tr>
                  <td class="stars">{{ s.stars }}</td>
                  <td class="num">{{ s.leads }}</td>
                  <td class="num">{{ s.qualified }}</td>
                  <td class="num">{{ s.converted }}</td>
                  <td class="num">{{ s.won }}</td>
                  <td class="barcell">
                    <div class="bar" [style.width.%]="width(s.wonPct)"></div>
                    {{ pct(s.wonPct) }}
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
        <div class="table-scroll">
          <table class="plain">
            <thead>
              <tr>
                <th>Deal rating</th>
                <th class="num">Deals</th>
                <th class="num">Open</th>
                <th class="num">Won</th>
                <th class="num">Lost</th>
                <th class="num">Won value</th>
                <th class="barcell">Win rate</th>
              </tr>
            </thead>
            <tbody>
              @for (s of a.dealsByRating; track s.stars) {
                <tr>
                  <td class="stars">{{ s.stars }}</td>
                  <td class="num">{{ s.deals }}</td>
                  <td class="num">{{ s.open }}</td>
                  <td class="num">{{ s.won }}</td>
                  <td class="num">{{ s.lost }}</td>
                  <td class="num">{{ money(s.wonValue) }}</td>
                  <td class="barcell">
                    <div
                      class="bar"
                      [style.width.%]="width(s.winRatePct)"
                    ></div>
                    {{ pct(s.winRatePct) }}
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <h2>Which tasks and activities lead somewhere</h2>
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Task or activity</th>
                <th>Category</th>
                <th class="num">Done / planned</th>
                <th class="num">Leads touched</th>
                <th class="num">Qualified</th>
                <th class="num">Became deals</th>
                <th class="num">Yield</th>
              </tr>
            </thead>
            <tbody>
              @for (y of yields(a); track y.name + (y.category ?? '')) {
                <tr>
                  <td>{{ y.name }}</td>
                  <td>{{ y.category ?? 'Activity' }}</td>
                  <td class="num">{{ y.completed }} / {{ y.tasks }}</td>
                  <td class="num">{{ y.leadsTouched }}</td>
                  <td class="num">{{ y.leadsQualified }}</td>
                  <td class="num">{{ y.leadsConverted }}</td>
                  <td class="num">{{ pct(y.yieldPct) }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
    }

    <div class="card" id="drill-panel">
      <h2>Behind the numbers</h2>
      <div class="filters">
        @for (k of kinds; track k) {
          <button
            mat-stroked-button
            [disabled]="spec().kind === k && !spec().label"
            (click)="spec.set({ kind: k })"
          >
            {{ kindLabel[k] }}
          </button>
        }
      </div>
      @if (spec().label) {
        <p>
          Showing: <strong>{{ spec().label }}</strong>
          <button mat-button (click)="spec.set({ kind: spec().kind })">
            Show all
          </button>
        </p>
      }
      @if (drill(); as dr) {
        <p class="muted">
          {{ dr.total }} {{ kindLabel[dr.kind].toLowerCase() }} match the
          filters{{
            dr.total > dr.rows.length
              ? ' (first ' + dr.rows.length + ' shown)'
              : ''
          }}.
        </p>
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Reference</th>
                <th>What</th>
                <th>Owner</th>
                <th>When</th>
                <th>Status</th>
                <th>Rating</th>
                <th class="num">Value</th>
              </tr>
            </thead>
            <tbody>
              @for (x of dr.rows; track x.id) {
                <tr>
                  <td>
                    <a class="name" [routerLink]="x.link">{{ x.reference }}</a>
                  </td>
                  <td>
                    {{ x.title }}
                    @if (x.subtitle) {
                      <div class="muted">{{ x.subtitle }}</div>
                    }
                  </td>
                  <td>{{ x.owner ?? '—' }}</td>
                  <td class="nowrap">
                    {{ x.when ? (x.when | date: 'dd MMM yyyy') : '—' }}
                  </td>
                  <td>{{ x.status }}</td>
                  <td class="stars">{{ stars(x.stars) }}</td>
                  <td class="num">{{ x.value ? money(x.value) : '—' }}</td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="7" class="empty">Nothing matches.</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </div>
  `,
})
export class PerformancePage {
  /** Which half of the Performance screen this is: the work done and its results, or what predicts results. */
  readonly section = input<'work' | 'insights'>('work');
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  protected readonly money = rupees;
  protected readonly stars = starsText;
  protected readonly kinds = KINDS;
  protected readonly kindLabel = KIND_LABEL;
  protected readonly activityTypes = ACTIVITY_TYPES;
  protected readonly starChoices = STAR_CHOICES;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });

  protected readonly from = signal(
    iso(new Date(new Date().getFullYear(), new Date().getMonth(), 1)),
  );
  protected readonly to = signal(iso(new Date()));
  protected readonly employeeId = signal<number | null>(null);
  protected readonly branchId = signal<number | null>(null);
  protected readonly regionId = signal<number | null>(null);
  protected readonly sourceId = signal<number | null>(null);
  protected readonly activityType = signal<string | null>(null);
  protected readonly taskTypeId = signal<number | null>(null);
  protected readonly leadStars = signal<number | null>(null);
  protected readonly dealStars = signal<number | null>(null);
  protected readonly stageId = signal<number | null>(null);
  protected readonly result = signal<'Won' | 'Lost' | 'Pending' | null>(null);
  /** What the "Behind the numbers" panel shows: a kind of record, narrowed by whichever number was clicked. */
  protected readonly spec = signal<DrillSpec>({ kind: 'tasks' });

  protected readonly loading = signal(false);
  protected readonly dashboard = signal<PerformanceDashboard | null>(null);
  protected readonly analysis = signal<RatingAnalysis | null>(null);
  protected readonly drill = signal<DrillResult | null>(null);
  protected readonly taskTypes = signal<TaskTypeOut[]>([]);

  protected readonly team = computed(() =>
    this.auth.hasAnyPermission([
      PRE_ACTIVITY_VIEW_TEAM,
      PRE_OPPORTUNITY_VIEW_TEAM,
      PRE_TRACKING_VIEW_TEAM,
    ]),
  );
  protected readonly rows = computed<PerformanceRow[]>(() => {
    const d = this.dashboard();
    return d ? [...d.rows, d.team] : [];
  });

  private readonly filters = computed(() => ({
    fromDate: this.from(),
    toDate: this.to(),
    employeeId: this.employeeId(),
    branchId: this.branchId(),
    regionId: this.regionId(),
    leadSourceId: this.sourceId(),
    activityType: this.activityType(),
    taskTypeId: this.taskTypeId(),
    leadStars: this.leadStars(),
    opportunityStars: this.dealStars(),
    stageId: this.stageId(),
    result: this.result(),
  }));

  constructor() {
    this.api
      .call(listTaskTypes, { includeInactive: false })
      .subscribe((t) => this.taskTypes.set(t));
    effect(() => {
      const f = this.filters();
      untracked(() => {
        this.loading.set(true);
        const done = () => this.loading.set(false);
        this.api.call(getPerformanceDashboard, f).subscribe({
          next: (d) => this.dashboard.set(d),
          complete: done,
          error: done,
        });
        this.api
          .call(getRatingAnalysis, f)
          .subscribe((a) => this.analysis.set(a));
      });
    });
    effect(() => {
      const f = this.filters();
      const spec = this.spec();
      untracked(() =>
        this.api
          .call(drillPerformance, {
            ...f,
            employeeId: spec.employeeId ?? f.employeeId,
            activityType: spec.activityType ?? f.activityType,
            result: spec.result ?? f.result,
            status: spec.status ?? null,
            kind: spec.kind,
            pageSize: 50,
          })
          .subscribe((r) => this.drill.set(r)),
      );
    });
  }

  /** A number of the dashboard was clicked: open the records it counts. */
  protected show(
    row: PerformanceRow,
    kind: Kind,
    narrow: Pick<DrillSpec, 'status' | 'activityType' | 'result'> = {},
  ): void {
    const team = row === this.dashboard()?.team;
    const bits = [
      team ? 'Whole team' : row.employeeName,
      narrow.status,
      narrow.activityType,
      narrow.result,
      KIND_LABEL[kind].toLowerCase(),
    ].filter(Boolean);
    this.spec.set({
      kind,
      employeeId: team ? undefined : row.employeeId,
      ...narrow,
      label: bits.join(' · '),
    });
    document
      .getElementById('drill-panel')
      ?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  }

  protected pct(value: string | null): string {
    return value === null || value === undefined ? '—' : `${value}%`;
  }

  protected width(value: string | null): number {
    return value ? Math.max(1, Math.min(100, Math.round(+value))) : 0;
  }

  protected yields(a: RatingAnalysis) {
    return [...a.taskYield, ...a.activityYield];
  }
}
