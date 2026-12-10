import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  input,
  signal,
  OnInit,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { RouterLink } from '@angular/router';
import {
  AdvanceSummary,
  ApiClient,
  FinanceApplicationOut,
  FinancerOut,
  OpportunityDetail,
  listFinanceApplications,
  listFinancers,
  listOpportunityAdvances,
  rejectFinanceApplication,
  submitFinanceApplication,
} from '@trishul/core-api';
import { HasPermission } from '@trishul/core-auth';
import {
  PRE_ADVANCE_MANAGE,
  PRE_FINANCE_MANAGE,
} from '@trishul/presales-data-access';
import { StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { Observable } from 'rxjs';
import {
  AdvanceDialog,
  ApplicationDialogData,
  DisbursementDialog,
  FinanceApplicationDialog,
  SanctionDialog,
} from './finance-dialogs';
import { ReasonData, ReasonDialog } from './opportunity-dialogs';
import { rupees } from './presales.shared';

const FINANCE_STATUS: Record<string, StatusSeverity> = {
  'Docs pending': 'neutral',
  Submitted: 'info',
  Sanctioned: 'success',
  Disbursed: 'success',
  Rejected: 'contrast',
};

const ADVANCE_STATUS: Record<string, StatusSeverity> = {
  Received: 'success',
  Adjusted: 'info',
  Bounced: 'danger',
  Cancelled: 'contrast',
};

/** The loan applications of a deal: from the documents to the financer's payout. */
@Component({
  selector: 'trishul-deal-finance',
  imports: [DatePipe, MatButton, MatIcon, HasPermission, StatusBadge],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <div class="card">
      <h2>
        Loan applications ({{ applications().length }})
        @if (open()) {
          <span class="head-actions">
            <button
              mat-flat-button
              *trishulHasPermission="manage"
              (click)="start()"
            >
              <mat-icon>account_balance</mat-icon>New application
            </button>
          </span>
        }
      </h2>
      <table class="plain wide">
        <thead>
          <tr>
            <th>Application</th>
            <th>Financer</th>
            <th class="num">Loan</th>
            <th class="num">Sanctioned</th>
            <th class="num">Disbursed</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          @for (a of applications(); track a.id) {
            <tr>
              <td>
                {{ a.applicationNo }}
                <div class="muted">
                  {{
                    a.appliedOn
                      ? 'applied ' + (a.appliedOn | date: 'dd MMM yyyy')
                      : 'not submitted yet'
                  }}
                </div>
              </td>
              <td>
                {{ a.financerName }}
                <div class="muted">{{ a.financerReference ?? '' }}</div>
              </td>
              <td class="num">
                {{ money(a.loanAmount) }}
                @if (a.interestRate || a.tenureMonths) {
                  <div class="muted">
                    {{ a.interestRate ? a.interestRate + '%' : '' }}
                    {{ a.tenureMonths ? a.tenureMonths + ' m' : '' }}
                  </div>
                }
              </td>
              <td class="num">
                {{ a.sanctionedAmount ? money(a.sanctionedAmount) : '—' }}
              </td>
              <td class="num">
                {{ a.disbursedAmount ? money(a.disbursedAmount) : '—' }}
              </td>
              <td>
                <trishul-status-badge
                  [status]="a.status"
                  [severities]="severity"
                />
              </td>
              <td class="actions">
                <div
                  style="display: flex; flex-wrap: nowrap; gap: 4px; justify-content: flex-end; white-space: nowrap"
                >
                <ng-container *trishulHasPermission="manage">
                  @if (a.status === 'Docs pending') {
                    <button mat-button (click)="edit(a)">Edit</button>
                    <button mat-button (click)="submit(a)">
                      Mark submitted
                    </button>
                  }
                  @if (a.status === 'Submitted') {
                    <button mat-button (click)="edit(a)">Edit</button>
                    <button mat-button (click)="sanction(a)">Sanctioned</button>
                  }
                  @if (a.status === 'Sanctioned') {
                    <button mat-button (click)="disburse(a)">Disbursed</button>
                  }
                  @if (
                    a.status === 'Docs pending' || a.status === 'Submitted'
                  ) {
                    <button mat-button (click)="reject(a)">Rejected</button>
                  }
                </ng-container>
                </div>
              </td>
            </tr>
          } @empty {
            <tr>
              <td colspan="7" class="empty">
                {{
                  deal().financeMode === 'Cash'
                    ? 'This is a cash deal.'
                    : 'No loan application yet.'
                }}
              </td>
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
})
export class DealFinanceCard implements OnInit {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  readonly deal = input.required<OpportunityDetail>();
  protected readonly manage = PRE_FINANCE_MANAGE;
  protected readonly severity = FINANCE_STATUS;
  protected readonly money = rupees;
  protected readonly applications = signal<FinanceApplicationOut[]>([]);
  private financers: FinancerOut[] = [];

  ngOnInit(): void {
    this.load();
  }

  protected open(): boolean {
    const status = this.deal().status;
    return status === 'Open' || status === 'On hold';
  }

  private load(): void {
    this.api
      .call(listFinanceApplications, { opportunityId: this.deal().id })
      .subscribe((a) => this.applications.set(a));
    this.api.call(listFinancers).subscribe((f) => (this.financers = f));
  }

  private replace(updated: FinanceApplicationOut | undefined): void {
    if (updated) this.load();
  }

  protected start(): void {
    this.dialog
      .open<
        FinanceApplicationDialog,
        ApplicationDialogData,
        FinanceApplicationOut
      >(FinanceApplicationDialog, {
        data: { deal: this.deal(), financers: this.financers },
      })
      .afterClosed()
      .subscribe((a) => this.replace(a));
  }

  protected edit(a: FinanceApplicationOut): void {
    this.dialog
      .open<
        FinanceApplicationDialog,
        ApplicationDialogData,
        FinanceApplicationOut
      >(FinanceApplicationDialog, {
        data: { deal: this.deal(), financers: this.financers, existing: a },
      })
      .afterClosed()
      .subscribe((x) => this.replace(x));
  }

  protected submit(a: FinanceApplicationOut): void {
    this.api
      .call(submitFinanceApplication, { applicationId: a.id, body: {} })
      .subscribe(() => this.load());
  }

  protected sanction(a: FinanceApplicationOut): void {
    this.dialog
      .open<SanctionDialog, FinanceApplicationOut, FinanceApplicationOut>(
        SanctionDialog,
        { data: a },
      )
      .afterClosed()
      .subscribe((x) => this.replace(x));
  }

  protected disburse(a: FinanceApplicationOut): void {
    this.dialog
      .open<DisbursementDialog, FinanceApplicationOut, FinanceApplicationOut>(
        DisbursementDialog,
        { data: a },
      )
      .afterClosed()
      .subscribe((x) => this.replace(x));
  }

  protected reject(a: FinanceApplicationOut): void {
    const request = (note: string): Observable<FinanceApplicationOut> =>
      this.api.call(rejectFinanceApplication, {
        applicationId: a.id,
        body: { note },
      });
    this.dialog
      .open<ReasonDialog, ReasonData, string>(ReasonDialog, {
        data: {
          title: 'Application rejected',
          label: 'Why?',
          confirmText: 'Record',
          required: true,
        },
      })
      .afterClosed()
      .subscribe((note) => {
        if (note) request(note).subscribe(() => this.load());
      });
  }
}

/** The booking advance of a deal: money received before the order, held on the customer's advance account. */
@Component({
  selector: 'trishul-deal-advances',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatIcon,
    HasPermission,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <div class="card">
      <h2>
        Booking advance
        @if (summary(); as s) {
          <span class="muted">
            · {{ money(s.totalReceived) }} received{{
              s.percentOfDeal ? ' (' + s.percentOfDeal + '% of the deal)' : ''
            }}
          </span>
        }
        @if (open()) {
          <span class="head-actions">
            <button
              mat-flat-button
              *trishulHasPermission="takePermission"
              (click)="take()"
            >
              <mat-icon>payments</mat-icon>Take advance
            </button>
          </span>
        }
      </h2>
      <table class="plain">
        <thead>
          <tr>
            <th>Receipt</th>
            <th>Date</th>
            <th>Mode</th>
            <th>Reference</th>
            <th class="num">Amount</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          @for (a of summary()?.items ?? []; track a.receiptId) {
            <tr>
              <td>
                <a
                  class="name"
                  [routerLink]="['/sales/receipts', a.receiptId]"
                  >{{ a.receiptNo }}</a
                >
                @if (a.orderNo) {
                  <div class="muted">order {{ a.orderNo }}</div>
                }
              </td>
              <td class="nowrap">{{ a.receiptDate | date: 'dd MMM yyyy' }}</td>
              <td>{{ a.paymentMode }}</td>
              <td>{{ a.referenceNo ?? '—' }}</td>
              <td class="num">{{ money(a.amount) }}</td>
              <td>
                <trishul-status-badge
                  [status]="a.status"
                  [severities]="severity"
                />
              </td>
            </tr>
          } @empty {
            <tr>
              <td colspan="6" class="empty">No advance received yet.</td>
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
})
export class DealAdvancesCard implements OnInit {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  readonly deal = input.required<OpportunityDetail>();
  protected readonly takePermission = PRE_ADVANCE_MANAGE;
  protected readonly severity = ADVANCE_STATUS;
  protected readonly money = rupees;
  protected readonly summary = signal<AdvanceSummary | null>(null);

  ngOnInit(): void {
    this.load();
  }

  protected open(): boolean {
    const status = this.deal().status;
    return status === 'Open' || status === 'On hold';
  }

  private load(): void {
    this.api
      .call(listOpportunityAdvances, { opportunityId: this.deal().id })
      .subscribe((s) => this.summary.set(s));
  }

  protected take(): void {
    this.dialog
      .open<AdvanceDialog, OpportunityDetail, AdvanceSummary>(AdvanceDialog, {
        data: this.deal(),
      })
      .afterClosed()
      .subscribe((s) => s && this.summary.set(s));
  }
}
