import { ChangeDetectionStrategy, Component, inject, input } from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { catchError, map, of, startWith, switchMap } from 'rxjs';
import { EmployeesApi } from '@trishul/hr-data-access';

interface DutiesState {
  status: 'none' | 'loading' | 'ready' | 'failed';
  duties: string[];
}

const NO_TITLE: DutiesState = { status: 'none', duties: [] };

/** The work of the chosen job title, on the employee page. HR writes it in Organization Management. */
@Component({
  selector: 'trishul-job-duties',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (state().status !== 'none') {
      <section aria-labelledby="job-duties-title" [attr.aria-busy]="state().status === 'loading'">
        <h3 id="job-duties-title">Work details</h3>
        @switch (state().status) {
          @case ('loading') {
            <p>Loading…</p>
          }
          @case ('failed') {
            <p>The work details could not be loaded.</p>
          }
          @default {
            @if (state().duties.length) {
              <ol>
                @for (duty of state().duties; track $index) {
                  <li>{{ duty }}</li>
                }
              </ol>
            } @else {
              <p>
                No duties written for this job title yet. HR adds them in Organization Management, under Job titles.
              </p>
            }
          }
        }
      </section>
    }
  `,
  styles: `
    section {
      margin-top: 1rem;
    }
    h3 {
      margin: 0 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    ol {
      margin: 0;
      padding-left: 1.25rem;
    }
    li {
      overflow-wrap: anywhere;
    }
    li + li {
      margin-top: 0.25rem;
    }
    p {
      margin: 0;
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
  `,
})
export class JobDutiesPanel {
  readonly designationId = input.required<number | null>();

  private readonly api = inject(EmployeesApi);

  protected readonly state = toSignal(
    toObservable(this.designationId).pipe(
      switchMap((id) =>
        id === null
          ? of(NO_TITLE)
          : this.api.duties(id).pipe(
              map((duties): DutiesState => ({ status: 'ready', duties })),
              startWith<DutiesState>({ status: 'loading', duties: [] }),
              catchError(() => of<DutiesState>({ status: 'failed', duties: [] })),
            ),
      ),
    ),
    { initialValue: NO_TITLE },
  );
}
