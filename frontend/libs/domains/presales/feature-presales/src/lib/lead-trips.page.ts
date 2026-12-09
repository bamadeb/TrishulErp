import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  LeadTripHistoryItem,
  TripRoute,
  getLead,
  getOpportunity,
  getTripRoute,
  listLeadTrips,
  listOpportunityTrips,
} from '@trishul/core-api';
import { PageHeader, TripRouteMap } from '@trishul/shared-ui';
import { catchError, map, of, switchMap } from 'rxjs';

/** Status a trip has while it is running (the trk engine's IN_PROGRESS). */
const IN_PROGRESS = 'In progress';

/**
 * Trips the salespeople made for one lead (and the deal it became), or for one deal: who went, when,
 * how far, and the GPS route on a map. Trips are started and stopped from the mobile app; this page
 * only shows them. The route carries either `leadId` or `opportunityId`.
 */
@Component({
  selector: 'trishul-lead-trips-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatIcon,
    MatProgressBar,
    PageHeader,
    TripRouteMap,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .summary {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 2rem;
      margin: 0 0 1rem;
      font: var(--mat-sys-body-medium);
    }
    .summary strong {
      font: var(--mat-sys-title-medium);
    }
    .trip {
      margin-bottom: 1rem;
      padding: 1rem;
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: 12px;
      background: var(--mat-sys-surface);
    }
    .trip-head {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 0.25rem 1rem;
    }
    .trip-head h3 {
      margin: 0;
      font: var(--mat-sys-title-small);
    }
    .facts {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr));
      gap: 0.5rem 1rem;
      margin: 0.75rem 0;
    }
    .facts dt {
      font: var(--mat-sys-label-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .facts dd {
      margin: 0;
    }
    .live {
      color: var(--mat-sys-primary);
      font-weight: 600;
    }
    .review {
      color: var(--mat-sys-error);
    }
  `,
  template: `
    <trishul-page-header title="Trip history" [subtitle]="subtitle()">
      @if (opportunityId() !== undefined) {
        <a
          mat-stroked-button
          [routerLink]="['/presales/opportunities', opportunityId()]"
          ><mat-icon>arrow_back</mat-icon>Back to deal</a
        >
      } @else {
        <a mat-stroked-button [routerLink]="['/presales/leads', leadId()]"
          ><mat-icon>arrow_back</mat-icon>Back to lead</a
        >
      }
    </trishul-page-header>

    @if (trips() === undefined) {
      <mat-progress-bar mode="indeterminate" />
    } @else if (!trips()!.length) {
      <p class="empty">
        No trips yet. A salesperson starts a trip from the mobile app when they
        head out for this {{ opportunityId() !== undefined ? 'deal' : 'lead' }}.
      </p>
    } @else {
      <p class="summary">
        <span
          ><strong>{{ trips()!.length }}</strong> trips</span
        >
        <span
          ><strong>{{ totalKm() | number: '1.0-1' }}</strong> km in total</span
        >
      </p>
      @for (t of trips(); track t.id) {
        <section class="trip">
          <div class="trip-head">
            <h3>{{ t.engineerName ?? 'Salesperson' }}</h3>
            <span class="muted"
              >{{ t.activityType }} ·
              {{ t.startAt | date: 'dd MMM yyyy, HH:mm' }}</span
            >
            @if (isRunning(t)) {
              <span class="live">On a trip now</span>
            }
          </div>
          <dl class="facts">
            <div>
              <dt>Distance</dt>
              <dd>
                {{
                  t.effectiveDistanceKm === null
                    ? '—'
                    : (t.effectiveDistanceKm | number: '1.0-1') + ' km'
                }}
              </dd>
            </div>
            <div>
              <dt>Duration</dt>
              <dd>
                {{
                  t.durationMinutes === null ? '—' : t.durationMinutes + ' min'
                }}
              </dd>
            </div>
            <div>
              <dt>Vehicle</dt>
              <dd>{{ t.vehicleType ?? '—' }}</dd>
            </div>
            <div>
              <dt>Ended</dt>
              <dd>
                {{ t.endAt ? (t.endAt | date: 'dd MMM, HH:mm') : '—' }}
              </dd>
            </div>
          </dl>
          @if (t.needsReview) {
            <p class="review">
              {{ t.untrackedKm | number: '1.0-1' }} km had no GPS: a team lead
              should check the distance.
            </p>
          }
          @if (t.remarks) {
            <p class="muted">{{ t.remarks }}</p>
          }
          @if (t.isGpsTracked) {
            @if (routes()[t.id]; as r) {
              <trishul-trip-route-map
                [points]="r.points"
                [finished]="!isRunning(t)"
              />
            } @else {
              <button mat-stroked-button (click)="showRoute(t)">
                <mat-icon>route</mat-icon>Show route
              </button>
            }
          }
        </section>
      }
    }
  `,
})
export class LeadTripsPage {
  private readonly api = inject(ApiClient);
  /** Route parameter `leadId` (lead trips). */
  readonly leadId = input<number | undefined, string | number | undefined>(
    undefined,
    { transform: (v) => (v === undefined ? undefined : Number(v)) },
  );
  /** Route parameter `opportunityId` (deal trips). */
  readonly opportunityId = input<
    number | undefined,
    string | number | undefined
  >(undefined, { transform: (v) => (v === undefined ? undefined : Number(v)) });

  /** What the trips belong to: the lead or the deal named by the route. */
  private readonly subject$ = toObservable(
    computed(() => ({
      leadId: this.leadId(),
      opportunityId: this.opportunityId(),
    })),
  );
  private readonly header = toSignal(
    this.subject$.pipe(
      switchMap(({ leadId, opportunityId }) => {
        if (opportunityId !== undefined) {
          return this.api.call(getOpportunity, { opportunityId }).pipe(
            map((d) => d.opportunityNo + ' · ' + d.customerName),
            catchError(() => of('')),
          );
        }
        if (leadId !== undefined) {
          return this.api.call(getLead, { leadId }).pipe(
            map((l) => l.leadNo + ' · ' + l.prospectName),
            catchError(() => of('')),
          );
        }
        return of('');
      }),
    ),
    { initialValue: '' },
  );
  protected readonly subtitle = computed(() => this.header());
  /** Oldest first, as the API sends them; undefined while loading. */
  protected readonly trips = toSignal(
    this.subject$.pipe(
      switchMap(({ leadId, opportunityId }) => {
        const request =
          opportunityId !== undefined
            ? this.api.call(listOpportunityTrips, { opportunityId })
            : this.api.call(listLeadTrips, { leadId: leadId ?? 0 });
        return request.pipe(catchError(() => of<LeadTripHistoryItem[]>([])));
      }),
    ),
  );
  protected readonly routes = signal<Record<number, TripRoute>>({});

  protected isRunning(trip: LeadTripHistoryItem): boolean {
    return trip.status === IN_PROGRESS;
  }

  protected totalKm(): number {
    return (this.trips() ?? []).reduce(
      (sum, t) => sum + (t.effectiveDistanceKm ?? 0),
      0,
    );
  }

  protected showRoute(trip: LeadTripHistoryItem): void {
    this.api
      .call(getTripRoute, { tripId: trip.id })
      .subscribe((route) =>
        this.routes.update((all) => ({ ...all, [trip.id]: route })),
      );
  }
}
