import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  LeadFeedbackItem,
  createLeadFeedback,
  deleteLeadFeedback,
  withRowVersion,
} from '@trishul/core-api';

/** The dated remarks on a lead, oldest first (the client's "SO feedback 1, 2, 3 ..."), and a form to add the next. */
@Component({
  selector: 'trishul-lead-feedback-card',
  imports: [
    DatePipe,
    ReactiveFormsModule,
    MatButton,
    MatIconButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatIcon,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <div class="card">
      <h2>Feedback ({{ items().length }})</h2>
      @if (items().length) {
        <table class="plain">
          <thead>
            <tr>
              <th>#</th>
              <th>Date</th>
              <th>Feedback</th>
              <th>By</th>
              <th><span class="cdk-visually-hidden">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            @for (f of items(); track f.id) {
              <tr>
                <td>{{ f.sequenceNo }}</td>
                <td class="nowrap">
                  {{ f.feedbackDate | date: 'dd MMM yyyy' }}
                </td>
                <td>{{ f.feedbackText }}</td>
                <td>{{ f.createdBy ?? '—' }}</td>
                <td>
                  @if (canManage()) {
                    <button
                      mat-icon-button
                      type="button"
                      aria-label="Remove this feedback"
                      (click)="remove(f)"
                    >
                      <mat-icon>delete</mat-icon>
                    </button>
                  }
                </td>
              </tr>
            }
          </tbody>
        </table>
      } @else {
        <p class="muted">No feedback yet.</p>
      }
      @if (canManage()) {
        <form [formGroup]="form" (ngSubmit)="add()" class="form-grid">
          <mat-form-field appearance="outline">
            <mat-label>Date</mat-label>
            <input
              matInput
              type="date"
              formControlName="feedbackDate"
              [max]="today"
            />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>What the customer said</mat-label>
            <input
              matInput
              formControlName="feedbackText"
              maxlength="500"
              placeholder="Planning after Durga Puja"
            />
          </mat-form-field>
          <div>
            <button
              mat-flat-button
              type="submit"
              [disabled]="saving() || form.invalid"
            >
              Add feedback
            </button>
          </div>
        </form>
      }
    </div>
  `,
})
export class LeadFeedbackCard {
  private readonly api = inject(ApiClient);
  private readonly snack = inject(MatSnackBar);

  readonly leadId = input.required<number>();
  readonly items = input.required<LeadFeedbackItem[]>();
  readonly canManage = input(false);
  /** The lead's feedback after it changed, so the page can show it. */
  readonly changed = output<LeadFeedbackItem[]>();

  protected readonly saving = signal(false);
  protected readonly today = new Date().toISOString().slice(0, 10);
  protected readonly form = new FormGroup({
    feedbackDate: new FormControl(this.today, { nonNullable: true }),
    feedbackText: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.maxLength(500)],
    }),
  });

  protected add(): void {
    if (this.form.invalid) return;
    const { feedbackDate, feedbackText } = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(createLeadFeedback, {
        leadId: this.leadId(),
        body: { feedbackDate: feedbackDate || null, feedbackText },
      })
      .subscribe({
        next: (items) => {
          this.saving.set(false);
          this.form.controls.feedbackText.reset('');
          this.changed.emit(items);
        },
        error: () => this.saving.set(false),
      });
  }

  protected remove(f: LeadFeedbackItem): void {
    this.api
      .call(
        deleteLeadFeedback,
        { leadId: this.leadId(), feedbackId: f.id },
        withRowVersion(f.rowVersion),
      )
      .subscribe(() => {
        this.snack.open('Feedback removed', 'OK', { duration: 3000 });
        this.changed.emit(this.items().filter((x) => x.id !== f.id));
      });
  }
}
