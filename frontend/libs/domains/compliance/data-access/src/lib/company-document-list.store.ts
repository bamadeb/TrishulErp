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
import { CompanyDocumentApi } from './company-documents.api';
import {
  CompanyDocumentFormOptions,
  CompanyDocumentListItem,
  CompanyDocumentQuery,
} from './company-documents.models';

interface CompanyDocumentListState {
  query: CompanyDocumentQuery;
  items: CompanyDocumentListItem[];
  total: number;
  loading: boolean;
  failed: boolean;
  options: CompanyDocumentFormOptions | null;
}

const initialState: CompanyDocumentListState = {
  query: { page: 1, pageSize: 20, sort: 'expiryDate' },
  items: [],
  total: 0,
  loading: false,
  failed: false,
  options: null,
};

/** State of the Company documents register. Provide it in the page component. */
export const CompanyDocumentListStore = signalStore(
  withState(initialState),
  withMethods((store, api = inject(CompanyDocumentApi)) => {
    const load = rxMethod<CompanyDocumentQuery>(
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
      updateQuery(change: Partial<CompanyDocumentQuery>): void {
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
