import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTableModule } from '@angular/material/table';
import { RouterLink } from '@angular/router';
import {
  ComplianceApi,
  ComplianceSummary,
  ComplianceTask,
} from '@trishul/compliance-data-access';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';

interface Tile {
  label: string;
  value: number;
  hint: string;
  tone: 'good' | 'warn' | 'bad' | 'plain';
  link: unknown[];
  query?: Record<string, string | number | boolean>;
}

/**
 * Assets & Compliance > Dashboard: the documents the company holds, those due for renewal or expired, and those the
 * rules say are missing, by branch and by group; with the user's own tasks.
 */
@Component({
  selector: 'trishul-compliance-dashboard-page',
  imports: [DatePipe, RouterLink, MatButton, MatIcon, MatProgressBar, MatTableModule, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      title="Compliance dashboard"
      subtitle="Company documents held, due for renewal, expired and missing."
    >
      <a mat-stroked-button routerLink="/compliance/missing">
        <mat-icon>rule_folder</mat-icon>
        Missing documents
      </a>
      <a mat-flat-button routerLink="/compliance/documents">
        <mat-icon>folder_shared</mat-icon>
        Company documents
      </a>
    </trishul-page-header>

    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>
    @if (failed()) {
      <p class="note">
        Could not load the dashboard.
        <button mat-button type="button" (click)="load()">Try again</button>
      </p>
    }

    @if (summary(); as s) {
      <section class="tiles" aria-label="Totals">
        @for (t of tiles(); track t.label) {
          <a
            class="tile"
            [class.good]="t.tone === 'good'"
            [class.warn]="t.tone === 'warn'"
            [class.bad]="t.tone === 'bad'"
            [routerLink]="t.link"
            [queryParams]="t.query"
          >
            <span class="value">{{ t.value }}</span>
            <span class="label">{{ t.label }}</span>
            <span class="hint">{{ t.hint }}</span>
          </a>
        }
      </section>

      @if (s.branchesWithoutPremises > 0) {
        <p class="banner">
          <mat-icon aria-hidden="true">info</mat-icon>
          {{ s.branchesWithoutPremises }}
          {{ s.branchesWithoutPremises === 1 ? 'branch has' : 'branches have' }} no premises recorded (owned or
          rented), so the rental-agreement rules can't check {{ s.branchesWithoutPremises === 1 ? 'it' : 'them' }}.
          @if (canEditPremises) {
            <a routerLink="/admin/warehouses">Record premises</a>
          }
        </p>
      }

      <div class="layout">
        <section class="card wide">
          <h3>By branch</h3>
          <div class="table-scroll">
            <table mat-table [dataSource]="s.branches">
              <ng-container matColumnDef="branch">
                <th mat-header-cell *matHeaderCellDef>Branch</th>
                <td mat-cell *matCellDef="let b">
                  <a [routerLink]="['/compliance/documents']" [queryParams]="{ branchId: b.branchId }">{{
                    b.branchName
                  }}</a>
                  <div class="muted">{{ b.premisesTenure ?? 'Premises not recorded' }}</div>
                </td>
              </ng-container>
              <ng-container matColumnDef="available">
                <th mat-header-cell *matHeaderCellDef class="num">Held</th>
                <td mat-cell *matCellDef="let b" class="num">{{ b.available }}</td>
              </ng-container>
              <ng-container matColumnDef="due">
                <th mat-header-cell *matHeaderCellDef class="num">Due</th>
                <td mat-cell *matCellDef="let b" class="num" [class.warn]="b.dueForRenewal">{{ b.dueForRenewal }}</td>
              </ng-container>
              <ng-container matColumnDef="expired">
                <th mat-header-cell *matHeaderCellDef class="num">Expired</th>
                <td mat-cell *matCellDef="let b" class="num" [class.bad]="b.expired">{{ b.expired }}</td>
              </ng-container>
              <ng-container matColumnDef="gaps">
                <th mat-header-cell *matHeaderCellDef class="num">Missing</th>
                <td mat-cell *matCellDef="let b" class="num" [class.bad]="b.gaps">
                  @if (b.gaps) {
                    <a routerLink="/compliance/missing" [queryParams]="{ branchId: b.branchId }">{{ b.gaps }}</a>
                  } @else {
                    0
                  }
                </td>
              </ng-container>
              <tr mat-header-row *matHeaderRowDef="branchColumns"></tr>
              <tr mat-row *matRowDef="let row; columns: branchColumns"></tr>
              <tr class="mat-mdc-row" *matNoDataRow>
                <td class="empty" [attr.colspan]="branchColumns.length">No branches.</td>
              </tr>
            </table>
          </div>
        </section>

        <section class="card">
          <h3>My tasks</h3>
          @for (t of s.myTasks; track $index) {
            <a class="task" [routerLink]="taskLink(t)" [queryParams]="taskQuery(t)">
              <mat-icon aria-hidden="true">{{ taskIcon[t.kind] }}</mat-icon>
              <span class="what">
                <strong>{{ t.kind === 'Add' ? 'Add ' + t.title : t.title }}</strong>
                <span class="muted">{{ t.detail }}</span>
              </span>
              @if (t.dueDate) {
                <span class="muted when">{{ t.dueDate | date: 'dd MMM' }}</span>
              }
            </a>
          } @empty {
            <p class="muted">Nothing waiting for you.</p>
          }
        </section>

        <section class="card">
          <h3>By group</h3>
          <table mat-table [dataSource]="s.groups">
            <ng-container matColumnDef="group">
              <th mat-header-cell *matHeaderCellDef>Group</th>
              <td mat-cell *matCellDef="let g">{{ g.documentGroup }}</td>
            </ng-container>
            <ng-container matColumnDef="available">
              <th mat-header-cell *matHeaderCellDef class="num">Held</th>
              <td mat-cell *matCellDef="let g" class="num">{{ g.available }}</td>
            </ng-container>
            <ng-container matColumnDef="due">
              <th mat-header-cell *matHeaderCellDef class="num">Due</th>
              <td mat-cell *matCellDef="let g" class="num" [class.warn]="g.dueForRenewal">{{ g.dueForRenewal }}</td>
            </ng-container>
            <ng-container matColumnDef="expired">
              <th mat-header-cell *matHeaderCellDef class="num">Expired</th>
              <td mat-cell *matCellDef="let g" class="num" [class.bad]="g.expired">{{ g.expired }}</td>
            </ng-container>
            <ng-container matColumnDef="gaps">
              <th mat-header-cell *matHeaderCellDef class="num">Missing</th>
              <td mat-cell *matCellDef="let g" class="num" [class.bad]="g.gaps">{{ g.gaps }}</td>
            </ng-container>
            <tr mat-header-row *matHeaderRowDef="groupColumns"></tr>
            <tr mat-row *matRowDef="let row; columns: groupColumns"></tr>
            <tr class="mat-mdc-row" *matNoDataRow>
              <td class="empty" [attr.colspan]="groupColumns.length">No documents yet.</td>
            </tr>
          </table>
        </section>
      </div>
    }
  `,
  styles: `
    .progress {
      height: 4px;
    }
    .note {
      color: var(--mat-sys-on-surface-variant);
    }
    .tiles {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr));
      gap: 0.75rem;
      margin-bottom: 1rem;
    }
    .tile {
      display: flex;
      flex-direction: column;
      gap: 0.125rem;
      padding: 0.875rem 1rem;
      border: 1px solid var(--mat-sys-outline-variant);
      border-left-width: 4px;
      border-radius: var(--mat-sys-corner-medium);
      background: var(--mat-sys-surface);
      color: inherit;
      text-decoration: none;
      &:hover {
        background: var(--mat-sys-surface-container-high);
      }
      &.good {
        border-left-color: var(--trishul-success);
      }
      &.warn {
        border-left-color: var(--trishul-warn);
      }
      &.bad {
        border-left-color: var(--trishul-danger);
      }
      .value {
        font: var(--mat-sys-headline-medium);
      }
      .label {
        font: var(--mat-sys-title-small);
      }
      .hint {
        font: var(--mat-sys-body-small);
        color: var(--mat-sys-on-surface-variant);
      }
    }
    .banner {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.5rem;
      padding: 0.75rem 1rem;
      border-radius: var(--mat-sys-corner-medium);
      background: var(--trishul-info-container);
      color: var(--trishul-info);
    }
    .layout {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 1rem;
    }
    @media (max-width: 900px) {
      .layout {
        grid-template-columns: 1fr;
      }
    }
    .card {
      padding: 1rem 1.25rem;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
    }
    .wide {
      grid-column: 1 / -1;
    }
    h3 {
      margin: 0 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    .table-scroll {
      overflow-x: auto;
    }
    table {
      width: 100%;
      background: transparent;
    }
    .num {
      width: 5.5rem;
      text-align: right;
    }
    td.warn {
      color: var(--trishul-warn);
      font-weight: 600;
    }
    td.bad {
      color: var(--trishul-danger);
      font-weight: 600;
    }
    .muted {
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .empty {
      padding: 1.5rem;
      text-align: center;
      color: var(--mat-sys-on-surface-variant);
    }
    .task {
      display: flex;
      align-items: center;
      gap: 0.75rem;
      padding: 0.5rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      color: inherit;
      text-decoration: none;
      &:last-child {
        border-bottom: none;
      }
      &:hover strong {
        text-decoration: underline;
      }
      .what {
        display: flex;
        flex: 1;
        flex-direction: column;
        min-width: 0;
      }
      .when {
        white-space: nowrap;
      }
    }
  `,
})
export class ComplianceDashboardPage {
  private readonly api = inject(ComplianceApi);
  private readonly auth = inject(AuthStore);

  protected readonly canEditPremises = this.auth.hasPermission('core.warehouse.manage');
  protected readonly summary = signal<ComplianceSummary | null>(null);
  protected readonly loading = signal(true);
  protected readonly failed = signal(false);
  protected readonly branchColumns = ['branch', 'available', 'due', 'expired', 'gaps'];
  protected readonly groupColumns = ['group', 'available', 'due', 'expired', 'gaps'];
  protected readonly taskIcon: Record<ComplianceTask['kind'], string> = {
    Replace: 'report',
    Add: 'note_add',
    Renew: 'autorenew',
  };

  protected readonly tiles = computed((): Tile[] => {
    const c = this.summary()?.counts;
    if (!c) return [];
    const docs = '/compliance/documents';
    const missing = '/compliance/missing';
    return [
      { label: 'Held', value: c.available, hint: 'Current documents', tone: 'good', link: [docs] },
      {
        label: 'Due for renewal',
        value: c.dueForRenewal,
        hint: 'Renew before they expire',
        tone: c.dueForRenewal ? 'warn' : 'plain',
        link: [docs],
        query: { status: 'Due for renewal' },
      },
      {
        label: 'Expired',
        value: c.expired,
        hint: 'Not renewed',
        tone: c.expired ? 'bad' : 'plain',
        link: [docs],
        query: { status: 'Expired' },
      },
      {
        label: 'Missing',
        value: c.missing + c.requiredExpired + c.notYetValid,
        hint: `${c.missing} not held · ${c.requiredExpired} only expired`,
        tone: c.missing + c.requiredExpired ? 'bad' : 'plain',
        link: [missing],
      },
      {
        label: 'Exempt',
        value: c.exempt,
        hint: `${c.pendingExemptions} awaiting a decision`,
        tone: c.pendingExemptions ? 'warn' : 'plain',
        link: [missing],
        query: { tab: 'exemptions' },
      },
    ];
  });

  constructor() {
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.api.summary().subscribe({
      next: (summary) => {
        this.summary.set(summary);
        this.failed.set(false);
        this.loading.set(false);
      },
      error: () => {
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected taskLink(t: ComplianceTask): unknown[] {
    return t.documentId ? ['/compliance/documents', t.documentId] : ['/compliance/missing'];
  }

  protected taskQuery(t: ComplianceTask): Record<string, unknown> | null {
    return t.documentRequirementId ? { requirementId: t.documentRequirementId, mine: true } : null;
  }
}
