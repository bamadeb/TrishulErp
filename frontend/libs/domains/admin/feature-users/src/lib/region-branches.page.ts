import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  RegionBranch,
  RegionOut,
  WarehouseApi,
} from '@trishul/admin-data-access';
import { PageHeader } from '@trishul/shared-ui';

/**
 * Administration > Regions: pick a region (Coastal, West) and see its warehouses and the branches each
 * warehouse supplies. The warehouse decides the region; the mapping is changed on the server, not here.
 */
@Component({
  selector: 'trishul-region-branches-page',
  imports: [
    MatFormField,
    MatLabel,
    MatIcon,
    MatProgressBar,
    MatSelect,
    MatOption,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      title="Regions"
      subtitle="Choose a region to see its warehouses and the branches they supply."
    />

    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>

    @if (failed()) {
      <p class="note">Could not load the regions.</p>
    } @else {
      <mat-form-field class="picker">
        <mat-label>Region</mat-label>
        <mat-select
          [value]="regionId()"
          (selectionChange)="choose($event.value)"
          aria-label="Region"
        >
          @for (region of regions(); track region.id) {
            <mat-option [value]="region.id">{{ region.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>

      @if (selected(); as region) {
        <p class="summary">
          {{ region.warehouseCount }}
          {{ region.warehouseCount === 1 ? 'warehouse' : 'warehouses' }} ·
          {{ region.branchCount }}
          {{ region.branchCount === 1 ? 'branch' : 'branches' }}
        </p>
      }

      <table class="sites">
        <thead>
          <tr>
            <th>Code</th>
            <th>Name</th>
            <th>Type</th>
            <th>Supplying warehouse</th>
            <th class="num">Stock locations</th>
          </tr>
        </thead>
        <tbody>
          @for (site of sites(); track site.id) {
            <tr [class.warehouse]="site.branchType === 'Warehouse'">
              <td>{{ site.code }}</td>
              <td>
                @if (site.branchType === 'Warehouse') {
                  <mat-icon class="kind" aria-hidden="true">warehouse</mat-icon>
                }
                {{ site.name }}
              </td>
              <td>{{ site.branchType }}</td>
              <td>
                {{
                  site.branchType === 'Warehouse'
                    ? '—'
                    : (site.warehouseName ?? 'None')
                }}
              </td>
              <td class="num">{{ site.locationCount }}</td>
            </tr>
          } @empty {
            @if (!loading()) {
              <tr>
                <td colspan="5" class="note">No branches in this region.</td>
              </tr>
            }
          }
        </tbody>
      </table>
    }
  `,
  styles: `
    .progress {
      height: 4px;
      margin-bottom: 0.5rem;
    }
    .picker {
      width: min(20rem, 100%);
    }
    .summary,
    .note {
      color: var(--mat-sys-on-surface-variant);
      margin: 0 0 0.75rem;
    }
    .sites {
      width: 100%;
      border-collapse: collapse;
    }
    .sites th,
    .sites td {
      text-align: left;
      padding: 0.6rem 0.75rem;
      border-top: 1px solid var(--mat-sys-outline-variant);
    }
    .sites th {
      font: var(--mat-sys-label-large);
      color: var(--mat-sys-on-surface-variant);
      border-top: 0;
    }
    .sites .num {
      text-align: right;
    }
    .sites tr.warehouse {
      background: var(--mat-sys-surface-container);
      font-weight: 500;
    }
    .kind {
      vertical-align: middle;
      margin-right: 0.25rem;
      color: var(--mat-sys-primary);
    }
  `,
})
export class RegionBranchesPage {
  private readonly api = inject(WarehouseApi);

  protected readonly loading = signal(true);
  protected readonly failed = signal(false);
  protected readonly regions = signal<RegionOut[]>([]);
  protected readonly regionId = signal<number | null>(null);
  protected readonly sites = signal<RegionBranch[]>([]);
  protected readonly selected = computed(
    () => this.regions().find((r) => r.id === this.regionId()) ?? null,
  );

  constructor() {
    this.api.regions().subscribe({
      next: (regions) => {
        this.regions.set(regions);
        if (regions.length > 0) this.choose(regions[0].id);
        else this.loading.set(false);
      },
      error: () => {
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected choose(regionId: number): void {
    this.regionId.set(regionId);
    this.loading.set(true);
    this.api.regionBranches(regionId).subscribe({
      next: (sites) => {
        if (this.regionId() !== regionId) return; // a newer choice is on its way
        this.sites.set(sites);
        this.loading.set(false);
      },
      error: () => {
        this.sites.set([]);
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }
}
