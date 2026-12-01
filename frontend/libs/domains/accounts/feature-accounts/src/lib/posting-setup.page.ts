import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  ACC_SETUP_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  CategoryLedgerItem,
  LedgerItem,
  PostingRoleItem,
  PostingSetup,
  TaxLedgerItem,
  getPostingSetup,
  listLedgers,
  setCategoryLedgers,
  setPostingLedger,
  setTaxLedger,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import { Observable, finalize, forkJoin } from 'rxjs';

type CategoryField = 'sales' | 'purchase' | 'stock' | 'cogs';

const CATEGORY_RULES: Record<
  CategoryField,
  { classes: string[]; type: string | null; label: string }
> = {
  sales: { classes: ['Income'], type: null, label: 'Sales' },
  purchase: { classes: ['Expense'], type: null, label: 'Purchases' },
  stock: { classes: ['Asset'], type: 'Stock', label: 'Stock' },
  cogs: { classes: ['Expense'], type: null, label: 'Cost of goods sold' },
};

/** Accounts › Setup › Posting set-up: the ledgers automatic postings use, per company. */
@Component({
  selector: 'trishul-posting-setup-page',
  imports: [
    RouterLink,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatIcon,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .notice {
      display: flex;
      gap: 8px;
      align-items: flex-start;
      padding: 12px 16px;
      margin-bottom: 16px;
      border-radius: 8px;
    }
    .notice.missing {
      background: var(--mat-sys-error-container);
      color: var(--mat-sys-on-error-container);
    }
    .notice.ready {
      background: var(--mat-sys-tertiary-container);
      color: var(--mat-sys-on-tertiary-container);
    }
    h2 {
      font-size: 1.05rem;
      margin: 24px 0 4px;
    }
    .lead {
      margin: 0 0 8px;
    }
    .pick {
      min-width: 18rem;
      width: 100%;
    }
    td.role {
      width: 32%;
    }
    tr.unset td.role {
      color: var(--mat-sys-error);
    }
  `,
  template: `
    <trishul-page-header
      title="Posting set-up"
      subtitle="The ledgers automatic postings use: sales, purchases, stock, GST and the rest"
    />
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

    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>

    @if (setup(); as s) {
      @if (s.missing.length) {
        <div class="notice missing">
          <mat-icon>error</mat-icon>
          <span>
            Still to set before {{ ctx.company()?.code }} can post:
            {{ s.missing.join(', ') }}.
            @if (!ledgers().length) {
              Start with the
              <a routerLink="/accounts/chart">chart of accounts template</a>,
              which fills all of them.
            }
          </span>
        </div>
      } @else {
        <div class="notice ready">
          <mat-icon>check_circle</mat-icon>
          <span>Every ledger needed for automatic postings is set.</span>
        </div>
      }

      <h2>Default ledgers</h2>
      <p class="muted lead">
        Used by every invoice, receipt, payment and stock movement unless an
        item category has its own ledger below.
      </p>
      <div class="table-card">
        <table class="plain wide">
          <tbody>
            @for (r of s.roles; track r.role) {
              <tr [class.unset]="!r.ledger">
                <td class="role">
                  <strong>{{ r.label }}</strong>
                  <div class="muted">{{ r.description }}</div>
                </td>
                <td>
                  <mat-form-field
                    class="pick"
                    appearance="outline"
                    subscriptSizing="dynamic"
                  >
                    <mat-select
                      [value]="r.ledger?.id ?? null"
                      [disabled]="!canSetup || busy()"
                      [placeholder]="'Pick a ' + allowedText(r) + ' ledger'"
                      [attr.aria-label]="r.label + ' ledger'"
                      (valueChange)="setRole(r, $event)"
                    >
                      @for (
                        l of fitting(r.allowedClasses, r.requiredType);
                        track l.id
                      ) {
                        <mat-option [value]="l.id"
                          >{{ l.accountCode }} · {{ l.accountName }}</mat-option
                        >
                      }
                    </mat-select>
                  </mat-form-field>
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>

      <h2>GST ledgers</h2>
      <p class="muted lead">
        Output tax on sales, input credit on purchases, and tax payable under
        reverse charge. Cess ledgers are needed only if Cess is charged.
      </p>
      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th></th>
                @for (c of components; track c) {
                  <th>{{ c }}</th>
                }
              </tr>
            </thead>
            <tbody>
              @for (d of directions; track d) {
                <tr>
                  <td>
                    <strong>{{ d }}</strong>
                  </td>
                  @for (c of components; track c) {
                    @if (tax(s, c, d); as t) {
                      <td>
                        <mat-form-field
                          class="pick"
                          appearance="outline"
                          subscriptSizing="dynamic"
                        >
                          <mat-select
                            [value]="t.ledger?.id ?? null"
                            [disabled]="!canSetup || busy()"
                            [attr.aria-label]="d + ' ' + c + ' ledger'"
                            (valueChange)="setTax(t, $event)"
                          >
                            @if (!t.required) {
                              <mat-option [value]="null">Not used</mat-option>
                            }
                            @for (
                              l of fitting(t.allowedClasses, null);
                              track l.id
                            ) {
                              <mat-option [value]="l.id"
                                >{{ l.accountCode }} ·
                                {{ l.accountName }}</mat-option
                              >
                            }
                          </mat-select>
                        </mat-form-field>
                      </td>
                    }
                  }
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>

      <h2>Item category ledgers <span class="muted">(optional)</span></h2>
      <p class="muted lead">
        For profit by product line: a category with its own ledger posts there;
        "Default" uses the default ledger above.
      </p>
      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Category</th>
                @for (f of categoryFields; track f) {
                  <th>{{ categoryRules[f].label }}</th>
                }
              </tr>
            </thead>
            <tbody>
              @for (cat of s.categories; track cat.itemCategoryId) {
                <tr>
                  <td>
                    {{ cat.name }}
                    <div class="muted">{{ cat.code }}</div>
                  </td>
                  @for (f of categoryFields; track f) {
                    <td>
                      <mat-form-field
                        class="pick"
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <mat-select
                          [value]="cat[f]?.id ?? null"
                          [disabled]="!canSetup || busy()"
                          [attr.aria-label]="
                            cat.name + ' ' + categoryRules[f].label
                          "
                          (valueChange)="setCategory(cat, f, $event)"
                        >
                          <mat-option [value]="null">Default</mat-option>
                          @for (
                            l of fitting(
                              categoryRules[f].classes,
                              categoryRules[f].type
                            );
                            track l.id
                          ) {
                            <mat-option [value]="l.id"
                              >{{ l.accountCode }} ·
                              {{ l.accountName }}</mat-option
                            >
                          }
                        </mat-select>
                      </mat-form-field>
                    </td>
                  }
                </tr>
              } @empty {
                <tr>
                  <td colspan="5" class="empty">No item categories.</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
    }
  `,
})
export class PostingSetupPage {
  private readonly api = inject(ApiClient);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canSetup =
    inject(AuthStore).hasPermission(ACC_SETUP_MANAGE);

  protected readonly components = ['CGST', 'SGST', 'IGST', 'Cess'] as const;
  protected readonly directions = [
    'Output',
    'Input',
    'Reverse charge',
  ] as const;
  protected readonly categoryFields: CategoryField[] = [
    'sales',
    'purchase',
    'stock',
    'cogs',
  ];
  protected readonly categoryRules = CATEGORY_RULES;

  protected readonly setup = signal<PostingSetup | null>(null);
  protected readonly ledgers = signal<LedgerItem[]>([]);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);

  private readonly byClass = computed(() => {
    const map = new Map<string, LedgerItem[]>();
    for (const l of this.ledgers()) {
      const list = map.get(l.classType) ?? [];
      list.push(l);
      map.set(l.classType, list);
    }
    return map;
  });

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  protected fitting(classes: string[], type: string | null): LedgerItem[] {
    return classes
      .flatMap((c) => this.byClass().get(c) ?? [])
      .filter((l) => !type || l.accountType === type)
      .sort((a, b) => a.accountCode.localeCompare(b.accountCode));
  }

  protected allowedText(r: PostingRoleItem): string {
    return r.requiredType
      ? r.requiredType.toLowerCase()
      : r.allowedClasses.map((c) => c.toLowerCase()).join(' or ');
  }

  protected tax(
    s: PostingSetup,
    component: string,
    direction: string,
  ): TaxLedgerItem | undefined {
    return s.taxLedgers.find(
      (t) => t.taxComponent === component && t.direction === direction,
    );
  }

  protected setRole(r: PostingRoleItem, glAccountId: number): void {
    const companyId = this.ctx.companyId();
    if (companyId && glAccountId) {
      this.save(
        this.api.call(setPostingLedger, {
          companyId,
          body: { role: r.role, glAccountId },
        }),
        `${r.label} ledger saved.`,
      );
    }
  }

  protected setTax(t: TaxLedgerItem, glAccountId: number | null): void {
    const companyId = this.ctx.companyId();
    if (companyId) {
      this.save(
        this.api.call(setTaxLedger, {
          companyId,
          body: {
            taxComponent: t.taxComponent,
            direction: t.direction,
            glAccountId,
          },
        }),
        `${t.direction} ${t.taxComponent} ledger saved.`,
      );
    }
  }

  protected setCategory(
    cat: CategoryLedgerItem,
    field: CategoryField,
    glAccountId: number | null,
  ): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    const chosen = {
      sales: cat.sales?.id ?? null,
      purchase: cat.purchase?.id ?? null,
      stock: cat.stock?.id ?? null,
      cogs: cat.cogs?.id ?? null,
      [field]: glAccountId,
    };
    this.save(
      this.api.call(setCategoryLedgers, {
        companyId,
        body: {
          itemCategoryId: cat.itemCategoryId,
          salesGlAccountId: chosen.sales,
          purchaseGlAccountId: chosen.purchase,
          stockGlAccountId: chosen.stock,
          cogsGlAccountId: chosen.cogs,
        },
      }),
      `${cat.name} ledgers saved.`,
    );
  }

  private save(request: Observable<PostingSetup>, message: string): void {
    this.busy.set(true);
    request.pipe(finalize(() => this.busy.set(false))).subscribe({
      next: (setup) => {
        this.setup.set(setup);
        this.snack.open(message, 'OK', { duration: 2500 });
      },
      // On a refusal, show the saved choice again (the error toast says why).
      error: () => this.load(this.ctx.companyId()),
    });
  }

  private load(companyId: number | null): void {
    this.setup.set(null);
    this.ledgers.set([]);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    forkJoin({
      setup: this.api.call(getPostingSetup, { companyId }),
      ledgers: this.api.call(listLedgers, { companyId }),
    })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe(({ setup, ledgers }) => {
        if (this.ctx.companyId() === companyId) {
          this.ledgers.set(ledgers);
          this.setup.set(setup);
        }
      });
  }
}
