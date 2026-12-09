import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
} from '@angular/core';

type Band = 'Excellent' | 'Good' | 'Average' | 'Needs improvement';

const DOTS: Record<Band, string> = {
  Excellent: '🟢',
  Good: '🔵',
  Average: '🟡',
  'Needs improvement': '🔴',
};

/** A score out of 100 with its band: 85+ Excellent, 70+ Good, 50+ Average, else Needs improvement. The word is shown too, so colour is never the only cue. */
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
    .Excellent {
      background: var(--trishul-success-container);
      color: var(--trishul-success);
    }
    .Good {
      background: var(--mat-sys-primary-container);
      color: var(--mat-sys-on-primary-container);
    }
    .Average {
      background: var(--trishul-warn-container);
      color: var(--trishul-warn);
    }
    .Needs-improvement {
      background: var(--trishul-danger-container);
      color: var(--trishul-danger);
    }
    .word {
      font-weight: 400;
    }
  `,
  template: `
    <span class="chip" [class]="cssClass()" [title]="title()">
      <span aria-hidden="true">{{ dot() }}</span>
      {{ score() === null ? '—' : score() + ' / 100' }}
      <span class="word">{{ band() ?? 'Not rated' }}</span>
    </span>
  `,
})
export class RatingChip {
  /** The score, 0 to 100, or null when there is nothing to rate. */
  readonly score = input<string | null>(null);
  readonly band = input<Band | null>(null);

  protected readonly dot = computed(() => {
    const b = this.band();
    return b ? DOTS[b] : '⚪';
  });
  protected readonly cssClass = computed(
    () => 'chip ' + (this.band() ?? 'none').replace(' ', '-'),
  );
  protected readonly title = computed(() =>
    this.score() ? `Score ${this.score()} out of 100` : 'Nothing to rate yet',
  );
}
