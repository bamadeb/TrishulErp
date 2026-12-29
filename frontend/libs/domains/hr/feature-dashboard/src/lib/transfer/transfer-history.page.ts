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
import { ActivatedRoute, RouterLink } from '@angular/router';
import { TransferApi, TransferDetail, TransferLookups, TransferRow } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-transfer-history-page',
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
  templateUrl: './transfer-history.page.html',
  styleUrl: './transfer.scss',
})
export class TransferHistoryPage {
  private readonly api = inject(TransferApi);
  private readonly route = inject(ActivatedRoute);
  protected readonly loading = signal(false);
  protected readonly rows = signal<TransferRow[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(10);
  protected readonly lookups = signal<TransferLookups | null>(null);
  protected readonly search = signal('');
  protected readonly departmentId = signal<number | null>(null);
  protected readonly branchId = signal<number | null>(null);
  protected readonly fromDate = signal('');
  protected readonly toDate = signal('');
  protected readonly detail = signal<TransferDetail | null>(null);

  constructor() {
    this.api.lookups().subscribe((lookups) => this.lookups.set(lookups));
    this.load();
    const id = Number(this.route.snapshot.queryParamMap.get('transferId'));
    if (id) this.view(id);
  }

  protected apply(): void {
    this.page.set(1);
    this.load();
  }

  protected reset(): void {
    this.search.set('');
    this.departmentId.set(null);
    this.branchId.set(null);
    this.fromDate.set('');
    this.toDate.set('');
    this.apply();
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
    this.pageSize.set(event.pageSize);
    this.load();
  }

  protected view(id: number): void {
    this.api.get(id).subscribe((detail) => this.detail.set(detail));
  }

  protected load(): void {
    this.loading.set(true);
    this.api
      .list({
        page: this.page(),
        pageSize: this.pageSize(),
        search: this.search(),
        departmentId: this.departmentId(),
        branchId: this.branchId(),
        fromDate: this.fromDate(),
        toDate: this.toDate(),
        historyOnly: true,
      })
      .subscribe({
        next: (page) => {
          this.rows.set(page.items);
          this.total.set(page.total);
          this.loading.set(false);
        },
        error: () => this.loading.set(false),
      });
  }
}
