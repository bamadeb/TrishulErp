import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MatButtonToggle,
  MatButtonToggleGroup,
} from '@angular/material/button-toggle';
import { MatDialog } from '@angular/material/dialog';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  ActivityListItem,
  ApiClient,
  ListSalesActivities$Params,
  listFollowUps,
  listSalesActivities,
  startSalesActivity,
} from '@trishul/core-api';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import {
  PRE_ACTIVITY_MANAGE,
  PRE_CHECKIN_MANAGE,
} from '@trishul/presales-data-access';
import { PageHeader } from '@trishul/shared-ui';
import {
  ActivityHistoryDialog,
  CompleteActivityDialog,
  EditActivityDialog,
  checkInOut,
} from './activity.dialogs';
import { pagedList } from './presales.shared';

type View = 'open' | 'overdue' | 'followUps' | 'done';

/** My day: what is planned, what is due for a follow-up and what is finished. Check in at the customer from here. */
@Component({
  selector: 'trishul-activities-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatButtonToggleGroup,
    MatButtonToggle,
    MatPaginator,
    MatProgressBar,
    HasPermission,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    /* The row's buttons sit side by side (wrapping only when the screen is narrow), not one per line. */
    td.actions {
      width: auto;
      min-width: 22rem;
    }
    .row-actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 0.25rem 0.25rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Sales activities"
      subtitle="Calls, visits, demos and meetings"
    />
    <div class="filters">
      <mat-button-toggle-group
        [value]="view()"
        (valueChange)="setView($event)"
        aria-label="Show"
      >
        <mat-button-toggle value="open">Planned</mat-button-toggle>
        <mat-button-toggle value="overdue">Overdue</mat-button-toggle>
        <mat-button-toggle value="followUps">Follow-ups due</mat-button-toggle>
        <mat-button-toggle value="done">Done</mat-button-toggle>
      </mat-button-toggle-group>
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
              <th>Type</th>
              <th>For</th>
              <th>Who</th>
              <th>{{ view() === 'followUps' ? 'Follow up on' : 'Planned' }}</th>
              <th>Status</th>
              <th>Outcome · notes</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (a of list.items(); track a.id) {
              <tr>
                <td>
                  {{ a.taskTypeName ?? a.title ?? a.activityType }}
                  @if (a.taskTypeName || a.title) {
                    <div class="muted">
                      {{ a.categoryName ?? 'Task'
                      }}{{ a.taskTypeName && a.title ? ' · ' + a.title : '' }}
                    </div>
                  }
                  @if (a.priority === 'High') {
                    <div class="negative">High priority</div>
                  }
                </td>
                <td>
                  @if (a.leadId) {
                    <a
                      class="name"
                      [routerLink]="['/presales/leads', a.leadId]"
                      >{{ a.leadName }}</a
                    >
                  } @else {
                    {{ a.customerName ?? '—' }}
                  }
                </td>
                <td>{{ a.employeeName }}</td>
                <td class="nowrap">
                  {{
                    (view() === 'followUps' ? a.nextFollowUpAt : a.plannedAt)
                      | date: 'dd MMM, HH:mm'
                  }}
                </td>
                <td [class.negative]="a.status === 'Overdue'">
                  {{ a.status }}
                </td>
                <td>
                  {{ a.outcome ?? '' }}
                  <div class="muted">{{ a.notes ?? '' }}</div>
                </td>
                <td class="actions">
                  <div class="row-actions">
                    @if (!a.endedAt && mine(a)) {
                      @if (!a.startedAt) {
                        <button
                          mat-button
                          *trishulHasPermission="manage"
                          (click)="start(a)"
                        >
                          Start
                        </button>
                      }
                      <button
                        mat-button
                        *trishulHasPermission="manage"
                        (click)="edit(a)"
                      >
                        Change
                      </button>
                      <button
                        mat-button
                        *trishulHasPermission="checkIn"
                        (click)="check(a, 'in')"
                      >
                        Check in
                      </button>
                      <button
                        mat-button
                        *trishulHasPermission="checkIn"
                        (click)="check(a, 'out')"
                      >
                        Check out
                      </button>
                      <button
                        mat-button
                        *trishulHasPermission="manage"
                        (click)="complete(a)"
                      >
                        Complete
                      </button>
                    }
                    <button mat-button (click)="history(a)">History</button>
                    @if (view() === 'followUps' && a.leadId) {
                      <a mat-button [routerLink]="['/presales/leads', a.leadId]"
                        >Open lead</a
                      >
                    }
                  </div>
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty">
                  {{ list.loading() ? 'Loading…' : 'Nothing here.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="list.total()"
        [pageIndex]="page() - 1"
        [pageSize]="pageSize()"
        [pageSizeOptions]="[20, 50, 100]"
        aria-label="Pages of activities"
        (page)="onPage($event)"
      />
    </div>
  `,
})
export class ActivitiesPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  private readonly employeeId = inject(AuthStore).user()?.employeeId ?? null;
  protected readonly manage = PRE_ACTIVITY_MANAGE;
  protected readonly checkIn = PRE_CHECKIN_MANAGE;
  protected readonly view = signal<View>('open');
  protected readonly page = signal(1);
  protected readonly pageSize = signal(20);
  protected readonly query = computed(() => ({
    view: this.view(),
    page: this.page(),
    pageSize: this.pageSize(),
  }));
  protected readonly list = pagedList(this.query, (q) => {
    if (q.view === 'followUps') {
      return this.api.call(listFollowUps, {
        page: q.page,
        pageSize: q.pageSize,
      });
    }
    const params: ListSalesActivities$Params = {
      page: q.page,
      pageSize: q.pageSize,
      openOnly: q.view === 'open' || q.view === 'overdue',
      status: q.view === 'overdue' ? ['Overdue' as const] : undefined,
      sort: q.view === 'open' ? 'plannedAt' : '-plannedAt',
    };
    return this.api.call(listSalesActivities, params);
  });

  protected setView(view: View): void {
    this.view.set(view);
    this.page.set(1);
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
    this.pageSize.set(event.pageSize);
  }

  /** A team viewer's list includes colleagues; only the owner completes or checks in. */
  protected mine(a: ActivityListItem): boolean {
    return a.employeeId === this.employeeId;
  }

  protected complete(a: ActivityListItem): void {
    this.dialog
      .open<CompleteActivityDialog, ActivityListItem, ActivityListItem>(
        CompleteActivityDialog,
        { data: a },
      )
      .afterClosed()
      .subscribe((done) => done && this.list.reload());
  }

  protected start(a: ActivityListItem): void {
    this.api
      .call(startSalesActivity, { activityId: a.id })
      .subscribe(() => this.list.reload());
  }

  protected edit(a: ActivityListItem): void {
    this.dialog
      .open<EditActivityDialog, ActivityListItem, ActivityListItem>(
        EditActivityDialog,
        { data: a },
      )
      .afterClosed()
      .subscribe((changed) => changed && this.list.reload());
  }

  protected history(a: ActivityListItem): void {
    this.dialog.open<ActivityHistoryDialog, ActivityListItem>(
      ActivityHistoryDialog,
      { data: a },
    );
  }

  protected check(a: ActivityListItem, direction: 'in' | 'out'): void {
    checkInOut(this.api, this.snack, a, direction, () => this.list.reload());
  }
}
