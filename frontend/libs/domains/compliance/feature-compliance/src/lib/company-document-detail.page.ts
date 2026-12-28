import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';
import { filter, switchMap } from 'rxjs';
import {
  COMPANY_DOCUMENT_ENTITY,
  COMPANY_DOCUMENT_STATUS_SEVERITY,
  CompanyDocumentApi,
  CompanyDocumentDetail,
  CompanyDocumentFormOptions,
} from '@trishul/compliance-data-access';
import { DocumentPanel } from '@trishul/core-documents';
import { PageHeader, StatusBadge, confirmAction } from '@trishul/shared-ui';
import {
  CompanyDocumentFormMode,
  openCompanyDocumentForm,
} from './company-document-form.dialog';

/** One company document: its details, its scanned files, and every version in its renewal chain. */
@Component({
  selector: 'trishul-company-document-detail-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatIcon,
    MatProgressBar,
    PageHeader,
    StatusBadge,
    DocumentPanel,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      [title]="doc()?.title ?? 'Company document'"
      [subtitle]="doc() ? doc()!.documentTypeName + ' · ' + doc()!.ownerLabel : ''"
    >
      <a mat-button routerLink="/compliance/documents">
        <mat-icon>arrow_back</mat-icon>
        All documents
      </a>
      @if (doc()?.canEdit && options()) {
        <button mat-stroked-button type="button" (click)="open('edit')">
          <mat-icon>edit</mat-icon>
          Correct
        </button>
        @if (!doc()!.supersededByDocumentId) {
          <button mat-stroked-button type="button" (click)="remove()">
            <mat-icon>delete</mat-icon>
            Remove
          </button>
          <button mat-flat-button type="button" (click)="open('renew')">
            <mat-icon>autorenew</mat-icon>
            Renew
          </button>
        }
      }
    </trishul-page-header>

    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>

    @if (failed()) {
      <p class="note">This document could not be loaded, or you may not see it.</p>
    }

    @if (doc(); as d) {
      @if (d.supersededByDocumentId) {
        <p class="banner">
          <mat-icon aria-hidden="true">info</mat-icon>
          This version has been renewed.
          <a [routerLink]="['/compliance/documents', d.supersededByDocumentId]">Open the current version</a>
        </p>
      }
      <div class="layout">
        <section class="card">
          <div class="status-line">
            <trishul-status-badge [status]="d.status" [severities]="severities" />
            <span class="muted">{{ expiryText() }}</span>
            @if (d.isConfidential) {
              <span class="confidential"><mat-icon aria-hidden="true">lock</mat-icon>Confidential</span>
            }
          </div>
          <dl>
            <dt>Document number</dt>
            <dd>{{ d.documentNumber ?? '—' }}</dd>
            <dt>Issued by</dt>
            <dd>{{ d.issuer ?? '—' }}</dd>
            <dt>Belongs to</dt>
            <dd>
              {{ d.ownerLabel }}
              @if (d.appliesTo !== 'Company') {
                <span class="muted"> · {{ d.companyName }}</span>
              }
            </dd>
            <dt>Group</dt>
            <dd>{{ d.documentGroup }}</dd>
            <dt>Issue date</dt>
            <dd>{{ (d.issueDate | date: 'dd MMM yyyy') ?? '—' }}</dd>
            <dt>Valid from</dt>
            <dd>{{ (d.validFrom | date: 'dd MMM yyyy') ?? '—' }}</dd>
            <dt>Expiry</dt>
            <dd>{{ d.expiryDate ? (d.expiryDate | date: 'dd MMM yyyy') : 'Does not expire' }}</dd>
            <dt>Renewal due</dt>
            <dd>
              {{ (d.renewalDueDate | date: 'dd MMM yyyy') ?? '—' }}
              @if (d.renewalDueDate && !d.enteredRenewalDueDate) {
                <span class="muted"> (from the reminder days of the type)</span>
              }
            </dd>
            <dt>Responsible</dt>
            <dd>{{ d.responsibleName ?? '—' }}</dd>
            <dt>Remarks</dt>
            <dd class="remarks">{{ d.remarks ?? '—' }}</dd>
          </dl>
        </section>

        <section class="card">
          <trishul-document-panel
            [entityType]="entity"
            [entityId]="d.id"
            title="Scanned copies"
            [readonly]="!d.canEdit"
          />
        </section>

        <section class="card wide">
          <h3>Versions</h3>
          <ol class="history">
            @for (v of d.history; track v.id) {
              <li [class.current]="v.id === d.id">
                @if (v.id === d.id) {
                  <strong>{{ v.documentNumber ?? v.title }}</strong>
                } @else {
                  <a [routerLink]="['/compliance/documents', v.id]">{{ v.documentNumber ?? v.title }}</a>
                }
                <span class="muted">
                  {{ (v.validFrom | date: 'dd MMM yyyy') ?? '…' }} –
                  {{ (v.expiryDate | date: 'dd MMM yyyy') ?? 'no expiry' }} · {{ v.fileCount }}
                  {{ v.fileCount === 1 ? 'file' : 'files' }}
                </span>
                <trishul-status-badge [status]="v.status" [severities]="severities" />
              </li>
            }
          </ol>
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
    .banner {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      padding: 0.75rem 1rem;
      border-radius: var(--mat-sys-corner-medium);
      background: var(--trishul-info-container);
      color: var(--trishul-info);
    }
    .layout {
      display: grid;
      grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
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
    .status-line {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.75rem;
      margin-bottom: 0.75rem;
    }
    .confidential {
      display: inline-flex;
      align-items: center;
      gap: 0.25rem;
      font: var(--mat-sys-label-medium);
      mat-icon {
        width: 16px;
        height: 16px;
        font-size: 16px;
      }
    }
    dl {
      display: grid;
      grid-template-columns: 10rem 1fr;
      gap: 0.5rem 1rem;
      margin: 0;
    }
    dt {
      color: var(--mat-sys-on-surface-variant);
    }
    dd {
      margin: 0;
    }
    .remarks {
      white-space: pre-line;
    }
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font: var(--mat-sys-body-small);
    }
    h3 {
      margin: 0 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    .history {
      margin: 0;
      padding-left: 1.25rem;
      li {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.5rem;
        padding: 0.25rem 0;
      }
    }
  `,
})
export class CompanyDocumentDetailPage {
  /** From the route (:documentId). */
  readonly documentId = input<string>();

  private readonly api = inject(CompanyDocumentApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  private readonly router = inject(Router);

  protected readonly entity = COMPANY_DOCUMENT_ENTITY;
  protected readonly severities = COMPANY_DOCUMENT_STATUS_SEVERITY;
  protected readonly doc = signal<CompanyDocumentDetail | null>(null);
  protected readonly options = signal<CompanyDocumentFormOptions | null>(null);
  protected readonly loading = signal(true);
  protected readonly failed = signal(false);

  protected readonly expiryText = computed(() => {
    const days = this.doc()?.daysLeft;
    if (days === null || days === undefined) return 'No expiry';
    if (days < 0) return `Expired ${-days} days ago`;
    if (days === 0) return 'Expires today';
    return `Expires in ${days} days`;
  });

  constructor() {
    effect(() => {
      const id = Number(this.documentId());
      if (id > 0) this.load(id);
    });
    this.api.options().subscribe({
      next: (options) => this.options.set(options),
      error: () => this.options.set(null),
    });
  }

  private load(id: number): void {
    this.loading.set(true);
    this.api.get(id).subscribe({
      next: (doc) => {
        this.doc.set(doc);
        this.failed.set(false);
        this.loading.set(false);
      },
      error: () => {
        this.doc.set(null);
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected open(mode: CompanyDocumentFormMode): void {
    const document = this.doc();
    const options = this.options();
    if (!document || !options) return;
    openCompanyDocumentForm(this.dialog, { mode, options, document })
      .pipe(filter(Boolean))
      .subscribe((saved) => {
        if (mode === 'renew') {
          this.snackBar.open('Renewal saved. Upload its scanned copy.', 'OK', {
            duration: 5000,
          });
          this.router.navigate(['/compliance/documents', saved.id]);
        } else {
          this.doc.set(saved);
          this.snackBar.open('Document saved', 'OK', { duration: 4000 });
        }
      });
  }

  protected remove(): void {
    const d = this.doc();
    if (!d) return;
    const previous = d.supersedesDocumentId;
    confirmAction(this.dialog, {
      title: 'Remove document?',
      message:
        `"${d.title}" will be removed from the register. Use this for a document entered by mistake; ` +
        (previous
          ? 'the version it renewed becomes current again.'
          : 'to replace an expiring document, renew it instead.'),
      confirmText: 'Remove',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() => this.api.remove(d.id)),
      )
      .subscribe(({ restoredDocumentId }) => {
        this.snackBar.open('Document removed', 'OK', { duration: 4000 });
        this.router.navigate(
          restoredDocumentId
            ? ['/compliance/documents', restoredDocumentId]
            : ['/compliance/documents'],
        );
      });
  }
}
