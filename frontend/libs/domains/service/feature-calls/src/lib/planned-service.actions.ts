import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
} from '@angular/core';
import { MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatMenuModule } from '@angular/material/menu';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import {
  PlannedServiceItem,
  SCHEDULE_MANAGE_PERMISSION,
  SERVICE_CALL_CREATE_PERMISSION,
  SERVICE_CALL_OPEN_PERMISSIONS,
  ScheduleApi,
} from '@trishul/service-data-access';
import { StatusSeverity } from '@trishul/shared-ui';
import { EMPTY, catchError } from 'rxjs';
import {
  PlannedServiceAction,
  PlannedServiceDialog,
  PlannedServiceHistoryDialog,
} from './planned-service.dialogs';

export const PLANNED_SERVICE_SEVERITY: Record<string, StatusSeverity> = {
  Overdue: 'danger',
  Due: 'warn',
  Upcoming: 'info',
  'Call raised': 'contrast',
  Done: 'success',
  Skipped: 'neutral',
  Cancelled: 'neutral',
};

const CHANGEABLE = ['Upcoming', 'Due', 'Overdue'];

/** The "⋮" menu of a planned service: create or open its call, change date, assign, skip, put back, history. */
@Component({
  selector: 'trishul-planned-service-actions',
  imports: [MatIconButton, MatIcon, MatMenuModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <button
      mat-icon-button
      type="button"
      [matMenuTriggerFor]="menu"
      [attr.aria-label]="'Actions for ' + item().serialNumber"
    >
      <mat-icon>more_vert</mat-icon>
    </button>
    <mat-menu #menu="matMenu">
      @if (canRaiseCall()) {
        <a
          mat-menu-item
          routerLink="/service/calls/new"
          [queryParams]="{ plannedService: item().id }"
        >
          <mat-icon>add_call</mat-icon>
          Create call
        </a>
      }
      @if (item().serviceCallId && canOpenCall) {
        <a
          mat-menu-item
          [routerLink]="['/service/calls', item().serviceCallId]"
        >
          <mat-icon>open_in_new</mat-icon>
          Open call {{ item().callNo }}
        </a>
      }
      @if (canChange()) {
        <button mat-menu-item type="button" (click)="open('reschedule')">
          <mat-icon>edit_calendar</mat-icon>
          Change date
        </button>
        <button mat-menu-item type="button" (click)="open('assign')">
          <mat-icon>person_add</mat-icon>
          Assign engineer
        </button>
        <button mat-menu-item type="button" (click)="open('skip')">
          <mat-icon>event_busy</mat-icon>
          Skip
        </button>
      }
      @if (canPutBack()) {
        <button mat-menu-item type="button" (click)="putBack()">
          <mat-icon>undo</mat-icon>
          Put back on the schedule
        </button>
      }
      <button mat-menu-item type="button" (click)="history()">
        <mat-icon>history</mat-icon>
        History
      </button>
    </mat-menu>
  `,
})
export class PlannedServiceActions {
  private readonly dialog = inject(MatDialog);
  private readonly api = inject(ScheduleApi);
  private readonly auth = inject(AuthStore);

  readonly item = input.required<PlannedServiceItem>();
  readonly changed = output<PlannedServiceItem>();

  private readonly canManage = computed(() =>
    this.auth.hasPermission(SCHEDULE_MANAGE_PERMISSION),
  );
  protected readonly canChange = computed(
    () => this.canManage() && CHANGEABLE.includes(this.item().status),
  );
  protected readonly canRaiseCall = computed(
    () =>
      this.canChange() &&
      this.auth.hasPermission(SERVICE_CALL_CREATE_PERMISSION),
  );
  protected readonly canOpenCall = this.auth.hasAnyPermission(
    SERVICE_CALL_OPEN_PERMISSIONS,
  );
  protected readonly canPutBack = computed(
    () =>
      this.canManage() &&
      this.item().status === 'Skipped' &&
      this.item().source !== 'Model',
  );

  protected open(action: PlannedServiceAction): void {
    this.dialog
      .open(PlannedServiceDialog, { data: { item: this.item(), action } })
      .afterClosed()
      .subscribe((changed?: PlannedServiceItem) => {
        if (changed) this.changed.emit(changed);
      });
  }

  protected putBack(): void {
    this.api
      .undoSkip(this.item())
      .pipe(catchError(() => EMPTY)) // the error toast has been shown
      .subscribe((changed) => this.changed.emit(changed));
  }

  protected history(): void {
    this.dialog.open(PlannedServiceHistoryDialog, { data: this.item() });
  }
}
