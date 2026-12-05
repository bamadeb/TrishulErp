import { DatePipe, DecimalPipe } from '@angular/common';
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
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatTab, MatTabContent, MatTabGroup } from '@angular/material/tabs';
import {
  ActivityRow,
  ApiClient,
  FunnelReport,
  TrishulApiModulesPresalesReportSchemasOverview as Overview,
  PipelineReport,
  TargetOut,
  TeamTodayRow,
  TravelRow,
  VisitCheckReport,
  WinLossReport,
  deleteSalesTarget,
  getActivityReport,
  getFunnelReport,
  getPipelineReport,
  getPresalesOverview,
  getTeamToday,
  getTravelReport,
  getVisitCheckReport,
  getWinLossReport,
  listSalesTargets,
  setSalesTarget,
  takePipelineSnapshot,
  withRowVersion,
} from '@trishul/core-api';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import {
  NO_PRESALES_OPTIONS,
  PRE_TARGET_MANAGE,
  PRE_TRACKING_VIEW_TEAM,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { rupees } from './presales.shared';

type TabKey =
  | 'funnel'
  | 'pipeline'
  | 'winLoss'
  | 'activities'
  | 'targets'
  | 'visits'
  | 'travel'
  | 'team';

const TAB_LABEL: Record<TabKey, string> = {
  funnel: 'Funnel',
  pipeline: 'Pipeline',
  winLoss: 'Won and lost',
  activities: 'Activities',
  targets: 'Targets',
  visits: 'Visit checks',
  travel: 'Travel',
  team: 'Team today',
};

const FLAG_TEXT: Record<string, string> = {
  noCheckIn: 'No check-in',
  outsideGeofence: 'Away from the customer',
  mockLocation: 'Mock location',
  late: 'Late',
  missed: 'Missed',
  noTarget: 'No customer location',
};

const iso = (d: Date): string => d.toISOString().slice(0, 10);

/** Pre-sales reports: how the funnel, the pipeline, the targets and the team's field work are going. */
@Component({
  selector: 'trishul-reports-page',
  imports: [
    DatePipe,
    DecimalPipe,
    ReactiveFormsModule,
    MatButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    MatTab,
    MatTabContent,
    MatTabGroup,
    HasPermission,
    PageHeader,
  ],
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
    .bar {
      height: 0.625rem;
      min-width: 2px;
      background: var(--mat-sys-primary);
      border-radius: 999px;
    }
    .bar.warn {
      background: var(--trishul-warn);
    }
    .barcell {
      width: 30%;
    }
    .flag {
      display: inline-block;
      margin: 0 0.25rem 0.125rem 0;
      padding: 0 0.5rem;
      color: var(--trishul-warn);
      background: var(--trishul-warn-container);
      border-radius: 999px;
      font: var(--mat-sys-label-small);
    }
  `,
  template: `
    <trishul-page-header
      title="Pre-sales reports"
      subtitle="How leads, deals, targets and field work are going"
    >
      <button
        mat-stroked-button
        *trishulHasPermission="targetPermission"
        (click)="snapshot()"
      >
        Take today's pipeline snapshot
      </button>
    </trishul-page-header>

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
    </div>
    @if (loading()) {
      <mat-progress-bar mode="indeterminate" />
    }

    <mat-tab-group
      animationDuration="0"
      (selectedIndexChange)="tabIndex.set($event)"
    >
      @for (key of tabs(); track key) {
        <mat-tab [label]="label[key]">
          <ng-template matTabContent>
            @switch (key) {
              @case ('funnel') {
                @if (funnel(); as f) {
                  <div class="card">
                    <h2>
                      From lead to deal
                      <span class="muted">
                        · lead to deal {{ f.leadToDealPct ?? '—' }}% · deal to
                        won {{ f.dealToWonPct ?? '—' }}%
                      </span>
                    </h2>
                    <table class="plain">
                      <tbody>
                        @for (s of f.steps; track s.label) {
                          <tr>
                            <td>{{ s.label }}</td>
                            <td class="num">{{ s.count }}</td>
                            <td class="barcell">
                              <div
                                class="bar"
                                [style.width.%]="
                                  share(s.count, f.steps[0].count)
                                "
                              ></div>
                            </td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                  <div class="card">
                    <h2>By lead source</h2>
                    <table class="plain">
                      <thead>
                        <tr>
                          <th>Source</th>
                          <th class="num">Leads</th>
                          <th class="num">Deals</th>
                          <th class="num">Won</th>
                          <th class="num">Lost</th>
                        </tr>
                      </thead>
                      <tbody>
                        @for (s of f.bySource; track s.sourceName) {
                          <tr>
                            <td>{{ s.sourceName }}</td>
                            <td class="num">{{ s.leads }}</td>
                            <td class="num">{{ s.converted }}</td>
                            <td class="num">{{ s.won }}</td>
                            <td class="num">{{ s.lost }}</td>
                          </tr>
                        } @empty {
                          <tr>
                            <td colspan="5" class="empty">
                              No leads in this period.
                            </td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                }
              }
              @case ('pipeline') {
                @if (pipeline(); as p) {
                  <div class="card">
                    <h2>
                      Open deals by stage
                      <span class="muted">
                        · {{ p.totalDeals }} deals · {{ money(p.totalValue) }} ·
                        weighted {{ money(p.totalWeighted) }} ·
                        {{ p.lateDeals }} late · {{ p.onHold }} on hold
                      </span>
                    </h2>
                    <table class="plain">
                      <thead>
                        <tr>
                          <th>Stage</th>
                          <th class="num">Deals</th>
                          <th class="num">Value</th>
                          <th class="num">Weighted</th>
                          <th class="num">Avg days</th>
                          <th class="num">Late</th>
                          <th></th>
                        </tr>
                      </thead>
                      <tbody>
                        @for (s of p.stages; track s.sequence) {
                          <tr>
                            <td>{{ s.sequence }}. {{ s.stageName }}</td>
                            <td class="num">{{ s.deals }}</td>
                            <td class="num">{{ money(s.value) }}</td>
                            <td class="num">{{ money(s.weightedValue) }}</td>
                            <td class="num">{{ s.averageDays ?? '—' }}</td>
                            <td class="num" [class.negative]="s.late > 0">
                              {{ s.late }}
                            </td>
                            <td class="barcell">
                              <div
                                class="bar"
                                [style.width.%]="share(+s.value, +p.totalValue)"
                              ></div>
                            </td>
                          </tr>
                        } @empty {
                          <tr>
                            <td colspan="7" class="empty">No open deals.</td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                  <div class="card">
                    <h2>Last 30 days</h2>
                    <table class="plain">
                      <thead>
                        <tr>
                          <th>Day</th>
                          <th class="num">Deals</th>
                          <th class="num">Value</th>
                          <th class="num">Weighted</th>
                        </tr>
                      </thead>
                      <tbody>
                        @for (t of p.trend; track t.snapshotDate) {
                          <tr>
                            <td>{{ t.snapshotDate | date: 'dd MMM' }}</td>
                            <td class="num">{{ t.deals }}</td>
                            <td class="num">{{ money(t.value) }}</td>
                            <td class="num">{{ money(t.weightedValue) }}</td>
                          </tr>
                        } @empty {
                          <tr>
                            <td colspan="4" class="empty">
                              The nightly snapshot has not run yet.
                            </td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                }
              }
              @case ('winLoss') {
                @if (winLoss(); as w) {
                  <div class="card">
                    <h2>Won and lost</h2>
                    <dl class="facts">
                      <div>
                        <dt>Won</dt>
                        <dd>
                          {{ w.wonDeals }} deals · {{ money(w.wonValue) }}
                        </dd>
                      </div>
                      <div>
                        <dt>Lost</dt>
                        <dd>
                          {{ w.lostDeals }} deals · {{ money(w.lostValue) }}
                        </dd>
                      </div>
                      <div>
                        <dt>Win rate</dt>
                        <dd>
                          {{ w.winRatePct ?? '—' }}{{ w.winRatePct ? '%' : '' }}
                        </dd>
                      </div>
                      <div>
                        <dt>Days to win</dt>
                        <dd>{{ w.averageDaysToWin ?? '—' }}</dd>
                      </div>
                    </dl>
                  </div>
                  <div class="card">
                    <h2>Why deals were lost</h2>
                    <table class="plain">
                      <tbody>
                        @for (r of w.lostReasons; track r.name) {
                          <tr>
                            <td>{{ r.name }}</td>
                            <td class="num">{{ r.deals }}</td>
                            <td class="num">{{ money(r.value) }}</td>
                          </tr>
                        } @empty {
                          <tr>
                            <td class="empty">No lost deals in this period.</td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                  <div class="card">
                    <h2>Lost to</h2>
                    <table class="plain">
                      <tbody>
                        @for (r of w.lostTo; track r.name) {
                          <tr>
                            <td>{{ r.name }}</td>
                            <td class="num">{{ r.deals }}</td>
                            <td class="num">{{ money(r.value) }}</td>
                          </tr>
                        } @empty {
                          <tr>
                            <td class="empty">No lost deals in this period.</td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                }
              }
              @case ('activities') {
                <div class="card">
                  <table class="plain wide">
                    <thead>
                      <tr>
                        <th>Salesperson</th>
                        <th class="num">Calls</th>
                        <th class="num">Visits</th>
                        <th class="num">Demos</th>
                        <th class="num">Meetings</th>
                        <th class="num">Messages</th>
                        <th class="num">Done</th>
                        <th class="num">Still planned</th>
                        <th class="num">Follow-ups overdue</th>
                        <th class="num">Leads</th>
                        <th class="num">Deals</th>
                        <th class="num">Won</th>
                      </tr>
                    </thead>
                    <tbody>
                      @for (a of activities(); track a.employeeId) {
                        <tr>
                          <td>{{ a.employeeName }}</td>
                          <td class="num">{{ a.calls }}</td>
                          <td class="num">{{ a.visits }}</td>
                          <td class="num">{{ a.demos }}</td>
                          <td class="num">{{ a.meetings }}</td>
                          <td class="num">{{ a.messages }}</td>
                          <td class="num">{{ a.completed }}</td>
                          <td class="num">{{ a.stillPlanned }}</td>
                          <td
                            class="num"
                            [class.negative]="a.followUpsOverdue > 0"
                          >
                            {{ a.followUpsOverdue }}
                          </td>
                          <td class="num">{{ a.leadsCaptured }}</td>
                          <td class="num">{{ a.dealsCreated }}</td>
                          <td class="num">{{ a.dealsWon }}</td>
                        </tr>
                      } @empty {
                        <tr>
                          <td colspan="12" class="empty">
                            No activity in this period.
                          </td>
                        </tr>
                      }
                    </tbody>
                  </table>
                </div>
              }
              @case ('targets') {
                <div class="card">
                  <h2>
                    Targets
                    <input
                      type="month"
                      aria-label="Month"
                      [value]="month()"
                      (change)="month.set($any($event.target).value)"
                      style="margin-left: 1rem"
                    />
                  </h2>
                  <ng-container *trishulHasPermission="targetPermission">
                    <form
                      [formGroup]="targetForm"
                      class="form-grid"
                      (ngSubmit)="saveTarget()"
                    >
                      <mat-form-field appearance="outline">
                        <mat-label>Salesperson</mat-label>
                        <mat-select formControlName="employeeId">
                          @for (e of options().employees; track e.id) {
                            <mat-option [value]="e.id">{{ e.name }}</mat-option>
                          }
                        </mat-select>
                      </mat-form-field>
                      <mat-form-field appearance="outline">
                        <mat-label>Brand</mat-label>
                        <mat-select formControlName="principalId">
                          @for (b of options().brands; track b.id) {
                            <mat-option [value]="b.id">{{ b.name }}</mat-option>
                          }
                        </mat-select>
                      </mat-form-field>
                      <mat-form-field appearance="outline">
                        <mat-label>Model (optional)</mat-label>
                        <mat-select formControlName="machineModelId">
                          <mat-option [value]="null">All models</mat-option>
                          @for (m of modelsOfBrand(); track m.id) {
                            <mat-option [value]="m.id">{{ m.name }}</mat-option>
                          }
                        </mat-select>
                      </mat-form-field>
                      <mat-form-field appearance="outline">
                        <mat-label>Units</mat-label>
                        <input
                          matInput
                          type="number"
                          min="0"
                          formControlName="targetUnits"
                        />
                      </mat-form-field>
                      <mat-form-field appearance="outline">
                        <mat-label>Value (₹)</mat-label>
                        <input
                          matInput
                          type="number"
                          min="0"
                          formControlName="targetValue"
                        />
                      </mat-form-field>
                      <div class="form-actions">
                        <button
                          mat-flat-button
                          type="submit"
                          [disabled]="targetForm.invalid"
                        >
                          Set target
                        </button>
                      </div>
                    </form>
                  </ng-container>
                  <table class="plain wide">
                    <thead>
                      <tr>
                        <th>Salesperson</th>
                        <th>Brand · model</th>
                        <th class="num">Units</th>
                        <th class="num">Value</th>
                        <th class="barcell">Reached</th>
                        <th></th>
                      </tr>
                    </thead>
                    <tbody>
                      @for (t of targets(); track t.id) {
                        <tr>
                          <td>{{ t.employeeName }}</td>
                          <td>
                            {{ t.principalName }} ·
                            {{ t.machineModelName ?? 'all models' }}
                          </td>
                          <td class="num">
                            {{ t.actualUnits }} / {{ t.targetUnits ?? '—' }}
                          </td>
                          <td class="num">
                            {{ money(t.actualValue) }} /
                            {{ t.targetValue ? money(t.targetValue) : '—' }}
                          </td>
                          <td class="barcell">
                            <div
                              class="bar"
                              [class.warn]="reached(t) < 50"
                              [style.width.%]="clamp(reached(t))"
                            ></div>
                            {{ reached(t) }}%
                          </td>
                          <td class="actions">
                            <button
                              mat-button
                              *trishulHasPermission="targetPermission"
                              (click)="removeTarget(t)"
                            >
                              Remove
                            </button>
                          </td>
                        </tr>
                      } @empty {
                        <tr>
                          <td colspan="6" class="empty">
                            No targets for this month.
                          </td>
                        </tr>
                      }
                    </tbody>
                  </table>
                </div>
              }
              @case ('visits') {
                @if (visits(); as v) {
                  <div class="card">
                    <h2>
                      Visits against their check-ins
                      <span class="muted"
                        >· {{ v.visits }} visits · {{ v.verified }} verified ·
                        {{ v.flagged }} to look at</span
                      >
                    </h2>
                    <table class="plain wide">
                      <thead>
                        <tr>
                          <th>Salesperson</th>
                          <th>Visit</th>
                          <th>Planned</th>
                          <th>Checked in</th>
                          <th class="num">Away (m)</th>
                          <th>Check</th>
                        </tr>
                      </thead>
                      <tbody>
                        @for (r of v.rows; track r.activityId) {
                          <tr>
                            <td>{{ r.employeeName }}</td>
                            <td>{{ r.activityType }} · {{ r.subject }}</td>
                            <td class="nowrap">
                              {{
                                r.plannedAt
                                  ? (r.plannedAt | date: 'dd MMM, HH:mm')
                                  : '—'
                              }}
                            </td>
                            <td class="nowrap">
                              {{
                                r.checkedInAt
                                  ? (r.checkedInAt | date: 'dd MMM, HH:mm')
                                  : '—'
                              }}
                            </td>
                            <td class="num">
                              {{ r.distanceFromTargetM ?? '—' }}
                            </td>
                            <td>
                              @for (f of r.flags; track f) {
                                <span class="flag">{{ flagText[f] ?? f }}</span>
                              } @empty {
                                {{ r.checkedInAt ? 'OK' : '—' }}
                              }
                            </td>
                          </tr>
                        } @empty {
                          <tr>
                            <td colspan="6" class="empty">
                              No visits in this period.
                            </td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                }
              }
              @case ('travel') {
                <div class="card">
                  <h2>Travel on sales trips</h2>
                  <table class="plain">
                    <thead>
                      <tr>
                        <th>Salesperson</th>
                        <th class="num">Trips</th>
                        <th class="num">Km</th>
                        <th class="num">Minutes</th>
                      </tr>
                    </thead>
                    <tbody>
                      @for (t of travel(); track t.employeeId) {
                        <tr>
                          <td>{{ t.employeeName }}</td>
                          <td class="num">{{ t.trips }}</td>
                          <td class="num">
                            {{ t.distanceKm | number: '1.1-1' }}
                          </td>
                          <td class="num">{{ t.minutes }}</td>
                        </tr>
                      } @empty {
                        <tr>
                          <td colspan="4" class="empty">
                            No trips in this period.
                          </td>
                        </tr>
                      }
                    </tbody>
                  </table>
                  <p class="muted">
                    Kilometres use the adjusted distance where an admin
                    corrected it, else the map distance.
                  </p>
                </div>
              }
              @case ('team') {
                <div class="card">
                  <h2>Where the team is today</h2>
                  <table class="plain wide">
                    <thead>
                      <tr>
                        <th>Salesperson</th>
                        <th>Now</th>
                        <th class="num">Visits planned</th>
                        <th class="num">Done</th>
                        <th>Last seen</th>
                        <th>Location</th>
                      </tr>
                    </thead>
                    <tbody>
                      @for (r of teamToday(); track r.employeeId) {
                        <tr>
                          <td>{{ r.employeeName }}</td>
                          <td>{{ r.state }}</td>
                          <td class="num">{{ r.plannedToday }}</td>
                          <td class="num">{{ r.doneToday }}</td>
                          <td class="nowrap">
                            {{
                              r.lastSeenAt
                                ? (r.lastSeenAt | date: 'HH:mm')
                                : '—'
                            }}
                            @if (r.batteryPct !== null) {
                              <span class="muted">
                                · battery {{ r.batteryPct }}%</span
                              >
                            }
                          </td>
                          <td>
                            @if (r.lastLatitude !== null) {
                              <a
                                target="_blank"
                                rel="noopener"
                                [href]="
                                  'https://www.google.com/maps?q=' +
                                  r.lastLatitude +
                                  ',' +
                                  r.lastLongitude
                                "
                                >Open map</a
                              >
                            } @else {
                              —
                            }
                          </td>
                        </tr>
                      } @empty {
                        <tr>
                          <td colspan="6" class="empty">
                            Nobody has anything planned or started today.
                          </td>
                        </tr>
                      }
                    </tbody>
                  </table>
                </div>
              }
            }
          </ng-template>
        </mat-tab>
      }
    </mat-tab-group>
  `,
})
export class ReportsPage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  protected readonly label = TAB_LABEL;
  protected readonly flagText = FLAG_TEXT;
  protected readonly money = rupees;
  protected readonly targetPermission = PRE_TARGET_MANAGE;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });

  protected readonly from = signal(
    iso(new Date(new Date().getFullYear(), new Date().getMonth(), 1)),
  );
  protected readonly to = signal(iso(new Date()));
  protected readonly employeeId = signal<number | null>(null);
  protected readonly month = signal(iso(new Date()).slice(0, 7));
  protected readonly tabIndex = signal(0);
  protected readonly loading = signal(false);

  protected readonly team = computed(() =>
    this.auth.hasAnyPermission([
      'pre.activity.view.team',
      'pre.opportunity.view.team',
      PRE_TRACKING_VIEW_TEAM,
    ]),
  );
  protected readonly tabs = computed<TabKey[]>(() => {
    const keys: TabKey[] = [
      'funnel',
      'pipeline',
      'winLoss',
      'activities',
      'targets',
      'visits',
      'travel',
    ];
    if (this.auth.hasPermission(PRE_TRACKING_VIEW_TEAM)) keys.push('team');
    return keys;
  });

  protected readonly overview = signal<Overview | null>(null);
  protected readonly funnel = signal<FunnelReport | null>(null);
  protected readonly pipeline = signal<PipelineReport | null>(null);
  protected readonly winLoss = signal<WinLossReport | null>(null);
  protected readonly activities = signal<ActivityRow[]>([]);
  protected readonly targets = signal<TargetOut[]>([]);
  protected readonly visits = signal<VisitCheckReport | null>(null);
  protected readonly travel = signal<TravelRow[]>([]);
  protected readonly teamToday = signal<TeamTodayRow[]>([]);

  protected readonly targetForm = new FormGroup({
    employeeId: new FormControl<number | null>(null, Validators.required),
    principalId: new FormControl<number | null>(null, Validators.required),
    machineModelId: new FormControl<number | null>(null),
    targetUnits: new FormControl<number | null>(null, Validators.min(0)),
    targetValue: new FormControl<number | null>(null, Validators.min(0)),
  });
  private readonly brand = toSignal(
    this.targetForm.controls.principalId.valueChanges,
    { initialValue: null },
  );
  protected readonly modelsOfBrand = computed(() => {
    const brand = this.brand();
    return this.options().models.filter(
      (m) => brand === null || m.principalId === brand,
    );
  });

  constructor() {
    this.api.call(getPresalesOverview).subscribe((o) => this.overview.set(o));
    effect(() => {
      const key = this.tabs()[this.tabIndex()] ?? 'funnel';
      const params = {
        fromDate: this.from(),
        toDate: this.to(),
        employeeId: this.employeeId(),
      };
      const month = this.month();
      untracked(() => this.load(key, params, month));
    });
  }

  protected share(part: number, whole: number): number {
    return whole > 0 ? Math.max(1, Math.round((part / whole) * 100)) : 0;
  }

  /** How far a target is reached: by value if it has one, else by units. */
  protected reached(t: TargetOut): number {
    return Number(t.valuePct ?? t.unitsPct ?? 0);
  }

  protected clamp(value: number): number {
    return Math.min(100, Math.max(1, value));
  }

  private load(
    key: TabKey,
    params: { fromDate: string; toDate: string; employeeId: number | null },
    month: string,
  ): void {
    this.loading.set(true);
    const done = () => this.loading.set(false);
    const api = this.api;
    switch (key) {
      case 'funnel':
        api.call(getFunnelReport, params).subscribe({
          next: (r) => this.funnel.set(r),
          complete: done,
          error: done,
        });
        break;
      case 'pipeline':
        api.call(getPipelineReport, params).subscribe({
          next: (r) => this.pipeline.set(r),
          complete: done,
          error: done,
        });
        break;
      case 'winLoss':
        api.call(getWinLossReport, params).subscribe({
          next: (r) => this.winLoss.set(r),
          complete: done,
          error: done,
        });
        break;
      case 'activities':
        api.call(getActivityReport, params).subscribe({
          next: (r) => this.activities.set(r),
          complete: done,
          error: done,
        });
        break;
      case 'targets':
        api
          .call(listSalesTargets, {
            month: `${month}-01`,
            employeeId: params.employeeId,
          })
          .subscribe({
            next: (r) => this.targets.set(r),
            complete: done,
            error: done,
          });
        break;
      case 'visits':
        api.call(getVisitCheckReport, params).subscribe({
          next: (r) => this.visits.set(r),
          complete: done,
          error: done,
        });
        break;
      case 'travel':
        api.call(getTravelReport, params).subscribe({
          next: (r) => this.travel.set(r),
          complete: done,
          error: done,
        });
        break;
      case 'team':
        api.call(getTeamToday).subscribe({
          next: (r) => this.teamToday.set(r),
          complete: done,
          error: done,
        });
        break;
    }
  }

  protected saveTarget(): void {
    const v = this.targetForm.getRawValue();
    this.api
      .call(setSalesTarget, {
        body: {
          employeeId: v.employeeId as number,
          principalId: v.principalId as number,
          machineModelId: v.machineModelId,
          periodMonth: `${this.month()}-01`,
          targetUnits: v.targetUnits,
          targetValue: v.targetValue,
        },
      })
      .subscribe(() => {
        this.targetForm.patchValue({ targetUnits: null, targetValue: null });
        this.month.update((m) => m); // reload through the effect below
        this.reloadTargets();
      });
  }

  protected removeTarget(t: TargetOut): void {
    this.api
      .call(deleteSalesTarget, { targetId: t.id }, withRowVersion(t.rowVersion))
      .subscribe(() => this.reloadTargets());
  }

  private reloadTargets(): void {
    this.api
      .call(listSalesTargets, {
        month: `${this.month()}-01`,
        employeeId: this.employeeId(),
      })
      .subscribe((r) => this.targets.set(r));
  }

  protected snapshot(): void {
    this.api.call(takePipelineSnapshot).subscribe(() =>
      this.load(
        'pipeline',
        {
          fromDate: this.from(),
          toDate: this.to(),
          employeeId: this.employeeId(),
        },
        this.month(),
      ),
    );
  }
}
