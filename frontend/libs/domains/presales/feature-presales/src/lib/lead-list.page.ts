import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import { ApiClient, ListLeads$Params, listLeads } from '@trishul/core-api';
import { HasPermission } from '@trishul/core-auth';
import {
  NO_PRESALES_OPTIONS,
  PRE_LEAD_MANAGE,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged } from 'rxjs';
import { starsText } from './rating-card.component';
import { LEAD_STATUS, LEAD_STATUSES, pagedList } from './presales.shared';

/** Leads: enquiries before they are qualified. A salesperson sees their own; a manager sees the branch. */
@Component({
  selector: 'trishul-lead-list-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatIcon,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatPaginator,
    MatProgressBar,
    HasPermission,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <trishul-page-header
      title="Leads"
      subtitle="Enquiries and referrals before they become deals"
    >
      <a mat-flat-button routerLink="new" *trishulHasPermission="manage"
        ><mat-icon>add</mat-icon>New lead</a
      >
    </trishul-page-header>
    <div class="filters">
      <mat-form-field
        class="search"
        appearance="outline"
        subscriptSizing="dynamic"
      >
        <mat-icon matPrefix>search</mat-icon>
        <input
          matInput
          type="search"
          placeholder="Name, firm, phone or lead no"
          aria-label="Search leads"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Status</mat-label>
        <mat-select
          multiple
          [value]="query().status ?? []"
          (valueChange)="update({ status: $event })"
        >
          @for (s of statuses; track s) {
            <mat-option [value]="s">{{ s }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Source</mat-label>
        <mat-select
          [value]="query().sourceId ?? null"
          (valueChange)="update({ sourceId: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          @for (s of options().sources; track s.id) {
            <mat-option [value]="s.id">{{ s.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Assigned to</mat-label>
        <mat-select
          [value]="query().assignedToEmployeeId ?? null"
          (valueChange)="update({ assignedToEmployeeId: $event })"
        >
          <mat-option [value]="null">Anyone</mat-option>
          @for (e of options().owners; track e.id) {
            <mat-option [value]="e.id">{{ e.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Show</mat-label>
        <mat-select [value]="view()" (valueChange)="setView($event)">
          <mat-option value="all">All leads</mat-option>
          <mat-option value="followUp">Follow-up due</mat-option>
          <mat-option value="unassigned">Unassigned</mat-option>
        </mat-select>
      </mat-form-field>
    </div>

    <div class="table-card">
      <div class="progress">
        @if (list.loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table class="plain wide">
          <thead>
            <tr>
              <th>Lead</th>
              <th>Prospect</th>
              <th>Phone</th>
              <th>Interested in</th>
              <th>Source · branch</th>
              <th>Assigned to</th>
              <th>Next follow-up</th>
              <th>Rating</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            @for (l of list.items(); track l.id) {
              <tr>
                <td>
                  <a class="name" [routerLink]="[l.id]">{{ l.leadNo }}</a>
                  <div class="muted">
                    {{ l.createdAt | date: 'dd MMM yyyy' }}
                  </div>
                </td>
                <td>
                  {{ l.prospectName }}
                  @if (l.companyName) {
                    <div class="muted">{{ l.companyName }}</div>
                  }
                </td>
                <td class="nowrap">{{ l.phone }}</td>
                <td>
                  {{ l.interestedModelName ?? '—' }}
                  @if (l.expectedPurchaseMonth) {
                    <div class="muted">
                      {{ l.expectedPurchaseMonth | date: 'MMM yyyy' }}
                    </div>
                  }
                </td>
                <td>
                  {{ l.sourceName }}
                  <div class="muted">{{ l.branchName }}</div>
                </td>
                <td>{{ l.assignedToName ?? 'Unassigned' }}</td>
                <td class="nowrap">
                  {{
                    l.nextFollowUpAt
                      ? (l.nextFollowUpAt | date: 'dd MMM, HH:mm')
                      : '—'
                  }}
                </td>
                <td
                  class="nowrap"
                  [attr.aria-label]="(l.stars ?? 0) + ' stars'"
                >
                  {{ stars(l.stars) }}
                </td>
                <td>
                  <trishul-status-badge
                    [status]="l.status"
                    [severities]="severity"
                  />
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="9" class="empty">
                  {{ list.loading() ? 'Loading…' : 'No leads match.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="list.total()"
        [pageIndex]="(query().page ?? 1) - 1"
        [pageSize]="query().pageSize ?? 20"
        [pageSizeOptions]="[20, 50, 100]"
        aria-label="Pages of leads"
        (page)="onPage($event)"
      />
    </div>
  `,
})
export class LeadListPage {
  private readonly api = inject(ApiClient);
  protected readonly manage = PRE_LEAD_MANAGE;
  protected readonly statuses = LEAD_STATUSES;
  protected readonly stars = starsText;
  protected readonly severity = LEAD_STATUS;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly query = signal<ListLeads$Params>({
    page: 1,
    pageSize: 20,
  });
  protected readonly view = signal<'all' | 'followUp' | 'unassigned'>('all');
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listLeads, q),
  );
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
  }

  protected update(change: Partial<ListLeads$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
  }

  protected setView(view: 'all' | 'followUp' | 'unassigned'): void {
    this.view.set(view);
    this.update({
      followUpDue: view === 'followUp',
      unassigned: view === 'unassigned',
    });
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }
}
