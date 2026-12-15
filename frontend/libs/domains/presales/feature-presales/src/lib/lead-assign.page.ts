import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import {
  takeUntilDestroyed,
  toObservable,
  toSignal,
} from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatFormField, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import {
  Subject,
  catchError,
  concatMap,
  debounceTime,
  distinctUntilChanged,
  finalize,
  from,
  map,
  of,
  switchMap,
  tap,
  toArray,
} from 'rxjs';
import {
  ApiClient,
  LeadListItem,
  LeadWorkloadItem,
  PageLeadListItem,
  assignLead,
  listLeadAssignmentWorkload,
  listLeads,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';

const NO_LEADS: PageLeadListItem = {
  items: [],
  total: 0,
  page: 1,
  pageSize: 20,
};

/**
 * Lead assigning board, like the service call board: open leads nobody has on the left, the salespeople and how busy
 * each one is on the right. Tick one or more leads, pick a salesperson, assign; the board then moves to what is left.
 */
@Component({
  selector: 'trishul-lead-assign-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatPrefix,
    MatIcon,
    MatInput,
    MatPaginator,
    MatProgressBar,
    MatSlideToggle,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './lead-assign.page.html',
  styleUrl: './lead-assign.page.scss',
})
export class LeadAssignPage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  private readonly snackBar = inject(MatSnackBar);

  protected readonly query = signal({ page: 1, pageSize: 20, search: '' });
  /** Leads ticked on the left, kept by id with the row (for its branch and number). */
  protected readonly ticked = signal<Map<number, LeadListItem>>(new Map());
  protected readonly salespersonId = signal<number | null>(null);
  /** Only salespeople of the branch the ticked leads are in (when they are all in one). */
  protected readonly sameBranch = signal(true);
  protected readonly filter = signal('');
  protected readonly saving = signal(false);
  protected readonly loadingLeads = signal(false);
  protected readonly loadingPeople = signal(false);

  private readonly refresh = signal(0);
  private readonly search$ = new Subject<string>();

  private readonly leadsRequest = computed(() => ({
    query: this.query(),
    refresh: this.refresh(),
    branchId: this.auth.branchId(),
    principalId: this.auth.principalId(),
  }));
  private readonly peopleRequest = computed(() => ({
    refresh: this.refresh(),
    branchId: this.auth.branchId(),
  }));

  protected readonly leadsPage = toSignal(
    toObservable(this.leadsRequest).pipe(
      tap(() => this.loadingLeads.set(true)),
      switchMap(({ query }) =>
        this.api
          .call(listLeads, {
            unassigned: true,
            status: ['New', 'Contacted', 'Qualified'],
            search: query.search || undefined,
            page: query.page,
            pageSize: query.pageSize,
            sort: 'createdAt',
          })
          .pipe(catchError(() => of(NO_LEADS))),
      ),
      tap(() => this.loadingLeads.set(false)),
    ),
    { initialValue: NO_LEADS },
  );

  protected readonly people = toSignal(
    toObservable(this.peopleRequest).pipe(
      tap(() => this.loadingPeople.set(true)),
      switchMap(() =>
        this.api
          .call(listLeadAssignmentWorkload, {})
          .pipe(catchError(() => of<LeadWorkloadItem[]>([]))),
      ),
      tap(() => this.loadingPeople.set(false)),
    ),
    { initialValue: [] as LeadWorkloadItem[] },
  );

  protected readonly tickedLeads = computed(() => [...this.ticked().values()]);

  /** The one branch all ticked leads are in, or null when none is ticked or they are spread over branches. */
  protected readonly leadBranch = computed(() => {
    const branches = new Set(this.tickedLeads().map((l) => l.branchName));
    return branches.size === 1 ? [...branches][0] : null;
  });

  protected readonly shownPeople = computed(() => {
    const term = this.filter().trim().toLowerCase();
    const branch = this.sameBranch() ? this.leadBranch() : null;
    return this.people().filter(
      (p) =>
        p.name.toLowerCase().includes(term) &&
        (!branch || p.branchName === branch),
    );
  });

  protected readonly salesperson = computed(
    () =>
      this.people().find((p) => p.employeeId === this.salespersonId()) ?? null,
  );

  protected readonly allOnPageTicked = computed(() => {
    const items = this.leadsPage().items;
    return items.length > 0 && items.every((l) => this.ticked().has(l.id));
  });

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) =>
        this.query.update((q) => ({ ...q, search, page: 1 })),
      );
  }

  protected onSearch(value: string): void {
    this.search$.next(value.trim());
  }

  protected onPage(event: PageEvent): void {
    this.query.update((q) => ({
      ...q,
      page: event.pageIndex + 1,
      pageSize: event.pageSize,
    }));
  }

  protected isTicked(lead: LeadListItem): boolean {
    return this.ticked().has(lead.id);
  }

  protected toggleLead(lead: LeadListItem): void {
    this.ticked.update((current) => {
      const next = new Map(current);
      if (next.has(lead.id)) next.delete(lead.id);
      else next.set(lead.id, lead);
      return next;
    });
  }

  /** A click on the row itself picks just that lead; the tick box adds it to the others. */
  protected selectOnly(lead: LeadListItem): void {
    this.ticked.set(new Map([[lead.id, lead]]));
  }

  protected toggleAllOnPage(): void {
    const items = this.leadsPage().items;
    const all = this.allOnPageTicked();
    this.ticked.update((current) => {
      const next = new Map(current);
      for (const lead of items) {
        if (all) next.delete(lead.id);
        else next.set(lead.id, lead);
      }
      return next;
    });
  }

  protected clearTicks(): void {
    this.ticked.set(new Map());
  }

  protected pick(person: LeadWorkloadItem): void {
    this.salespersonId.set(
      this.salespersonId() === person.employeeId ? null : person.employeeId,
    );
  }

  protected assign(): void {
    const person = this.salesperson();
    const leads = this.tickedLeads();
    if (!person || !leads.length) return;
    this.saving.set(true);
    from(leads)
      .pipe(
        // One at a time, so a refused lead (taken meanwhile, closed) doesn't stop the rest.
        concatMap((lead) =>
          this.api
            .call(assignLead, {
              leadId: lead.id,
              body: { employeeId: person.employeeId },
            })
            .pipe(
              map(() => lead),
              catchError(() => of(null)),
            ),
        ),
        toArray(),
        finalize(() => this.saving.set(false)),
      )
      .subscribe((results) => {
        const done = results.filter((l): l is LeadListItem => l !== null);
        this.ticked.set(new Map());
        this.refresh.update((n) => n + 1);
        if (!done.length) return; // the error itself is already shown
        const what =
          done.length === 1 ? done[0].leadNo : `${done.length} leads`;
        const failed = leads.length - done.length;
        this.snackBar.open(
          `${what} assigned to ${person.name}` +
            (failed ? ` · ${failed} could not be assigned` : ''),
          'OK',
          { duration: 5000 },
        );
      });
  }
}
