import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import {
  ACC_VOUCHER_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  VoucherDetail,
  VoucherTemplateItem,
  deleteVoucherTemplate,
  listVoucherTemplates,
  withRowVersion,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { filter, finalize, switchMap } from 'rxjs';
import { inr } from './ledger.shared';
import { useQuickEntry } from './quick-entry.open';

/**
 * Accounts › Quick entries: saved vouchers and journals (rent, electricity, bank charges ...). Using one fills in the
 * voucher or journal form; it is then saved and approved like any other voucher. New quick entries are saved from
 * the voucher / journal form or from an existing voucher ("Save as quick entry").
 */
@Component({
  selector: 'trishul-quick-entries-page',
  imports: [
    RouterLink,
    MatButton,
    MatIconButton,
    MatFormField,
    MatLabel,
    MatIcon,
    MatProgressBar,
    MatSelect,
    MatOption,
    MatTooltip,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .warn {
      color: var(--mat-sys-error);
    }
  `,
  template: `
    <trishul-page-header
      title="Quick entries"
      subtitle="Saved vouchers and journals for routine bills: use one to fill in the form, then check and save"
    >
      <a mat-stroked-button routerLink="/accounts/vouchers">
        <mat-icon>receipt</mat-icon>Vouchers
      </a>
    </trishul-page-header>
    <div class="filters">
      @if ((ctx.companies() ?? []).length > 1) {
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Company</mat-label>
          <mat-select
            [value]="ctx.companyId()"
            (valueChange)="ctx.pick($event)"
          >
            @for (c of ctx.companies(); track c.id) {
              <mat-option [value]="c.id"
                >{{ c.code }} · {{ c.legalName }}</mat-option
              >
            }
          </mat-select>
        </mat-form-field>
      }
    </div>
    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table class="plain wide">
          <thead>
            <tr>
              <th>Name</th>
              <th>Type</th>
              <th>Account</th>
              <th class="num">Lines</th>
              <th class="num">Fixed amount</th>
              <th>Narration</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (t of rows(); track t.id) {
              <tr>
                <td>
                  {{ t.name }}
                  @if (t.problems) {
                    <div class="warn">
                      {{ t.problems }} item(s) to pick again
                    </div>
                  }
                </td>
                <td>{{ t.voucherType }}</td>
                <td>{{ t.account ?? '—' }}</td>
                <td class="num">{{ t.lineCount || '—' }}</td>
                <td class="num">
                  {{ t.fixedAmount ? money(t.fixedAmount) : 'typed each time' }}
                </td>
                <td class="muted">{{ t.narration ?? '' }}</td>
                <td class="nowrap">
                  @if (canManage) {
                    <button mat-button [disabled]="busy()" (click)="use(t)">
                      <mat-icon>play_arrow</mat-icon>Use
                    </button>
                    <button
                      mat-icon-button
                      matTooltip="Remove"
                      aria-label="Remove quick entry"
                      [disabled]="busy()"
                      (click)="remove(t)"
                    >
                      <mat-icon>delete</mat-icon>
                    </button>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty">
                  {{
                    loading()
                      ? 'Loading…'
                      : 'No quick entries yet. Save one from the New voucher / New journal form, or from an existing voucher.'
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </div>
  `,
})
export class QuickEntriesPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canManage =
    inject(AuthStore).hasPermission(ACC_VOUCHER_MANAGE);
  protected readonly money = inr;
  protected readonly rows = signal<VoucherTemplateItem[]>([]);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  protected use(t: VoucherTemplateItem): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.busy.set(true);
    useQuickEntry(this.dialog, this.api, companyId, t.id)
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((saved: VoucherDetail | undefined) => {
        this.load(companyId);
        if (saved) {
          this.snack.open(
            saved.status === 'Posted'
              ? `${saved.voucherNo} posted.`
              : `${saved.voucherNo} sent for approval.`,
            'OK',
            { duration: 3000 },
          );
        }
      });
  }

  protected remove(t: VoucherTemplateItem): void {
    const companyId = this.ctx.companyId();
    confirmAction(this.dialog, {
      title: `Remove “${t.name}”?`,
      message: 'Vouchers already made from it are not changed.',
      confirmText: 'Remove',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(
              deleteVoucherTemplate,
              { templateId: t.id },
              withRowVersion(t.rowVersion),
            )
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe(() => this.load(companyId));
  }

  private load(companyId: number | null): void {
    this.rows.set([]);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    this.api
      .call(listVoucherTemplates, { companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((rows) => this.rows.set(rows));
  }
}
