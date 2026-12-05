import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  CriterionScore,
  RatingDetail,
  assessRating,
  clearRatingOverride,
  getRating,
  overrideRating,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  PRE_LEAD_MANAGE,
  PRE_OPPORTUNITY_MANAGE,
  PRE_RATING_MANAGE,
} from '@trishul/presales-data-access';
import { Observable } from 'rxjs';

/** Five stars as text: filled for the rating, outlined for the rest. */
export function starsText(stars: number | null | undefined): string {
  if (!stars) return '—';
  return '★'.repeat(stars) + '☆'.repeat(5 - stars);
}

/** The star rating of a lead or a deal: how it was worked out, a manual assessment, a manager's override and the history. */
@Component({
  selector: 'trishul-rating-card',
  imports: [DatePipe, MatButton],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .stars {
      font-size: 1.5rem;
      letter-spacing: 0.1rem;
      color: var(--trishul-warn);
    }
    .score-input {
      width: 4rem;
    }
    .row-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      align-items: center;
      margin-top: 0.75rem;
    }
  `,
  template: `
    @if (rating(); as r) {
      <h2>
        {{ subject() === 'Lead' ? 'Lead rating' : 'Deal rating' }}
        <span class="stars" [attr.aria-label]="r.stars + ' of 5 stars'">{{
          stars(r.stars)
        }}</span>
        <span class="muted"> · {{ sourceText(r) }}</span>
      </h2>
      <table class="plain">
        <thead>
          <tr>
            <th>What is looked at</th>
            <th class="num">Weight</th>
            <th class="num">From the records</th>
            <th class="num">Assessed</th>
            <th class="num">Used</th>
          </tr>
        </thead>
        <tbody>
          @for (c of r.criteria; track c.criterionId) {
            <tr>
              <td>
                {{ c.name }}
                @if (c.description) {
                  <div class="muted">{{ c.description }}</div>
                }
              </td>
              <td class="num">{{ c.weight }}</td>
              <td class="num">{{ c.dataScore ?? '—' }}</td>
              <td class="num">
                @if (editing()) {
                  <input
                    class="score-input"
                    type="number"
                    min="1"
                    max="5"
                    [attr.aria-label]="'Score for ' + c.name"
                    [value]="draft()[c.criterionId] ?? ''"
                    (input)="setDraft(c, $any($event.target).value)"
                  />
                } @else {
                  {{ c.manualScore ?? '—' }}
                }
              </td>
              <td class="num">{{ c.usedScore ?? '—' }}</td>
            </tr>
          }
        </tbody>
      </table>
      <p class="muted">
        Scores run from 1 (very low) to 5 (very high). What someone assesses by
        hand is used instead of what the records say.
        {{ r.criteriaUsed }} of {{ r.criteriaTotal }} points have a score.
      </p>
      @if (r.manualStars) {
        <p>
          A manager set this to {{ stars(r.manualStars) }} because:
          {{ r.manualReason }}. The calculated rating is
          {{ stars(r.calculatedStars) }}.
        </p>
      }
      <div class="row-actions">
        @if (canAssess()) {
          @if (editing()) {
            <button mat-flat-button (click)="saveAssessment()">
              Save assessment
            </button>
            <button mat-button (click)="editing.set(false)">Cancel</button>
          } @else {
            <button mat-stroked-button (click)="startEditing()">Assess</button>
          }
        }
        @if (canOverride()) {
          @if (overriding()) {
            <label>
              Stars
              <input
                class="score-input"
                type="number"
                min="1"
                max="5"
                aria-label="Stars"
                [value]="overrideStars()"
                (input)="overrideStars.set(+$any($event.target).value)"
              />
            </label>
            <input
              type="text"
              aria-label="Reason"
              placeholder="Why?"
              maxlength="300"
              [value]="overrideReason()"
              (input)="overrideReason.set($any($event.target).value)"
            />
            <button
              mat-flat-button
              [disabled]="!overrideValid()"
              (click)="saveOverride()"
            >
              Set rating
            </button>
            <button mat-button (click)="overriding.set(false)">Cancel</button>
          } @else {
            <button mat-button (click)="startOverride(r)">
              Set the rating myself
            </button>
            @if (r.manualStars) {
              <button mat-button (click)="clearOverride()">
                Go back to the calculated rating
              </button>
            }
          }
        }
      </div>
      @if (r.history.length) {
        <h3>How the rating changed</h3>
        <table class="plain">
          <tbody>
            @for (h of r.history; track h.changedAt) {
              <tr>
                <td class="nowrap">
                  {{ h.changedAt | date: 'dd MMM, HH:mm' }}
                </td>
                <td>{{ stars(h.oldStars) }} → {{ stars(h.newStars) }}</td>
                <td>
                  {{ h.source }}{{ h.changedBy ? ' · ' + h.changedBy : '' }}
                  @if (h.reason) {
                    <div class="muted">{{ h.reason }}</div>
                  }
                </td>
              </tr>
            }
          </tbody>
        </table>
      }
    }
  `,
})
export class RatingCard {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  private readonly snack = inject(MatSnackBar);

  readonly subject = input.required<'Lead' | 'Opportunity'>();
  /** The word the API uses in the URL for this subject. */
  private readonly segment = computed(() =>
    this.subject() === 'Lead' ? 'leads' : 'opportunities',
  );
  readonly entityId = input.required<number>();

  protected readonly stars = starsText;
  protected readonly rating = signal<RatingDetail | null>(null);
  protected readonly editing = signal(false);
  protected readonly draft = signal<Record<number, number | null>>({});
  protected readonly overriding = signal(false);
  protected readonly overrideStars = signal(3);
  protected readonly overrideReason = signal('');

  protected readonly canAssess = computed(() =>
    this.auth.hasPermission(
      this.subject() === 'Lead' ? PRE_LEAD_MANAGE : PRE_OPPORTUNITY_MANAGE,
    ),
  );
  protected readonly canOverride = computed(() =>
    this.auth.hasPermission(PRE_RATING_MANAGE),
  );
  protected readonly overrideValid = computed(
    () =>
      this.overrideStars() >= 1 &&
      this.overrideStars() <= 5 &&
      this.overrideReason().trim().length >= 3,
  );

  constructor() {
    effect(() => {
      this.api
        .call(getRating, {
          subject: this.segment(),
          entityId: this.entityId(),
        })
        .subscribe((r) => this.rating.set(r));
    });
  }

  protected sourceText(r: RatingDetail): string {
    if (r.source === 'Manual') return 'set by a manager';
    if (r.source === 'Calculated') return 'worked out from the criteria';
    return 'not enough information to rate yet';
  }

  protected startEditing(): void {
    const draft: Record<number, number | null> = {};
    for (const c of this.rating()?.criteria ?? []) {
      draft[c.criterionId] = c.manualScore;
    }
    this.draft.set(draft);
    this.editing.set(true);
  }

  protected setDraft(c: CriterionScore, raw: string): void {
    const n = raw === '' ? null : Math.min(5, Math.max(1, Math.round(+raw)));
    this.draft.update((d) => ({ ...d, [c.criterionId]: n }));
  }

  protected saveAssessment(): void {
    const before = this.rating();
    const answers = (before?.criteria ?? [])
      .filter(
        (c) =>
          (this.draft()[c.criterionId] ?? null) !== (c.manualScore ?? null),
      )
      .map((c) => ({
        criterionId: c.criterionId,
        score: this.draft()[c.criterionId] ?? null,
      }));
    if (!answers.length) {
      this.editing.set(false);
      return;
    }
    this.apply(
      this.api.call(assessRating, {
        subject: this.segment(),
        entityId: this.entityId(),
        body: { answers },
      }),
      'Assessment saved',
      () => this.editing.set(false),
    );
  }

  protected startOverride(r: RatingDetail): void {
    this.overrideStars.set(r.stars ?? 3);
    this.overrideReason.set('');
    this.overriding.set(true);
  }

  protected saveOverride(): void {
    this.apply(
      this.api.call(overrideRating, {
        subject: this.segment(),
        entityId: this.entityId(),
        body: {
          stars: this.overrideStars(),
          reason: this.overrideReason().trim(),
        },
      }),
      'Rating set',
      () => this.overriding.set(false),
    );
  }

  protected clearOverride(): void {
    this.apply(
      this.api.call(clearRatingOverride, {
        subject: this.segment(),
        entityId: this.entityId(),
      }),
      'Back to the calculated rating',
    );
  }

  private apply(
    request: Observable<RatingDetail>,
    message: string,
    done?: () => void,
  ): void {
    request.subscribe((r) => {
      this.rating.set(r);
      done?.();
      this.snack.open(message, 'OK', { duration: 3000 });
    });
  }
}
