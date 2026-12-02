import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { Router } from '@angular/router';
import { ApiClient, JournalDetail, getJournal } from '@trishul/core-api';
import { StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { inr, sourceLink, sourceName } from './ledger.shared';

/** One journal and its ledger lines, with links to its source document and to its reversal. */
@Component({
  selector: 'trishul-journal-dialog',
  imports: [
    DatePipe,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatIcon,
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
      gap: 6px 24px;
      margin-bottom: 12px;
    }
    tfoot td {
      font-weight: 600;
    }
  `,
  template: `
    <h2 mat-dialog-title>
      {{ journal()?.journalNo ?? 'Journal' }}
    </h2>
    <mat-dialog-content>
      @if (!journal()) {
        <mat-progress-bar mode="indeterminate" />
      }
      @if (journal(); as j) {
        <div class="facts">
          <span>{{ j.journalDate | date: 'dd MMM yyyy' }}</span>
          <span>{{ j.journalType }} · {{ name(j.sourceDocumentType) }}</span>
          <trishul-status-badge
            [status]="j.status"
            [severities]="statusSeverity"
          />
          @if (j.branchName) {
            <span class="muted">{{ j.branchName }}</span>
          }
          @if (j.postedBy) {
            <span class="muted"
              >Posted by {{ j.postedBy }}
              {{ j.postedAt | date: 'dd MMM yyyy HH:mm' }}</span
            >
          }
        </div>
        @if (j.narration) {
          <p>{{ j.narration }}</p>
        }
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Ledger</th>
                <th>Party / branch</th>
                <th class="num">Debit</th>
                <th class="num">Credit</th>
              </tr>
            </thead>
            <tbody>
              @for (l of j.lines; track l.lineNo) {
                <tr>
                  <td>
                    {{ l.accountCode }} · {{ l.accountName }}
                    @if (l.narration) {
                      <div class="muted">{{ l.narration }}</div>
                    }
                  </td>
                  <td>
                    {{ l.party ?? '' }}
                    <div class="muted">
                      {{ l.branchName ?? ''
                      }}{{ l.brandName ? ' · ' + l.brandName : '' }}
                    </div>
                  </td>
                  <td class="num">{{ money(l.debit, true) }}</td>
                  <td class="num">{{ money(l.credit, true) }}</td>
                </tr>
              }
            </tbody>
            <tfoot>
              <tr>
                <td colspan="2">Total</td>
                <td class="num">{{ money(j.total) }}</td>
                <td class="num">{{ money(j.total) }}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      @if (journal(); as j) {
        @if (j.reversedJournalId) {
          <button mat-button (click)="open(j.reversedJournalId)">
            <mat-icon>undo</mat-icon>Journal it reverses
          </button>
        }
        @if (j.reversedByJournalId) {
          <button mat-button (click)="open(j.reversedByJournalId)">
            <mat-icon>redo</mat-icon>Its reversal
          </button>
        }
        @if (link(j); as route) {
          <button mat-button (click)="go(route)">
            <mat-icon>open_in_new</mat-icon>Open
            {{ name(j.sourceDocumentType).toLowerCase() }}
          </button>
        }
      }
      <button mat-flat-button mat-dialog-close>Close</button>
    </mat-dialog-actions>
  `,
})
export class JournalDialog {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly ref = inject(MatDialogRef<JournalDialog>);
  protected readonly journal = signal<JournalDetail | null>(null);
  protected readonly money = inr;
  protected readonly name = sourceName;
  protected readonly statusSeverity: Record<string, StatusSeverity> = {
    Posted: 'success',
    Reversed: 'contrast',
    Draft: 'neutral',
  };

  constructor() {
    this.open(inject<{ journalId: number }>(MAT_DIALOG_DATA).journalId);
  }

  protected open(journalId: number): void {
    this.journal.set(null);
    this.api
      .call(getJournal, { journalId })
      .subscribe((j) => this.journal.set(j));
  }

  protected link(j: JournalDetail): string[] | null {
    return sourceLink(j.sourceDocumentType, j.sourceDocumentId);
  }

  protected go(route: string[]): void {
    this.ref.close();
    void this.router.navigate(route);
  }
}
