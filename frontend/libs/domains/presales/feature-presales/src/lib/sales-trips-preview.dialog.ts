import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  inject,
  signal,
} from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { MatProgressBarModule } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  LeadTripHistoryItem,
  listLeadTrips,
  listOpportunityTrips,
} from '@trishul/core-api';

export interface SalesTripsPreviewData {
  /** Exactly one of these names what the trips are for. */
  leadId?: number;
  opportunityId?: number;
  /** The lead or deal number shown in the dialog. */
  label: string;
}

/** How many of the latest trips the preview lists; the full history is one click away. */
const PREVIEW_COUNT = 5;
const IN_PROGRESS = 'In progress';

/** The latest few trips made for a lead or a deal, with a link to the full history and route maps. */
@Component({
  selector: 'trishul-sales-trips-preview-dialog',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatDialogModule,
    MatButtonModule,
    MatIconModule,
    MatProgressBarModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Trips</h2>
    <mat-dialog-content>
      <p class="sub">
        {{ data.label }} ·
        @if (loading()) {
          loading…
        } @else {
          {{ total() }} {{ total() === 1 ? 'trip' : 'trips' }}
          @if (total() > latest().length) {
            · latest {{ latest().length }}
          }
        }
      </p>
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" aria-label="Loading trips" />
      } @else if (error()) {
        <p class="msg error" role="alert">
          <mat-icon inline>error_outline</mat-icon> {{ error() }}
        </p>
      } @else if (!latest().length) {
        <p class="muted">No trips yet.</p>
      } @else {
        <table>
          <thead>
            <tr>
              <th>Salesperson</th>
              <th>Visit</th>
              <th>Started</th>
              <th class="num">Km</th>
            </tr>
          </thead>
          <tbody>
            @for (t of latest(); track t.id) {
              <tr>
                <td>{{ t.engineerName ?? '—' }}</td>
                <td>{{ t.activityType }}</td>
                <td>
                  {{ t.startAt | date: 'dd MMM yyyy, hh:mm a' }}
                  @if (t.status === running) {
                    <span class="live">· on a trip now</span>
                  }
                </td>
                <td class="num">
                  {{
                    t.effectiveDistanceKm === null
                      ? '—'
                      : (t.effectiveDistanceKm | number: '1.0-1')
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <a mat-button mat-dialog-close [routerLink]="historyLink()"
        >View all &amp; routes</a
      >
      <button mat-button mat-dialog-close>Close</button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 1rem;
      color: var(--mat-sys-on-surface-variant);
    }
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th {
      text-align: left;
      font: var(--mat-sys-label-small);
      color: var(--mat-sys-on-surface-variant);
    }
    th,
    td {
      padding: 0.375rem 0.5rem 0.375rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
    .num {
      text-align: right;
    }
    .live {
      color: var(--mat-sys-primary);
      font-weight: 600;
    }
    .muted {
      color: var(--mat-sys-on-surface-variant);
    }
    .msg {
      display: flex;
      align-items: center;
      gap: 0.375rem;
      margin: 0;
    }
    .error {
      color: var(--mat-sys-error);
    }
  `,
})
export class SalesTripsPreviewDialog implements OnInit {
  protected readonly data = inject<SalesTripsPreviewData>(MAT_DIALOG_DATA);
  private readonly api = inject(ApiClient);

  protected readonly running = IN_PROGRESS;
  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly total = signal(0);
  protected readonly latest = signal<LeadTripHistoryItem[]>([]);

  protected historyLink(): string[] {
    return this.data.opportunityId !== undefined
      ? ['/presales/opportunities', String(this.data.opportunityId), 'trips']
      : ['/presales/leads', String(this.data.leadId), 'trips'];
  }

  ngOnInit(): void {
    const request =
      this.data.opportunityId !== undefined
        ? this.api.call(listOpportunityTrips, {
            opportunityId: this.data.opportunityId,
          })
        : this.api.call(listLeadTrips, { leadId: this.data.leadId ?? 0 });
    request.subscribe({
      next: (trips) => {
        // The API sends oldest first; the newest are what matter here.
        const newest = [...trips].sort((a, b) =>
          b.startAt.localeCompare(a.startAt),
        );
        this.total.set(newest.length);
        this.latest.set(newest.slice(0, PREVIEW_COUNT));
        this.loading.set(false);
      },
      error: () => {
        this.error.set('Could not load the trips. Please try again.');
        this.loading.set(false);
      },
    });
  }
}
