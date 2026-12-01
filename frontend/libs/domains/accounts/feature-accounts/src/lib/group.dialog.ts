import {
  ChangeDetectionStrategy,
  Component,
  computed,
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
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  AccountGroupItem,
  ApiClient,
  createAccountGroup,
  updateAccountGroup,
  withRowVersion,
} from '@trishul/core-api';
import { finalize } from 'rxjs';
import { GroupOption } from './chart.shared';

export interface GroupDialogData {
  companyId: number;
  groups: GroupOption[];
  /** Renaming this company group; empty = a new one. */
  group?: AccountGroupItem;
}

/** Add a company group under an existing group (it takes that group's class), or rename one. */
@Component({
  selector: 'trishul-group-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    mat-dialog-content {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: min(28rem, 80vw);
    }
  `,
  template: `
    <h2 mat-dialog-title>{{ data.group ? 'Rename group' : 'Add group' }}</h2>
    <mat-dialog-content>
      @if (!data.group) {
        <mat-form-field appearance="outline">
          <mat-label>Under</mat-label>
          <mat-select [value]="parentId()" (valueChange)="parentId.set($event)">
            @for (g of data.groups; track g.id) {
              <mat-option [value]="g.id">{{ g.label }}</mat-option>
            }
          </mat-select>
          <mat-hint>The new group takes this group's class</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Code</mat-label>
          <input
            matInput
            maxlength="10"
            [value]="code()"
            (input)="code.set($any($event.target).value)"
          />
        </mat-form-field>
      }
      <mat-form-field appearance="outline">
        <mat-label>Name</mat-label>
        <input
          matInput
          maxlength="100"
          [value]="name()"
          (input)="name.set($any($event.target).value)"
        />
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="!valid() || saving()"
        (click)="save()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
})
export class GroupDialog {
  protected readonly data = inject<GroupDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<GroupDialog, AccountGroupItem>);
  private readonly api = inject(ApiClient);

  protected readonly parentId = signal<number | null>(null);
  protected readonly code = signal('');
  protected readonly name = signal(this.data.group?.name ?? '');
  protected readonly saving = signal(false);
  protected readonly valid = computed(
    () =>
      !!this.name().trim() &&
      (!!this.data.group || (!!this.parentId() && !!this.code().trim())),
  );

  protected save(): void {
    if (!this.valid()) {
      return;
    }
    this.saving.set(true);
    const group = this.data.group;
    const request = group
      ? this.api.call(
          updateAccountGroup,
          { groupId: group.id, body: { name: this.name().trim() } },
          withRowVersion(group.rowVersion),
        )
      : this.api.call(createAccountGroup, {
          body: {
            companyId: this.data.companyId,
            parentGroupId: this.parentId() as number,
            code: this.code().trim(),
            name: this.name().trim(),
          },
        });
    request
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }
}
