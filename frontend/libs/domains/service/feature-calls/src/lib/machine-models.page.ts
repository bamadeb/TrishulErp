import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTableModule } from '@angular/material/table';
import {
  ApiClient,
  MachineModelFormOptions,
  MachineModelItem,
  activateMachineModel,
  deactivateMachineModel,
  getMachineModelFormOptions,
  listMachineModels,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  MACHINE_MANAGE_PERMISSION,
  SLA_RULES_PERMISSION,
  WarrantyFill,
} from '@trishul/service-data-access';
import {
  PageHeader,
  StatusBadge,
  StatusSeverity,
  confirmAction,
} from '@trishul/shared-ui';
import { EMPTY, catchError, filter, finalize, switchMap } from 'rxjs';
import { openMachineModelDialog } from './machine-model.dialog';
import { WarrantyFillDialog } from './warranty-fill.dialog';

type ModelFilter = 'active' | 'inactive' | 'all';
const STATUS_SEVERITY: Record<string, StatusSeverity> = {
  'In use': 'success',
  Retired: 'neutral',
};

/** Machine models: the list behind the Model dropdown on Add machine. Service admins add and retire models. */
@Component({
  selector: 'trishul-machine-models-page',
  imports: [
    MatTableModule,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatButton,
    MatIconButton,
    MatIcon,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrls: ['./machine-list.page.scss'],
  template: `
    <trishul-page-header
      title="Machine models"
      subtitle="The models offered when adding a machine, by brand"
    >
      @if (canFill) {
        <button mat-stroked-button type="button" (click)="fillWarranties()">
          <mat-icon>verified_user</mat-icon>
          Fill warranties
        </button>
      }
      @if (canEdit) {
        <button mat-flat-button type="button" (click)="edit(null)">
          <mat-icon>add</mat-icon>
          Add model
        </button>
      }
    </trishul-page-header>

    <div class="filters">
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Search code or name</mat-label>
        <mat-icon matPrefix>search</mat-icon>
        <input
          matInput
          [value]="search()"
          (input)="setSearch($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Show</mat-label>
        <mat-select [value]="status()" (valueChange)="setStatus($event)">
          <mat-option value="active">In use</mat-option>
          <mat-option value="inactive">Retired</mat-option>
          <mat-option value="all">All</mat-option>
        </mat-select>
      </mat-form-field>
    </div>

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table mat-table [dataSource]="models()">
          <ng-container matColumnDef="code">
            <th mat-header-cell *matHeaderCellDef>Code</th>
            <td mat-cell *matCellDef="let m">
              <b>{{ m.modelCode }}</b>
            </td>
          </ng-container>

          <ng-container matColumnDef="name">
            <th mat-header-cell *matHeaderCellDef>Name</th>
            <td mat-cell *matCellDef="let m">
              {{ m.modelName }}
              @if (m.engineModel) {
                <div class="muted">Engine {{ m.engineModel }}</div>
              }
            </td>
          </ng-container>

          <ng-container matColumnDef="line">
            <th mat-header-cell *matHeaderCellDef>Product line</th>
            <td mat-cell *matCellDef="let m">{{ m.productLine }}</td>
          </ng-container>

          <ng-container matColumnDef="brand">
            <th mat-header-cell *matHeaderCellDef>Brand</th>
            <td mat-cell *matCellDef="let m">{{ m.brandName ?? '—' }}</td>
          </ng-container>

          <ng-container matColumnDef="warranty">
            <th mat-header-cell *matHeaderCellDef>Standard warranty</th>
            <td mat-cell *matCellDef="let m" [class.muted]="!warranty(m)">
              {{ warranty(m) || 'Not set' }}
            </td>
          </ng-container>

          <ng-container matColumnDef="machines">
            <th mat-header-cell *matHeaderCellDef class="num">Machines</th>
            <td mat-cell *matCellDef="let m" class="num">
              {{ m.machineCount }}
            </td>
          </ng-container>

          <ng-container matColumnDef="status">
            <th mat-header-cell *matHeaderCellDef>Status</th>
            <td mat-cell *matCellDef="let m">
              <trishul-status-badge
                [status]="m.isActive ? 'In use' : 'Retired'"
                [severities]="statusSeverity"
              />
            </td>
          </ng-container>

          <ng-container matColumnDef="actions">
            <th mat-header-cell *matHeaderCellDef>
              <span class="sr-only">Actions</span>
            </th>
            <td mat-cell *matCellDef="let m" class="actions">
              @if (canEdit) {
                <button
                  mat-icon-button
                  [matMenuTriggerFor]="menu"
                  [attr.aria-label]="'Actions for model ' + m.modelCode"
                >
                  <mat-icon>more_vert</mat-icon>
                </button>
                <mat-menu #menu="matMenu">
                  <button mat-menu-item (click)="edit(m)">
                    <mat-icon>edit</mat-icon>Edit
                  </button>
                  @if (m.isActive) {
                    <button
                      mat-menu-item
                      [disabled]="m.modelCode === 'UNMAPPED'"
                      (click)="retire(m)"
                    >
                      <mat-icon>block</mat-icon>Retire
                    </button>
                  } @else {
                    <button mat-menu-item (click)="bringBack(m)">
                      <mat-icon>check_circle</mat-icon>Use again
                    </button>
                  }
                </mat-menu>
              }
            </td>
          </ng-container>

          <tr mat-header-row *matHeaderRowDef="columns; sticky: true"></tr>
          <tr mat-row *matRowDef="let row; columns: columns"></tr>
          <tr class="mat-mdc-row" *matNoDataRow>
            <td class="empty" [attr.colspan]="columns.length">
              {{ loading() ? 'Loading…' : 'No machine models found.' }}
            </td>
          </tr>
        </table>
      </div>
    </div>
  `,
  styles: `
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font-size: 0.85em;
    }
    .num {
      text-align: right;
    }
  `,
})
export class MachineModelsPage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly canEdit = this.auth.hasPermission(SLA_RULES_PERMISSION);
  /** It changes machines, not models. */
  protected readonly canFill = this.auth.hasPermission(
    MACHINE_MANAGE_PERMISSION,
  );
  protected readonly statusSeverity = STATUS_SEVERITY;
  protected readonly columns = [
    'code',
    'name',
    'line',
    'brand',
    'warranty',
    'machines',
    'status',
    'actions',
  ];

  protected readonly status = signal<ModelFilter>('active');
  protected readonly search = signal('');
  protected readonly models = signal<MachineModelItem[]>([]);
  protected readonly loading = signal(false);
  private options: MachineModelFormOptions | null = null;
  private searchTimer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    // Reload when the brand picked at the top of the screen changes.
    effect(() => {
      this.auth.principalId();
      untracked(() => this.load());
    });
  }

  protected setStatus(status: ModelFilter): void {
    this.status.set(status);
    this.load();
  }

  protected setSearch(text: string): void {
    this.search.set(text);
    clearTimeout(this.searchTimer);
    this.searchTimer = setTimeout(() => this.load(), 300);
  }

  protected warranty(model: MachineModelItem): string {
    const parts = [
      model.defaultWarrantyMonths !== null
        ? `${model.defaultWarrantyMonths} months`
        : '',
      model.defaultWarrantyHours !== null
        ? `${model.defaultWarrantyHours} h`
        : '',
    ].filter(Boolean);
    return parts.join(' or ');
  }

  protected edit(model: MachineModelItem | null): void {
    this.withOptions((options) =>
      openMachineModelDialog(this.dialog, {
        model,
        options,
        brandId: this.auth.principalId(),
      }).subscribe((saved) => {
        if (!saved) return;
        this.notify(model ? 'Model saved' : `Model ${saved.modelCode} added`);
        this.load();
      }),
    );
  }

  protected fillWarranties(): void {
    this.dialog
      .open(WarrantyFillDialog, { width: '760px', maxWidth: '95vw' })
      .afterClosed()
      .subscribe((saved?: WarrantyFill) => {
        if (saved)
          this.notify(
            `Warranty filled on ${saved.machines} ${saved.machines === 1 ? 'machine' : 'machines'}`,
          );
      });
  }

  protected retire(model: MachineModelItem): void {
    confirmAction(this.dialog, {
      title: `Retire ${model.modelCode}?`,
      message:
        model.machineCount > 0
          ? `It will no longer be offered when adding a machine. The ${model.machineCount} machine(s) of this model keep it.`
          : 'It will no longer be offered when adding a machine.',
      confirmText: 'Retire',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() =>
          this.api
            .call(deactivateMachineModel, { modelId: model.id })
            .pipe(catchError(() => EMPTY)),
        ),
      )
      .subscribe(() => {
        this.notify(`${model.modelCode} retired`);
        this.load();
      });
  }

  protected bringBack(model: MachineModelItem): void {
    this.api
      .call(activateMachineModel, { modelId: model.id })
      .pipe(catchError(() => EMPTY))
      .subscribe(() => {
        this.notify(`${model.modelCode} in use again`);
        this.load();
      });
  }

  private withOptions(open: (options: MachineModelFormOptions) => void): void {
    if (this.options) {
      open(this.options);
      return;
    }
    this.api
      .call(getMachineModelFormOptions, {})
      .pipe(catchError(() => EMPTY))
      .subscribe((options) => {
        this.options = options;
        open(options);
      });
  }

  private load(): void {
    this.loading.set(true);
    this.api
      .call(listMachineModels, {
        status: this.status(),
        q: this.search().trim() || null,
      })
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((models) => this.models.set(models));
  }

  private notify(message: string): void {
    this.snackBar.open(message, 'OK', { duration: 4000 });
  }
}
