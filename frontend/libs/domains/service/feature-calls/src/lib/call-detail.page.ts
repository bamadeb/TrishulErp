import { DatePipe, DecimalPipe } from '@angular/common';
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
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatOptgroup } from '@angular/material/core';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';
import { EMPTY, catchError, finalize } from 'rxjs';
import {
  CallPriority,
  CallStatus,
  CallStatusLogItem,
  CallVisit,
  ServiceCallApi,
  ServiceCallDetail,
  SERVICE_CALL_ASSIGN_PERMISSION,
  SERVICE_CALL_CREATE_PERMISSION,
  ServiceReportApi,
} from '@trishul/service-data-access';
import { AuthStore } from '@trishul/core-auth';
import { mapsUrl } from '@trishul/shared-data-access';
import { CallSiteData, CallSiteDialog } from './call-site.dialog';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { AscBadge } from './asc-badge';

const STATUS_SEVERITY: Record<CallStatus, StatusSeverity> = {
  Logged: 'info',
  Assigned: 'info',
  'Call ID linked': 'info',
  'Customer contacted': 'info',
  'Trip started': 'warn',
  'Reached site': 'warn',
  'In progress': 'warn',
  'Report submitted': 'warn',
  'Awaiting parts': 'danger',
  'Quotation sent': 'warn',
  'Parts ready': 'warn',
  'Revisit scheduled': 'warn',
  Closed: 'success',
  'Pending OEM closure': 'neutral',
  Completed: 'success',
  Reopened: 'danger',
  Cancelled: 'contrast',
};

const PRIORITY_SEVERITY: Record<CallPriority, StatusSeverity> = {
  Critical: 'danger',
  High: 'warn',
  Normal: 'info',
  Low: 'neutral',
};

/** One service call (/service/calls/:callId): details, status change and the status history. */
/** Statuses that finish a call (the server checks a report was submitted and no trip is running). */
const FINISHING_STATUSES: CallStatus[] = [
  'Completed',
  'Closed',
  'Pending OEM closure',
];

@Component({
  selector: 'trishul-call-detail-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    ReactiveFormsModule,
    MatButton,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatProgressBar,
    MatSelect,
    MatOption,
    MatOptgroup,
    PageHeader,
    StatusBadge,
    AscBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './call-detail.page.html',
  styleUrl: './call-detail.page.scss',
})
export class CallDetailPage {
  private readonly api = inject(ServiceCallApi);
  private readonly reports = inject(ServiceReportApi);
  private readonly router = inject(Router);
  private readonly snackBar = inject(MatSnackBar);
  private readonly dialog = inject(MatDialog);
  private readonly auth = inject(AuthStore);
  /** The office can set the call's site (engineers do it from the phone). */
  protected readonly canSetSite =
    this.auth.hasPermission(SERVICE_CALL_ASSIGN_PERMISSION) ||
    this.auth.hasPermission(SERVICE_CALL_CREATE_PERMISSION);
  protected readonly maps = mapsUrl;

  readonly callId = input<string>();

  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly call = signal<ServiceCallDetail | null>(null);
  protected readonly history = signal<CallStatusLogItem[]>([]);
  protected readonly visits = signal<CallVisit[]>([]);
  protected readonly statusSeverity = STATUS_SEVERITY;
  protected readonly prioritySeverity = PRIORITY_SEVERITY;

  protected readonly statusForm = new FormGroup({
    status: new FormControl<CallStatus | null>(null, Validators.required),
    remarks: new FormControl('', {
      nonNullable: true,
      validators: Validators.maxLength(500),
    }),
  });

  /** The status picked in the form, to tell an out-of-order move (remarks required) from a usual one. */
  protected readonly chosenStatus = signal<CallStatus | null>(null);
  protected readonly outOfOrder = computed(() => {
    const call = this.call();
    const status = this.chosenStatus();
    return !!call && !!status && (call.overrideStatuses ?? []).includes(status);
  });
  /** Finishing the call while parts are still on order: allowed, but the user is warned. */
  protected readonly finishingWithOpenParts = computed(() => {
    const call = this.call();
    const status = this.chosenStatus();
    return (
      !!call &&
      !!status &&
      FINISHING_STATUSES.includes(status) &&
      (call.openPartRequests ?? 0) > 0
    );
  });

  constructor() {
    effect(() => {
      const id = this.callId();
      untracked(() => {
        if (id) this.load(Number(id));
      });
    });
  }

  protected onStatusChosen(status: CallStatus | null): void {
    this.chosenStatus.set(status);
    const remarks = this.statusForm.controls.remarks;
    remarks.setValidators(
      this.outOfOrder()
        ? [Validators.required, Validators.maxLength(500)]
        : Validators.maxLength(500),
    );
    remarks.updateValueAndValidity();
  }

  protected changeStatus(): void {
    const call = this.call();
    const { status, remarks } = this.statusForm.getRawValue();
    if (!call || !status || this.statusForm.invalid || this.saving()) return;
    this.saving.set(true);
    this.api
      .changeStatus(call.id, call.rowVersion, {
        status,
        remarks: remarks.trim() || null,
      })
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => {
          this.load(call.id); // e.g. 409: someone else changed it, so show the current state
          return EMPTY;
        }),
      )
      .subscribe((updated) => {
        this.call.set(updated);
        this.statusForm.reset();
        this.onStatusChosen(null);
        this.loadHistory(call.id);
        this.snackBar.open(`Status changed to ${updated.currentStatus}`, 'OK', {
          duration: 4000,
        });
      });
  }

  protected changeSite(): void {
    const c = this.call();
    if (!c) return;
    this.dialog
      .open<CallSiteDialog, CallSiteData>(CallSiteDialog, {
        data: {
          callId: c.id,
          callNo: c.callNo,
          customerId: c.customerId,
          customerName: c.customerName,
          currentSiteId: c.customerSiteId,
          hasMachine: c.machineUnitId !== null,
        },
        maxWidth: '95vw',
      })
      .afterClosed()
      .subscribe((result) => {
        if (!result) return;
        this.snackBar.open(
          result.machineMoved
            ? `Site set to ${result.siteName}; the machine is now there`
            : `Site set to ${result.siteName}`,
          'OK',
          { duration: 4000 },
        );
        this.load(c.id);
      });
  }

  private load(id: number): void {
    this.loading.set(true);
    this.api
      .get(id)
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          void this.router.navigate(['/service/calls']);
          return EMPTY;
        }),
      )
      .subscribe((call) => {
        this.call.set(call);
        this.loadHistory(id);
        this.loadVisits(id);
      });
  }

  /** Opens the visit's report; starts it first when the engineer is on site and has not begun one. */
  protected openReport(visit: CallVisit): void {
    const call = this.call();
    if (!call) return;
    const go = (): void => {
      void this.router.navigate([
        '/service/calls',
        call.id,
        'visits',
        visit.id,
        'report',
      ]);
    };
    if (visit.report || !visit.canStartReport) {
      go();
      return;
    }
    this.reports.start(visit.id).subscribe(() => go());
  }

  private loadVisits(id: number): void {
    this.reports
      .visits(id)
      .pipe(catchError(() => EMPTY))
      .subscribe((rows) => this.visits.set(rows));
  }

  private loadHistory(id: number): void {
    this.api
      .statusHistory(id)
      .pipe(catchError(() => EMPTY))
      .subscribe((rows) => this.history.set(rows));
  }
}
