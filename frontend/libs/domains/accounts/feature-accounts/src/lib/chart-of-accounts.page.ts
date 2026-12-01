import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { ACC_COA_MANAGE, AccountsContext } from '@trishul/accounts-data-access';
import {
  AccountGroupItem,
  ApiClient,
  LedgerItem,
  activateLedger,
  applyChartTemplate,
  deactivateLedger,
  listAccountGroups,
  listLedgers,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { Observable, filter, finalize, forkJoin, switchMap } from 'rxjs';
import { CLASS_ORDER, GroupOption, groupTree } from './chart.shared';
import { GroupDialog, GroupDialogData } from './group.dialog';
import { LedgerDialog, LedgerDialogData } from './ledger.dialog';

type Row =
  | { kind: 'class'; key: string; label: string; count: number }
  | { kind: 'group'; key: string; option: GroupOption; count: number }
  | { kind: 'ledger'; key: string; ledger: LedgerItem; depth: number };

/** Accounts › Chart of accounts: a company's groups and ledgers as one tree. */
@Component({
  selector: 'trishul-chart-of-accounts-page',
  imports: [
    MatButton,
    MatIconButton,
    MatIcon,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatProgressBar,
    MatTooltip,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    tr.class-row td {
      background: var(--mat-sys-surface-container-high);
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      font-size: 0.8rem;
    }
    tr.group-row td {
      font-weight: 600;
      background: var(--mat-sys-surface-container-low);
    }
    tr.inactive td {
      opacity: 0.55;
    }
    .chip {
      display: inline-block;
      padding: 1px 8px;
      margin: 1px 4px 1px 0;
      border-radius: 10px;
      font-size: 0.75rem;
      background: var(--mat-sys-secondary-container);
      color: var(--mat-sys-on-secondary-container);
      white-space: nowrap;
    }
    .code {
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }
    .own {
      font-weight: 400;
      font-size: 0.75rem;
      margin-left: 6px;
    }
    .setup {
      padding: 24px;
      display: flex;
      flex-direction: column;
      gap: 12px;
      align-items: flex-start;
    }
  `,
  template: `
    <trishul-page-header
      title="Chart of accounts"
      subtitle="Groups and ledgers of each company; tags show the ledgers used for automatic postings and GST"
    >
      @if (canManage && ctx.companyId()) {
        <button
          mat-stroked-button
          [disabled]="busy()"
          (click)="applyTemplate()"
        >
          <mat-icon>auto_fix_high</mat-icon>
          {{
            ledgers().length
              ? 'Add missing standard ledgers'
              : 'Set up from template'
          }}
        </button>
        <button mat-stroked-button [disabled]="busy()" (click)="addGroup()">
          <mat-icon>create_new_folder</mat-icon>Add group
        </button>
        <button mat-flat-button [disabled]="busy()" (click)="addLedger()">
          <mat-icon>add</mat-icon>Add ledger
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
      <mat-form-field
        class="search"
        appearance="outline"
        subscriptSizing="dynamic"
      >
        <mat-icon matPrefix>search</mat-icon>
        <input
          matInput
          type="search"
          placeholder="Ledger code or name"
          aria-label="Search ledgers"
          (input)="search.set($any($event.target).value)"
        />
      </mat-form-field>
      <mat-checkbox
        [checked]="showInactive()"
        (change)="showInactive.set($event.checked)"
      >
        Show inactive ledgers
      </mat-checkbox>
      <mat-checkbox
        [checked]="showEmpty()"
        (change)="showEmpty.set($event.checked)"
      >
        Show empty groups
      </mat-checkbox>
    </div>

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      @if (!loading() && ctx.companyId() && !ledgers().length && !search()) {
        <div class="setup">
          <strong>{{ ctx.company()?.code }} has no ledgers yet.</strong>
          <span class="muted">
            The standard chart adds about 75 ledgers (debtors, creditors, GST
            input and output, sales, purchases, common expenses) and sets the
            ledgers used for automatic postings. You can rename, add or
            deactivate ledgers afterwards.
          </span>
          @if (canManage) {
            <button
              mat-flat-button
              [disabled]="busy()"
              (click)="applyTemplate()"
            >
              <mat-icon>auto_fix_high</mat-icon>Set up from template
            </button>
          }
        </div>
      } @else {
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Code</th>
                <th>Ledger</th>
                <th>Type</th>
                <th>Used for</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (row of rows(); track row.key) {
                @switch (row.kind) {
                  @case ('class') {
                    <tr class="class-row">
                      <td colspan="5">{{ row.label }} · {{ row.count }}</td>
                    </tr>
                  }
                  @case ('group') {
                    <tr class="group-row">
                      <td></td>
                      <td [style.padding-left.px]="12 + row.option.depth * 20">
                        {{ row.option.group.name }}
                        @if (row.option.group.companyId) {
                          <span class="muted own">company group</span>
                        }
                      </td>
                      <td class="muted">
                        {{ row.count }} ledger{{ row.count === 1 ? '' : 's' }}
                      </td>
                      <td></td>
                      <td class="actions">
                        @if (canManage) {
                          <button
                            mat-icon-button
                            [matMenuTriggerFor]="groupMenu"
                            aria-label="Group actions"
                          >
                            <mat-icon>more_vert</mat-icon>
                          </button>
                          <mat-menu #groupMenu="matMenu">
                            <button
                              mat-menu-item
                              (click)="addLedger(row.option.id)"
                            >
                              <mat-icon>add</mat-icon>Add ledger here
                            </button>
                            @if (row.option.group.companyId) {
                              <button
                                mat-menu-item
                                (click)="renameGroup(row.option.group)"
                              >
                                <mat-icon>edit</mat-icon>Rename group
                              </button>
                            }
                          </mat-menu>
                        }
                      </td>
                    </tr>
                  }
                  @case ('ledger') {
                    <tr [class.inactive]="!row.ledger.isActive">
                      <td class="code">{{ row.ledger.accountCode }}</td>
                      <td [style.padding-left.px]="12 + row.depth * 20 + 20">
                        {{ row.ledger.accountName }}
                        @if (!row.ledger.isActive) {
                          <span class="muted own">inactive</span>
                        }
                        @if (!row.ledger.allowManualEntry) {
                          <mat-icon
                            class="muted"
                            inline
                            matTooltip="Posted automatically only; no manual journals"
                            >lock</mat-icon
                          >
                        }
                      </td>
                      <td>{{ row.ledger.accountType }}</td>
                      <td>
                        @for (r of row.ledger.roles; track r) {
                          <span class="chip">{{ r }}</span>
                        }
                      </td>
                      <td class="actions">
                        @if (canManage) {
                          <button
                            mat-icon-button
                            [matMenuTriggerFor]="ledgerMenu"
                            aria-label="Ledger actions"
                          >
                            <mat-icon>more_vert</mat-icon>
                          </button>
                          <mat-menu #ledgerMenu="matMenu">
                            <button
                              mat-menu-item
                              (click)="editLedger(row.ledger)"
                            >
                              <mat-icon>edit</mat-icon>Edit
                            </button>
                            @if (row.ledger.isActive) {
                              <button
                                mat-menu-item
                                (click)="setActive(row.ledger, false)"
                              >
                                <mat-icon>block</mat-icon>Deactivate
                              </button>
                            } @else {
                              <button
                                mat-menu-item
                                (click)="setActive(row.ledger, true)"
                              >
                                <mat-icon>check_circle</mat-icon>Activate
                              </button>
                            }
                          </mat-menu>
                        }
                      </td>
                    </tr>
                  }
                }
              } @empty {
                <tr>
                  <td colspan="5" class="empty">
                    {{ loading() ? 'Loading…' : 'No ledger matches.' }}
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </div>
  `,
})
export class ChartOfAccountsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canManage =
    inject(AuthStore).hasPermission(ACC_COA_MANAGE);

  protected readonly groups = signal<AccountGroupItem[]>([]);
  protected readonly ledgers = signal<LedgerItem[]>([]);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly search = signal('');
  protected readonly showInactive = signal(false);
  protected readonly showEmpty = signal(false);

  protected readonly tree = computed(() => groupTree(this.groups()));

  protected readonly rows = computed<Row[]>(() => {
    const term = this.search().trim().toLowerCase();
    const visible = this.ledgers().filter(
      (l) =>
        (this.showInactive() || l.isActive) &&
        (!term ||
          l.accountCode.toLowerCase().includes(term) ||
          l.accountName.toLowerCase().includes(term)),
    );
    const byGroup = new Map<number, LedgerItem[]>();
    for (const l of visible) {
      const list = byGroup.get(l.accountGroupId) ?? [];
      list.push(l);
      byGroup.set(l.accountGroupId, list);
    }
    // A group shows when it (or a group under it) has a visible ledger, or when empty groups are wanted.
    const tree = this.tree();
    const inside = new Map<number, number>();
    for (let i = tree.length - 1; i >= 0; i--) {
      const g = tree[i];
      let count = byGroup.get(g.id)?.length ?? 0;
      for (let j = i + 1; j < tree.length && tree[j].depth > g.depth; j++) {
        if (tree[j].depth === g.depth + 1) {
          count += inside.get(tree[j].id) ?? 0;
        }
      }
      inside.set(g.id, count);
    }
    const keepEmpty = this.showEmpty() && !term;
    const rows: Row[] = [];
    for (const cls of CLASS_ORDER) {
      const groups = tree.filter((g) => g.group.classType === cls.type);
      const count = groups
        .filter((g) => g.depth === 0)
        .reduce((sum, g) => sum + (inside.get(g.id) ?? 0), 0);
      if (!count && !keepEmpty) {
        continue;
      }
      rows.push({
        kind: 'class',
        key: `c-${cls.type}`,
        label: cls.label,
        count,
      });
      for (const g of groups) {
        const total = inside.get(g.id) ?? 0;
        if (!total && !keepEmpty) {
          continue;
        }
        rows.push({ kind: 'group', key: `g-${g.id}`, option: g, count: total });
        for (const l of byGroup.get(g.id) ?? []) {
          rows.push({
            kind: 'ledger',
            key: `l-${l.id}`,
            ledger: l,
            depth: g.depth,
          });
        }
      }
    }
    return rows;
  });

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  protected applyTemplate(): void {
    const company = this.ctx.company();
    if (!company) {
      return;
    }
    confirmAction(this.dialog, {
      title: this.ledgers().length
        ? 'Add missing standard ledgers?'
        : 'Set up from template?',
      message:
        `Adds the standard ledgers ${company.code} does not have yet (matched by code) and sets the ` +
        'ledgers for automatic postings and GST where none is set. Nothing you already have is changed.',
      confirmText: 'Go ahead',
    })
      .pipe(
        filter(Boolean),
        switchMap(() =>
          this.withBusy(
            this.api.call(applyChartTemplate, { companyId: company.id }),
          ),
        ),
      )
      .subscribe((result) => {
        this.snack.open(
          `${result.ledgersCreated} ledgers added, ${result.rolesFilled} posting roles and ` +
            `${result.taxLedgersFilled} GST ledgers set.`,
          'OK',
          { duration: 5000 },
        );
        this.load(company.id);
      });
  }

  protected addLedger(groupId?: number): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    this.openLedger({ companyId, groups: this.tree(), groupId });
  }

  protected editLedger(ledger: LedgerItem): void {
    this.openLedger({
      companyId: ledger.companyId,
      groups: this.tree(),
      ledger,
    });
  }

  protected addGroup(): void {
    const companyId = this.ctx.companyId();
    if (companyId) {
      this.openGroup({ companyId, groups: this.tree() });
    }
  }

  protected renameGroup(group: AccountGroupItem): void {
    const companyId = this.ctx.companyId();
    if (companyId) {
      this.openGroup({ companyId, groups: this.tree(), group });
    }
  }

  protected setActive(ledger: LedgerItem, active: boolean): void {
    const request = () =>
      this.withBusy(
        this.api.call(active ? activateLedger : deactivateLedger, {
          ledgerId: ledger.id,
        }),
      );
    if (active) {
      request().subscribe((saved) => this.replace(saved));
      return;
    }
    confirmAction(this.dialog, {
      title: `Deactivate ${ledger.accountCode} ${ledger.accountName}?`,
      message:
        'It disappears from pick lists. It can be activated again at any time.',
      confirmText: 'Deactivate',
      destructive: true,
    })
      .pipe(filter(Boolean), switchMap(request))
      .subscribe((saved) => this.replace(saved));
  }

  private openLedger(data: LedgerDialogData): void {
    this.dialog
      .open<LedgerDialog, LedgerDialogData, LedgerItem>(LedgerDialog, { data })
      .afterClosed()
      .pipe(filter((saved): saved is LedgerItem => !!saved))
      .subscribe((saved) => {
        this.snack.open(
          `${saved.accountCode} ${saved.accountName} saved.`,
          'OK',
          { duration: 3000 },
        );
        this.load(saved.companyId);
      });
  }

  private openGroup(data: GroupDialogData): void {
    this.dialog
      .open<GroupDialog, GroupDialogData, AccountGroupItem>(GroupDialog, {
        data,
      })
      .afterClosed()
      .pipe(filter((saved): saved is AccountGroupItem => !!saved))
      .subscribe(() => {
        this.showEmpty.set(true);
        this.load(data.companyId);
      });
  }

  private replace(saved: LedgerItem): void {
    this.ledgers.update((list) =>
      list.map((l) => (l.id === saved.id ? saved : l)),
    );
  }

  private withBusy<T>(request: Observable<T>): Observable<T> {
    this.busy.set(true);
    return request.pipe(finalize(() => this.busy.set(false)));
  }

  private load(companyId: number | null): void {
    this.groups.set([]);
    this.ledgers.set([]);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    forkJoin({
      groups: this.api.call(listAccountGroups, { companyId }),
      ledgers: this.api.call(listLedgers, { companyId, status: 'all' }),
    })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe(({ groups, ledgers }) => {
        if (this.ctx.companyId() === companyId) {
          this.groups.set(groups);
          this.ledgers.set(ledgers);
        }
      });
  }
}
