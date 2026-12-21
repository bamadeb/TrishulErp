import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { DatePipe } from '@angular/common';
import { MatButtonModule } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  FinancerOption,
  MachineCover,
  MachineFinanceOut,
  MachineInsuranceOut,
  getMachineCover,
  removeMachineFinance,
  removeMachineInsurance,
} from '@trishul/core-api';
import { StatusBadge, StatusSeverity, confirmAction } from '@trishul/shared-ui';
import { EMPTY, catchError, filter, of, switchMap } from 'rxjs';
import { openMachineCoverDialog } from './machine-cover.dialog';

const SEVERITY: Record<string, StatusSeverity> = {
  Active: 'success',
  Running: 'success',
  Upcoming: 'info',
  'Expiring soon': 'warn',
  'Ending soon': 'warn',
  Expired: 'danger',
  Ended: 'neutral',
  Closed: 'neutral',
};

/** Insurance policies and loans of a machine (client point 68), on the machine page. */
@Component({
  selector: 'trishul-machine-cover-panel',
  imports: [DatePipe, MatButtonModule, MatIconModule, StatusBadge],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="cover" aria-label="Insurance and finance">
      <div class="head">
        <h2>Insurance</h2>
        @if (canManage()) {
          <button mat-stroked-button type="button" (click)="addPolicy()">
            <mat-icon>add</mat-icon>
            {{
              cover().insurance.length ? 'Renewal / new policy' : 'Add policy'
            }}
          </button>
        }
      </div>
      @if (cover().insurance.length === 0) {
        <p class="muted">No insurance recorded.</p>
      } @else {
        <table>
          <thead>
            <tr>
              <th>Insurer / policy</th>
              <th>Period</th>
              <th class="num">Insured value</th>
              <th class="num">Premium</th>
              <th>Status</th>
              @if (canManage()) {
                <th></th>
              }
            </tr>
          </thead>
          <tbody>
            @for (p of cover().insurance; track p.id) {
              <tr>
                <td>
                  <div>{{ p.insurerName }}</div>
                  <div class="muted">
                    {{ p.policyNumber ?? 'No policy no.' }}
                    @if (p.coverType) {
                      · {{ p.coverType }}
                    }
                  </div>
                </td>
                <td>
                  {{
                    p.startDate
                      ? (p.startDate | date: 'd MMM y') + ' – '
                      : 'to '
                  }}
                  {{ p.endDate | date: 'd MMM y' }}
                </td>
                <td class="num">{{ amount(p.insuredValue) }}</td>
                <td class="num">{{ amount(p.premium) }}</td>
                <td>
                  <trishul-status-badge
                    [status]="p.status"
                    [severities]="severity"
                  />
                  <div class="muted">{{ daysText(p.daysLeft, p.status) }}</div>
                </td>
                @if (canManage()) {
                  <td class="actions">
                    <button
                      mat-icon-button
                      type="button"
                      aria-label="Change policy"
                      (click)="editPolicy(p)"
                    >
                      <mat-icon>edit</mat-icon>
                    </button>
                    <button
                      mat-icon-button
                      type="button"
                      aria-label="Remove policy"
                      (click)="removePolicy(p)"
                    >
                      <mat-icon>delete</mat-icon>
                    </button>
                  </td>
                }
              </tr>
            }
          </tbody>
        </table>
      }

      <div class="head">
        <h2>Finance</h2>
        @if (canManage()) {
          <button mat-stroked-button type="button" (click)="addLoan()">
            <mat-icon>add</mat-icon>
            Add loan
          </button>
        }
      </div>
      @if (cover().finance.length === 0) {
        <p class="muted">No loan recorded.</p>
      } @else {
        <table>
          <thead>
            <tr>
              <th>Financer / account</th>
              <th>EMIs</th>
              <th class="num">Loan</th>
              <th class="num">EMI</th>
              <th>Status</th>
              @if (canManage()) {
                <th></th>
              }
            </tr>
          </thead>
          <tbody>
            @for (l of cover().finance; track l.id) {
              <tr>
                <td>
                  <div>{{ l.financerName }}</div>
                  <div class="muted">
                    {{ l.loanAccountNo ?? 'No account no.' }}
                  </div>
                </td>
                <td>
                  {{
                    l.startDate
                      ? (l.startDate | date: 'd MMM y') + ' – '
                      : 'to '
                  }}
                  {{ l.endDate | date: 'd MMM y' }}
                  @if (l.closedOn) {
                    <div class="muted">
                      Paid off {{ l.closedOn | date: 'd MMM y' }}
                    </div>
                  }
                </td>
                <td class="num">{{ amount(l.loanAmount) }}</td>
                <td class="num">{{ amount(l.emiAmount) }}</td>
                <td>
                  <trishul-status-badge
                    [status]="l.status"
                    [severities]="severity"
                  />
                  <div class="muted">{{ daysText(l.daysLeft, l.status) }}</div>
                </td>
                @if (canManage()) {
                  <td class="actions">
                    <button
                      mat-icon-button
                      type="button"
                      aria-label="Change loan"
                      (click)="editLoan(l)"
                    >
                      <mat-icon>edit</mat-icon>
                    </button>
                    <button
                      mat-icon-button
                      type="button"
                      aria-label="Remove loan"
                      (click)="removeLoan(l)"
                    >
                      <mat-icon>delete</mat-icon>
                    </button>
                  </td>
                }
              </tr>
            }
          </tbody>
        </table>
      }
    </section>
  `,
  styles: `
    .cover {
      margin-top: 1rem;
      padding: 1.25rem;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      overflow-x: auto;
    }
    .head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-top: 8px;
    }
    .head h2 {
      margin: 0;
      font-size: 1rem;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      margin: 8px 0 16px;
    }
    th,
    td {
      text-align: left;
      padding: 6px 8px;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      vertical-align: top;
    }
    th {
      font-weight: 500;
      color: var(--mat-sys-on-surface-variant);
    }
    .num {
      text-align: right;
      white-space: nowrap;
    }
    .actions {
      white-space: nowrap;
      text-align: right;
    }
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font-size: 0.85em;
    }
  `,
})
export class MachineCoverPanel {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);

  readonly machineId = input.required<number>();
  readonly serialNumber = input.required<string>();
  readonly canManage = input(false);
  readonly financers = input<FinancerOption[]>([]);

  protected readonly cover = signal<MachineCover>({
    insurance: [],
    finance: [],
  });
  protected readonly severity = SEVERITY;

  constructor() {
    effect(() => {
      const machineId = this.machineId();
      untracked(() => this.load(machineId));
    });
  }

  protected amount(value: string | null): string {
    if (value === null) return '—';
    const n = Number(value);
    return Number.isFinite(n)
      ? '₹' + n.toLocaleString('en-IN', { maximumFractionDigits: 2 })
      : value;
  }

  protected daysText(days: number, status: string): string {
    if (status === 'Closed') return '';
    if (days < 0) return `${-days} days ago`;
    if (days === 0) return 'ends today';
    return `${days} days left`;
  }

  protected addPolicy(): void {
    this.openInsurance();
  }

  protected editPolicy(policy: MachineInsuranceOut): void {
    this.openInsurance(policy);
  }

  protected addLoan(): void {
    this.openFinance();
  }

  protected editLoan(loan: MachineFinanceOut): void {
    this.openFinance(loan);
  }

  protected removePolicy(p: MachineInsuranceOut): void {
    confirmAction(this.dialog, {
      title: 'Remove policy?',
      message: `Remove ${p.insurerName} ${p.policyNumber ?? ''} as entered by mistake? For a renewal, add the new policy instead and keep this one as history.`,
      confirmText: 'Remove',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() =>
          this.api
            .call(removeMachineInsurance, { insuranceId: p.id })
            .pipe(catchError(() => EMPTY)),
        ),
      )
      .subscribe((cover) => this.done(cover, 'Policy removed'));
  }

  protected removeLoan(l: MachineFinanceOut): void {
    confirmAction(this.dialog, {
      title: 'Remove loan?',
      message: `Remove the ${l.financerName} loan as entered by mistake? For a loan that was paid off, change it and fill in "Paid off on" instead.`,
      confirmText: 'Remove',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() =>
          this.api
            .call(removeMachineFinance, { financeId: l.id })
            .pipe(catchError(() => EMPTY)),
        ),
      )
      .subscribe((cover) => this.done(cover, 'Loan removed'));
  }

  private openInsurance(policy?: MachineInsuranceOut): void {
    openMachineCoverDialog(this.dialog, {
      kind: 'insurance',
      machineId: this.machineId(),
      serialNumber: this.serialNumber(),
      policy,
    }).subscribe((cover) => {
      if (cover) this.done(cover, policy ? 'Policy saved' : 'Policy added');
    });
  }

  private openFinance(loan?: MachineFinanceOut): void {
    openMachineCoverDialog(this.dialog, {
      kind: 'finance',
      machineId: this.machineId(),
      serialNumber: this.serialNumber(),
      financers: this.financers(),
      loan,
    }).subscribe((cover) => {
      if (cover) this.done(cover, loan ? 'Loan saved' : 'Loan added');
    });
  }

  private done(cover: MachineCover, message: string): void {
    this.cover.set(cover);
    this.snackBar.open(message, 'OK', { duration: 4000 });
  }

  private load(machineId: number): void {
    this.api
      .call(getMachineCover, { machineId })
      .pipe(
        catchError(() => of({ insurance: [], finance: [] } as MachineCover)),
      )
      .subscribe((cover) => this.cover.set(cover));
  }
}
