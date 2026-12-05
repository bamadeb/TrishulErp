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
  floor: string;
  target: string;
  active: boolean;
}

const SECTIONS: { key: PerformanceRuleOut['section']; title: string }[] = [
  { key: 'LEAD', title: 'Lead generation and follow-up' },
  { key: 'DEAL', title: 'Opportunity and deal conversion' },
  { key: 'OVERALL', title: 'Overall rating: how much each section counts' },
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
    .how {
      margin: 0 0 1rem;
      color: var(--mat-sys-on-surface-variant);
    }
  `,
  template: `
    <div class="card">
      <h2>Rating rules</h2>
      <p class="how">
        Each measure scores 1 star at the first value (or worse) and 5 stars at
        the second (or better), in a straight line between. Counts are per
        person per month. A section's score is the weighted average of its
        measures; 4-5 stars is green, 3 yellow, 1-2 red. A measure with no data
        yet is left out.
        @if (!canEdit()) {
          Changing the rules needs the rating permission.
        }
      </p>
      @for (s of sections; track s.key) {
        <h3>{{ s.title }}</h3>
        <div class="table-scroll">
          <table class="plain">
            <thead>
              <tr>
                <th>Measure</th>
                @if (s.key !== 'OVERALL') {
                  <th class="num">Scores 1 star at</th>
                  <th class="num">Scores 5 stars at</th>
                }
                <th class="num">Weight</th>
                <th>Counts</th>
                @if (canEdit()) {
                  <th></th>
                }
              </tr>
            </thead>
            <tbody>
              @for (r of inSection(s.key); track r.id) {
                @let d = draft(r);
                <tr>
                  <td>
                    {{ r.name }}
                    <div class="muted">{{ r.description }}</div>
                  </td>
                  @if (s.key !== 'OVERALL') {
                    <td class="num">
                      @if (canEdit()) {
                        <input
                          class="small"
                          type="number"
                          [attr.aria-label]="r.name + ' scores 1 star at'"
                          [value]="d.floor"
                          (input)="
                            edit(r, { floor: $any($event.target).value })
                          "
                        />
                      } @else {
                        {{ r.floorValue }}
                      }
                    </td>
                    <td class="num">
                      @if (canEdit()) {
                        <input
                          class="small"
                          type="number"
                          [attr.aria-label]="r.name + ' scores 5 stars at'"
                          [value]="d.target"
                          (input)="
                            edit(r, { target: $any($event.target).value })
                          "
                        />
                      } @else {
                        {{ r.targetValue }}
                      }
                    </td>
                  }
                  <td class="num">
                    @if (canEdit()) {
                      <input
                        class="small"
                        type="number"
                        [attr.aria-label]="r.name + ' weight'"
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
  protected readonly sections = SECTIONS;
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

  protected inSection(section: PerformanceRuleOut['section']) {
    return this.rules().filter((r) => r.section === section);
  }

  protected draft(r: PerformanceRuleOut): Draft {
    return (
      this.drafts()[r.id] ?? {
        weight: r.weight,
        floor: r.floorValue ?? '',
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
    const number = (v: string) => (v === '' ? null : Number(v));
    this.api
      .call(
        updatePerformanceRule,
        {
          ruleId: r.id,
          body: {
            weight: Number(d.weight),
            floorValue: number(d.floor),
            targetValue: number(d.target),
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
