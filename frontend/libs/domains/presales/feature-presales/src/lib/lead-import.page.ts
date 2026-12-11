import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  LeadImportResult,
  getLeadImportTemplate,
  importLeads,
} from '@trishul/core-api';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';

const MAX_MB = 10;
const ROW_SEVERITY = {
  Ready: 'info',
  Imported: 'success',
  Skipped: 'warn',
  Error: 'danger',
} as const;

/**
 * Import leads from the client's lead list (Excel or CSV): check the file first (nothing is saved), read what each
 * row would do, then import the good rows.
 */
@Component({
  selector: 'trishul-lead-import-page',
  imports: [
    RouterLink,
    MatButton,
    MatIcon,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <trishul-page-header
      title="Import leads"
      subtitle="Bring in the client's lead list from an Excel or CSV file"
    >
      <a mat-stroked-button routerLink=".."> <mat-icon>list</mat-icon>Leads </a>
    </trishul-page-header>

    <div class="card">
      <h2>1. Choose the file</h2>
      <p class="muted">
        Columns are found by their heading: CUSTOMER NAME, CONTACT NUMBER,
        SOURCE, MODEL, DATE, LOCATION, SALES PERSON, Billed/Loss, Month
        Expected, TELE CALLING and the SO FEEDBACK DATE / SO FEEDBACK n pairs.
        Nothing is saved until you import. A phone number that is already on an
        open lead is skipped.
      </p>
      <input
        type="file"
        hidden
        #fileInput
        accept=".xlsx,.csv"
        (change)="onFile($any($event.target).files?.[0]); fileInput.value = ''"
      />
      <button mat-stroked-button type="button" (click)="fileInput.click()">
        <mat-icon>upload_file</mat-icon>
        {{ file() ? 'Choose another file' : 'Choose a file' }}
      </button>
      <button mat-button type="button" (click)="template()">
        <mat-icon>download</mat-icon>Download template
      </button>
      @if (file(); as f) {
        <p>
          <strong>{{ f.name }}</strong>
        </p>
      }
    </div>

    @if (busy()) {
      <mat-progress-bar mode="indeterminate" />
    }

    @if (result(); as r) {
      <div class="card">
        <h2>{{ r.dryRun ? '2. Check the result' : 'Imported' }}</h2>
        <p role="status">
          {{ r.totalRows }} rows ·
          <strong>{{ r.ready }}</strong>
          {{ r.dryRun ? 'ready to import' : 'leads imported' }} ·
          {{ r.skipped }} skipped · {{ r.errors }} with errors ·
          {{ r.feedbackRemarks }} feedback remarks
        </p>
        @for (n of r.notes; track n) {
          <p class="muted">{{ n }}</p>
        }
        @if (r.dryRun) {
          <button
            mat-flat-button
            type="button"
            [disabled]="busy() || r.ready === 0"
            (click)="apply()"
          >
            Import {{ r.ready }} {{ r.ready === 1 ? 'lead' : 'leads' }}
          </button>
        }
      </div>

      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Row</th>
                <th>Customer</th>
                <th>Phone</th>
                <th>Result</th>
                <th>Lead</th>
                <th>Notes</th>
              </tr>
            </thead>
            <tbody>
              @for (row of r.rows; track row.rowNumber) {
                <tr>
                  <td>{{ row.rowNumber }}</td>
                  <td>{{ row.prospectName ?? '—' }}</td>
                  <td class="nowrap">{{ row.phone ?? '—' }}</td>
                  <td>
                    <trishul-status-badge
                      [status]="row.status"
                      [severities]="severity"
                    />
                  </td>
                  <td class="nowrap">{{ row.leadNo ?? '—' }}</td>
                  <td>
                    @for (m of row.messages; track m) {
                      <div>{{ m }}</div>
                    }
                    @for (w of row.warnings; track w) {
                      <div class="muted">{{ w }}</div>
                    }
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
    }
  `,
})
export class LeadImportPage {
  private readonly api = inject(ApiClient);
  private readonly snack = inject(MatSnackBar);

  protected readonly severity = ROW_SEVERITY;
  protected readonly file = signal<File | null>(null);
  protected readonly result = signal<LeadImportResult | null>(null);
  protected readonly busy = signal(false);

  protected onFile(file: File | undefined): void {
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) {
      this.snack.open(`The file is over ${MAX_MB} MB.`, 'OK', {
        duration: 5000,
      });
      return;
    }
    this.file.set(file);
    this.result.set(null);
    this.send(true);
  }

  protected apply(): void {
    this.send(false);
  }

  private send(dryRun: boolean): void {
    const file = this.file();
    if (!file) return;
    this.busy.set(true);
    // The generated body types the file as string (OpenAPI binary); at runtime it is sent as the File.
    this.api
      .call(importLeads, { body: { file: file as unknown as string, dryRun } })
      .subscribe({
        next: (result) => {
          this.busy.set(false);
          this.result.set(result);
          if (!dryRun) {
            this.snack.open(`${result.ready} leads imported`, 'OK', {
              duration: 5000,
            });
          }
        },
        error: () => this.busy.set(false),
      });
  }

  protected template(): void {
    this.api.call(getLeadImportTemplate).subscribe((blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'lead-import-template.xlsx';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    });
  }
}
