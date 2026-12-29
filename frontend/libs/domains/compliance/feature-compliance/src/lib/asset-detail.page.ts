import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, effect, inject, input, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import { filter, switchMap } from 'rxjs';
import { MatTooltip } from '@angular/material/tooltip';
import {
  AMC_SEVERITY,
  ASSET_ENTITY,
  ASSET_STATUS_SEVERITY,
  AssetApi,
  AssetDetail,
  AssetAmcOut,
  AssetFormOptions,
  AssetMaintenanceOut,
  AssetStatus,
  WARRANTY_SEVERITY,
} from '@trishul/compliance-data-access';
import { DocumentPanel } from '@trishul/core-documents';
import { PageHeader, StatusBadge, confirmAction } from '@trishul/shared-ui';
import { AssetAction, openAssetAction } from './asset-action.dialog';
import { openAssetForm } from './asset-form.dialog';
import { openAmcDialog, openMaintenanceDialog } from './asset-lifecycle.dialogs';

const ACTION_DONE: Record<AssetAction, string> = {
  assign: 'Asset given out',
  return: 'Asset taken back',
  transfer: 'Asset moved',
  repair: 'Repair status saved',
  dispose: 'Asset taken out of use',
};

/** One asset: its details, who has held it, where it has been, and its files (invoice, warranty card, photos). */
@Component({
  selector: 'trishul-asset-detail-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatIconButton,
    MatIcon,
    MatTooltip,
    MatProgressBar,
    PageHeader,
    StatusBadge,
    DocumentPanel,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      [title]="asset() ? asset()!.assetTag + ' · ' + (asset()!.description ?? '') : 'Asset'"
      [subtitle]="asset() ? (asset()!.categoryName ?? '') + ' · ' + (asset()!.branchName ?? '') : ''"
    >
      <a mat-button routerLink="/compliance/assets">
        <mat-icon>arrow_back</mat-icon>
        Asset register
      </a>
      @if (asset() && inUse()) {
        <button mat-stroked-button type="button" (click)="label()"><mat-icon>qr_code_2</mat-icon>QR label</button>
      }
      @if (asset(); as a) {
        @if (a.canEdit && options() && inUse()) {
          <button mat-stroked-button type="button" (click)="edit()"><mat-icon>edit</mat-icon>Correct</button>
          @if (a.status === 'In store') {
            <button mat-stroked-button type="button" (click)="run('repair')"><mat-icon>build</mat-icon>Repair</button>
            <button mat-flat-button type="button" (click)="run('assign')"><mat-icon>person_add</mat-icon>Give out</button>
          }
          @if (a.status === 'Repair') {
            <button mat-stroked-button type="button" (click)="run('repair')"><mat-icon>build</mat-icon>Back from repair</button>
          }
          @if (a.status === 'Assigned') {
            <button mat-flat-button type="button" (click)="run('return')"><mat-icon>assignment_return</mat-icon>Take back</button>
          }
          <button mat-stroked-button type="button" (click)="run('transfer')"><mat-icon>local_shipping</mat-icon>Move</button>
          <button mat-stroked-button type="button" (click)="run('dispose')"><mat-icon>delete_sweep</mat-icon>Take out of use</button>
        }
      }
    </trishul-page-header>

    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>
    @if (failed()) {
      <p class="note">This asset could not be loaded, or you may not see it.</p>
    }

    @if (asset(); as a) {
      <div class="layout">
        <section class="card">
          <div class="status-line">
            <trishul-status-badge [status]="status()" [severities]="statusSeverity" />
            @if (a.holderName) {
              <span>Held by <strong>{{ a.holderName }}</strong></span>
            }
            @if (a.warrantyStatus) {
              <trishul-status-badge [status]="a.warrantyStatus" [severities]="warrantySeverity" />
            }
            @if (a.replacementStatus) {
              <span class="warn">Replacement {{ a.replacementStatus.toLowerCase() }}</span>
            }
            @if (a.serviceStatus) {
              <span class="warn">Service {{ a.serviceStatus.toLowerCase() }} ({{ a.nextServiceDate | date: 'dd MMM' }})</span>
            }
          </div>
          <dl>
            <dt>Where</dt>
            <dd>{{ where() }}</dd>
            <dt>Make and model</dt>
            <dd>{{ [a.make, a.model].join(' ').trim() || '—' }}</dd>
            <dt>Serial number</dt>
            <dd>{{ a.serialNo ?? '—' }}</dd>
            <dt>Condition</dt>
            <dd>{{ a.condition ?? '—' }}</dd>
            <dt>Bought</dt>
            <dd>
              {{ a.purchaseDate ? (a.purchaseDate | date: 'dd MMM yyyy') : '—' }}
              @if (a.purchaseValue) {
                · ₹{{ a.purchaseValue | number: '1.2-2' }}
              }
              @if (a.ageMonths !== null) {
                <span class="muted"> ({{ a.ageMonths }} months old)</span>
              }
            </dd>
            <dt>Supplier</dt>
            <dd>{{ a.supplierName ?? '—' }}{{ a.invoiceNo ? ' · invoice ' + a.invoiceNo : '' }}</dd>
            <dt>Warranty ends</dt>
            <dd>{{ a.warrantyEndDate ? (a.warrantyEndDate | date: 'dd MMM yyyy') : '—' }}</dd>
            <dt>Replace by</dt>
            <dd>
              {{ a.replacementDueDate ? (a.replacementDueDate | date: 'dd MMM yyyy') : '—' }}
              @if (a.replacementDueDate && !a.enteredReplacementDueDate) {
                <span class="muted"> (from the expected life)</span>
              }
            </dd>
            <dt>Responsible</dt>
            <dd>{{ a.responsibleName ?? '—' }}</dd>
            @if (!inUse()) {
              <dt>Taken out of use</dt>
              <dd>
                {{ a.disposalDate | date: 'dd MMM yyyy' }} · {{ a.disposalReason }}
                @if (a.disposalValue) {
                  · ₹{{ a.disposalValue | number: '1.2-2' }}
                }
              </dd>
            }
            <dt>Notes</dt>
            <dd class="pre">{{ a.notes ?? '—' }}</dd>
          </dl>
        </section>

        <section class="card">
          <trishul-document-panel [entityType]="entity" [entityId]="a.id" title="Invoice, warranty and photos" [readonly]="!a.canEdit" />
        </section>

        <section class="card">
          <div class="section-head">
            <h3>Maintenance contracts</h3>
            @if (a.canEdit && inUse() && options()) {
              <button mat-stroked-button type="button" (click)="amc()"><mat-icon>add</mat-icon>Add contract</button>
            }
          </div>
          @for (c of a.amcs; track c.id) {
            <div class="row">
              <div class="what">
                <strong>{{ c.vendor ?? '—' }}</strong>{{ c.contractNo ? ' · ' + c.contractNo : '' }}
                <span class="muted">
                  {{ (c.startDate | date: 'dd MMM yyyy') ?? '…' }} – {{ c.endDate | date: 'dd MMM yyyy' }}
                  @if (c.cost) { · ₹{{ c.cost | number: '1.0-0' }} }
                  @if (c.visitsIncluded !== null) { · {{ c.visitsUsed }} of {{ c.visitsIncluded }} visits }
                </span>
              </div>
              <trishul-status-badge [status]="c.status" [severities]="amcSeverity" />
              @if (a.canEdit && options()) {
                <button mat-icon-button type="button" matTooltip="Correct" aria-label="Correct contract" (click)="amc(c)"><mat-icon>edit</mat-icon></button>
                <button mat-icon-button type="button" matTooltip="Remove" aria-label="Remove contract" (click)="removeAmc(c)"><mat-icon>delete</mat-icon></button>
              }
            </div>
          } @empty {
            <p class="muted">No maintenance contract.</p>
          }
        </section>

        <section class="card">
          <div class="section-head">
            <h3>Services and repairs</h3>
            @if (a.canEdit && inUse() && options()) {
              <button mat-stroked-button type="button" (click)="maintenance()"><mat-icon>add</mat-icon>Record</button>
            }
          </div>
          <p class="muted">
            Spent ₹{{ a.maintenanceCost | number: '1.0-0' }} in all · ₹{{ a.maintenanceCost12Months | number: '1.0-0' }} in the last
            12 months
            @if (costShare(); as share) {
              · {{ share }}% of its cost
            }
          </p>
          @for (m of a.maintenance; track m.id) {
            <div class="row">
              <div class="what">
                <strong>{{ m.maintenanceDate | date: 'dd MMM yyyy' }} · {{ m.maintenanceType }}</strong>
                <span>{{ m.description }}</span>
                <span class="muted">
                  {{ m.vendor ?? 'In-house' }}
                  @if (m.cost) { · ₹{{ m.cost | number: '1.0-0' }} }
                  @if (m.downtimeDays) { · {{ m.downtimeDays }} days out of use }
                  @if (m.amcContractNo) { · under {{ m.amcContractNo }} }
                  @if (m.nextDueDate) { · next {{ m.nextDueDate | date: 'dd MMM yyyy' }} }
                </span>
              </div>
              @if (a.canEdit && options()) {
                <button mat-icon-button type="button" matTooltip="Correct" aria-label="Correct service record" (click)="maintenance(m)"><mat-icon>edit</mat-icon></button>
                <button mat-icon-button type="button" matTooltip="Remove" aria-label="Remove service record" (click)="removeMaintenance(m)"><mat-icon>delete</mat-icon></button>
              }
            </div>
          } @empty {
            <p class="muted">No services or repairs recorded.</p>
          }
        </section>

        <section class="card">
          <h3>Held by</h3>
          @for (h of a.assignments; track h.id) {
            <div class="line">
              <strong>{{ h.employeeName }}</strong>
              <span class="muted">
                {{ h.assignedOn | date: 'dd MMM yyyy' }} – {{ h.returnedOn ? (h.returnedOn | date: 'dd MMM yyyy') : 'now' }}
                @if (h.issuedByName) { · given by {{ h.issuedByName }} }
              </span>
              @if (h.conditionOnReturn) {
                <span class="muted">Returned: {{ h.conditionOnReturn }}</span>
              }
            </div>
          } @empty {
            <p class="muted">Never given out.</p>
          }
        </section>

        <section class="card">
          <h3>Moves</h3>
          @for (m of a.movements; track m.id) {
            <div class="line">
              <strong>{{ m.fromText }} → {{ m.toText }}</strong>
              <span class="muted">
                {{ m.movedOn | date: 'dd MMM yyyy' }}{{ m.reason ? ' · ' + m.reason : '' }}{{
                  m.movedByName ? ' · ' + m.movedByName : ''
                }}
              </span>
            </div>
          } @empty {
            <p class="muted">Not moved since it was added.</p>
          }
        </section>
      </div>
    }
  `,
  styles: `
    .progress {
      height: 4px;
    }
    .note {
      color: var(--mat-sys-on-surface-variant);
    }
    .layout {
      display: grid;
      grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
      gap: 1rem;
    }
    @media (max-width: 900px) {
      .layout {
        grid-template-columns: 1fr;
      }
    }
    .card {
      padding: 1rem 1.25rem;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
    }
    .status-line {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.75rem;
      margin-bottom: 0.75rem;
    }
    .warn {
      color: var(--trishul-warn);
      font-weight: 600;
    }
    dl {
      display: grid;
      grid-template-columns: 10rem 1fr;
      gap: 0.5rem 1rem;
      margin: 0;
    }
    dt {
      color: var(--mat-sys-on-surface-variant);
    }
    dd {
      margin: 0;
    }
    .pre {
      white-space: pre-line;
    }
    h3 {
      margin: 0 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    .line {
      display: flex;
      flex-direction: column;
      padding: 0.375rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      &:last-child {
        border-bottom: none;
      }
    }
    .muted {
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .section-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.5rem;
      margin-bottom: 0.25rem;
    }
    .row {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      padding: 0.375rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      &:last-child {
        border-bottom: none;
      }
      .what {
        display: flex;
        flex: 1;
        flex-direction: column;
        min-width: 0;
      }
    }
  `,
})
export class AssetDetailPage {
  /** From the route (:assetId). */
  readonly assetId = input<string>();

  private readonly api = inject(AssetApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);

  protected readonly entity = ASSET_ENTITY;
  protected readonly statusSeverity = ASSET_STATUS_SEVERITY;
  protected readonly warrantySeverity = WARRANTY_SEVERITY;
  protected readonly amcSeverity = AMC_SEVERITY;
  protected readonly asset = signal<AssetDetail | null>(null);
  protected readonly options = signal<AssetFormOptions | null>(null);
  protected readonly loading = signal(true);
  protected readonly failed = signal(false);

  protected readonly status = computed(() => (this.asset()?.status ?? 'In store') as AssetStatus);
  protected readonly inUse = computed(() => !['Retired', 'Lost', 'Disposed'].includes(this.status()));
  /** Spent on upkeep, as a share of what the asset cost to buy. */
  protected readonly costShare = computed(() => {
    const a = this.asset();
    const bought = Number(a?.purchaseValue ?? 0);
    const spent = Number(a?.maintenanceCost ?? 0);
    return bought > 0 && spent > 0 ? Math.round((spent * 100) / bought) : null;
  });
  protected readonly where = computed(() => {
    const a = this.asset();
    if (!a) return '';
    return [a.branchName, a.locationText, a.departmentName].filter((p) => !!p).join(' · ') || '—';
  });

  constructor() {
    effect(() => {
      const id = Number(this.assetId());
      if (id > 0) this.load(id);
    });
    this.api.options().subscribe({ next: (o) => this.options.set(o), error: () => this.options.set(null) });
  }

  private load(id: number): void {
    this.loading.set(true);
    this.api.get(id).subscribe({
      next: (a) => {
        this.asset.set(a);
        this.failed.set(false);
        this.loading.set(false);
      },
      error: () => {
        this.asset.set(null);
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected label(): void {
    const asset = this.asset();
    if (asset) this.api.printLabels({ assetIds: [asset.id], layout: 'roll' });
  }

  protected edit(): void {
    const asset = this.asset();
    const options = this.options();
    if (!asset || !options) return;
    openAssetForm(this.dialog, { options, asset })
      .pipe(filter(Boolean))
      .subscribe((saved) => {
        this.asset.set(saved);
        this.snackBar.open('Asset saved', 'OK', { duration: 4000 });
      });
  }

  protected amc(amc?: AssetAmcOut): void {
    const asset = this.asset();
    const options = this.options();
    if (!asset || !options) return;
    openAmcDialog(this.dialog, { asset, options, amc })
      .pipe(filter(Boolean))
      .subscribe((saved) => this.saved(saved, 'Maintenance contract saved'));
  }

  protected removeAmc(amc: AssetAmcOut): void {
    confirmAction(this.dialog, {
      title: 'Remove contract?',
      message: `The contract ${amc.contractNo ?? 'with ' + (amc.vendor ?? 'the vendor')} will be removed. Use this for a contract entered by mistake.`,
      confirmText: 'Remove',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() => this.api.removeAmc(amc.id)),
      )
      .subscribe((saved) => this.saved(saved, 'Contract removed'));
  }

  protected maintenance(record?: AssetMaintenanceOut): void {
    const asset = this.asset();
    const options = this.options();
    if (!asset || !options) return;
    openMaintenanceDialog(this.dialog, { asset, options, record })
      .pipe(filter(Boolean))
      .subscribe((saved) => this.saved(saved, 'Service record saved'));
  }

  protected removeMaintenance(record: AssetMaintenanceOut): void {
    confirmAction(this.dialog, {
      title: 'Remove service record?',
      message: `The ${record.maintenanceType.toLowerCase()} of ${record.maintenanceDate} will be removed.`,
      confirmText: 'Remove',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() => this.api.removeMaintenance(record.id)),
      )
      .subscribe((saved) => this.saved(saved, 'Service record removed'));
  }

  private saved(asset: AssetDetail, message: string): void {
    this.asset.set(asset);
    this.snackBar.open(message, 'OK', { duration: 4000 });
  }

  protected run(action: AssetAction): void {
    const asset = this.asset();
    const options = this.options();
    if (!asset || !options) return;
    openAssetAction(this.dialog, { action, asset, options })
      .pipe(filter(Boolean))
      .subscribe((saved) => {
        this.asset.set(saved);
        this.snackBar.open(ACTION_DONE[action], 'OK', { duration: 4000 });
      });
  }
}
