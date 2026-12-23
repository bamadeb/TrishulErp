import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import { TransferApi, TransferLookups, TransferRow } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-transfer-requests-page',
  imports: [
    DatePipe,
    FormsModule,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatPaginator,
    MatProgressBar,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './transfer-requests.page.html',
  styleUrl: './transfer.scss',
})
export class TransferRequestsPage {
  private readonly api = inject(TransferApi);
  protected readonly loading = signal(false);
  protected readonly rows = signal<TransferRow[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(10);
  protected readonly counts = signal<Record<string, number>>({});
  protected readonly lookups = signal<TransferLookups | null>(null);
  protected readonly search = signal('');
  protected readonly status = signal('');
  protected readonly transferType = signal('');
  protected readonly departmentId = signal<number | null>(null);
  protected readonly branchId = signal<number | null>(null);
  protected readonly tabs = [
    { id: '', label: 'All Requests' },
    { id: 'Pending', label: 'Pending' },
    { id: 'Approved', label: 'Approved' },
    { id: 'Rejected', label: 'Rejected' },
    { id: 'Scheduled', label: 'Scheduled' },
    { id: 'Draft', label: 'Draft' },
  ];

  constructor() {
    this.api.lookups().subscribe((lookups) => this.lookups.set(lookups));
    this.load();
  }

  protected initials(name: string): string {
    return name.split(' ').filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  }

  protected tabCount(id: string): number {
    const counts = this.counts();
    if (!id) return counts['all'] ?? 0;
    return counts[id.toLowerCase()] ?? 0;
  }

  protected setStatus(status: string): void {
    this.status.set(status);
    this.page.set(1);
    this.load();
  }

  protected apply(): void {
    this.page.set(1);
    this.load();
  }

  protected reset(): void {
    this.search.set('');
    this.status.set('');
    this.transferType.set('');
    this.departmentId.set(null);
    this.branchId.set(null);
    this.apply();
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
    this.pageSize.set(event.pageSize);
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.api
      .list({
        page: this.page(),
        pageSize: this.pageSize(),
        search: this.search(),
        status: this.status(),
        transferType: this.transferType(),
        departmentId: this.departmentId(),
        branchId: this.branchId(),
      })
      .subscribe({
        next: (page) => {
          this.rows.set(page.items);
          this.total.set(page.total);
          this.counts.set(page.counts);
          this.loading.set(false);
        },
        error: () => this.loading.set(false),
      });
  }
}
