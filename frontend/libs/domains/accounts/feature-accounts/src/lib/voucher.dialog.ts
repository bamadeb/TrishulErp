import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { ACC_VOUCHER_MANAGE } from '@trishul/accounts-data-access';
import {
  ApiClient,
  VoucherDetail,
  approveVoucher,
  cancelVoucher,
  getVoucher,
  rejectVoucher,
  saveVoucherAsTemplate,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { Observable, filter, finalize, switchMap } from 'rxjs';
import { JournalDialog } from './journal.dialog';
import { inr } from './ledger.shared';
import { askQuickEntryName } from './quick-entry.shared';

export const VOUCHER_STATUS: Record<string, StatusSeverity> = {
  Posted: 'success',
  'Pending approval': 'warn',
  Rejected: 'danger',
  Cancelled: 'contrast',
};

type Action = 'approve' | 'reject' | 'cancel';

/** One voucher: its lines and GST, approve or reject it (someone else's, above the limit), or cancel it. */
@Component({
  selector: 'trishul-voucher-dialog',
  imports: [
    DatePipe,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatProgressBar,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    mat-dialog-content {
      min-width: min(52rem, 85vw);
    }
    .facts {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 24px;
      margin-bottom: 12px;
    }
    tfoot td {
      font-weight: 600;
    }
    .remarks {
      width: 100%;
      margin-top: 12px;
    }
  `,
  template: `
    <h2 mat-dialog-title>
      {{ voucher()?.voucherNo ?? 'Voucher' }}
    </h2>
    <mat-dialog-content>
      @if (!voucher()) {
        <mat-progress-bar mode="indeterminate" />
      }
      @if (voucher(); as v) {
        <div class="facts">
          <span>{{ v.voucherDate | date: 'dd MMM yyyy' }}</span>
          <span>{{ v.voucherType }} voucher</span>
          <trishul-status-badge [status]="v.status" [severities]="severity" />
          @if (v.branchName) {
            <span class="muted">{{ v.branchName }}</span>
          }
        </div>
        <div class="facts">
          @if (v.account) {
            <span
              >{{ fromLabel(v) }}: <strong>{{ v.account }}</strong></span
            >
          }
          @if (v.reverseOn) {
            <span
              >Reversed on
              <strong>{{ v.reverseOn | date: 'dd MMM yyyy' }}</strong></span
            >
          }
          @if (v.toAccount) {
            <span
              >To: <strong>{{ v.toAccount }}</strong></span
            >
          }
          @if (v.partyName) {
            <span
              >{{ v.voucherType === 'Payment' ? 'Paid to' : 'Received from' }}:
              <strong>{{ v.partyName }}</strong></span
            >
          }
          @if (v.paymentMode || v.referenceNo) {
            <span class="muted"
              >{{ v.paymentMode ?? '' }} {{ v.referenceNo ?? '' }}</span
            >
          }
        </div>
        @if (v.narration) {
          <p>{{ v.narration }}</p>
        }
        @if (v.voucherType === 'Journal') {
          <div class="table-scroll">
            <table class="plain wide">
              <thead>
                <tr>
                  <th>Ledger</th>
                  <th>Customer / supplier</th>
                  <th>Cost centre</th>
                  <th class="num">Debit</th>
                  <th class="num">Credit</th>
                </tr>
              </thead>
              <tbody>
                @for (l of v.lines; track l.lineNo) {
                  <tr>
                    <td>
                      {{ l.accountCode }} · {{ l.accountName }}
                      @if (l.narration) {
                        <div class="muted">{{ l.narration }}</div>
                      }
                    </td>
                    <td>{{ l.party ?? '' }}</td>
                    <td>{{ l.costCentre ?? '' }}</td>
                    <td class="num">
                      {{ l.entrySide === 'Dr' ? money(l.amount) : '' }}
                    </td>
                    <td class="num">
                      {{ l.entrySide === 'Cr' ? money(l.amount) : '' }}
                    </td>
                  </tr>
                }
              </tbody>
              <tfoot>
                <tr>
                  <td colspan="3">Total</td>
                  <td class="num">{{ money(v.amount) }}</td>
                  <td class="num">{{ money(v.amount) }}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        } @else if (v.lines.length) {
          <div class="table-scroll">
            <table class="plain wide">
              <thead>
                <tr>
                  <th>Ledger</th>
                  <th>Cost centre</th>
                  <th class="num">Amount</th>
                  <th class="num">GST</th>
                  <th class="num">Total</th>
                </tr>
              </thead>
              <tbody>
                @for (l of v.lines; track l.lineNo) {
                  <tr>
                    <td>
                      {{ l.accountCode }} · {{ l.accountName }}
                      @if (l.narration) {
                        <div class="muted">{{ l.narration }}</div>
                      }
                    </td>
                    <td>{{ l.costCentre ?? '' }}</td>
                    <td class="num">{{ money(l.amount) }}</td>
                    <td class="num">
                      {{ money(lineTax(l), true) }}
                      @if (Number(l.gstPct)) {
                        <div class="muted">
                          {{ Number(l.gstPct) }}%
                          {{ Number(l.igst) ? 'IGST' : 'CGST+SGST' }}
                        </div>
                      }
                    </td>
                    <td class="num">
                      {{ money(Number(l.amount) + lineTax(l)) }}
                    </td>
                  </tr>
                }
              </tbody>
              <tfoot>
                <tr>
                  <td colspan="4">Total</td>
                  <td class="num">{{ money(v.amount) }}</td>
                </tr>
                @if (Number(v.tdsAmount)) {
                  <tr>
                    <td colspan="4">Less TDS</td>
                    <td class="num">{{ money(v.tdsAmount) }}</td>
                  </tr>
                  <tr>
                    <td colspan="4">Paid</td>
                    <td class="num">
                      {{ money(Number(v.amount) - Number(v.tdsAmount)) }}
                    </td>
                  </tr>
                }
              </tfoot>
            </table>
          </div>
        } @else {
          <p>
            Amount <strong>{{ money(v.amount) }}</strong>
          </p>
        }
        <p class="muted">
          Entered by {{ v.enteredBy ?? '—' }}
          {{ v.enteredAt | date: 'dd MMM yyyy HH:mm' }}
          @if (v.approvedBy) {
            · {{ v.status === 'Rejected' ? 'Rejected' : 'Approved' }} by
            {{ v.approvedBy }} {{ v.approvedAt | date: 'dd MMM yyyy HH:mm' }}
          }
          @if (v.decisionRemarks) {
            · “{{ v.decisionRemarks }}”
          }
          @if (v.cancelReason) {
            · Cancelled {{ v.cancelledAt | date: 'dd MMM yyyy' }}: “{{
              v.cancelReason
            }}”
          }
        </p>
        @if (action(); as a) {
          <mat-form-field appearance="outline" class="remarks">
            <mat-label>{{
              a === 'cancel'
                ? 'Why cancel?'
                : a === 'reject'
                  ? 'Why reject?'
                  : 'Remarks (optional)'
            }}</mat-label>
            <textarea
              matInput
              rows="2"
              maxlength="300"
              [value]="remarks()"
              (input)="remarks.set($any($event.target).value)"
            ></textarea>
          </mat-form-field>
        }
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      @if (voucher(); as v) {
        @if (action(); as a) {
          <button mat-button (click)="action.set(null)">Back</button>
          <button
            mat-flat-button
            [disabled]="!remarksOk() || busy()"
            (click)="confirm(v, a)"
          >
            {{
              a === 'approve'
                ? 'Approve and post'
                : a === 'reject'
                  ? 'Reject'
                  : 'Cancel voucher'
            }}
          </button>
        } @else {
          @if (v.journalId) {
            <button mat-button (click)="openJournal(v.journalId)">
              <mat-icon>receipt_long</mat-icon>Journal
            </button>
          }
          @if (v.reversalJournalId) {
            <button mat-button (click)="openJournal(v.reversalJournalId)">
              <mat-icon>undo</mat-icon>Reversal
            </button>
          }
          @if (canManage) {
            <button mat-button (click)="saveAsQuickEntry(v)">
              <mat-icon>bookmark_add</mat-icon>Save as quick entry
            </button>
          }
          @if (
            canManage &&
            (v.status === 'Posted' || v.status === 'Pending approval')
          ) {
            <button mat-button (click)="start('cancel')">
              <mat-icon>block</mat-icon>Cancel voucher
            </button>
          }
          @if (v.canApprove) {
            <button mat-button (click)="start('reject')">Reject</button>
            <button mat-flat-button (click)="start('approve')">Approve</button>
          }
          <button mat-flat-button mat-dialog-close>Close</button>
        }
      }
    </mat-dialog-actions>
  `,
})
export class VoucherDialog {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly canManage =
    inject(AuthStore).hasPermission(ACC_VOUCHER_MANAGE);
  protected readonly voucher = signal<VoucherDetail | null>(null);
  protected readonly action = signal<Action | null>(null);
  protected readonly remarks = signal('');
  protected readonly busy = signal(false);
  protected readonly money = inr;
  protected readonly severity = VOUCHER_STATUS;
  protected readonly Number = Number;
  /** Set once something changed, so the list reloads. */
  changed = false;

  protected readonly remarksOk = computed(() => {
    const text = this.remarks().trim();
    const a = this.action();
    return a === 'approve' || text.length >= (a === 'cancel' ? 3 : 1);
  });

  constructor() {
    const { voucherId } = inject<{ voucherId: number }>(MAT_DIALOG_DATA);
    this.api
      .call(getVoucher, { voucherId })
      .subscribe((v) => this.voucher.set(v));
  }

  protected fromLabel(v: VoucherDetail): string {
    return v.voucherType === 'Payment'
      ? 'Paid from'
      : v.voucherType === 'Receipt'
        ? 'Received into'
        : 'From';
  }

  protected lineTax(l: VoucherDetail['lines'][number]): number {
    return Number(l.cgst) + Number(l.sgst) + Number(l.igst);
  }

  protected start(a: Action): void {
    this.remarks.set('');
    this.action.set(a);
  }

  protected confirm(v: VoucherDetail, a: Action): void {
    const text = this.remarks().trim();
    let request: Observable<VoucherDetail>;
    if (a === 'cancel') {
      request = this.api.call(cancelVoucher, {
        voucherId: v.id,
        body: { reason: text },
      });
    } else {
      const fn = a === 'approve' ? approveVoucher : rejectVoucher;
      request = this.api.call(fn, {
        voucherId: v.id,
        body: { remarks: text || null },
      });
    }
    this.busy.set(true);
    request.pipe(finalize(() => this.busy.set(false))).subscribe((saved) => {
      this.changed = true;
      this.action.set(null);
      this.voucher.set(saved);
    });
  }

  protected saveAsQuickEntry(v: VoucherDetail): void {
    askQuickEntryName(
      this.dialog,
      v.partyName ?? '',
      undefined,
      'Same accounts, lines and amounts; change them when you use it',
    )
      .pipe(
        filter((answer) => !!answer),
        switchMap((answer) =>
          this.api.call(saveVoucherAsTemplate, {
            voucherId: v.id,
            body: { name: answer?.name ?? '' },
          }),
        ),
      )
      .subscribe((saved) =>
        this.snack.open(`Quick entry “${saved.name}” saved.`, 'OK', {
          duration: 3000,
        }),
      );
  }

  protected openJournal(journalId: number): void {
    this.dialog.open(JournalDialog, { data: { journalId } });
  }
}
