import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ACC_SETUP_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  BankAccountItem,
  activateBankAccount,
  createBranchCashAccounts,
  deactivateBankAccount,
  getBankAccount,
  getCostCentreOptions,
  listBankAccounts,
  listLedgers,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { filter, finalize, forkJoin, map, switchMap } from 'rxjs';
import {
  BankAccountDialog,
  BankAccountDialogData,
} from './bank-account.dialog';

/** Accounts › Setup › Bank accounts: bank and cash accounts per company and branch, each with its ledger. */
@Component({
  selector: 'trishul-bank-accounts-page',
  imports: [
    MatButton,
    MatIconButton,
    MatIcon,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    tr.inactive td {
      opacity: 0.55;
    }
    .number {
      font-family: ui-monospace, monospace;
      white-space: nowrap;
    }
  `,
  template: `
    <trishul-page-header
      title="Bank and cash accounts"
      subtitle="Each account posts to its own ledger; account numbers are shown masked"
    >
      @if (canSetup && ctx.companyId()) {
        <button mat-stroked-button [disabled]="busy()" (click)="branchCash()">
          <mat-icon>point_of_sale</mat-icon>Cash account per branch
        </button>
        <button mat-flat-button [disabled]="busy()" (click)="add()">
          <mat-icon>add</mat-icon>Add account
        </button>
      }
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
      <mat-checkbox
        [checked]="showInactive()"
        (change)="showInactive.set($event.checked); reload()"
      >
        Show inactive
      </mat-checkbox>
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
              <th>Account</th>
              <th>Type</th>
              <th>Number</th>
              <th>IFSC</th>
              <th>Our branch</th>
              <th>Ledger</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (a of accounts(); track a.id) {
              <tr [class.inactive]="!a.isActive">
                <td>
                  {{ a.bankName }}
                  @if (a.bankBranch) {
                    <div class="muted">{{ a.bankBranch }}</div>
                  }
                  @if (!a.isActive) {
                    <div class="muted">inactive</div>
                  }
                </td>
                <td>{{ a.accountType }}</td>
                <td class="number">{{ a.accountNumberMasked ?? '—' }}</td>
                <td class="number">{{ a.ifsc ?? '—' }}</td>
                <td>{{ a.branchName ?? 'Company-wide' }}</td>
                <td>
                  {{ a.ledgerCode }}
                  <div class="muted">{{ a.ledgerName }}</div>
                </td>
                <td class="actions">
                  @if (canSetup) {
                    <button
                      mat-icon-button
                      [matMenuTriggerFor]="menu"
                      aria-label="Account actions"
                    >
                      <mat-icon>more_vert</mat-icon>
                    </button>
                    <mat-menu #menu="matMenu">
                      <button mat-menu-item (click)="edit(a)">
                        <mat-icon>edit</mat-icon>Edit
                      </button>
                      @if (a.isActive) {
                        <button mat-menu-item (click)="setActive(a, false)">
                          <mat-icon>block</mat-icon>Deactivate
                        </button>
                      } @else {
                        <button mat-menu-item (click)="setActive(a, true)">
                          <mat-icon>check_circle</mat-icon>Activate
                        </button>
                      }
                    </mat-menu>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty">
                  {{ loading() ? 'Loading…' : 'No bank or cash account yet.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </div>
  `,
})
export class BankAccountsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canSetup =
    inject(AuthStore).hasPermission(ACC_SETUP_MANAGE);

  protected readonly accounts = signal<BankAccountItem[]>([]);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly showInactive = signal(false);

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  protected reload(): void {
    this.load(this.ctx.companyId());
  }

  protected branchCash(): void {
    const company = this.ctx.company();
    if (!company) {
      return;
    }
    confirmAction(this.dialog, {
      title: 'Add a cash account per branch?',
      message:
        `Adds a cash account and its "Cash - <branch>" ledger for every active ${company.code} ` +
        'branch that has none yet.',
      confirmText: 'Add',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(createBranchCashAccounts, { companyId: company.id })
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe((result) => {
        this.snack.open(
          `${result.created} cash account(s) added; ${result.existing} branch(es) already had one.`,
          'OK',
          { duration: 4000 },
        );
        this.reload();
      });
  }

  protected add(): void {
    const companyId = this.ctx.companyId();
    if (companyId) {
      this.openWith(companyId);
    }
  }

  protected edit(account: BankAccountItem): void {
    // Opened with the full account number (the list only has it masked).
    this.api
      .call(getBankAccount, { bankAccountId: account.id })
      .subscribe((full) => this.openWith(account.companyId, full));
  }

  protected setActive(account: BankAccountItem, active: boolean): void {
    this.busy.set(true);
    this.api
      .call(active ? activateBankAccount : deactivateBankAccount, {
        bankAccountId: account.id,
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe(() => this.reload());
  }

  private openWith(companyId: number, account?: BankAccountItem): void {
    const used = new Set(this.accounts().map((a) => a.glAccountId));
    forkJoin({
      branches: this.api
        .call(getCostCentreOptions, { companyId })
        .pipe(map((o) => o.branches)),
      ledgers: this.api.call(listLedgers, { companyId }),
    })
      .pipe(
        switchMap(({ branches, ledgers }) =>
          this.dialog
            .open<BankAccountDialog, BankAccountDialogData, BankAccountItem>(
              BankAccountDialog,
              {
                data: {
                  companyId,
                  branches,
                  account,
                  freeLedgers: ledgers.filter(
                    (l) =>
                      (l.accountType === 'Bank' || l.accountType === 'Cash') &&
                      !used.has(l.id),
                  ),
                },
              },
            )
            .afterClosed(),
        ),
        filter((saved): saved is BankAccountItem => !!saved),
      )
      .subscribe((saved) => {
        this.snack.open(`${saved.ledgerName} saved.`, 'OK', { duration: 3000 });
        this.reload();
      });
  }

  private load(companyId: number | null): void {
    this.accounts.set([]);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    this.api
      .call(listBankAccounts, {
        companyId,
        includeInactive: this.showInactive(),
      })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((list) => {
        if (this.ctx.companyId() === companyId) {
          this.accounts.set(list);
        }
      });
  }
}
