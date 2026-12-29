import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatTableModule } from '@angular/material/table';
import { Router, RouterLink } from '@angular/router';
import {
  ASSET_VERIFY_RUN_PERMISSIONS,
  AssetApi,
  AssetFormOptions,
  AssetVerificationOut,
} from '@trishul/compliance-data-access';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';

/** Assets & Compliance > Asset verification: rounds of physical checks by branch; start one and scan the QR labels. */
@Component({
  selector: 'trishul-asset-verifications-page',
  imports: [
    DatePipe,
    FormsModule,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
    MatIcon,
    MatProgressBar,
    MatTableModule,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header title="Asset verification" subtitle="Walk a branch, scan each QR label, and see what is missing or moved.">
      <a mat-button routerLink="/compliance/assets"><mat-icon>arrow_back</mat-icon>Asset register</a>
    </trishul-page-header>

    @if (canRun && options(); as o) {
      <section class="start">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Branch</mat-label>
          <mat-select [(ngModel)]="branchId">
            @for (b of o.branches; track b.id) {
              <mat-option [value]="b.id">{{ b.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic" class="title">
          <mat-label>Title (optional)</mat-label>
          <input matInput [(ngModel)]="title" maxlength="120" />
        </mat-form-field>
        <button mat-flat-button type="button" [disabled]="!branchId || starting()" (click)="start()">
          <mat-icon>fact_check</mat-icon>
          Start verification
        </button>
      </section>
    }

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table mat-table [dataSource]="rounds()">
          <ng-container matColumnDef="title">
            <th mat-header-cell *matHeaderCellDef>Round</th>
            <td mat-cell *matCellDef="let r">
              <a class="name" [routerLink]="['/compliance/asset-verification', r.id]">{{ r.title }}</a>
              <div class="muted">{{ r.branchName }}</div>
            </td>
          </ng-container>
          <ng-container matColumnDef="status">
            <th mat-header-cell *matHeaderCellDef>Status</th>
            <td mat-cell *matCellDef="let r">
              {{ r.status }}
              <div class="muted">
                {{ r.startedAt | date: 'dd MMM yyyy' }}{{ r.closedAt ? ' – ' + (r.closedAt | date: 'dd MMM yyyy') : '' }}
              </div>
            </td>
          </ng-container>
          <ng-container matColumnDef="counts">
            <th mat-header-cell *matHeaderCellDef>Found</th>
            <td mat-cell *matCellDef="let r">
              {{ r.counts.found + r.counts.damaged }} of {{ r.counts.expected }}
              <div class="muted">
                @if (r.counts.notFound) { <span class="missing">{{ r.counts.notFound }} not found</span> · }
                @if (r.counts.damaged) { {{ r.counts.damaged }} damaged · }
                @if (r.counts.moved) { {{ r.counts.moved }} moved · }
                {{ r.counts.unchecked }} to check
              </div>
            </td>
          </ng-container>
          <ng-container matColumnDef="by">
            <th mat-header-cell *matHeaderCellDef>Started by</th>
            <td mat-cell *matCellDef="let r">{{ r.startedByName ?? '—' }}</td>
          </ng-container>
          <tr mat-header-row *matHeaderRowDef="columns"></tr>
          <tr mat-row *matRowDef="let row; columns: columns"></tr>
          <tr class="mat-mdc-row" *matNoDataRow>
            <td class="empty" [attr.colspan]="columns.length">{{ loading() ? 'Loading…' : 'No verification rounds yet.' }}</td>
          </tr>
        </table>
      </div>
    </div>
  `,
  styleUrl: './compliance-table.scss',
  styles: `
    .start {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.75rem;
      margin-bottom: 1rem;
      .title {
        flex: 1 1 16rem;
      }
    }
  `,
})
export class AssetVerificationsPage {
  private readonly api = inject(AssetApi);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthStore);

  protected readonly canRun = this.auth.hasAnyPermission(ASSET_VERIFY_RUN_PERMISSIONS);
  protected readonly columns = ['title', 'status', 'counts', 'by'];
  protected readonly rounds = signal<AssetVerificationOut[]>([]);
  protected readonly options = signal<AssetFormOptions | null>(null);
  protected readonly loading = signal(true);
  protected readonly starting = signal(false);
  protected branchId: number | null = null;
  protected title = '';

  constructor() {
    this.api.verifications({ page: 1, pageSize: 100 }).subscribe({
      next: (page) => {
        this.rounds.set(page.items);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
    if (this.canRun) {
      this.api.options().subscribe({ next: (o) => this.options.set(o), error: () => this.options.set(null) });
    }
  }

  protected start(): void {
    if (!this.branchId) return;
    this.starting.set(true);
    this.api.startVerification({ branchId: this.branchId, title: this.title.trim() || null }).subscribe({
      next: (round) => this.router.navigate(['/compliance/asset-verification', round.id]),
      error: () => this.starting.set(false),
    });
  }
}
