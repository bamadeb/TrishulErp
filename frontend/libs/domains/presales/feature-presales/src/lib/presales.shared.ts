import { Signal, computed, signal } from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { StatusSeverity } from '@trishul/shared-ui';
import {
  Observable,
  catchError,
  combineLatest,
  debounceTime,
  finalize,
  of,
  switchMap,
} from 'rxjs';

export const LEAD_STATUS: Record<string, StatusSeverity> = {
  New: 'info',
  Contacted: 'warn',
  Qualified: 'success',
  Converted: 'success',
  Lost: 'contrast',
};
export const LEAD_STATUSES = [
  'New',
  'Contacted',
  'Qualified',
  'Converted',
  'Lost',
] as const;
export const OPPORTUNITY_STATUS: Record<string, StatusSeverity> = {
  Open: 'info',
  'On hold': 'warn',
  Won: 'success',
  Lost: 'contrast',
};
export const OPPORTUNITY_STATUSES = ['Open', 'On hold', 'Won', 'Lost'] as const;

/** Rupees with the Indian digit grouping, no decimals; blank for nothing. */
export function rupees(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(Number(value));
}

export const ACTIVITY_TYPES = [
  'Call',
  'Visit',
  'Demo',
  'Meeting',
  'WhatsApp',
  'Email',
] as const;
export const SOURCE_TYPES = [
  'Referral',
  'Walk in',
  'Campaign',
  'Service engineer',
  'TATA HITACHI',
  'Website',
  'Old customer',
  'Other',
  'Indiamart',
  'Tele calling',
  'Expo',
  'Demo',
] as const;
export const FINANCER_TYPES = ['Bank', 'NBFC', 'OEM captive'] as const;
export const CAMPAIGN_TYPES = [
  'Expo',
  'Demo',
  'Mela',
  'Digital',
  'Other',
] as const;

export interface PagedList<T> {
  readonly items: Signal<T[]>;
  readonly total: Signal<number>;
  readonly loading: Signal<boolean>;
  reload(): void;
}

/** A paged list that reloads whenever the query signal changes (or reload() is called). Call in an injection context. */
export function pagedList<Q, T>(
  query: Signal<Q>,
  fetch: (query: Q) => Observable<{ items: T[]; total: number }>,
): PagedList<T> {
  const loading = signal(false);
  const reloads = signal(0);
  const page = toSignal(
    combineLatest([toObservable(query), toObservable(reloads)]).pipe(
      debounceTime(0),
      switchMap(([q]) => {
        loading.set(true);
        return fetch(q).pipe(
          catchError(() => of({ items: [] as T[], total: 0 })),
          finalize(() => loading.set(false)),
        );
      }),
    ),
    { initialValue: { items: [] as T[], total: 0 } },
  );
  return {
    items: computed(() => page().items),
    total: computed(() => page().total),
    loading,
    reload: () => reloads.update((n) => n + 1),
  };
}

/** A <input type="datetime-local"> value ("2026-12-04T10:30") as a UTC timestamp for the API. */
export function localToIso(value: string | null | undefined): string | null {
  return value ? new Date(value).toISOString() : null;
}

/** An API timestamp as a datetime-local value in the browser's time zone. */
export function isoToLocal(value: string | null | undefined): string {
  if (!value) return '';
  const d = new Date(value);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export interface Fix {
  latitude: number;
  longitude: number;
  accuracyM: number;
}

/** The phone's or browser's current position. */
export function currentFix(): Observable<Fix> {
  return new Observable<Fix>((subscriber) => {
    if (!('geolocation' in navigator)) {
      subscriber.error(new Error('This device cannot give its location.'));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (p) => {
        subscriber.next({
          latitude: p.coords.latitude,
          longitude: p.coords.longitude,
          accuracyM: Math.round(p.coords.accuracy),
        });
        subscriber.complete();
      },
      () =>
        subscriber.error(
          new Error('Allow location access to check in, then try again.'),
        ),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
    );
  });
}
