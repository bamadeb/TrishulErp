import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ACC_SETUP_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  CostCentreItem,
  CostCentreOptions,
  activateCostCentre,
  createBranchCostCentres,
  deactivateCostCentre,
  getCostCentreOptions,
  listCostCentres,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { filter, finalize, forkJoin, switchMap } from 'rxjs';
import { CostCentreDialog, CostCentreDialogData } from './cost-centre.dialog';

/** Accounts › Setup › Cost centres: where income and costs are reported (branch, line of business, brand). */
@Component({
  selector: 'trishul-cost-centres-page',
  imports: [
    MatButton,
    MatIconButton,
    MatIcon,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    tr.inactive td {
      opacity: 0.55;
    }
    .code {
      white-space: nowrap;
    }
  `,
  template: `
    <trishul-page-header
      title="Cost centres"
      subtitle="Where income and costs are reported: per branch, line of business or brand"
    >
      @if (canSetup && ctx.companyId()) {
        <button mat-stroked-button [disabled]="busy()" (click)="fromBranches()">
          <mat-icon>account_tree</mat-icon>One per branch
        </button>
        <button mat-flat-button [disabled]="busy()" (click)="add()">
          <mat-icon>add</mat-icon>Add cost centre
        </button>
      }
    </trishul-page-header>
    <div class="filters">
      @if ((ctx.companies() ?? []).length > 1) {
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Company</mat-label>
          <mat-select
            [value]="ctx.companyId()"
            (valueChange)="ctx.pick($event)"
          >
            @for (c of ctx.companies(); track c.id) {
              <mat-option [value]="c.id"
                >{{ c.code }} · {{ c.legalName }}</mat-option
              >
            }
          </mat-select>
        </mat-form-field>
      }
      <mat-checkbox
        [checked]="showInactive()"
        (change)="showInactive.set($event.checked); reload()"
      >
        Show inactive
      </mat-checkbox>
    </div>
    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table class="plain wide">
          <thead>
            <tr>
              <th>Code</th>
              <th>Name</th>
              <th>Type</th>
              <th>Branch</th>
              <th>Brand</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (c of centres(); track c.id) {
              <tr [class.inactive]="!c.isActive">
                <td class="code">{{ c.code }}</td>
                <td>
                  {{ c.name }}
                  @if (!c.isActive) {
                    <span class="muted"> · inactive</span>
                  }
                </td>
                <td>{{ c.costCentreType }}</td>
                <td>{{ c.branchName ?? '—' }}</td>
                <td>{{ c.principalName ?? '—' }}</td>
                <td class="actions">
                  @if (canSetup) {
                    <button
                      mat-icon-button
                      [matMenuTriggerFor]="menu"
                      aria-label="Cost centre actions"
                    >
                      <mat-icon>more_vert</mat-icon>
                    </button>
                    <mat-menu #menu="matMenu">
                      <button mat-menu-item (click)="edit(c)">
                        <mat-icon>edit</mat-icon>Edit
                      </button>
                      @if (c.isActive) {
                        <button mat-menu-item (click)="setActive(c, false)">
                          <mat-icon>block</mat-icon>Deactivate
                        </button>
                      } @else {
                        <button mat-menu-item (click)="setActive(c, true)">
                          <mat-icon>check_circle</mat-icon>Activate
                        </button>
                      }
                    </mat-menu>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">
                  {{
                    loading()
                      ? 'Loading…'
                      : 'No cost centres yet.' +
                        (canSetup
                          ? ' "One per branch" adds a cost centre for every branch.'
                          : '')
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </div>
  `,
})
export class CostCentresPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canSetup =
    inject(AuthStore).hasPermission(ACC_SETUP_MANAGE);

  protected readonly centres = signal<CostCentreItem[]>([]);
  private readonly options = signal<CostCentreOptions>({
    branches: [],
    brands: [],
  });
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly showInactive = signal(false);

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  protected reload(): void {
    this.load(this.ctx.companyId());
  }

  protected fromBranches(): void {
    const company = this.ctx.company();
    if (!company) {
      return;
    }
    confirmAction(this.dialog, {
      title: 'Add a cost centre per branch?',
      message: `Adds one cost centre for each active ${company.code} branch that has none (code = branch code).`,
      confirmText: 'Add',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(createBranchCostCentres, { companyId: company.id })
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe((result) => {
        this.snack.open(
          `${result.created} cost centre(s) added; ${result.existing} branch(es) already had one.`,
          'OK',
          { duration: 4000 },
        );
        this.reload();
      });
  }

  protected add(): void {
    const companyId = this.ctx.companyId();
    if (companyId) {
      this.open({ companyId, options: this.options() });
    }
  }

  protected edit(centre: CostCentreItem): void {
    this.open({
      companyId: centre.companyId,
      options: this.options(),
      centre,
    });
  }

  protected setActive(centre: CostCentreItem, active: boolean): void {
    this.busy.set(true);
    this.api
      .call(active ? activateCostCentre : deactivateCostCentre, {
        costCentreId: centre.id,
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe(() => this.reload());
  }

  private open(data: CostCentreDialogData): void {
    this.dialog
      .open<CostCentreDialog, CostCentreDialogData, CostCentreItem>(
        CostCentreDialog,
        { data },
      )
      .afterClosed()
      .pipe(filter((saved): saved is CostCentreItem => !!saved))
      .subscribe((saved) => {
        this.snack.open(`${saved.code} saved.`, 'OK', { duration: 3000 });
        this.reload();
      });
  }

  private load(companyId: number | null): void {
    this.centres.set([]);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    forkJoin({
      centres: this.api.call(listCostCentres, {
        companyId,
        includeInactive: this.showInactive(),
      }),
      options: this.api.call(getCostCentreOptions, { companyId }),
    })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe(({ centres, options }) => {
        if (this.ctx.companyId() === companyId) {
          this.centres.set(centres);
          this.options.set(options);
        }
      });
  }
}
