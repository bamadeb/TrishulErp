import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTableModule } from '@angular/material/table';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import { filter } from 'rxjs';
import {
  COMPLIANCE_CONFIGURE_PERMISSION,
  CompanyDocumentApi,
  CompanyDocumentFormOptions,
  ComplianceApi,
  DocumentRequirementOut,
} from '@trishul/compliance-data-access';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import { DocumentRuleDialog, DocumentRuleDialogData } from './document-rule.dialog';

/** Assets & Compliance > Document rules: which documents must exist where, and how many places hold them today. */
@Component({
  selector: 'trishul-document-rules-page',
  imports: [
    RouterLink,
    MatTableModule,
    MatProgressBar,
    MatButton,
    MatIconButton,
    MatIcon,
    MatTooltip,
    PageHeader,
    HasPermission,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      title="Document rules"
      subtitle="Which documents must exist where: e.g. every rented branch keeps its rental agreement."
    >
      <button
        mat-flat-button
        type="button"
        *trishulHasPermission="configurePermission"
        [disabled]="!options()"
        (click)="edit()"
      >
        <mat-icon>add</mat-icon>
        Add rule
      </button>
    </trishul-page-header>

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table mat-table [dataSource]="rules()">
          <ng-container matColumnDef="document">
            <th mat-header-cell *matHeaderCellDef>Document required</th>
            <td mat-cell *matCellDef="let r">
              <div [class.off]="!r.isActive">{{ r.documentTypeName }}</div>
              <div class="muted">{{ r.documentGroup }}@if (!r.isActive) { · not in use }</div>
            </td>
          </ng-container>
          <ng-container matColumnDef="scope">
            <th mat-header-cell *matHeaderCellDef>Who must hold it</th>
            <td mat-cell *matCellDef="let r">
              {{ r.scopeText }}
              @if (r.notes) {
                <div class="muted">{{ r.notes }}</div>
              }
            </td>
          </ng-container>
          <ng-container matColumnDef="responsible">
            <th mat-header-cell *matHeaderCellDef>Responsible</th>
            <td mat-cell *matCellDef="let r">{{ r.responsibleName ?? '—' }}</td>
          </ng-container>
          <ng-container matColumnDef="coverage">
            <th mat-header-cell *matHeaderCellDef>Today</th>
            <td mat-cell *matCellDef="let r">
              @if (r.isActive) {
                {{ r.coveredCount }} of {{ r.targetCount }} held
                @if (r.gapCount) {
                  ·
                  <a routerLink="/compliance/missing" [queryParams]="{ requirementId: r.id }" class="bad"
                    >{{ r.gapCount }} missing</a
                  >
                }
                @if (r.exemptCount) {
                  <span class="muted"> · {{ r.exemptCount }} exempt</span>
                }
              } @else {
                —
              }
            </td>
          </ng-container>
          <ng-container matColumnDef="actions">
            <th mat-header-cell *matHeaderCellDef><span class="sr-only">Actions</span></th>
            <td mat-cell *matCellDef="let r" class="actions">
              @if (canConfigure) {
                <button
                  mat-icon-button
                  type="button"
                  matTooltip="Change"
                  [attr.aria-label]="'Change the rule for ' + r.documentTypeName"
                  [disabled]="!options()"
                  (click)="edit(r)"
                >
                  <mat-icon>edit</mat-icon>
                </button>
              }
            </td>
          </ng-container>
          <tr mat-header-row *matHeaderRowDef="columns; sticky: true"></tr>
          <tr mat-row *matRowDef="let row; columns: columns"></tr>
          <tr class="mat-mdc-row" *matNoDataRow>
            <td class="empty" [attr.colspan]="columns.length">
              @if (loading()) { Loading… } @else if (failed()) { Could not load the rules. } @else { No rules yet. }
            </td>
          </tr>
        </table>
      </div>
    </div>
  `,
  styleUrl: './compliance-table.scss',
  styles: `
    .off {
      color: var(--mat-sys-on-surface-variant);
    }
    .bad {
      color: var(--trishul-danger);
      font-weight: 600;
    }
  `,
})
export class DocumentRulesPage {
  private readonly api = inject(ComplianceApi);
  private readonly documents = inject(CompanyDocumentApi);
  private readonly dialog = inject(MatDialog);
  private readonly auth = inject(AuthStore);

  protected readonly configurePermission = COMPLIANCE_CONFIGURE_PERMISSION;
  protected readonly canConfigure = this.auth.hasPermission(COMPLIANCE_CONFIGURE_PERMISSION);
  protected readonly columns = ['document', 'scope', 'responsible', 'coverage', 'actions'];
  protected readonly rules = signal<DocumentRequirementOut[]>([]);
  protected readonly options = signal<CompanyDocumentFormOptions | null>(null);
  protected readonly loading = signal(true);
  protected readonly failed = signal(false);

  constructor() {
    this.reload();
    this.documents.options().subscribe({ next: (o) => this.options.set(o), error: () => this.options.set(null) });
  }

  protected reload(): void {
    this.loading.set(true);
    this.api.rules().subscribe({
      next: (rules) => {
        this.rules.set(rules);
        this.failed.set(false);
        this.loading.set(false);
      },
      error: () => {
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected edit(rule?: DocumentRequirementOut): void {
    const options = this.options();
    if (!options) return;
    this.dialog
      .open<DocumentRuleDialog, DocumentRuleDialogData, DocumentRequirementOut>(DocumentRuleDialog, {
        data: { options, rule },
        width: '38rem',
        maxWidth: '95vw',
        autoFocus: 'first-tabbable',
      })
      .afterClosed()
      .pipe(filter(Boolean))
      .subscribe(() => this.reload());
  }
}
