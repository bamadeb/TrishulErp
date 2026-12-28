import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTableModule } from '@angular/material/table';
import { Router, RouterLink } from '@angular/router';
import { AssetApi, AssetImportResult } from '@trishul/compliance-data-access';
import { PageHeader } from '@trishul/shared-ui';

/**
 * Assets & Compliance > Load asset list: fill the template, check it (nothing saved), then load it. A file with any
 * error loads nothing, so the register never holds half a list: fix the rows shown and check again.
 */
@Component({
  selector: 'trishul-asset-import-page',
  imports: [RouterLink, MatButton, MatIcon, MatProgressBar, MatTableModule, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header title="Load asset list" subtitle="Enter the assets you already have from an Excel sheet.">
      <a mat-button routerLink="/compliance/assets"><mat-icon>arrow_back</mat-icon>Asset register</a>
    </trishul-page-header>

    <ol class="steps">
      <li>
        <button mat-stroked-button type="button" (click)="api.downloadTemplate()">
          <mat-icon>download</mat-icon>
          Download the template
        </button>
        <span class="muted">One row per asset. The "Read me" sheet lists the categories and branch codes.</span>
      </li>
      <li>
        <input #picker type="file" accept=".xlsx" hidden (change)="choose($event)" />
        <button mat-stroked-button type="button" (click)="picker.click()">
          <mat-icon>attach_file</mat-icon>
          Choose the filled sheet
        </button>
        <span class="muted">{{ file()?.name ?? 'No file chosen' }}</span>
      </li>
      <li>
        <button mat-flat-button type="button" [disabled]="!file() || busy()" (click)="check()">
          <mat-icon>fact_check</mat-icon>
          Check
        </button>
        <button mat-flat-button type="button" [disabled]="!canLoad() || busy()" (click)="load()">
          <mat-icon>upload</mat-icon>
          Load {{ result()?.valid ?? '' }} assets
        </button>
      </li>
    </ol>

    <div class="progress">
      @if (busy()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>

    @if (result(); as r) {
      <p class="summary" [class.bad]="r.invalid > 0">
        @if (r.created) {
          {{ r.created }} assets loaded.
        } @else if (r.invalid) {
          {{ r.invalid }} of {{ r.rows.length }} rows need fixing; nothing is loaded until every row is right.
        } @else {
          All {{ r.valid }} rows are right. Load them when ready.
        }
      </p>
      <div class="table-card">
        <table mat-table [dataSource]="r.rows">
          <ng-container matColumnDef="row">
            <th mat-header-cell *matHeaderCellDef>Row</th>
            <td mat-cell *matCellDef="let x">{{ x.row }}</td>
          </ng-container>
          <ng-container matColumnDef="tag">
            <th mat-header-cell *matHeaderCellDef>Tag</th>
            <td mat-cell *matCellDef="let x">{{ x.assetTag ?? '—' }}</td>
          </ng-container>
          <ng-container matColumnDef="asset">
            <th mat-header-cell *matHeaderCellDef>Asset</th>
            <td mat-cell *matCellDef="let x">
              {{ x.description ?? '—' }}
              <div class="muted">{{ x.categoryName ?? '' }}{{ x.branchName ? ' · ' + x.branchName : '' }}{{ x.holderName ? ' · ' + x.holderName : '' }}</div>
            </td>
          </ng-container>
          <ng-container matColumnDef="errors">
            <th mat-header-cell *matHeaderCellDef>Problems</th>
            <td mat-cell *matCellDef="let x" [class.bad]="x.errors.length">{{ x.errors.length ? x.errors.join(' ') : 'OK' }}</td>
          </ng-container>
          <tr mat-header-row *matHeaderRowDef="columns"></tr>
          <tr mat-row *matRowDef="let row; columns: columns"></tr>
        </table>
      </div>
    }
  `,
  styleUrl: './compliance-table.scss',
  styles: `
    .steps {
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      padding-left: 1.25rem;
      li {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.75rem;
      }
    }
    .summary {
      font: var(--mat-sys-title-small);
    }
    .bad {
      color: var(--trishul-danger);
    }
  `,
})
export class AssetImportPage {
  protected readonly api = inject(AssetApi);
  private readonly snackBar = inject(MatSnackBar);
  private readonly router = inject(Router);

  protected readonly columns = ['row', 'tag', 'asset', 'errors'];
  protected readonly file = signal<File | null>(null);
  protected readonly result = signal<AssetImportResult | null>(null);
  protected readonly busy = signal(false);
  protected readonly canLoad = computed(() => {
    const r = this.result();
    return !!this.file() && !!r && r.invalid === 0 && r.created === 0 && r.valid > 0;
  });

  protected choose(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.file.set(input.files?.[0] ?? null);
    this.result.set(null);
    input.value = '';
  }

  protected check(): void {
    const file = this.file();
    if (!file) return;
    this.busy.set(true);
    this.api.previewImport(file).subscribe({
      next: (r) => {
        this.result.set(r);
        this.busy.set(false);
      },
      error: () => this.busy.set(false),
    });
  }

  protected load(): void {
    const file = this.file();
    if (!file) return;
    this.busy.set(true);
    this.api.importList(file).subscribe({
      next: (r) => {
        this.result.set(r);
        this.busy.set(false);
        if (r.created) {
          this.snackBar.open(`${r.created} assets loaded`, 'OK', { duration: 5000 });
          this.router.navigate(['/compliance/assets']);
        }
      },
      error: () => this.busy.set(false),
    });
  }
}
