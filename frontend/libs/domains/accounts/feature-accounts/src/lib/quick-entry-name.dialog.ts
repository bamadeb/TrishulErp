import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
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

export interface QuickEntryNameData {
  name: string;
  hint: string;
  /** Opened from this quick entry: offer to replace it. */
  replaceName?: string;
}

export interface QuickEntryName {
  name: string;
  replace: boolean;
}

/** Asks for a quick entry's name (and whether to replace the one the form came from). */
@Component({
  selector: 'trishul-quick-entry-name-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatHint,
    MatLabel,
    MatInput,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    mat-form-field {
      width: min(28rem, 80vw);
    }
  `,
  template: `
    <h2 mat-dialog-title>Save as quick entry</h2>
    <mat-dialog-content>
      <mat-form-field appearance="outline">
        <mat-label>Name</mat-label>
        <input
          matInput
          maxlength="100"
          cdkFocusInitial
          [value]="name()"
          (input)="name.set($any($event.target).value)"
          (keydown.enter)="ok()"
        />
        <mat-hint>{{ data.hint }}</mat-hint>
      </mat-form-field>
      @if (data.replaceName) {
        <div>
          <mat-checkbox
            [checked]="replace()"
            (change)="replace.set($event.checked)"
            >Replace “{{ data.replaceName }}”</mat-checkbox
          >
        </div>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="name().trim().length < 2"
        (click)="ok()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
})
export class QuickEntryNameDialog {
  protected readonly data = inject<QuickEntryNameData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<QuickEntryNameDialog, QuickEntryName>,
  );
  protected readonly name = signal(this.data.name);
  protected readonly replace = signal(!!this.data.replaceName);

  protected ok(): void {
    const name = this.name().trim();
    if (name.length >= 2) {
      this.ref.close({ name, replace: this.replace() });
    }
  }
}
