import { inject } from '@angular/core';
import { patchState, signalStore, withMethods, withState } from '@ngrx/signals';
import { rxMethod } from '@ngrx/signals/rxjs-interop';
import { EMPTY, catchError, pipe, switchMap, tap } from 'rxjs';
import { ScheduleApi } from './schedule.api';
import {
  PlannedServiceCounts,
  PlannedServiceItem,
  ScheduleQuery,
} from './schedule.models';

interface ScheduleListState {
  query: ScheduleQuery;
  items: PlannedServiceItem[];
  total: number;
  loading: boolean;
  failed: boolean;
  /** The count tiles; null until loaded. */
  counts: PlannedServiceCounts | null;
}

const initialState: ScheduleListState = {
  query: { page: 1, pageSize: 20, status: 'open' },
  items: [],
  total: 0,
  loading: false,
  failed: false,
  counts: null,
};

/** State of the service schedule page. Provide it in the page component; the page calls reload() to start. */
export const ScheduleListStore = signalStore(
  withState(initialState),
  withMethods((store, api = inject(ScheduleApi)) => {
    const load = rxMethod<ScheduleQuery>(
      pipe(
        tap(() => patchState(store, { loading: true, failed: false })),
        switchMap((query) =>
          api.list(query).pipe(
            tap((page) =>
              patchState(store, {
                items: page.items,
                total: page.total,
                loading: false,
              }),
            ),
            catchError(() => {
              patchState(store, { loading: false, failed: true });
              return EMPTY;
            }),
          ),
        ),
      ),
    );

    const loadCounts = rxMethod<ScheduleQuery>(
      pipe(
        switchMap((query) =>
          // The "No engineer" tile counts whatever engineer is chosen, so it can be used to choose it.
          api
            .counts({ ...query, engineerId: query.engineerId || undefined })
            .pipe(
              tap((counts) => patchState(store, { counts })),
              catchError(() => EMPTY),
            ),
        ),
      ),
    );

    return {
      /** Sets filters without loading; reload() follows. */
      setQuery(change: Partial<ScheduleQuery>): void {
        patchState(store, { query: { ...store.query(), ...change, page: 1 } });
      },
      /** Filter changes go back to page 1. */
      updateQuery(change: Partial<ScheduleQuery>): void {
        const resetPage = !('page' in change);
        const countsChange = Object.keys(change).some(
          (key) => !['page', 'pageSize', 'sort', 'status'].includes(key),
        );
        patchState(store, {
          query: {
            ...store.query(),
            ...change,
            ...(resetPage ? { page: 1 } : {}),
          },
        });
        load(store.query());
        if (countsChange) loadCounts(store.query());
      },
      reload(): void {
        load(store.query());
        loadCounts(store.query());
      },
    };
  }),
);
