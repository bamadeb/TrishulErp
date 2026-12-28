import { inject } from '@angular/core';
import {
  patchState,
  signalStore,
  withHooks,
  withMethods,
  withState,
} from '@ngrx/signals';
import { rxMethod } from '@ngrx/signals/rxjs-interop';
import { EMPTY, catchError, pipe, switchMap, tap } from 'rxjs';
import { AssetApi } from './assets.api';
import { AssetFormOptions, AssetListItem, AssetQuery } from './assets.models';

interface AssetListState {
  query: AssetQuery;
  items: AssetListItem[];
  total: number;
  loading: boolean;
  failed: boolean;
  options: AssetFormOptions | null;
}

const initialState: AssetListState = {
  query: { page: 1, pageSize: 50, sort: 'assetTag' },
  items: [],
  total: 0,
  loading: false,
  failed: false,
  options: null,
};

/** State of the Asset register page. Provide it in the page component. */
export const AssetListStore = signalStore(
  withState(initialState),
  withMethods((store, api = inject(AssetApi)) => {
    const load = rxMethod<AssetQuery>(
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

    const loadOptions = rxMethod<void>(
      pipe(
        switchMap(() =>
          api.options().pipe(
            tap((options) => patchState(store, { options })),
            // The filters stay empty; the list itself still works.
            catchError(() => EMPTY),
          ),
        ),
      ),
    );

    return {
      /** Filter changes go back to page 1. */
      updateQuery(change: Partial<AssetQuery>): void {
        const resetPage = !('page' in change);
        patchState(store, {
          query: {
            ...store.query(),
            ...change,
            ...(resetPage ? { page: 1 } : {}),
          },
        });
        load(store.query());
      },
      reload(): void {
        load(store.query());
      },
      loadOptions,
    };
  }),
  withHooks({
    onInit: (store) => {
      store.loadOptions();
      store.reload();
    },
  }),
);
