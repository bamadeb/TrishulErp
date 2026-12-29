import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { TransferApi, TransferDetail, TransferRow } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-transfer-order-page',
  imports: [DatePipe, RouterLink, MatButton, MatIcon, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './transfer-order.page.html',
  styleUrl: './transfer.scss',
})
export class TransferOrderPage {
  private readonly api = inject(TransferApi);
  private readonly route = inject(ActivatedRoute);
  protected readonly loading = signal(false);
  protected readonly rows = signal<TransferRow[]>([]);
  protected readonly detail = signal<TransferDetail | null>(null);

  constructor() {
    this.loading.set(true);
    this.api.list({ page: 1, pageSize: 50 }).subscribe({
      next: (page) => {
        const ready = page.items.filter((row) => row.status === 'Completed' || row.status === 'Approved');
        this.rows.set(ready);
        const requested = Number(this.route.snapshot.queryParamMap.get('transferId'));
        const id = requested || ready[0]?.id;
        if (id) this.open(id);
        else this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  protected open(id: number): void {
    this.loading.set(true);
    this.api.get(id).subscribe({
      next: (detail) => {
        this.detail.set(detail);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  protected download(): void {
    const detail = this.detail();
    if (!detail) return;
    this.api.orderPdf(detail.id).subscribe((blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${(detail.orderNo || detail.transferNo).replaceAll('/', '-')}.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    });
  }

  protected print(): void {
    window.print();
  }
}
