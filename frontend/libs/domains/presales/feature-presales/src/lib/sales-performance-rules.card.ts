import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  output,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  PerformanceRuleOut,
  listPerformanceRules,
  updatePerformanceRule,
  withRowVersion,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PRE_RATING_MANAGE } from '@trishul/presales-data-access';

interface Draft {
  weight: string;
  target: string;
  active: boolean;
}

const GROUPS: { key: PerformanceRuleOut['group']; title: string }[] = [
  { key: 'ACTIVITY', title: 'Activity' },
  { key: 'QUALITY', title: 'Quality' },
  { key: 'RESULTS', title: 'Results' },
];

/** The business rules the ratings are worked out from. Anyone may read them; the rating managers change them. */
@Component({
  selector: 'trishul-sales-performance-rules',
  imports: [MatButton, MatCheckbox],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    input.small {
      width: 5.5rem;
      text-align: right;
      padding: 0.25rem 0.375rem;
      font: inherit;
    }
    .warn {
      margin: 0 0 1rem;
      color: var(--trishul-warn);
    }
    .how {
      margin: 0 0 1rem;
      color: var(--mat-sys-on-surface-variant);
    }
  `,
  template: `
    <div class="card">
      <h2>Rating rules</h2>
      <p class="how">
        Each measure is worth points, 100 in all. It earns its points times
        (actual ÷ target), at most all of them; the score is the points earned.
        Counts are per person per month. 85 and over is Excellent, 70 Good, 50
        Average, below that Needs improvement. A measure with too little data
        yet is left out and the score is scaled over the others.
        @if (!canEdit()) {
          Changing the rules needs the rating permission.
        }
      </p>
      @if (total() !== 100) {
        <p class="warn" role="alert">
          The measures in use are worth {{ total() }} points, not 100. The score
          still works, with each measure counted as its share of the total, but
          100 is easier to read.
        </p>
      }
      @for (g of groups; track g.key) {
        <h3>{{ g.title }}</h3>
        <div class="table-scroll">
          <table class="plain">
            <thead>
              <tr>
                <th>Measure</th>
                <th class="num">Target (all points)</th>
                <th class="num">Points</th>
                <th>Counts</th>
                @if (canEdit()) {
                  <th></th>
                }
              </tr>
            </thead>
            <tbody>
              @for (r of inGroup(g.key); track r.id) {
                @let d = draft(r);
                <tr>
                  <td>
                    {{ r.name }}
                    <div class="muted">{{ r.description }}</div>
                  </td>
                  <td class="num">
                    @if (canEdit()) {
                      <input
                        class="small"
                        type="number"
                        [attr.aria-label]="r.name + ' target'"
                        [value]="d.target"
                        (input)="edit(r, { target: $any($event.target).value })"
                      />
                    } @else {
                      {{ r.targetValue }}
                    }
                  </td>
                  <td class="num">
                    @if (canEdit()) {
                      <input
                        class="small"
                        type="number"
                        [attr.aria-label]="r.name + ' points'"
                        [value]="d.weight"
                        (input)="edit(r, { weight: $any($event.target).value })"
                      />
                    } @else {
                      {{ r.weight }}
                    }
                  </td>
                  <td>
                    <mat-checkbox
                      [checked]="d.active"
                      [disabled]="!canEdit()"
                      (change)="edit(r, { active: $event.checked })"
                    >
                      In use
                    </mat-checkbox>
                  </td>
                  @if (canEdit()) {
                    <td>
                      <button
                        mat-stroked-button
                        [disabled]="!dirty(r)"
                        (click)="save(r)"
                      >
                        Save
                      </button>
                    </td>
                  }
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </div>
  `,
})
export class SalesPerformanceRules {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  private readonly snack = inject(MatSnackBar);

  readonly saved = output<void>();
  protected readonly groups = GROUPS;
  protected readonly rules = signal<PerformanceRuleOut[]>([]);
  private readonly drafts = signal<Record<number, Draft>>({});
  protected readonly canEdit = computed(() =>
    this.auth.hasAnyPermission([PRE_RATING_MANAGE]),
  );

  constructor() {
    this.api
      .call(listPerformanceRules, { includeInactive: true })
      .subscribe((r) => this.rules.set(r));
  }

  protected inGroup(group: PerformanceRuleOut['group']) {
    return this.rules().filter((r) => r.group === group);
  }

  /** The points of the measures in use, as saved. */
  protected readonly total = computed(() =>
    this.rules()
      .filter((r) => r.isActive)
      .reduce((sum, r) => sum + Number(r.weight), 0),
  );

  protected draft(r: PerformanceRuleOut): Draft {
    return (
      this.drafts()[r.id] ?? {
        weight: r.weight,
        target: r.targetValue ?? '',
        active: r.isActive,
      }
    );
  }

  protected dirty(r: PerformanceRuleOut): boolean {
    return r.id in this.drafts();
  }

  protected edit(r: PerformanceRuleOut, change: Partial<Draft>): void {
    this.drafts.update((all) => ({
      ...all,
      [r.id]: { ...this.draft(r), ...change },
    }));
  }

  protected save(r: PerformanceRuleOut): void {
    const d = this.draft(r);
    this.api
      .call(
        updatePerformanceRule,
        {
          ruleId: r.id,
          body: {
            weight: Number(d.weight),
            targetValue: Number(d.target),
            isActive: d.active,
          },
        },
        withRowVersion(r.rowVersion),
      )
      .subscribe((updated) => {
        this.rules.update((all) =>
          all.map((x) => (x.id === updated.id ? updated : x)),
        );
        this.drafts.update((all) =>
          Object.fromEntries(
            Object.entries(all).filter(([id]) => Number(id) !== r.id),
          ),
        );
        this.snack.open(
          'Rule saved. The ratings above are recalculated.',
          'OK',
          {
            duration: 3000,
          },
        );
        this.saved.emit();
      });
  }
}
