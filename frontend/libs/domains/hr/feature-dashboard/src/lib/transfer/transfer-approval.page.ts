import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { TransferApi, TransferDetail, TransferRow } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-transfer-approval-page',
  imports: [DatePipe, FormsModule, RouterLink, MatButton, MatFormField, MatLabel, MatIcon, MatInput, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './transfer-approval.page.html',
  styleUrl: './transfer.scss',
})
export class TransferApprovalPage {
  private readonly api = inject(TransferApi);
  private readonly snack = inject(MatSnackBar);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly queue = signal<TransferRow[]>([]);
  protected readonly detail = signal<TransferDetail | null>(null);
  protected readonly remarks = signal('');

  constructor() {
    this.loadQueue();
  }

  protected initials(name: string): string {
    return name.split(' ').filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  }

  protected open(id: number): void {
    this.loading.set(true);
    this.api.get(id).subscribe({
      next: (detail) => {
        this.detail.set(detail);
        this.remarks.set('');
        this.loading.set(false);
        void this.router.navigate([], { queryParams: { transferId: id }, replaceUrl: true });
      },
      error: () => this.loading.set(false),
    });
  }

  protected decide(action: 'approve' | 'reject' | 'sendBack'): void {
    const detail = this.detail();
    if (!detail) return;
    if (action !== 'approve' && !this.remarks().trim()) {
      this.snack.open('Enter remarks before rejecting or sending back.', 'Close', { duration: 3000 });
      return;
    }
    this.saving.set(true);
    const request =
      action === 'approve'
        ? this.api.approve(detail.id, this.remarks() || null)
        : action === 'reject'
          ? this.api.reject(detail.id, this.remarks())
          : this.api.sendBack(detail.id, this.remarks());
    request.subscribe({
      next: (updated) => {
        this.saving.set(false);
        this.detail.set(updated);
        this.snack.open('Decision saved.', 'Close', { duration: 3000 });
        this.loadQueue(false);
      },
      error: () => this.saving.set(false),
    });
  }

  private loadQueue(openFirst = true): void {
    this.loading.set(true);
    this.api.list({ page: 1, pageSize: 50, pendingOnly: true }).subscribe({
      next: (page) => {
        this.queue.set(page.items);
        const requested = Number(this.route.snapshot.queryParamMap.get('transferId'));
        const nextId = requested || page.items[0]?.id;
        if (openFirst && nextId) this.open(nextId);
        else this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
