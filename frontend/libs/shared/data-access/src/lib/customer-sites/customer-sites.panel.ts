import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { MatTooltipModule } from '@angular/material/tooltip';
import {
  ApiClient,
  CustomerSiteOut,
  listCustomerSites,
} from '@trishul/core-api';
import { catchError, filter, of } from 'rxjs';
import {
  StateChoice,
  mapsUrl,
  openCustomerSiteDialog,
} from './customer-site.dialog';

/** A customer's offices, operating sites and projects: where each is, whether its GPS location is known and how
 * many machines work there. Used on the customer screen. */
@Component({
  selector: 'trishul-customer-sites-panel',
  imports: [
    DatePipe,
    DecimalPipe,
    MatButtonModule,
    MatIconModule,
    MatTooltipModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="head">
      <h2>Sites</h2>
      @if (canManage()) {
        <button mat-stroked-button type="button" (click)="edit(null)">
          <mat-icon>add_location_alt</mat-icon>Add site
        </button>
      }
    </div>
    <p class="hint">
      Offices, mines, plants and projects of this customer. Engineers go to the
      site of a call; its GPS location tells the app when they have reached it.
    </p>
    @if (sites() === null) {
      <p class="hint">Loading…</p>
    } @else if (sites()!.length === 0) {
      <p class="empty">No sites yet.</p>
    } @else {
      <table>
        <thead>
          <tr>
            <th>Site</th>
            <th>Address</th>
            <th>GPS location</th>
            <th class="num">Machines</th>
            @if (canManage()) {
              <th></th>
            }
          </tr>
        </thead>
        <tbody>
          @for (s of sites(); track s.id) {
            <tr [class.inactive]="!s.isActive">
              <td>
                <div class="name">{{ s.siteName }}</div>
                <span
                  class="chip"
                  [class.site]="s.siteType === 'Site'"
                  [class.project]="s.siteType === 'Project'"
                  >{{ s.siteType }}</span
                >
                @if (!s.isActive) {
                  <span class="chip off">Inactive</span>
                }
              </td>
              <td>
                {{ s.address }}
                @if (s.stateName) {
                  <div class="muted">{{ s.stateName }}</div>
                }
                @if (s.siteContactName || s.siteContactPhone) {
                  <div class="muted">
                    {{ s.siteContactName }} {{ s.siteContactPhone }}
                  </div>
                }
              </td>
              <td>
                @if (s.latitude !== null && s.longitude !== null) {
                  <a
                    [href]="maps(s.latitude, s.longitude)"
                    target="_blank"
                    rel="noopener"
                  >
                    {{ s.latitude | number: '1.5-5' }},
                    {{ s.longitude | number: '1.5-5' }}
                  </a>
                  <div
                    class="muted"
                    [matTooltip]="
                      s.locationAccuracyM
                        ? 'Phone accuracy ' + s.locationAccuracyM + ' m'
                        : ''
                    "
                  >
                    {{ s.locationSetByName ?? '' }}
                    {{
                      s.locationSetAt ? (s.locationSetAt | date: 'd MMM y') : ''
                    }}
                  </div>
                } @else {
                  <span class="missing">Not set</span>
                }
              </td>
              <td class="num">{{ s.machineCount }}</td>
              @if (canManage()) {
                <td class="act">
                  <button mat-button type="button" (click)="edit(s)">
                    Edit
                  </button>
                </td>
              }
            </tr>
          }
        </tbody>
      </table>
    }
  `,
  styles: `
    .head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
    }
    h2 {
      margin: 0;
      font: var(--mat-sys-title-medium);
    }
    .hint,
    .empty,
    .muted {
      color: var(--mat-sys-on-surface-variant);
    }
    .hint {
      margin: 0.25rem 0 0.75rem;
      font: var(--mat-sys-body-small);
    }
    .muted {
      font: var(--mat-sys-body-small);
    }
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th,
    td {
      text-align: left;
      padding: 0.5rem;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      vertical-align: top;
    }
    th {
      font: var(--mat-sys-label-medium);
      color: var(--mat-sys-on-surface-variant);
    }
    .num {
      text-align: right;
    }
    .act {
      text-align: right;
      white-space: nowrap;
    }
    .name {
      font-weight: 500;
    }
    .chip {
      display: inline-block;
      margin: 0.15rem 0.25rem 0 0;
      padding: 0 0.5rem;
      border-radius: 1rem;
      font: var(--mat-sys-label-small);
      background: var(--mat-sys-surface-container-high);
    }
    .chip.site {
      background: var(--mat-sys-primary-container);
      color: var(--mat-sys-on-primary-container);
    }
    .chip.project {
      background: var(--mat-sys-tertiary-container);
      color: var(--mat-sys-on-tertiary-container);
    }
    .chip.off {
      background: var(--mat-sys-error-container);
      color: var(--mat-sys-on-error-container);
    }
    .missing {
      color: var(--mat-sys-error);
      font: var(--mat-sys-body-small);
    }
    tr.inactive td {
      opacity: 0.6;
    }
  `,
})
export class CustomerSitesPanel {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);

  readonly customerId = input.required<number>();
  readonly customerName = input('');
  readonly canManage = input(false);
  readonly states = input<readonly StateChoice[]>([]);
  /** A site was added or changed. */
  readonly changed = output<CustomerSiteOut>();

  protected readonly sites = signal<CustomerSiteOut[] | null>(null);
  protected readonly maps = mapsUrl;

  constructor() {
    effect(() => {
      const id = this.customerId();
      untracked(() => this.load(id));
    });
  }

  protected edit(site: CustomerSiteOut | null): void {
    openCustomerSiteDialog(this.dialog, {
      customerId: this.customerId(),
      customerName: this.customerName(),
      site: site ?? undefined,
      states: this.states(),
    })
      .pipe(filter((s): s is CustomerSiteOut => !!s))
      .subscribe((saved) => {
        this.changed.emit(saved);
        this.load(this.customerId());
      });
  }

  private load(customerId: number): void {
    this.sites.set(null);
    this.api
      .call(listCustomerSites, { customerId, includeInactive: true })
      .pipe(catchError(() => of([] as CustomerSiteOut[])))
      .subscribe((rows) => this.sites.set(rows));
  }
}
