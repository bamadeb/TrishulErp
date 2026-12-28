import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTableModule } from '@angular/material/table';
import { RouterLink } from '@angular/router';
import { AssetApi, AssetReport } from '@trishul/compliance-data-access';
import { PageHeader } from '@trishul/shared-ui';

/**
 * Assets & Compliance > Asset reports: assets in use by category, branch and age, what they cost to buy and to keep,
 * those whose warranty or AMC ends soon or that are due for replacement, and the costliest to keep running.
 */
@Component({
  selector: 'trishul-asset-reports-page',
  imports: [DecimalPipe, RouterLink, MatButton, MatIcon, MatProgressBar, MatTableModule, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header title="Asset reports" subtitle="Assets in use: cost, upkeep, age, and what needs attention.">
      <a mat-button routerLink="/compliance/assets"><mat-icon>arrow_back</mat-icon>Asset register</a>
      <button mat-flat-button type="button" (click)="api.downloadRegister()">
        <mat-icon>download</mat-icon>
        Register as Excel
      </button>
    </trishul-page-header>

    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>
    @if (failed()) {
      <p class="note">Could not load the reports. <button mat-button type="button" (click)="load()">Try again</button></p>
    }

    @if (report(); as r) {
      <section class="tiles" aria-label="Totals">
        <div class="tile"><span class="value">{{ r.totals.assetCount }}</span><span class="label">Assets in use</span></div>
        <div class="tile">
          <span class="value">₹{{ r.totals.purchaseValue | number: '1.0-0' }}</span><span class="label">Bought for</span>
        </div>
        <div class="tile">
          <span class="value">₹{{ r.totals.maintenanceCost12Months | number: '1.0-0' }}</span>
          <span class="label">Upkeep, last 12 months</span>
          <span class="hint">₹{{ r.totals.maintenanceCost | number: '1.0-0' }} in all</span>
        </div>
        <div class="tile" [class.warn]="r.totals.warrantyEnding">
          <span class="value">{{ r.totals.warrantyEnding }}</span><span class="label">Warranty ending in 30 days</span>
        </div>
        <div class="tile" [class.warn]="r.totals.amcEnding">
          <span class="value">{{ r.totals.amcEnding }}</span><span class="label">AMC ending in 30 days</span>
        </div>
        <a class="tile" [class.warn]="r.totals.replacementDue" routerLink="/compliance/assets" [queryParams]="{ replacement: 'Due soon' }">
          <span class="value">{{ r.totals.replacementDue }}</span><span class="label">Due for replacement</span>
          <span class="hint">now or within 90 days</span>
        </a>
        <a class="tile" [class.warn]="r.totals.inRepair" routerLink="/compliance/assets" [queryParams]="{ status: 'Repair' }">
          <span class="value">{{ r.totals.inRepair }}</span><span class="label">In repair</span>
        </a>
      </section>

      <div class="layout">
        @for (table of [{ title: 'By category', rows: r.byCategory }, { title: 'By branch', rows: r.byBranch }]; track table.title) {
          <section class="card">
            <h3>{{ table.title }}</h3>
            <div class="table-scroll">
              <table mat-table [dataSource]="table.rows">
                <ng-container matColumnDef="name">
                  <th mat-header-cell *matHeaderCellDef>{{ table.title === 'By branch' ? 'Branch' : 'Category' }}</th>
                  <td mat-cell *matCellDef="let g">{{ g.name }}</td>
                </ng-container>
                <ng-container matColumnDef="count">
                  <th mat-header-cell *matHeaderCellDef class="num">Assets</th>
                  <td mat-cell *matCellDef="let g" class="num">{{ g.assetCount }}</td>
                </ng-container>
                <ng-container matColumnDef="value">
                  <th mat-header-cell *matHeaderCellDef class="num">Bought for (₹)</th>
                  <td mat-cell *matCellDef="let g" class="num">{{ g.purchaseValue | number: '1.0-0' }}</td>
                </ng-container>
                <ng-container matColumnDef="upkeep">
                  <th mat-header-cell *matHeaderCellDef class="num">Upkeep 12 m (₹)</th>
                  <td mat-cell *matCellDef="let g" class="num">{{ g.maintenanceCost12Months | number: '1.0-0' }}</td>
                </ng-container>
                <ng-container matColumnDef="attention">
                  <th mat-header-cell *matHeaderCellDef>Needs attention</th>
                  <td mat-cell *matCellDef="let g" class="muted">{{ attention(g) }}</td>
                </ng-container>
                <tr mat-header-row *matHeaderRowDef="groupColumns"></tr>
                <tr mat-row *matRowDef="let row; columns: groupColumns"></tr>
                <tr class="mat-mdc-row" *matNoDataRow>
                  <td class="empty" [attr.colspan]="groupColumns.length">No assets yet.</td>
                </tr>
              </table>
            </div>
          </section>
        }

        <section class="card">
          <h3>By age</h3>
          <table mat-table [dataSource]="r.byAge">
            <ng-container matColumnDef="band">
              <th mat-header-cell *matHeaderCellDef>Age</th>
              <td mat-cell *matCellDef="let b">{{ b.band }}</td>
            </ng-container>
            <ng-container matColumnDef="count">
              <th mat-header-cell *matHeaderCellDef class="num">Assets</th>
              <td mat-cell *matCellDef="let b" class="num">{{ b.assetCount }}</td>
            </ng-container>
            <ng-container matColumnDef="value">
              <th mat-header-cell *matHeaderCellDef class="num">Bought for (₹)</th>
              <td mat-cell *matCellDef="let b" class="num">{{ b.purchaseValue | number: '1.0-0' }}</td>
            </ng-container>
            <tr mat-header-row *matHeaderRowDef="ageColumns"></tr>
            <tr mat-row *matRowDef="let row; columns: ageColumns"></tr>
          </table>
        </section>

        <section class="card">
          <h3>Costliest to keep running</h3>
          <p class="muted">Upkeep so far against what the asset cost to buy.</p>
          @for (c of r.costliest; track c.assetId) {
            <a class="cost-row" [routerLink]="['/compliance/assets', c.assetId]">
              <span class="what">
                <strong>{{ c.assetTag }}</strong> {{ c.description }}
                <span class="muted">{{ c.branchName }}{{ c.ageMonths !== null ? ' · ' + c.ageMonths + ' months old' : '' }}</span>
              </span>
              <span class="num">
                ₹{{ c.maintenanceCost | number: '1.0-0' }}
                @if (c.costRatioPercent !== null) {
                  <span [class.bad]="c.costRatioPercent >= 50"> ({{ c.costRatioPercent }}%)</span>
                }
              </span>
            </a>
          } @empty {
            <p class="muted">No upkeep recorded yet.</p>
          }
        </section>
      </div>
    }
  `,
  styleUrl: './compliance-table.scss',
  styles: `
    .note {
      color: var(--mat-sys-on-surface-variant);
    }
    .tiles {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr));
      gap: 0.75rem;
      margin-bottom: 1rem;
    }
    .tile {
      display: flex;
      flex-direction: column;
      gap: 0.125rem;
      padding: 0.875rem 1rem;
      border: 1px solid var(--mat-sys-outline-variant);
      border-left-width: 4px;
      border-radius: var(--mat-sys-corner-medium);
      background: var(--mat-sys-surface);
      color: inherit;
      text-decoration: none;
      &.warn {
        border-left-color: var(--trishul-warn);
      }
      .value {
        font: var(--mat-sys-headline-small);
      }
      .label {
        font: var(--mat-sys-title-small);
      }
      .hint {
        font: var(--mat-sys-body-small);
        color: var(--mat-sys-on-surface-variant);
      }
    }
    .layout {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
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
    h3 {
      margin: 0 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    table {
      min-width: 0;
    }
    .num {
      text-align: right;
      white-space: nowrap;
    }
    .cost-row {
      display: flex;
      align-items: center;
      gap: 0.75rem;
      padding: 0.375rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      color: inherit;
      text-decoration: none;
      .what {
        display: flex;
        flex: 1;
        flex-direction: column;
        min-width: 0;
      }
      &:hover strong {
        text-decoration: underline;
      }
    }
    .bad {
      color: var(--trishul-danger);
      font-weight: 600;
    }
  `,
})
export class AssetReportsPage {
  protected readonly api = inject(AssetApi);
  protected readonly report = signal<AssetReport | null>(null);
  protected readonly loading = signal(true);
  protected readonly failed = signal(false);
  protected readonly groupColumns = ['name', 'count', 'value', 'upkeep', 'attention'];
  protected readonly ageColumns = ['band', 'count', 'value'];

  constructor() {
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.api.report().subscribe({
      next: (r) => {
        this.report.set(r);
        this.failed.set(false);
        this.loading.set(false);
      },
      error: () => {
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected attention(g: AssetReport['totals']): string {
    const parts = [
      g.inRepair ? `${g.inRepair} in repair` : '',
      g.warrantyEnding ? `${g.warrantyEnding} warranty ending` : '',
      g.amcEnding ? `${g.amcEnding} AMC ending` : '',
      g.replacementDue ? `${g.replacementDue} to replace` : '',
    ].filter((p) => !!p);
    return parts.join(' · ') || '—';
  }
}
