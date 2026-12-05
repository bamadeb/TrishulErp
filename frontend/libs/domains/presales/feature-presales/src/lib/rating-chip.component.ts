import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
} from '@angular/core';

const WORDS = { Green: 'Good', Yellow: 'Average', Red: 'Poor' } as const;
const DOTS = { Green: '🟢', Yellow: '🟡', Red: '🔴' } as const;

/** A 1-5 rating with its traffic light: 4-5 green, 3 yellow, 1-2 red. The word is shown too, so colour is never the only cue. */
@Component({
  selector: 'trishul-rating-chip',
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .chip {
      display: inline-flex;
      align-items: center;
      gap: 0.375rem;
      padding: 0.125rem 0.625rem;
      border-radius: 999px;
      font-weight: 600;
      white-space: nowrap;
      background: var(--trishul-neutral-container);
      color: var(--trishul-neutral);
    }
    .Green {
      background: var(--trishul-success-container);
      color: var(--trishul-success);
    }
    .Yellow {
      background: var(--trishul-warn-container);
      color: var(--trishul-warn);
    }
    .Red {
      background: var(--trishul-danger-container);
      color: var(--trishul-danger);
    }
    .word {
      font-weight: 400;
    }
  `,
  template: `
    <span class="chip" [class]="indicator() ?? 'none'" [title]="title()">
      <span aria-hidden="true">{{ dot() }}</span>
      {{ rating() === null ? '—' : rating() + '/5' }}
      <span class="word">{{ word() }}</span>
    </span>
  `,
})
export class RatingChip {
  readonly rating = input<number | null>(null);
  readonly indicator = input<'Green' | 'Yellow' | 'Red' | null>(null);
  /** The exact score behind the rating, shown on hover. */
  readonly score = input<string | null>(null);

  protected readonly dot = computed(() => {
    const i = this.indicator();
    return i ? DOTS[i] : '⚪';
  });
  protected readonly word = computed(() => {
    const i = this.indicator();
    return i ? WORDS[i] : 'Not rated';
  });
  protected readonly title = computed(() =>
    this.score() ? `Score ${this.score()} out of 5` : 'Nothing to rate yet',
  );
}
