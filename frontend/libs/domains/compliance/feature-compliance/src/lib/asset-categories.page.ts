import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButton, MatButtonModule, MatIconButton } from '@angular/material/button';
import { MatCheckbox, MatCheckboxModule } from '@angular/material/checkbox';
import { MAT_DIALOG_DATA, MatDialog, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTableModule } from '@angular/material/table';
import { MatTooltip } from '@angular/material/tooltip';
import { EMPTY, catchError, filter, finalize } from 'rxjs';
import { ASSET_MANAGE_PERMISSION, AssetApi, AssetCategoryOut } from '@trishul/compliance-data-access';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';

/** Add or change a kind of asset. Closes with the saved category. */
@Component({
  selector: 'trishul-asset-category-dialog',
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatCheckboxModule, MatButtonModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ category ? 'Change asset category' : 'Add asset category' }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" class="grid" id="category-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Name</mat-label>
          <input matInput formControlName="name" maxlength="80" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Code</mat-label>
          <input matInput formControlName="code" maxlength="30" />
          @if (form.controls.code.invalid) {
            <mat-error>Letters, digits and _ only.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Tag prefix</mat-label>
          <input matInput formControlName="tagPrefix" maxlength="10" />
          <mat-hint>New tags: PREFIX-00001</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Usual life (months)</mat-label>
          <input matInput type="number" min="1" max="600" formControlName="defaultLifeMonths" />
        </mat-form-field>
        <mat-checkbox formControlName="amcExpected" class="check">Usually under AMC</mat-checkbox>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Description</mat-label>
          <input matInput formControlName="description" maxlength="200" />
        </mat-form-field>
        @if (category) {
          <mat-checkbox formControlName="isActive" class="wide">In use</mat-checkbox>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="category-form" [disabled]="saving()">{{ category ? 'Save' : 'Add' }}</button>
    </mat-dialog-actions>
  `,
  styles: `
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      column-gap: 12px;
      row-gap: 4px;
    }
    .wide {
      grid-column: 1 / -1;
    }
    .check {
      align-self: center;
    }
  `,
})
export class AssetCategoryDialog {
  protected readonly category = inject<AssetCategoryOut | undefined>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<AssetCategoryDialog, AssetCategoryOut>);
  private readonly api = inject(AssetApi);
  protected readonly saving = signal(false);

  protected readonly form = new FormGroup({
    name: new FormControl('', { nonNullable: true, validators: [Validators.required] }),
    code: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9_]+$/)] }),
    tagPrefix: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9]+$/)],
    }),
    defaultLifeMonths: new FormControl<number | null>(null, [Validators.min(1), Validators.max(600)]),
    amcExpected: new FormControl(false, { nonNullable: true }),
    description: new FormControl<string | null>(null),
    isActive: new FormControl(true, { nonNullable: true }),
  });

  constructor() {
    const c = this.category;
    if (c) {
      this.form.setValue({
        name: c.name,
        code: c.code,
        tagPrefix: c.tagPrefix,
        defaultLifeMonths: c.defaultLifeMonths,
        amcExpected: c.amcExpected,
        description: c.description,
        isActive: c.isActive,
      });
    }
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const body = { ...v, name: v.name.trim(), defaultLifeMonths: v.defaultLifeMonths || null, description: v.description?.trim() || null };
    this.saving.set(true);
    (this.category ? this.api.updateCategory(this.category, body) : this.api.createCategory(body))
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}

/** Assets & Compliance > Asset categories: the kinds of asset, their tag prefix and usual life. */
@Component({
  selector: 'trishul-asset-categories-page',
  imports: [MatTableModule, MatProgressBar, MatButton, MatIconButton, MatIcon, MatTooltip, MatCheckbox, PageHeader, HasPermission],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header title="Asset categories" subtitle="Kinds of asset: tag prefix, usual life and whether an AMC is usual.">
      <button mat-flat-button type="button" *trishulHasPermission="managePermission" (click)="edit()">
        <mat-icon>add</mat-icon>
        Add category
      </button>
    </trishul-page-header>
    <div class="filters">
      <mat-checkbox [checked]="showInactive()" (change)="showInactive.set($event.checked); reload()">Show categories no longer in use</mat-checkbox>
    </div>
    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table mat-table [dataSource]="categories()">
          <ng-container matColumnDef="name">
            <th mat-header-cell *matHeaderCellDef>Category</th>
            <td mat-cell *matCellDef="let c">
              {{ c.name }}
              <div class="muted">{{ c.code }}@if (!c.isActive) { · not in use }</div>
            </td>
          </ng-container>
          <ng-container matColumnDef="prefix">
            <th mat-header-cell *matHeaderCellDef>Tags</th>
            <td mat-cell *matCellDef="let c">{{ c.tagPrefix }}-00001</td>
          </ng-container>
          <ng-container matColumnDef="life">
            <th mat-header-cell *matHeaderCellDef>Usual life</th>
            <td mat-cell *matCellDef="let c">{{ c.defaultLifeMonths ? c.defaultLifeMonths + ' months' : '—' }}</td>
          </ng-container>
          <ng-container matColumnDef="amc">
            <th mat-header-cell *matHeaderCellDef>AMC</th>
            <td mat-cell *matCellDef="let c">{{ c.amcExpected ? 'Usual' : '—' }}</td>
          </ng-container>
          <ng-container matColumnDef="count">
            <th mat-header-cell *matHeaderCellDef>Assets</th>
            <td mat-cell *matCellDef="let c">{{ c.assetCount }}</td>
          </ng-container>
          <ng-container matColumnDef="actions">
            <th mat-header-cell *matHeaderCellDef><span class="sr-only">Actions</span></th>
            <td mat-cell *matCellDef="let c" class="actions">
              @if (canManage) {
                <button mat-icon-button type="button" matTooltip="Change" [attr.aria-label]="'Change ' + c.name" (click)="edit(c)">
                  <mat-icon>edit</mat-icon>
                </button>
              }
            </td>
          </ng-container>
          <tr mat-header-row *matHeaderRowDef="columns; sticky: true"></tr>
          <tr mat-row *matRowDef="let row; columns: columns"></tr>
          <tr class="mat-mdc-row" *matNoDataRow>
            <td class="empty" [attr.colspan]="columns.length">
              @if (loading()) { Loading… } @else if (failed()) { Could not load the categories. } @else { No categories. }
            </td>
          </tr>
        </table>
      </div>
    </div>
  `,
  styleUrl: './compliance-table.scss',
})
export class AssetCategoriesPage {
  private readonly api = inject(AssetApi);
  private readonly dialog = inject(MatDialog);
  private readonly auth = inject(AuthStore);

  protected readonly managePermission = ASSET_MANAGE_PERMISSION;
  protected readonly canManage = this.auth.hasPermission(ASSET_MANAGE_PERMISSION);
  protected readonly columns = ['name', 'prefix', 'life', 'amc', 'count', 'actions'];
  protected readonly categories = signal<AssetCategoryOut[]>([]);
  protected readonly loading = signal(true);
  protected readonly failed = signal(false);
  protected readonly showInactive = signal(false);

  constructor() {
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.api.categories(this.showInactive()).subscribe({
      next: (c) => {
        this.categories.set(c);
        this.failed.set(false);
        this.loading.set(false);
      },
      error: () => {
        this.failed.set(true);
        this.loading.set(false);
      },
    });
  }

  protected edit(category?: AssetCategoryOut): void {
    this.dialog
      .open<AssetCategoryDialog, AssetCategoryOut | undefined, AssetCategoryOut>(AssetCategoryDialog, {
        data: category,
        width: '32rem',
        maxWidth: '95vw',
        autoFocus: 'first-tabbable',
      })
      .afterClosed()
      .pipe(filter(Boolean))
      .subscribe(() => this.reload());
  }
}
