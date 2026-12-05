import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  CriterionOut,
  TaskCategoryOut,
  TaskTypeOut,
  createRatingCriterion,
  createTaskType,
  listRatingCriteria,
  listTaskCategories,
  listTaskTypes,
  recalculateRatings,
  updateRatingCriterion,
  updateTaskType,
  withRowVersion,
} from '@trishul/core-api';
import { PageHeader } from '@trishul/shared-ui';

type Subject = CriterionOut['subject'];
const SUBJECTS: { key: Subject; title: string; hint: string }[] = [
  {
    key: 'Lead',
    title: 'Lead rating',
    hint: 'How promising a lead is.',
  },
  {
    key: 'Opportunity',
    title: 'Deal rating',
    hint: 'How likely a deal is to close.',
  },
  {
    key: 'Activity',
    title: 'Activity rating',
    hint: "How good a salesperson's work was in a month.",
  },
];

/** What the ratings look at and how much each counts, plus the kinds of task a salesperson can plan. */
@Component({
  selector: 'trishul-rating-criteria-page',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .weight {
      width: 5rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Rating criteria and task types"
      subtitle="What a rating looks at, how much each point counts, and the kinds of task"
    >
      <button mat-stroked-button (click)="recalculate()">
        Recalculate every rating now
      </button>
    </trishul-page-header>

    @for (s of subjects; track s.key) {
      <div class="card">
        <h2>
          {{ s.title }} <span class="muted">· {{ s.hint }}</span>
        </h2>
        <table class="plain">
          <thead>
            <tr>
              <th>Criterion</th>
              <th>Scored from</th>
              <th class="num">Weight</th>
              <th>In use</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (c of of(s.key); track c.id) {
              <tr>
                <td>
                  {{ c.name }}
                  @if (c.description) {
                    <div class="muted">{{ c.description }}</div>
                  }
                </td>
                <td>
                  {{ c.workedOutFromData ? 'The records' : 'Assessed by hand' }}
                </td>
                <td class="num">
                  <input
                    class="weight"
                    type="number"
                    min="0"
                    max="100"
                    [attr.aria-label]="'Weight of ' + c.name"
                    [value]="c.weight"
                    (change)="save(c, { weight: +$any($event.target).value })"
                  />
                </td>
                <td>
                  <mat-checkbox
                    [checked]="c.isActive"
                    (change)="save(c, { isActive: $event.checked })"
                  />
                </td>
                <td></td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    }
    <p class="muted">
      Weights are relative: they do not have to add up to 100. A criterion the
      records have nothing on is left out of that rating rather than counted as
      zero.
    </p>

    <div class="card">
      <h2>Add a criterion to be assessed by hand</h2>
      <form
        [formGroup]="criterionForm"
        class="form-grid"
        (ngSubmit)="addCriterion()"
      >
        <mat-form-field appearance="outline">
          <mat-label>For</mat-label>
          <mat-select formControlName="subject">
            <mat-option value="Lead">Lead rating</mat-option>
            <mat-option value="Opportunity">Deal rating</mat-option>
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Code</mat-label>
          <input matInput formControlName="code" maxlength="30" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Name</mat-label>
          <input matInput formControlName="name" maxlength="80" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Weight</mat-label>
          <input matInput type="number" formControlName="weight" />
        </mat-form-field>
        <div class="form-actions">
          <button
            mat-flat-button
            type="submit"
            [disabled]="criterionForm.invalid"
          >
            Add
          </button>
        </div>
      </form>
    </div>

    <div class="card">
      <h2>Task types</h2>
      <table class="plain">
        <thead>
          <tr>
            <th>Task</th>
            <th>Category</th>
            <th>Counts as customer contact</th>
            <th>In use</th>
          </tr>
        </thead>
        <tbody>
          @for (t of taskTypes(); track t.id) {
            <tr>
              <td>{{ t.name }}</td>
              <td>{{ t.categoryName }}</td>
              <td>{{ t.isCustomerContact ? 'Yes' : 'No' }}</td>
              <td>
                <mat-checkbox
                  [checked]="t.isActive"
                  (change)="saveType(t, $event.checked)"
                />
              </td>
            </tr>
          }
        </tbody>
      </table>
      <form [formGroup]="typeForm" class="form-grid" (ngSubmit)="addType()">
        <mat-form-field appearance="outline">
          <mat-label>Category</mat-label>
          <mat-select formControlName="taskCategoryId">
            @for (c of categories(); track c.id) {
              <mat-option [value]="c.id">{{ c.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Code</mat-label>
          <input matInput formControlName="code" maxlength="30" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Task</mat-label>
          <input matInput formControlName="name" maxlength="80" />
        </mat-form-field>
        <mat-checkbox formControlName="isCustomerContact"
          >Counts as customer contact</mat-checkbox
        >
        <div class="form-actions">
          <button mat-flat-button type="submit" [disabled]="typeForm.invalid">
            Add task type
          </button>
        </div>
      </form>
    </div>
  `,
})
export class RatingCriteriaPage {
  private readonly api = inject(ApiClient);
  private readonly snack = inject(MatSnackBar);
  protected readonly subjects = SUBJECTS;
  protected readonly criteria = signal<CriterionOut[]>([]);
  protected readonly taskTypes = signal<TaskTypeOut[]>([]);
  protected readonly categories = signal<TaskCategoryOut[]>([]);

  protected readonly criterionForm = new FormGroup({
    subject: new FormControl<'Lead' | 'Opportunity'>('Lead', {
      nonNullable: true,
    }),
    code: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9_]+$/)],
    }),
    name: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    weight: new FormControl(10, {
      nonNullable: true,
      validators: [Validators.min(0), Validators.max(100)],
    }),
  });
  protected readonly typeForm = new FormGroup({
    taskCategoryId: new FormControl<number | null>(null, Validators.required),
    code: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9_]+$/)],
    }),
    name: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    isCustomerContact: new FormControl(false, { nonNullable: true }),
  });

  constructor() {
    this.reload();
    this.api.call(listTaskCategories).subscribe((c) => this.categories.set(c));
  }

  protected of(subject: Subject): CriterionOut[] {
    return this.criteria().filter((c) => c.subject === subject);
  }

  private reload(): void {
    this.api
      .call(listRatingCriteria, { includeInactive: true })
      .subscribe((c) => this.criteria.set(c));
    this.api
      .call(listTaskTypes, { includeInactive: true })
      .subscribe((t) => this.taskTypes.set(t));
  }

  protected save(
    c: CriterionOut,
    change: { weight?: number; isActive?: boolean },
  ): void {
    this.api
      .call(
        updateRatingCriterion,
        {
          criterionId: c.id,
          body: {
            name: c.name,
            description: c.description,
            sortOrder: c.sortOrder,
            weight: change.weight ?? c.weight,
            isActive: change.isActive ?? c.isActive,
          },
        },
        withRowVersion(c.rowVersion),
      )
      .subscribe((updated) => {
        this.criteria.update((all) =>
          all.map((x) => (x.id === updated.id ? updated : x)),
        );
        this.snack.open(
          'Saved. Ratings follow at the next recalculation.',
          'OK',
          {
            duration: 3000,
          },
        );
      });
  }

  protected addCriterion(): void {
    const v = this.criterionForm.getRawValue();
    this.api
      .call(createRatingCriterion, {
        body: {
          subject: v.subject,
          code: v.code,
          name: v.name,
          weight: v.weight,
        },
      })
      .subscribe(() => {
        this.criterionForm.patchValue({ code: '', name: '' });
        this.reload();
      });
  }

  protected saveType(t: TaskTypeOut, isActive: boolean): void {
    this.api
      .call(
        updateTaskType,
        {
          typeId: t.id,
          body: {
            taskCategoryId: t.taskCategoryId,
            code: t.code,
            name: t.name,
            sortOrder: t.sortOrder,
            isCustomerContact: t.isCustomerContact,
            isActive,
          },
        },
        withRowVersion(t.rowVersion),
      )
      .subscribe(() => this.reload());
  }

  protected addType(): void {
    const v = this.typeForm.getRawValue();
    this.api
      .call(createTaskType, {
        body: {
          taskCategoryId: v.taskCategoryId as number,
          code: v.code,
          name: v.name,
          isCustomerContact: v.isCustomerContact,
        },
      })
      .subscribe(() => {
        this.typeForm.patchValue({ code: '', name: '' });
        this.reload();
      });
  }

  protected recalculate(): void {
    this.api
      .call(recalculateRatings)
      .subscribe(() =>
        this.snack.open('Ratings recalculated', 'OK', { duration: 3000 }),
      );
  }
}
