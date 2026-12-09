import { NgTemplateOutlet } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  ApiClient,
  MetricScore,
  PerformanceCard,
  SalesPerformanceDashboard,
  getSalesPerformance,
} from '@trishul/core-api';
import {
  NO_PRESALES_OPTIONS,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { rupees } from './presales.shared';
import { RatingChip } from './rating-chip.component';
import { SalesPerformanceRules } from './sales-performance-rules.card';

type View = 'teams' | 'people' | 'managers';
type Status = 'Open' | 'On hold' | 'Won' | 'Lost';
type Choices = SalesPerformanceDashboard['options'];

const VIEWS: { key: View; label: string }[] = [
  { key: 'teams', label: 'Sales teams' },
  { key: 'people', label: 'Sales people' },
  { key: 'managers', label: 'Sales managers' },
];
const STATUSES: Status[] = ['Open', 'On hold', 'Won', 'Lost'];
const NO_CHOICES: Choices = { teams: [], managers: [], people: [] };
const iso = (d: Date): string => d.toISOString().slice(0, 10);

/** Sales performance rating: lead generation and deal conversion, each rated 1-5 by configurable rules, plus an overall rating. */
@Component({
  selector: 'trishul-sales-performance-page',
  imports: [
    NgTemplateOutlet,
    MatButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    PageHeader,
    RatingChip,
    SalesPerformanceRules,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .summary {
      display: flex;
      flex-wrap: wrap;
      gap: 1.5rem;
      align-items: center;
    }
    .summary .block {
      display: grid;
      gap: 0.25rem;
    }
    .summary .label {
      color: var(--mat-sys-on-surface-variant);
      font-size: 0.8125rem;
    }
    .views {
      display: flex;
      gap: 0.5rem;
      margin-bottom: 1rem;
    }
    tr.pickable {
      cursor: pointer;
    }
    tr.selected td {
      background: var(--mat-sys-surface-container);
    }
    .two {
      display: grid;
      /* Side by side only where each box can hold its five columns. */
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 34rem), 1fr));
      gap: 1rem;
    }
    .two > .card {
      display: flex;
      flex-direction: column;
      min-width: 0;
    }
    /* The tables line up although one box has more figures than the other. */
    .measures {
      margin-top: auto;
    }
    .figures {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr));
      gap: 0.75rem;
      margin: 0.75rem 0 1rem;
    }
    .figures dt {
      color: var(--mat-sys-on-surface-variant);
      font-size: 0.8125rem;
    }
    .figures dd {
      margin: 0;
      font-weight: 600;
    }
    .mix {
      white-space: nowrap;
    }
    .note {
      margin: 0 0 1rem;
      color: var(--mat-sys-on-surface-variant);
    }
  `,
  template: `
    <trishul-page-header
      title="Sales performance rating"
      subtitle="Lead generation and deal conversion, rated 1 to 5 by your own rules"
    />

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
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Sales team</mat-label>
        <mat-select [value]="teamId()" (valueChange)="teamId.set($event)">
          <mat-option [value]="null">All</mat-option>
          @for (o of choices().teams; track o.id) {
            <mat-option [value]="o.id">{{ o.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Sales manager</mat-label>
        <mat-select [value]="managerId()" (valueChange)="managerId.set($event)">
          <mat-option [value]="null">All</mat-option>
          @for (o of choices().managers; track o.id) {
            <mat-option [value]="o.id">{{ o.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Sales person</mat-label>
        <mat-select
          [value]="employeeId()"
          (valueChange)="employeeId.set($event)"
        >
          <mat-option [value]="null">All</mat-option>
          @for (o of choices().people; track o.id) {
            <mat-option [value]="o.id">{{ o.name }}</mat-option>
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
        <mat-label>Opportunity status</mat-label>
        <mat-select [value]="status()" (valueChange)="status.set($event)">
          <mat-option [value]="null">Any</mat-option>
          @for (s of statuses; track s) {
            <mat-option [value]="s">{{ s }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
    </div>
    @if (loading()) {
      <mat-progress-bar mode="indeterminate" />
    }

    @if (data(); as d) {
      <div class="card">
        <h2>Overall</h2>
        <div class="summary">
          <div class="block">
            <span class="label">Overall rating</span>
            <trishul-rating-chip
              [rating]="d.everyone.overall.rating"
              [indicator]="d.everyone.overall.indicator"
              [score]="d.everyone.overall.score"
            />
          </div>
          <div class="block">
            <span class="label">Lead generation and follow-up</span>
            <trishul-rating-chip
              [rating]="d.everyone.lead.rating"
              [indicator]="d.everyone.lead.indicator"
              [score]="d.everyone.lead.score"
            />
          </div>
          <div class="block">
            <span class="label">Opportunity and deal conversion</span>
            <trishul-rating-chip
              [rating]="d.everyone.deal.rating"
              [indicator]="d.everyone.deal.indicator"
              [score]="d.everyone.deal.score"
            />
          </div>
          <div class="block">
            <span class="label">People in view</span>
            <strong>{{ d.everyone.people }}</strong>
          </div>
          <div class="block">
            <span class="label">Won</span>
            <strong>{{ money(d.everyone.dealFigures.wonValue) }}</strong>
          </div>
          <div class="block">
            <span class="label">In the pipeline</span>
            <strong>{{ money(d.everyone.dealFigures.pipelineValue) }}</strong>
          </div>
        </div>
      </div>

      <div class="views">
        @for (v of views; track v.key) {
          <button
            mat-stroked-button
            [disabled]="view() === v.key"
            (click)="switchTo(v.key)"
          >
            {{ v.label }}
          </button>
        }
      </div>

      <div class="card">
        <h2>{{ viewLabel() }}</h2>
        <p class="note">
          Pick a row to see the figures and how each rating was worked out.
        </p>
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>{{ view() === 'people' ? 'Sales person' : 'Name' }}</th>
                @if (view() === 'people') {
                  <th>Team / manager</th>
                } @else {
                  <th class="num">People</th>
                }
                <th>Lead generation and follow-up</th>
                <th>Deal conversion</th>
                <th>Overall</th>
                @if (view() !== 'people') {
                  <th>People rated good / average / poor</th>
                }
                <th class="num">Leads</th>
                <th class="num">Won</th>
                <th class="num">Won value</th>
              </tr>
            </thead>
            <tbody>
              @for (c of cards(); track c.id) {
                <tr
                  class="pickable"
                  [class.selected]="selected()?.id === c.id"
                  (click)="select(c)"
                >
                  <td>{{ c.name }}</td>
                  @if (view() === 'people') {
                    <td class="muted">{{ c.parent ?? '—' }}</td>
                  } @else {
                    <td class="num">{{ c.people }}</td>
                  }
                  <td>
                    <trishul-rating-chip
                      [rating]="c.lead.rating"
                      [indicator]="c.lead.indicator"
                      [score]="c.lead.score"
                    />
                  </td>
                  <td>
                    <trishul-rating-chip
                      [rating]="c.deal.rating"
                      [indicator]="c.deal.indicator"
                      [score]="c.deal.score"
                    />
                  </td>
                  <td>
                    <trishul-rating-chip
                      [rating]="c.overall.rating"
                      [indicator]="c.overall.indicator"
                      [score]="c.overall.score"
                    />
                  </td>
                  @if (view() !== 'people') {
                    <td class="mix">
                      @if (c.members; as m) {
                        🟢 {{ m.green }} · 🟡 {{ m.yellow }} · 🔴 {{ m.red }}
                        @if (m.unrated) {
                          · ⚪ {{ m.unrated }}
                        }
                      }
                    </td>
                  }
                  <td class="num">{{ c.leadFigures.leadsGenerated }}</td>
                  <td class="num">{{ c.dealFigures.won }}</td>
                  <td class="num">{{ money(c.dealFigures.wonValue) }}</td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="9" class="empty">
                    Nobody matches these filters.
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>

      @if (selected(); as c) {
        <div class="two">
          <div class="card">
            <h2>
              {{ c.name }}: lead generation and follow-up
              <trishul-rating-chip
                [rating]="c.lead.rating"
                [indicator]="c.lead.indicator"
                [score]="c.lead.score"
              />
            </h2>
            <dl class="figures">
              <div>
                <dt>Leads generated</dt>
                <dd>{{ c.leadFigures.leadsGenerated }}</dd>
              </div>
              <div>
                <dt>Qualified</dt>
                <dd>{{ c.leadFigures.leadsQualified }}</dd>
              </div>
              <div>
                <dt>Converted to deals</dt>
                <dd>{{ c.leadFigures.leadsConverted }}</dd>
              </div>
              <div>
                <dt>Follow-up activities</dt>
                <dd>
                  {{ c.leadFigures.activitiesCompleted }} done of
                  {{ c.leadFigures.activities }}
                </dd>
              </div>
              <div>
                <dt>Calls</dt>
                <dd>{{ c.leadFigures.calls }}</dd>
              </div>
              <div>
                <dt>Meetings, visits, demos</dt>
                <dd>{{ c.leadFigures.meetings }}</dd>
              </div>
              <div>
                <dt>Emails</dt>
                <dd>{{ c.leadFigures.emails }}</dd>
              </div>
              <div>
                <dt>Other interactions</dt>
                <dd>{{ c.leadFigures.otherInteractions }}</dd>
              </div>
              <div>
                <dt>Average lead rating</dt>
                <dd>{{ c.leadFigures.averageLeadRating ?? '—' }}</dd>
              </div>
            </dl>
            <ng-container
              [ngTemplateOutlet]="metrics"
              [ngTemplateOutletContext]="{ s: c.lead }"
            />
          </div>

          <div class="card">
            <h2>
              {{ c.name }}: opportunity and deal conversion
              <trishul-rating-chip
                [rating]="c.deal.rating"
                [indicator]="c.deal.indicator"
                [score]="c.deal.score"
              />
            </h2>
            <dl class="figures">
              <div>
                <dt>Opportunities created</dt>
                <dd>{{ c.dealFigures.opportunitiesCreated }}</dd>
              </div>
              <div>
                <dt>In progress</dt>
                <dd>{{ c.dealFigures.inProgress }}</dd>
              </div>
              <div>
                <dt>Under negotiation</dt>
                <dd>{{ c.dealFigures.underNegotiation }}</dd>
              </div>
              <div>
                <dt>Won</dt>
                <dd>{{ c.dealFigures.won }}</dd>
              </div>
              <div>
                <dt>Lost</dt>
                <dd>{{ c.dealFigures.lost }}</dd>
              </div>
              <div>
                <dt>Potential deal value</dt>
                <dd>{{ money(c.dealFigures.potentialValue) }}</dd>
              </div>
              <div>
                <dt>Pipeline value</dt>
                <dd>{{ money(c.dealFigures.pipelineValue) }}</dd>
              </div>
              <div>
                <dt>Actual revenue</dt>
                <dd>{{ money(c.dealFigures.wonValue) }}</dd>
              </div>
              <div>
                <dt>Value lost</dt>
                <dd>{{ money(c.dealFigures.lostValue) }}</dd>
              </div>
              <div>
                <dt>Conversion rate</dt>
                <dd>{{ pct(c.dealFigures.conversionPct) }}</dd>
              </div>
              <div>
                <dt>Win rate</dt>
                <dd>{{ pct(c.dealFigures.winRatePct) }}</dd>
              </div>
              <div>
                <dt>Average deal rating</dt>
                <dd>{{ c.dealFigures.averageDealRating ?? '—' }}</dd>
              </div>
            </dl>
            <ng-container
              [ngTemplateOutlet]="metrics"
              [ngTemplateOutletContext]="{ s: c.deal }"
            />
          </div>
        </div>
      }
    }

    <trishul-sales-performance-rules (saved)="reload()" />

    <ng-template #metrics let-s="s">
      <div class="table-scroll measures">
        <table class="plain">
          <thead>
            <tr>
              <th>Measure</th>
              <th class="num">Actual</th>
              <th class="num">1 star → 5 stars</th>
              <th class="num">Score</th>
              <th class="num">Weight</th>
            </tr>
          </thead>
          <tbody>
            @for (m of s.metrics; track m.code) {
              <tr>
                <td>{{ m.name }}</td>
                <td class="num">{{ shown(m) }}</td>
                <td class="num muted">{{ target(m) }}</td>
                <td class="num">{{ m.score ?? 'not counted' }}</td>
                <td class="num">{{ m.weight }}</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </ng-template>
  `,
})
export class SalesPerformancePage {
  private readonly api = inject(ApiClient);
  protected readonly money = rupees;
  protected readonly views = VIEWS;
  protected readonly statuses = STATUSES;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });

  protected readonly from = signal(
    iso(new Date(new Date().getFullYear(), new Date().getMonth(), 1)),
  );
  protected readonly to = signal(iso(new Date()));
  protected readonly teamId = signal<number | null>(null);
  protected readonly managerId = signal<number | null>(null);
  protected readonly employeeId = signal<number | null>(null);
  protected readonly sourceId = signal<number | null>(null);
  protected readonly status = signal<Status | null>(null);
  protected readonly view = signal<View>('teams');
  protected readonly loading = signal(false);
  protected readonly data = signal<SalesPerformanceDashboard | null>(null);
  protected readonly selected = signal<PerformanceCard | null>(null);
  private readonly refresh = signal(0);

  /** The dropdown lists of the first, unfiltered answer, so picking a team does not empty the other lists. */
  private readonly firstChoices = signal<Choices | null>(null);
  protected readonly choices = computed<Choices>(
    () => this.firstChoices() ?? this.data()?.options ?? NO_CHOICES,
  );

  protected readonly cards = computed<PerformanceCard[]>(() => {
    const d = this.data();
    return d ? d[this.view()] : [];
  });
  protected readonly viewLabel = computed(
    () => VIEWS.find((v) => v.key === this.view())?.label ?? '',
  );

  constructor() {
    effect(() => {
      const query = {
        fromDate: this.from(),
        toDate: this.to(),
        teamId: this.teamId(),
        managerId: this.managerId(),
        employeeId: this.employeeId(),
        leadSourceId: this.sourceId(),
        opportunityStatus: this.status(),
      };
      this.refresh();
      untracked(() => {
        this.loading.set(true);
        const done = () => this.loading.set(false);
        this.api.call(getSalesPerformance, query).subscribe({
          next: (d) => {
            this.data.set(d);
            this.firstChoices.update((c) => c ?? d.options);
            const keep = this.selected();
            this.selected.set(
              keep
                ? (d[this.view()].find((x) => x.id === keep.id) ?? null)
                : null,
            );
          },
          complete: done,
          error: done,
        });
      });
    });
  }

  protected switchTo(view: View): void {
    this.view.set(view);
    this.selected.set(null);
  }

  protected select(card: PerformanceCard): void {
    this.selected.set(this.selected()?.id === card.id ? null : card);
  }

  protected reload(): void {
    this.refresh.update((n) => n + 1);
  }

  protected pct(value: string | null): string {
    return value === null || value === undefined ? '—' : `${value}%`;
  }

  /** A measure's value with its unit: 62.5%, 4.0 / 5, 3.2 a month. */
  protected shown(m: MetricScore): string {
    if (m.value === null || m.value === undefined) return '—';
    if (m.unit === 'pct') return `${m.value}%`;
    return m.unit === 'stars' ? `${m.value} / 5` : `${m.value} a month`;
  }

  protected target(m: MetricScore): string {
    const suffix = m.unit === 'pct' ? '%' : '';
    return `${m.floorValue}${suffix} → ${m.targetValue}${suffix}`;
  }
}
