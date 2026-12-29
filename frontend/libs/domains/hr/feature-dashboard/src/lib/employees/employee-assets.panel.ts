import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, effect, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiClient, EmployeeAssetOut, listEmployeeAssets } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';

/** Who may open an asset in the register (hr.asset.* codes; the HR libraries don't depend on compliance ones). */
const ASSET_VIEW_PERMISSIONS = ['hr.asset.view', 'hr.asset.manage'];

/**
 * The company assets an employee holds now, and held before (Assets & Compliance > Asset register). Shown on the
 * employee page and in separation clearance, where assets not yet returned must come back.
 */
@Component({
  selector: 'trishul-employee-assets',
  imports: [DatePipe, DecimalPipe, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="assets" aria-label="Company assets">
      <h3>Company assets</h3>
      @if (failed()) {
        <p class="muted">The assets could not be loaded.</p>
      } @else if (loaded()) {
        @if (held().length) {
          <p class="muted">Holds {{ held().length }} now{{ heldValue() ? ' · bought for ₹' + (heldValue() | number: '1.0-0') : '' }}</p>
        }
        @for (a of assets(); track a.assetId + '-' + a.assignedOn) {
          <div class="row" [class.past]="a.returnedOn">
            @if (canOpen) {
              <a [routerLink]="['/compliance/assets', a.assetId]"><strong>{{ a.assetTag }}</strong></a>
            } @else {
              <strong>{{ a.assetTag }}</strong>
            }
            <span>{{ a.description }}{{ a.categoryName ? ' · ' + a.categoryName : '' }}</span>
            <span class="muted">
              Since {{ a.assignedOn | date: 'dd MMM yyyy' }}
              @if (a.returnedOn) {
                · returned {{ a.returnedOn | date: 'dd MMM yyyy' }}{{ a.conditionOnReturn ? ' (' + a.conditionOnReturn + ')' : '' }}
              } @else {
                · <span class="held">not returned</span>
              }
            </span>
          </div>
        } @empty {
          <p class="muted">No company assets given to this employee.</p>
        }
      }
    </section>
  `,
  styles: `
    .assets {
      margin-top: 1rem;
    }
    h3 {
      margin: 0 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    .row {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 0.25rem 0.75rem;
      padding: 0.375rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      &.past {
        opacity: 0.7;
      }
    }
    .muted {
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .held {
      color: var(--trishul-warn);
      font-weight: 600;
    }
  `,
})
export class EmployeeAssetsPanel {
  readonly employeeId = input.required<number>();

  private readonly api = inject(ApiClient);
  protected readonly canOpen = inject(AuthStore).hasAnyPermission(ASSET_VIEW_PERMISSIONS);
  protected readonly assets = signal<EmployeeAssetOut[]>([]);
  protected readonly held = signal<EmployeeAssetOut[]>([]);
  protected readonly heldValue = signal(0);
  protected readonly loaded = signal(false);
  protected readonly failed = signal(false);

  constructor() {
    effect(() => {
      const id = this.employeeId();
      if (!id) return;
      this.api.call(listEmployeeAssets, { employeeId: id }).subscribe({
        next: (assets) => {
          const held = assets.filter((a) => !a.returnedOn);
          this.assets.set(assets);
          this.held.set(held);
          this.heldValue.set(held.reduce((sum, a) => sum + Number(a.purchaseValue ?? 0), 0));
          this.loaded.set(true);
          this.failed.set(false);
        },
        error: () => this.failed.set(true),
      });
    });
  }
}
