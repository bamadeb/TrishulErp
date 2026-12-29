import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, input } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSort, MatSortHeader, Sort } from '@angular/material/sort';
import { MatTableModule } from '@angular/material/table';
import { MatTooltip } from '@angular/material/tooltip';
import { Router, RouterLink } from '@angular/router';
import { Subject, debounceTime, distinctUntilChanged, filter } from 'rxjs';
import {
  ASSET_MANAGE_PERMISSION,
  AssetApi,
  ASSET_STATUSES,
  ASSET_STATUS_SEVERITY,
  AssetListItem,
  AssetListStore,
  AssetStatus,
  WARRANTY_SEVERITY,
} from '@trishul/compliance-data-access';
import { HasPermission } from '@trishul/core-auth';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { openAssetForm } from './asset-form.dialog';

/**
 * Assets & Compliance > Asset register: every company asset with where it is, who holds it, its cost and age, its
 * warranty and when it is due for replacement. Retired, lost and disposed assets are hidden unless asked for.
 */
@Component({
  selector: 'trishul-asset-list-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatTableModule,
    MatSort,
    MatSortHeader,
    MatPaginator,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatCheckbox,
    MatButton,
    MatIcon,
    MatTooltip,
    PageHeader,
    StatusBadge,
    HasPermission,
  ],
  providers: [AssetListStore],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './asset-list.page.html',
  styleUrl: './compliance-table.scss',
})
export class AssetListPage implements OnInit {
  /** From the query string: ?replacement=Due, ?status=Repair. */
  readonly replacement = input<string>();
  readonly status = input<string>();

  protected readonly store = inject(AssetListStore);
  private readonly dialog = inject(MatDialog);
  private readonly router = inject(Router);
  private readonly api = inject(AssetApi);

  protected readonly columns = ['assetTag', 'description', 'category', 'branch', 'holder', 'status', 'purchaseDate', 'warrantyEndDate', 'replacement'];
  protected readonly statuses = ASSET_STATUSES;
  protected readonly statusSeverity = ASSET_STATUS_SEVERITY;
  protected readonly warrantySeverity = WARRANTY_SEVERITY;
  protected readonly managePermission = ASSET_MANAGE_PERMISSION;
  private readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.store.updateQuery({ search: search || undefined }));
  }

  ngOnInit(): void {
    const replacement = this.replacement();
    const status = this.status() as AssetStatus | undefined;
    if (replacement === 'Due' || replacement === 'Due soon' || (status && ASSET_STATUSES.includes(status))) {
      this.store.updateQuery({
        replacement: replacement === 'Due' || replacement === 'Due soon' ? replacement : undefined,
        status: status && ASSET_STATUSES.includes(status) ? status : undefined,
      });
    }
  }

  protected onSearch(value: string): void {
    this.search$.next(value.trim());
  }

  protected onSort(sort: Sort): void {
    this.store.updateQuery({
      sort: sort.direction ? `${sort.direction === 'desc' ? '-' : ''}${sort.active}` : undefined,
    });
  }

  protected onPage(event: PageEvent): void {
    this.store.updateQuery({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  protected statusOf(a: AssetListItem): AssetStatus {
    return a.status as AssetStatus;
  }

  protected makeModel(a: AssetListItem): string {
    return [a.make, a.model].filter((p) => !!p).join(' ');
  }

  protected place(a: AssetListItem): string {
    return [a.locationText, a.departmentName].filter((p) => !!p).join(' · ');
  }

  protected age(months: number | null): string {
    if (months === null) return '';
    const years = Math.floor(months / 12);
    const rest = months % 12;
    return years ? `${years} y ${rest} m` : `${rest} m`;
  }

  /** QR labels: for the branch or category filtered on, else for the assets on this page. */
  protected printLabels(): void {
    const q = this.store.query();
    if (q.branchId || q.assetCategoryId) {
      this.api.printLabels({ branchId: q.branchId, assetCategoryId: q.assetCategoryId, layout: 'sheet' });
    } else {
      this.api.printLabels({ assetIds: this.store.items().map((a) => a.id), layout: 'sheet' });
    }
  }

  protected add(): void {
    const options = this.store.options();
    if (!options) return;
    openAssetForm(this.dialog, { options })
      .pipe(filter(Boolean))
      .subscribe((saved) => this.router.navigate(['/compliance/assets', saved.id]));
  }
}
