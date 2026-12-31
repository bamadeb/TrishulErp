import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import {
  MatButtonToggle,
  MatButtonToggleGroup,
} from '@angular/material/button-toggle';
import { MatOptgroup } from '@angular/material/core';
import { MatDialog } from '@angular/material/dialog';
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
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatSort, MatSortHeader, Sort } from '@angular/material/sort';
import { MatTableModule } from '@angular/material/table';
import { Router, RouterLink } from '@angular/router';
import { AuthStore, BranchGroupsPipe } from '@trishul/core-auth';
import {
  ASC_VIEW_PERMISSIONS,
  MACHINE_VIEW_PERMISSIONS,
  SCHEDULE_MANAGE_PERMISSION,
  SCHEDULE_STATUS_LABELS,
  SCHEDULE_TILES,
  ScheduleApi,
  ScheduleEngineer,
  ScheduleListStore,
  SchedulePlan,
  ScheduleQuery,
  ScheduleSettings,
  ScheduleStatusFilter,
  ScheduleTile,
  plannedServiceName,
  SERVICE_CALL_OPEN_PERMISSIONS,
} from '@trishul/service-data-access';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import {
  EMPTY,
  Subject,
  catchError,
  debounceTime,
  distinctUntilChanged,
  finalize,
} from 'rxjs';
import {
  PLANNED_SERVICE_SEVERITY,
  PlannedServiceActions,
} from './planned-service.actions';
import { ScheduleCreateDialog } from './schedule-create.dialog';
import { ScheduleMonth } from './schedule-month';

type View = 'list' | 'month';

/** The service schedule: planned warranty and ASC services, who does them and when. Managers create, move, assign and skip. */
@Component({
  selector: 'trishul-planned-services-page',
  imports: [
    BranchGroupsPipe,
    DatePipe,
    RouterLink,
    MatButton,
    MatButtonToggle,
    MatButtonToggleGroup,
    MatFormField,
    MatIcon,
    MatInput,
    MatLabel,
    MatOptgroup,
    MatOption,
    MatPaginator,
    MatPrefix,
    MatProgressBar,
    MatSelect,
    MatSlideToggle,
    MatSort,
    MatSortHeader,
    MatTableModule,
    PageHeader,
    PlannedServiceActions,
    ScheduleMonth,
    StatusBadge,
  ],
  providers: [ScheduleListStore],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './planned-services.page.html',
  styleUrls: ['./machine-list.page.scss', './asc-list.page.scss'],
  styles: `
    .automatic {
      display: block;
      margin-bottom: 1rem;
    }
    .view {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      margin-bottom: 0.75rem;
    }
    .one {
      margin: 0 0 0.75rem;
    }
    .link {
      color: var(--mat-sys-primary);
    }
    .mat-column-actions {
      width: 3.5rem;
      text-align: right;
    }
  `,
})
export class PlannedServicesPage {
  protected readonly store = inject(ScheduleListStore);
  private readonly api = inject(ScheduleApi);
  private readonly auth = inject(AuthStore);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  private readonly router = inject(Router);

  /** The service of a reminder (/service/planned-services/:serviceId). */
  readonly serviceId = input<string>();
  /** From the dashboard's tiles (?status=Overdue&branch=3&engineer=none). */
  readonly status = input<string>();
  readonly branch = input<string>();
  readonly engineer = input<string>();

  protected readonly columns = [
    'dueDate',
    'serialNumber',
    'customerName',
    'service',
    'branchName',
    'status',
    'actions',
  ];
  protected readonly tiles = SCHEDULE_TILES;
  protected readonly statusLabels = SCHEDULE_STATUS_LABELS;
  protected readonly statuses = Object.keys(
    SCHEDULE_STATUS_LABELS,
  ) as ScheduleStatusFilter[];
  protected readonly severity = PLANNED_SERVICE_SEVERITY;
  protected readonly name = plannedServiceName;
  protected readonly canManage = this.auth.hasPermission(
    SCHEDULE_MANAGE_PERMISSION,
  );
  protected readonly canOpenAsc =
    this.auth.hasAnyPermission(ASC_VIEW_PERMISSIONS);
  protected readonly canOpenCall = this.auth.hasAnyPermission(
    SERVICE_CALL_OPEN_PERMISSIONS,
  );
  protected readonly canOpenMachine = this.auth.hasAnyPermission(
    MACHINE_VIEW_PERMISSIONS,
  );
  protected readonly branches = computed(
    () => this.auth.user()?.branches ?? [],
  );
  protected readonly engineers = signal<ScheduleEngineer[]>([]);
  protected readonly settings = signal<ScheduleSettings | null>(null);
  protected readonly view = signal<View>('list');
  protected readonly saving = signal(false);
  private readonly monthView = viewChild(ScheduleMonth);

  private readonly fromAddress = computed((): Partial<ScheduleQuery> => {
    const serviceId = Number(this.serviceId());
    if (serviceId) return { serviceId, status: 'all' };
    const status = this.statuses.find((s) => s === this.status());
    const branchId = Number(this.branch());
    return {
      ...(status ? { status } : {}),
      ...(branchId ? { branchId } : {}),
      ...(this.engineer() === 'none' ? { engineerId: 0 } : {}),
    };
  });

  private readonly search$ = new Subject<string>();

  constructor() {
    // The address first, so the first load already has its filters.
    effect(() => {
      const change = this.fromAddress();
      if (Object.keys(change).length)
        untracked(() => this.store.setQuery(change));
    });
    // Load now, and again when the user switches brand or opens another reminder.
    effect(() => {
      this.auth.principalId();
      this.fromAddress();
      untracked(() => this.reload());
    });
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) =>
        this.store.updateQuery({ search: search || undefined }),
      );
    this.api
      .settings()
      .pipe(catchError(() => EMPTY))
      .subscribe((settings) => this.settings.set(settings));
    if (this.canManage) {
      this.api
        .engineers()
        .pipe(catchError(() => EMPTY))
        .subscribe((engineers) => this.engineers.set(engineers));
    }
  }

  protected reload(): void {
    this.store.reload();
    this.monthView()?.load();
  }

  protected setView(view: View): void {
    this.view.set(view);
  }

  /** A day of the month view: list its services. */
  protected openDay(day: string): void {
    this.view.set('list');
    this.store.updateQuery({ status: 'all', dueFrom: day, dueTo: day });
  }

  protected showAll(): void {
    this.store.setQuery({ serviceId: undefined, status: 'open' });
    void this.router.navigate(['/service/planned-services']);
    this.store.reload();
  }

  protected saveExcel(): void {
    this.saving.set(true);
    this.api
      .saveExcel(this.store.query())
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe();
  }

  protected isSelected(tile: ScheduleTile): boolean {
    const query = this.store.query();
    return (
      query.status === tile.status &&
      (query.engineerId === 0) === !!tile.unassigned
    );
  }

  protected openTile(tile: ScheduleTile): void {
    this.view.set('list');
    const chosen = this.store.query().engineerId || undefined;
    this.store.updateQuery({
      status: tile.status,
      serviceId: undefined,
      engineerId: tile.unassigned ? 0 : chosen,
    });
  }

  protected onSearch(value: string): void {
    this.search$.next(value.trim());
  }

  protected onSort(sort: Sort): void {
    this.store.updateQuery({
      sort: sort.direction
        ? `${sort.direction === 'desc' ? '-' : ''}${sort.active}`
        : undefined,
    });
  }

  protected onPage(event: PageEvent): void {
    this.store.updateQuery({
      page: event.pageIndex + 1,
      pageSize: event.pageSize,
    });
  }

  protected createSchedule(): void {
    const branchId = this.store.query().branchId ?? undefined;
    const branchName =
      this.branches().find((b) => b.id === branchId)?.name ??
      'All your branches';
    this.dialog
      .open(ScheduleCreateDialog, {
        data: { branchId, branchName },
        width: '760px',
        maxWidth: '95vw',
      })
      .afterClosed()
      .subscribe((saved?: SchedulePlan) => {
        if (!saved) return;
        this.snackBar.open(
          `Schedule saved: ${saved.create} new, ${saved.change} changed, ${saved.cancel} cancelled.`,
          'OK',
          { duration: 6000 },
        );
        this.store.reload();
      });
  }

  protected setAutomatic(toggle: MatSlideToggle): void {
    this.api
      .setAutomatic(toggle.checked)
      .pipe(
        catchError(() => {
          toggle.checked = !toggle.checked; // the error toast has been shown
          return EMPTY;
        }),
      )
      .subscribe((settings) => this.settings.set(settings));
  }
}
