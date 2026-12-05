import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import {
  ApiClient,
  SopItemOut,
  SopStageOut,
  createSopItem,
  createSopStage,
  listSopStages,
  updateSopItem,
  updateSopStage,
  withRowVersion,
} from '@trishul/core-api';
import {
  NO_PRESALES_OPTIONS,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { PageHeader } from '@trishul/shared-ui';

/** The sales SOP: ordered stages and the tasks a deal must complete in each. A brand may have its own; others use the default. */
@Component({
  selector: 'trishul-sop-page',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    MatSelect,
    MatOption,
    MatSlideToggle,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <trishul-page-header
      title="Sales SOP"
      subtitle="The stages a deal goes through and the tasks required before it moves on"
    />
    <div class="card">
      <h2>{{ editingStage() ? 'Change stage' : 'Add a stage' }}</h2>
      <form [formGroup]="stageForm" class="form-grid" (ngSubmit)="saveStage()">
        <mat-form-field appearance="outline">
          <mat-label>For</mat-label>
          <mat-select formControlName="principalId">
            <mat-option [value]="null"
              >Default (every brand without its own SOP)</mat-option
            >
            @for (b of options().brands; track b.id) {
              <mat-option [value]="b.id">{{ b.name }} only</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Position</mat-label>
          <input
            matInput
            type="number"
            min="1"
            max="99"
            formControlName="sequence"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Code</mat-label>
          <input matInput formControlName="code" maxlength="20" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Name</mat-label>
          <input matInput formControlName="name" maxlength="80" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Days allowed</mat-label>
          <input
            matInput
            type="number"
            min="0"
            max="365"
            formControlName="expectedDays"
          />
          <mat-hint>Deals older than this in the stage show as late</mat-hint>
        </mat-form-field>
        <mat-slide-toggle formControlName="isActive">In use</mat-slide-toggle>
        <div class="form-actions">
          @if (editingStage()) {
            <button mat-button type="button" (click)="resetStage()">
              Cancel
            </button>
          }
          <button mat-flat-button type="submit" [disabled]="stageForm.invalid">
            {{ editingStage() ? 'Save stage' : 'Add stage' }}
          </button>
        </div>
      </form>
    </div>

    @if (editingItem() || addingTo(); as target) {
      <div class="card">
        <h2>
          {{
            editingItem()
              ? 'Change task'
              : 'Add a task to ' + stageName(addingTo())
          }}
        </h2>
        <form [formGroup]="itemForm" class="form-grid" (ngSubmit)="saveItem()">
          <mat-form-field appearance="outline">
            <mat-label>Position</mat-label>
            <input
              matInput
              type="number"
              min="1"
              max="99"
              formControlName="sequence"
            />
          </mat-form-field>
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Task</mat-label>
            <input matInput formControlName="itemText" maxlength="300" />
          </mat-form-field>
          <mat-slide-toggle formControlName="isMandatory"
            >Required to move on</mat-slide-toggle
          >
          <mat-slide-toggle formControlName="requiresAttachment"
            >Needs a document</mat-slide-toggle
          >
          <mat-slide-toggle formControlName="isActive">In use</mat-slide-toggle>
          <div class="form-actions">
            <button mat-button type="button" (click)="resetItem()">
              Cancel
            </button>
            <button mat-flat-button type="submit" [disabled]="itemForm.invalid">
              Save task
            </button>
          </div>
        </form>
      </div>
    }

    @for (group of groups(); track group.key) {
      <div class="card">
        <h2>{{ group.title }}</h2>
        @for (s of group.stages; track s.id) {
          <table class="plain" style="margin-bottom: 1rem">
            <thead>
              <tr>
                <th colspan="3">
                  {{ s.sequence }}. {{ s.name }}
                  <span class="muted">
                    ({{ s.code
                    }}{{
                      s.expectedDays !== null
                        ? ', ' + s.expectedDays + ' days'
                        : ''
                    }}{{ s.isActive ? '' : ', not in use' }})
                  </span>
                </th>
                <th class="actions">
                  <button mat-button (click)="editStage(s)">Edit stage</button>
                  <button mat-button (click)="addItem(s)">Add task</button>
                </th>
              </tr>
            </thead>
            <tbody>
              @for (i of s.items; track i.id) {
                <tr>
                  <td class="num">{{ i.sequence }}</td>
                  <td>
                    {{ i.itemText }}{{ i.isActive ? '' : ' (not in use)' }}
                  </td>
                  <td class="muted">
                    {{ i.isMandatory ? 'Required' : 'Optional'
                    }}{{ i.requiresAttachment ? ' · document' : '' }}
                  </td>
                  <td class="actions">
                    <button mat-button (click)="editItem(s, i)">Edit</button>
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="4" class="empty">No tasks.</td>
                </tr>
              }
            </tbody>
          </table>
        }
      </div>
    }
  `,
})
export class SopPage {
  private readonly api = inject(ApiClient);
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly stages = signal<SopStageOut[]>([]);
  protected readonly editingStage = signal<SopStageOut | null>(null);
  protected readonly addingTo = signal<SopStageOut | null>(null);
  protected readonly editingItem = signal<SopItemOut | null>(null);
  protected readonly groups = computed(() => {
    const map = new Map<
      string,
      { key: string; title: string; stages: SopStageOut[] }
    >();
    for (const s of this.stages()) {
      const key = String(s.principalId ?? 'default');
      const title = s.principalName
        ? `${s.principalName} SOP`
        : 'Default SOP (every brand without its own)';
      const group = map.get(key);
      if (group) group.stages.push(s);
      else map.set(key, { key, title, stages: [s] });
    }
    return [...map.values()];
  });

  protected readonly stageForm = new FormGroup({
    principalId: new FormControl<number | null>(null),
    sequence: new FormControl(1, {
      nonNullable: true,
      validators: [Validators.required, Validators.min(1)],
    }),
    code: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9_]+$/)],
    }),
    name: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    expectedDays: new FormControl<number | null>(null, [
      Validators.min(0),
      Validators.max(365),
    ]),
    isActive: new FormControl(true, { nonNullable: true }),
  });
  protected readonly itemForm = new FormGroup({
    sequence: new FormControl(1, {
      nonNullable: true,
      validators: [Validators.required, Validators.min(1)],
    }),
    itemText: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    isMandatory: new FormControl(true, { nonNullable: true }),
    requiresAttachment: new FormControl(false, { nonNullable: true }),
    isActive: new FormControl(true, { nonNullable: true }),
  });

  constructor() {
    this.load();
  }

  private load(): void {
    this.api
      .call(listSopStages, { includeInactive: true })
      .subscribe((s) => this.stages.set(s));
  }

  protected stageName(stage: SopStageOut | null): string {
    return stage ? stage.name : '';
  }

  // ------------------------------------------------------------ stages
  protected editStage(s: SopStageOut): void {
    this.editingStage.set(s);
    this.stageForm.setValue({
      principalId: s.principalId,
      sequence: s.sequence,
      code: s.code,
      name: s.name,
      expectedDays: s.expectedDays,
      isActive: s.isActive,
    });
  }

  protected resetStage(): void {
    this.editingStage.set(null);
    this.stageForm.reset({
      principalId: null,
      sequence: 1,
      code: '',
      name: '',
      expectedDays: null,
      isActive: true,
    });
  }

  protected saveStage(): void {
    const v = this.stageForm.getRawValue();
    const body = { ...v, isMandatory: true };
    const editing = this.editingStage();
    const request = editing
      ? this.api.call(
          updateSopStage,
          { stageId: editing.id, body },
          withRowVersion(editing.rowVersion),
        )
      : this.api.call(createSopStage, { body });
    request.subscribe(() => {
      this.resetStage();
      this.load();
    });
  }

  // ------------------------------------------------------------ tasks
  protected addItem(stage: SopStageOut): void {
    this.editingItem.set(null);
    this.addingTo.set(stage);
    this.itemForm.reset({
      sequence: stage.items.length + 1,
      itemText: '',
      isMandatory: true,
      requiresAttachment: false,
      isActive: true,
    });
  }

  protected editItem(stage: SopStageOut, item: SopItemOut): void {
    this.addingTo.set(stage);
    this.editingItem.set(item);
    this.itemForm.setValue({
      sequence: item.sequence,
      itemText: item.itemText,
      isMandatory: item.isMandatory,
      requiresAttachment: item.requiresAttachment,
      isActive: item.isActive,
    });
  }

  protected resetItem(): void {
    this.editingItem.set(null);
    this.addingTo.set(null);
  }

  protected saveItem(): void {
    const stage = this.addingTo();
    if (!stage) return;
    const body = { ...this.itemForm.getRawValue(), sopStageId: stage.id };
    const editing = this.editingItem();
    const request = editing
      ? this.api.call(
          updateSopItem,
          { itemId: editing.id, body },
          withRowVersion(editing.rowVersion),
        )
      : this.api.call(createSopItem, { body });
    request.subscribe(() => {
      this.resetItem();
      this.load();
    });
  }
}
