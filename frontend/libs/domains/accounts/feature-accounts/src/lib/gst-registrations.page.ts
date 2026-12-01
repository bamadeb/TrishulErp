import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  ACC_SETUP_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  GstBranchItem,
  GstinItem,
  activateGstin,
  deactivateGstin,
  linkGstinBranches,
  listGstBranches,
  listGstins,
  unlinkGstinBranches,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  PageHeader,
  StatusBadge,
  StatusSeverity,
  confirmAction,
} from '@trishul/shared-ui';
import { Observable, filter, finalize, forkJoin, switchMap } from 'rxjs';
import { GstinDialog, GstinDialogData } from './gstin.dialog';

/** Accounts › Setup › GST registrations: each company's GSTINs and the branches that invoice under each. */
@Component({
  selector: 'trishul-gst-registrations-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatIconButton,
    MatIcon,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .notice {
      display: flex;
      gap: 8px;
      align-items: center;
      padding: 12px 16px;
      margin-bottom: 16px;
      border-radius: 8px;
      background: var(--mat-sys-tertiary-container);
      color: var(--mat-sys-on-tertiary-container);
    }
    .gstin {
      font-family: ui-monospace, monospace;
      letter-spacing: 0.03em;
      white-space: nowrap;
    }
    h2 {
      font-size: 1.05rem;
      margin: 24px 0 8px;
    }
    .branch-gstin {
      min-width: 16rem;
    }
    .bulk {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      padding: 12px 16px 0;
    }
    tr.inactive td {
      opacity: 0.55;
    }
  `,
  template: `
    <trishul-page-header
      title="GST registrations"
      subtitle="Each company's GSTINs (one per state) and the branches that invoice under each"
    >
      @if (canSetup && ctx.company()) {
        <button mat-flat-button [disabled]="busy()" (click)="add()">
          <mat-icon>add</mat-icon>Add GSTIN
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
    </div>

    @if (ctx.company(); as company) {
      @if (!company.pan || !company.stateId) {
        <div class="notice">
          <mat-icon>info</mat-icon>
          <span>
            {{ company.code }} has no
            {{
              !company.pan && !company.stateId
                ? 'PAN or state'
                : !company.pan
                  ? 'PAN'
                  : 'state'
            }}
            on record. Add it in
            <a routerLink="/hr/organization">Organization Management</a>, so
            GSTINs are checked against the PAN.
          </span>
        </div>
      }
    }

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
              <th>GSTIN</th>
              <th>State</th>
              <th>Type</th>
              <th>Name</th>
              <th>E-invoicing from</th>
              <th class="num">Branches</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (g of registrations(); track g.id) {
              <tr [class.inactive]="!g.isActive">
                <td class="gstin">{{ g.gstin }}</td>
                <td>{{ g.stateName }} ({{ g.stateCode }})</td>
                <td>{{ g.registrationType }}</td>
                <td>
                  {{ g.legalName }}
                  @if (g.tradeName && g.tradeName !== g.legalName) {
                    <div class="muted">{{ g.tradeName }}</div>
                  }
                </td>
                <td>
                  {{
                    g.eInvoiceFrom
                      ? (g.eInvoiceFrom | date: 'dd MMM yyyy')
                      : 'Not applicable'
                  }}
                </td>
                <td class="num">{{ g.branchCount }}</td>
                <td>
                  <trishul-status-badge
                    [status]="g.isActive ? 'Active' : 'Inactive'"
                    [severities]="statusSeverity"
                  />
                </td>
                <td class="actions">
                  @if (canSetup) {
                    <button
                      mat-icon-button
                      [matMenuTriggerFor]="menu"
                      aria-label="GSTIN actions"
                    >
                      <mat-icon>more_vert</mat-icon>
                    </button>
                    <mat-menu #menu="matMenu">
                      <button mat-menu-item (click)="edit(g)">
                        <mat-icon>edit</mat-icon>Edit
                      </button>
                      @if (g.isActive) {
                        <button mat-menu-item (click)="setActive(g, false)">
                          <mat-icon>block</mat-icon>Deactivate
                        </button>
                      } @else {
                        <button mat-menu-item (click)="setActive(g, true)">
                          <mat-icon>check_circle</mat-icon>Activate
                        </button>
                      }
                    </mat-menu>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="8" class="empty">
                  {{
                    loading()
                      ? 'Loading…'
                      : 'No GSTIN registered yet.' +
                        (canSetup ? ' Add one above.' : '')
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </div>

    <h2>Branches</h2>
    <div class="table-card">
      @if (canSetup && bulk().length) {
        <div class="bulk">
          @for (b of bulk(); track b.registration.id) {
            <button
              mat-stroked-button
              [disabled]="busy()"
              (click)="link(b.registration, b.branchIds)"
            >
              <mat-icon>link</mat-icon>
              Link {{ b.branchIds.length }}
              {{ b.registration.stateName }} branch{{
                b.branchIds.length === 1 ? '' : 'es'
              }}
              without a GSTIN to {{ b.registration.gstin }}
            </button>
          }
        </div>
      }
      <div class="table-scroll">
        <table class="plain wide">
          <thead>
            <tr>
              <th>Branch</th>
              <th>Type</th>
              <th>State</th>
              <th>Invoices under</th>
            </tr>
          </thead>
          <tbody>
            @for (b of branches(); track b.id) {
              <tr>
                <td>
                  {{ b.name }}
                  <div class="muted">{{ b.code }}</div>
                </td>
                <td>{{ b.branchType }}</td>
                <td>{{ b.stateName }}</td>
                <td>
                  @if (canSetup) {
                    <mat-form-field
                      class="branch-gstin"
                      appearance="outline"
                      subscriptSizing="dynamic"
                    >
                      <mat-select
                        [value]="b.gstinRegistrationId"
                        [disabled]="busy()"
                        aria-label="GSTIN"
                        (valueChange)="choose(b, $event)"
                      >
                        <mat-option [value]="null">No GSTIN</mat-option>
                        @for (g of choicesFor(b); track g.id) {
                          <mat-option [value]="g.id">{{ g.gstin }}</mat-option>
                        }
                      </mat-select>
                    </mat-form-field>
                  } @else {
                    <span class="gstin">{{ b.gstin ?? '—' }}</span>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="4" class="empty">
                  {{ loading() ? 'Loading…' : 'This company has no branches.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </div>
  `,
})
export class GstRegistrationsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canSetup =
    inject(AuthStore).hasPermission(ACC_SETUP_MANAGE);
  protected readonly statusSeverity: Record<string, StatusSeverity> = {
    Active: 'success',
    Inactive: 'contrast',
  };

  protected readonly registrations = signal<GstinItem[]>([]);
  protected readonly branches = signal<GstBranchItem[]>([]);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);

  /** For each active GSTIN: the branches of its state that have no GSTIN yet. */
  protected readonly bulk = computed(() =>
    this.registrations()
      .filter((g) => g.isActive)
      .map((registration) => ({
        registration,
        branchIds: this.branches()
          .filter(
            (b) => !b.gstinRegistrationId && b.stateId === registration.stateId,
          )
          .map((b) => b.id),
      }))
      .filter((b) => b.branchIds.length > 0),
  );

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  protected choicesFor(branch: GstBranchItem): GstinItem[] {
    return this.registrations().filter(
      (g) =>
        g.stateId === branch.stateId &&
        (g.isActive || g.id === branch.gstinRegistrationId),
    );
  }

  protected choose(branch: GstBranchItem, gstinId: number | null): void {
    if (gstinId === branch.gstinRegistrationId) {
      return;
    }
    const current = branch.gstinRegistrationId;
    const request =
      gstinId === null && current
        ? this.api.call(unlinkGstinBranches, {
            gstinId: current,
            body: { branchIds: [branch.id] },
          })
        : this.api.call(linkGstinBranches, {
            gstinId: gstinId as number,
            body: { branchIds: [branch.id] },
          });
    this.withBusy(request).subscribe({
      next: (list) => this.linked(list),
      // Put the select back on a refusal (the error toast says why).
      error: () => this.reloadBranches(),
    });
  }

  protected link(registration: GstinItem, branchIds: number[]): void {
    this.withBusy(
      this.api.call(linkGstinBranches, {
        gstinId: registration.id,
        body: { branchIds },
      }),
    ).subscribe((list) => {
      this.snack.open(
        `${branchIds.length} branch(es) now invoice under ${registration.gstin}.`,
        'OK',
        { duration: 4000 },
      );
      this.linked(list);
    });
  }

  protected add(): void {
    const company = this.ctx.company();
    if (company) {
      this.open({ company });
    }
  }

  protected edit(registration: GstinItem): void {
    const company = this.ctx.company();
    if (company) {
      this.open({ company, registration });
    }
  }

  protected setActive(registration: GstinItem, active: boolean): void {
    const request = () =>
      this.withBusy(
        this.api.call(active ? activateGstin : deactivateGstin, {
          gstinId: registration.id,
        }),
      );
    const done = (saved: GstinItem) =>
      this.registrations.update((list) =>
        list.map((g) => (g.id === saved.id ? saved : g)),
      );
    if (active) {
      request().subscribe(done);
      return;
    }
    confirmAction(this.dialog, {
      title: `Deactivate ${registration.gstin}?`,
      message:
        'Branches can no longer be linked to it. A GSTIN that branches still invoice under ' +
        'cannot be deactivated.',
      confirmText: 'Deactivate',
      destructive: true,
    })
      .pipe(filter(Boolean), switchMap(request))
      .subscribe(done);
  }

  private open(data: GstinDialogData): void {
    this.dialog
      .open<GstinDialog, GstinDialogData, GstinItem>(GstinDialog, { data })
      .afterClosed()
      .pipe(filter((saved): saved is GstinItem => !!saved))
      .subscribe((saved) => {
        this.snack.open(`${saved.gstin} saved.`, 'OK', { duration: 3000 });
        this.load(saved.companyId);
      });
  }

  private linked(list: GstBranchItem[]): void {
    this.branches.set(list);
    const counts = new Map<number, number>();
    for (const b of list) {
      if (b.gstinRegistrationId) {
        counts.set(
          b.gstinRegistrationId,
          (counts.get(b.gstinRegistrationId) ?? 0) + 1,
        );
      }
    }
    this.registrations.update((regs) =>
      regs.map((g) => ({ ...g, branchCount: counts.get(g.id) ?? 0 })),
    );
  }

  private reloadBranches(): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.branches.set([]);
    this.api
      .call(listGstBranches, { companyId })
      .subscribe((list) => this.branches.set(list));
  }

  private withBusy<T>(request: Observable<T>): Observable<T> {
    this.busy.set(true);
    return request.pipe(finalize(() => this.busy.set(false)));
  }

  private load(companyId: number | null): void {
    this.registrations.set([]);
    this.branches.set([]);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    forkJoin({
      registrations: this.api.call(listGstins, { companyId }),
      branches: this.api.call(listGstBranches, { companyId }),
    })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe(({ registrations, branches }) => {
        if (this.ctx.companyId() === companyId) {
          this.registrations.set(registrations);
          this.branches.set(branches);
        }
      });
  }
}
