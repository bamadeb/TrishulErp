import { DatePipe, DecimalPipe } from '@angular/common';
import { LeadFeedbackCard } from './lead-feedback-card.component';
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
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';
import {
  ActivityListItem,
  ApiClient,
  LeadDetail,
  LeadFeedbackItem,
  OpportunityDetail,
  OpportunityListItem,
  assignLead,
  contactLead,
  getLead,
  listOpportunities,
  listSalesActivities,
  loseLead,
  qualifyLead,
  reopenLead,
} from '@trishul/core-api';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import {
  NO_PRESALES_OPTIONS,
  PRE_ACTIVITY_MANAGE,
  PRE_OPPORTUNITY_MANAGE,
  PRE_LEAD_ASSIGN,
  PRE_LEAD_MANAGE,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { Observable } from 'rxjs';
import { PlanActivityDialog, checkInOut } from './activity.dialogs';
import { AssignLeadData, AssignLeadDialog } from './assign-lead.dialog';
import { ConvertLeadDialog } from './opportunity-dialogs';
import { LoseLeadDialog, LoseResult, PickDialog } from './lead-dialogs';
import { LEAD_STATUS } from './presales.shared';
import { SalesOngoingTripDialog } from './sales-ongoing-trip.dialog';
import { SalesTripsPreviewDialog } from './sales-trips-preview.dialog';

/** One lead: details, what can be done next, its status history and its activities. */
@Component({
  selector: 'trishul-lead-detail-page',
  imports: [
    LeadFeedbackCard,
    RatingCard,
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatIcon,
    MatProgressBar,
    HasPermission,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    @if (lead(); as l) {
      <trishul-page-header
        [title]="l.leadNo + ' · ' + l.prospectName"
        [subtitle]="l.companyName ?? ''"
      >
        <trishul-status-badge [status]="l.status" [severities]="severity" />
        <a mat-stroked-button routerLink="trips"
          ><mat-icon>route</mat-icon>Trip history</a
        >
        @if (open()) {
          <a mat-stroked-button routerLink="edit" *trishulHasPermission="manage"
            ><mat-icon>edit</mat-icon>Edit</a
          >
          <button
            mat-stroked-button
            *trishulHasPermission="assign"
            (click)="reassign(l)"
          >
            <mat-icon>person_add</mat-icon>Assign
          </button>
          <button
            mat-stroked-button
            *trishulHasPermission="activity"
            (click)="plan(l)"
          >
            <mat-icon>event</mat-icon>Plan activity
          </button>
          @if (l.status === 'New') {
            <button
              mat-stroked-button
              *trishulHasPermission="manage"
              (click)="contact(l)"
            >
              <mat-icon>call</mat-icon>Mark contacted
            </button>
          }
          @if (l.status !== 'Qualified') {
            <button
              mat-flat-button
              *trishulHasPermission="manage"
              (click)="qualify(l)"
            >
              <mat-icon>verified</mat-icon>Qualify
            </button>
          }
          <button
            mat-stroked-button
            *trishulHasPermission="manage"
            (click)="lose(l)"
          >
            <mat-icon>thumb_down</mat-icon>Lost
          </button>
        }
        @if (l.status === 'Qualified' || l.status === 'Converted') {
          <button
            mat-flat-button
            *trishulHasPermission="deals"
            (click)="convert(l)"
          >
            <mat-icon>handshake</mat-icon
            >{{ l.status === 'Converted' ? 'Add another deal' : 'Create deal' }}
          </button>
        }
        @if (dealList().length === 1) {
          <a
            mat-stroked-button
            [routerLink]="['/presales/opportunities', dealList()[0].id]"
          >
            <mat-icon>handshake</mat-icon>Open deal
          </a>
        }
        @if (l.status === 'Lost') {
          <button
            mat-stroked-button
            *trishulHasPermission="manage"
            (click)="reopen(l)"
          >
            <mat-icon>undo</mat-icon>Reopen
          </button>
        }
      </trishul-page-header>

      @if (dealList().length) {
        <section class="card" aria-label="Deals from this lead">
          <h2>Deals from this lead</h2>
          <table class="plain">
            <tbody>
              @for (d of dealList(); track d.id) {
                <tr>
                  <td>
                    <a
                      class="name"
                      [routerLink]="['/presales/opportunities', d.id]"
                      >{{ d.opportunityNo }}</a
                    >
                  </td>
                  <td>{{ d.machineModelName ?? '—' }}</td>
                  <td>{{ d.stageName ?? '—' }}</td>
                  <td>{{ d.status }}</td>
                </tr>
              }
            </tbody>
          </table>
        </section>
      }

      <section class="card" aria-label="Trips">
        <h2>Trips</h2>
        @if (l.tripCount) {
          <p>
            <strong>{{ l.tripCount }}</strong>
            {{ l.tripCount === 1 ? 'trip' : 'trips' }} ·
            <strong>{{ l.tripKm | number: '1.0-1' }}</strong> km
            @if (l.lastTripAt) {
              · last by {{ l.lastTripBy ?? 'a salesperson' }} on
              {{ l.lastTripAt | date: 'dd MMM yyyy, hh:mm a' }}
            }
          </p>
        } @else {
          <p class="muted">
            No trips yet. They appear here once a salesperson travels for this
            lead.
          </p>
        }
        @if (l.ongoingTripBy; as by) {
          <p>
            <mat-icon inline>directions_car</mat-icon> {{ by }} is on a trip
            now.
            <button mat-button type="button" (click)="showOngoingTrip(l)">
              Show
            </button>
          </p>
        }
        @if (l.tripCount) {
          <button mat-stroked-button type="button" (click)="showTrips(l)">
            <mat-icon>list</mat-icon>Latest trips
          </button>
          <a mat-stroked-button routerLink="trips"
            ><mat-icon>route</mat-icon>All trips and routes</a
          >
        }
      </section>

      <section class="card" aria-label="Rating">
        <trishul-rating-card subject="Lead" [entityId]="l.id" />
      </section>

      <div class="card">
        <h2>Lead</h2>
        <dl class="facts">
          <div>
            <dt>Phone</dt>
            <dd>
              {{ l.phone
              }}{{ l.alternatePhone ? ' · ' + l.alternatePhone : '' }}
            </dd>
          </div>
          <div>
            <dt>Email</dt>
            <dd>{{ l.email ?? '—' }}</dd>
          </div>
          <div>
            <dt>District</dt>
            <dd>{{ l.districtName ?? '—' }}</dd>
          </div>
          <div>
            <dt>Location</dt>
            <dd>{{ l.locationText ?? '—' }}</dd>
          </div>
          <div>
            <dt>Requirement</dt>
            <dd>{{ l.requirementNote ?? '—' }}</dd>
          </div>
          <div>
            <dt>Interested in</dt>
            <dd>
              {{ l.interestedModelName ?? '—'
              }}{{ l.quantity ? ' × ' + l.quantity : '' }}
            </dd>
          </div>
          <div>
            <dt>Brand</dt>
            <dd>{{ l.principalName ?? '—' }}</dd>
          </div>
          <div>
            <dt>Expected</dt>
            <dd>
              {{
                l.expectedPurchaseMonth
                  ? (l.expectedPurchaseMonth | date: 'MMM yyyy')
                  : '—'
              }}{{
                l.expectedPurchaseNote ? ' · ' + l.expectedPurchaseNote : ''
              }}
            </dd>
          </div>
          @if (l.customerName) {
            <div>
              <dt>Existing customer</dt>
              <dd>{{ l.customerName }}</dd>
            </div>
          }
          <div>
            <dt>Source</dt>
            <dd>
              {{ l.sourceName
              }}{{ l.campaignName ? ' · ' + l.campaignName : '' }}
            </dd>
          </div>
          <div>
            <dt>Branch</dt>
            <dd>{{ l.branchName }}</dd>
          </div>
          <div>
            <dt>Assigned to</dt>
            <dd>{{ l.assignedToName ?? 'Unassigned' }}</dd>
          </div>
          @if (l.lostReason) {
            <div>
              <dt>Lost because</dt>
              <dd>{{ l.lostReason }}</dd>
            </div>
          }
          <div>
            <dt>Lead date</dt>
            <dd>
              {{ l.leadDate ? (l.leadDate | date: 'dd MMM yyyy') : '—' }}
            </dd>
          </div>
          <div>
            <dt>Captured</dt>
            <dd>{{ l.createdAt | date: 'dd MMM yyyy, HH:mm' }}</dd>
          </div>
        </dl>
      </div>

      <trishul-lead-feedback-card
        [leadId]="l.id"
        [items]="l.feedback"
        [canManage]="canManage()"
        (changed)="setFeedback($event)"
      />

      <div class="card">
        <h2>Activities ({{ activities().length }})</h2>
        <table class="plain">
          <thead>
            <tr>
              <th>Type</th>
              <th>Planned</th>
              <th>Status</th>
              <th>Outcome</th>
              <th>Notes</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (a of activities(); track a.id) {
              <tr>
                <td>{{ a.activityType }}</td>
                <td class="nowrap">
                  {{
                    a.plannedAt ? (a.plannedAt | date: 'dd MMM, HH:mm') : '—'
                  }}
                </td>
                <td>
                  {{
                    a.endedAt ? 'Done' : a.startedAt ? 'In progress' : 'Planned'
                  }}
                </td>
                <td>{{ a.outcome ?? '—' }}</td>
                <td>{{ a.notes ?? '' }}</td>
                <td class="actions">
                  @if (!a.endedAt) {
                    <button
                      mat-button
                      *trishulHasPermission="checkInPermission"
                      (click)="check(a, 'in')"
                    >
                      Check in
                    </button>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">No activities yet.</td>
              </tr>
            }
          </tbody>
        </table>
      </div>

      <div class="card">
        <h2>History</h2>
        <table class="plain">
          <thead>
            <tr>
              <th>When</th>
              <th>From</th>
              <th>To</th>
              <th>By</th>
              <th>Note</th>
            </tr>
          </thead>
          <tbody>
            @for (h of l.history; track h.changedAt) {
              <tr>
                <td class="nowrap">
                  {{ h.changedAt | date: 'dd MMM yyyy, HH:mm' }}
                </td>
                <td>{{ h.fromStatus ?? '—' }}</td>
                <td>{{ h.toStatus }}</td>
                <td>{{ h.changedBy ?? '—' }}</td>
                <td>{{ h.remarks ?? '' }}</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    } @else {
      <mat-progress-bar mode="indeterminate" />
    }
  `,
})
export class LeadDetailPage implements OnInit {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);

  protected showTrips(l: LeadDetail): void {
    this.dialog.open(SalesTripsPreviewDialog, {
      data: { leadId: l.id, label: 'Lead ' + l.leadNo },
      width: '36rem',
      maxWidth: '95vw',
    });
  }

  protected showOngoingTrip(l: LeadDetail): void {
    this.dialog.open(SalesOngoingTripDialog, {
      data: { leadId: l.id, label: 'Lead ' + l.leadNo },
      width: '32rem',
      maxWidth: '95vw',
    });
  }
  private readonly auth = inject(AuthStore);
  private readonly snack = inject(MatSnackBar);
  private readonly router = inject(Router);
  /** Route parameter `leadId`. */
  readonly leadId = input.required<number, string | number>({
    transform: Number,
  });
  protected readonly manage = PRE_LEAD_MANAGE;
  protected readonly assign = PRE_LEAD_ASSIGN;
  protected readonly activity = PRE_ACTIVITY_MANAGE;
  protected readonly deals = PRE_OPPORTUNITY_MANAGE;
  protected readonly dealList = signal<OpportunityListItem[]>([]);
  protected readonly checkInPermission = 'pre.checkin.manage';
  protected readonly severity = LEAD_STATUS;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly lead = signal<LeadDetail | null>(null);
  protected readonly activities = signal<ActivityListItem[]>([]);
  protected readonly canManage = computed(
    () => this.auth.hasPermission(PRE_LEAD_MANAGE) && this.open(),
  );
  protected setFeedback(feedback: LeadFeedbackItem[]): void {
    this.lead.update((l) => (l ? { ...l, feedback } : l));
  }
  protected readonly open = computed(() => {
    const status = this.lead()?.status;
    return status === 'New' || status === 'Contacted' || status === 'Qualified';
  });

  ngOnInit(): void {
    this.load();
  }

  private load(): void {
    this.api
      .call(getLead, { leadId: this.leadId() })
      .subscribe((l) => this.lead.set(l));
    this.api
      .call(listOpportunities, { leadId: this.leadId(), pageSize: 50 })
      .subscribe((p) => this.dealList.set(p.items));
    this.api
      .call(listSalesActivities, { leadId: this.leadId(), pageSize: 100 })
      .subscribe((p) => this.activities.set(p.items));
  }

  private run(request: Observable<LeadDetail>, message: string): void {
    request.subscribe((l) => {
      this.lead.set(l);
      this.snack.open(message, 'OK', { duration: 3000 });
    });
  }

  protected contact(l: LeadDetail): void {
    this.run(
      this.api.call(contactLead, { leadId: l.id, body: {} }),
      'Marked as contacted',
    );
  }

  protected qualify(l: LeadDetail): void {
    if (l.principalId !== null) {
      this.run(
        this.api.call(qualifyLead, { leadId: l.id, body: {} }),
        'Lead qualified',
      );
      return;
    }
    this.dialog
      .open<PickDialog, unknown, number>(PickDialog, {
        data: {
          title: 'Qualify lead',
          label: 'Brand',
          confirmText: 'Qualify',
          options: this.options().brands,
        },
      })
      .afterClosed()
      .subscribe((principalId) => {
        if (principalId) {
          this.run(
            this.api.call(qualifyLead, { leadId: l.id, body: { principalId } }),
            'Lead qualified',
          );
        }
      });
  }

  protected lose(l: LeadDetail): void {
    this.dialog
      .open<LoseLeadDialog, unknown, LoseResult>(LoseLeadDialog)
      .afterClosed()
      .subscribe((r) => {
        if (r) {
          this.run(
            this.api.call(loseLead, {
              leadId: l.id,
              body: { reasonLookupId: r.reasonLookupId, note: r.note },
            }),
            'Lead marked as lost',
          );
        }
      });
  }

  protected reopen(l: LeadDetail): void {
    this.run(
      this.api.call(reopenLead, { leadId: l.id, body: {} }),
      'Lead reopened',
    );
  }

  protected reassign(l: LeadDetail): void {
    this.dialog
      .open<AssignLeadDialog, AssignLeadData, number>(AssignLeadDialog, {
        data: { label: 'Lead ' + l.leadNo, current: l.assignedToEmployeeId },
        width: '52rem',
        maxWidth: '95vw',
      })
      .afterClosed()
      .subscribe((employeeId) => {
        if (employeeId) {
          this.run(
            this.api.call(assignLead, { leadId: l.id, body: { employeeId } }),
            'Lead assigned',
          );
        }
      });
  }

  protected convert(l: LeadDetail): void {
    this.dialog
      .open<ConvertLeadDialog, LeadDetail, OpportunityDetail>(
        ConvertLeadDialog,
        { data: l },
      )
      .afterClosed()
      .subscribe((deal) => {
        if (deal) {
          this.snack.open(`Deal ${deal.opportunityNo} created`, 'OK', {
            duration: 4000,
          });
          void this.router.navigate(['/presales/opportunities', deal.id]);
        }
      });
  }

  protected plan(l: LeadDetail): void {
    this.dialog
      .open<PlanActivityDialog, unknown, ActivityListItem>(PlanActivityDialog, {
        data: { leadId: l.id, subject: l.prospectName },
      })
      .afterClosed()
      .subscribe((a) => a && this.load());
  }

  protected check(a: ActivityListItem, direction: 'in' | 'out'): void {
    checkInOut(this.api, this.snack, a, direction, () => this.load());
  }
}
