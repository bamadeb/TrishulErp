import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, input } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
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
import { MatSort, MatSortHeader, Sort } from '@angular/material/sort';
import { MatTableModule } from '@angular/material/table';
import { MatTooltip } from '@angular/material/tooltip';
import { Router, RouterLink } from '@angular/router';
import { Subject, debounceTime, distinctUntilChanged, filter } from 'rxjs';
import {
  COMPANY_DOCUMENT_MANAGE_PERMISSION,
  COMPANY_DOCUMENT_STATUSES,
  COMPANY_DOCUMENT_STATUS_SEVERITY,
  CompanyDocumentListStore,
  CompanyDocumentStatus,
  DOCUMENT_GROUPS,
} from '@trishul/compliance-data-access';
import { HasPermission } from '@trishul/core-auth';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { openCompanyDocumentForm } from './company-document-form.dialog';

/**
 * Assets & Compliance > Company documents: the register of agreements, licences, policies, sanction letters and
 * statutory papers, each with its validity status from today's date. Renewed versions are hidden unless asked for.
 */
@Component({
  selector: 'trishul-company-document-list-page',
  imports: [
    DatePipe,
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
  providers: [CompanyDocumentListStore],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './company-document-list.page.html',
  styleUrl: './compliance-table.scss',
})
export class CompanyDocumentListPage implements OnInit {
  /** From the query string, e.g. a dashboard tile: ?status=Expired, ?branchId=10. */
  readonly status = input<string>();
  readonly branchId = input<string>();

  protected readonly store = inject(CompanyDocumentListStore);
  private readonly dialog = inject(MatDialog);
  private readonly router = inject(Router);

  protected readonly columns = [
    'title',
    'documentType',
    'owner',
    'expiryDate',
    'status',
    'responsible',
    'files',
  ];
  protected readonly statuses = COMPANY_DOCUMENT_STATUSES;
  protected readonly severities = COMPANY_DOCUMENT_STATUS_SEVERITY;
  protected readonly groups = DOCUMENT_GROUPS;
  protected readonly managePermission = COMPANY_DOCUMENT_MANAGE_PERMISSION;
  protected readonly expiryWindows = [30, 60, 90, 180];

  private readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) =>
        this.store.updateQuery({ search: search || undefined }),
      );
  }

  ngOnInit(): void {
    const status = this.status() as CompanyDocumentStatus | undefined;
    const branchId = Number(this.branchId()) || undefined;
    if ((status && COMPANY_DOCUMENT_STATUSES.includes(status)) || branchId) {
      this.store.updateQuery({
        status: status && COMPANY_DOCUMENT_STATUSES.includes(status) ? status : undefined,
        branchId,
      });
    }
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

  protected add(): void {
    const options = this.store.options();
    if (!options) return;
    openCompanyDocumentForm(this.dialog, { mode: 'add', options })
      .pipe(filter(Boolean))
      .subscribe((saved) =>
        this.router.navigate(['/compliance/documents', saved.id]),
      );
  }

  protected daysText(days: number | null): string {
    if (days === null) return 'No expiry';
    if (days < 0) return `${-days} days ago`;
    if (days === 0) return 'Today';
    return `In ${days} days`;
  }
}
