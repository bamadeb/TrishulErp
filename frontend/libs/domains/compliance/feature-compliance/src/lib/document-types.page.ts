import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTableModule } from '@angular/material/table';
import { MatTooltip } from '@angular/material/tooltip';
import { filter } from 'rxjs';
import {
  COMPANY_DOCUMENT_MANAGE_PERMISSION,
  CompanyDocumentApi,
  DOCUMENT_APPLIES_TO,
  DocumentTypeOut,
} from '@trishul/compliance-data-access';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import { DocumentTypeDialog, DocumentTypeDialogData } from './document-type.dialog';

/** Assets & Compliance > Document types: the kinds of company document, what they belong to and when they expire. */
@Component({
  selector: 'trishul-document-types-page',
  imports: [
    MatTableModule,
    MatProgressBar,
    MatButton,
    MatIconButton,
    MatIcon,
    MatTooltip,
    MatCheckbox,
    PageHeader,
    HasPermission,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      title="Document types"
      subtitle="The kinds of company document: what each belongs to, whether it expires and when to remind."
    >
      <button mat-flat-button type="button" *trishulHasPermission="managePermission" (click)="edit()">
        <mat-icon>add</mat-icon>
        Add document type
      </button>
    </trishul-page-header>

    <div class="filters">
      <mat-checkbox [checked]="showInactive()" (change)="showInactive.set($event.checked); reload()">
        Show types no longer in use
      </mat-checkbox>
    </div>

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table mat-table [dataSource]="types()">
          <ng-container matColumnDef="name">
            <th mat-header-cell *matHeaderCellDef>Document type</th>
            <td mat-cell *matCellDef="let t">
              <div [class.off]="!t.isActive">{{ t.name }}</div>
              <div class="muted">{{ t.code }}@if (!t.isActive) { · not in use }</div>
            </td>
          </ng-container>
          <ng-container matColumnDef="group">
            <th mat-header-cell *matHeaderCellDef>Group</th>
            <td mat-cell *matCellDef="let t">{{ t.documentGroup }}</td>
          </ng-container>
          <ng-container matColumnDef="appliesTo">
            <th mat-header-cell *matHeaderCellDef>Belongs to</th>
            <td mat-cell *matCellDef="let t">{{ appliesLabel(t) }}</td>
          </ng-container>
          <ng-container matColumnDef="validity">
            <th mat-header-cell *matHeaderCellDef>Validity</th>
            <td mat-cell *matCellDef="let t">
              @if (t.hasExpiry) {
                {{ t.defaultValidityMonths ? t.defaultValidityMonths + ' months' : 'Expires' }}
                <div class="muted">Remind {{ t.reminderDays }} days before</div>
              } @else {
                Does not expire
              }
            </td>
          </ng-container>
          <ng-container matColumnDef="confidential">
            <th mat-header-cell *matHeaderCellDef>Confidential</th>
            <td mat-cell *matCellDef="let t">
              @if (t.isConfidential) {
                <mat-icon matTooltip="Confidential by default" aria-label="Confidential">lock</mat-icon>
              }
            </td>
          </ng-container>
          <ng-container matColumnDef="count">
            <th mat-header-cell *matHeaderCellDef>Documents</th>
            <td mat-cell *matCellDef="let t">{{ t.documentCount }}</td>
          </ng-container>
          <ng-container matColumnDef="actions">
            <th mat-header-cell *matHeaderCellDef><span class="sr-only">Actions</span></th>
            <td mat-cell *matCellDef="let t" class="actions">
              @if (canManage) {
                <button
                  mat-icon-button
                  type="button"
                  matTooltip="Change"
                  [attr.aria-label]="'Change ' + t.name"
                  (click)="edit(t)"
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
              @if (loading()) { Loading… } @else if (failed()) { Could not load the document types. } @else {
              No document types yet. }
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
  `,
})
export class DocumentTypesPage {
  private readonly api = inject(CompanyDocumentApi);
  private readonly dialog = inject(MatDialog);
  private readonly auth = inject(AuthStore);

  protected readonly managePermission = COMPANY_DOCUMENT_MANAGE_PERMISSION;
  protected readonly canManage = this.auth.hasPermission(COMPANY_DOCUMENT_MANAGE_PERMISSION);
  protected readonly columns = ['name', 'group', 'appliesTo', 'validity', 'confidential', 'count', 'actions'];
  protected readonly types = signal<DocumentTypeOut[]>([]);
  protected readonly loading = signal(true);
  protected readonly failed = signal(false);
  protected readonly showInactive = signal(false);

  constructor() {
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.api.types(this.showInactive()).subscribe({
      next: (types) => {
        this.types.set(types);
        this.failed.set(false);
        this.loading.set(false);
      },
      error: () => {
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected appliesLabel(t: DocumentTypeOut): string {
    return DOCUMENT_APPLIES_TO.find((a) => a.value === t.appliesTo)?.label ?? t.appliesTo;
  }

  protected edit(type?: DocumentTypeOut): void {
    this.dialog
      .open<DocumentTypeDialog, DocumentTypeDialogData, DocumentTypeOut>(DocumentTypeDialog, {
        data: { type },
        width: '34rem',
        maxWidth: '95vw',
        autoFocus: 'first-tabbable',
      })
      .afterClosed()
      .pipe(filter(Boolean))
      .subscribe(() => this.reload());
  }
}
