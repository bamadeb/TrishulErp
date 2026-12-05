import { Injectable, inject } from '@angular/core';
import {
  ApiClient,
  PresalesFormOptions,
  getFormOptions,
} from '@trishul/core-api';
import { Observable, catchError, of, shareReplay } from 'rxjs';

export const NO_PRESALES_OPTIONS: PresalesFormOptions = {
  sources: [],
  campaigns: [],
  competitors: [],
  branches: [],
  brands: [],
  models: [],
  districts: [],
  employees: [],
  owners: [],
  regions: [],
  stages: [],
  lostReasons: [],
  applications: [],
  outcomes: [],
};

/** The dropdown lists every pre-sales form shares, loaded once. */
@Injectable({ providedIn: 'root' })
export class PresalesLookups {
  private readonly api = inject(ApiClient);
  private options$?: Observable<PresalesFormOptions>;

  options(): Observable<PresalesFormOptions> {
    this.options$ ??= this.api.call(getFormOptions).pipe(
      catchError(() => of(NO_PRESALES_OPTIONS)),
      shareReplay({ bufferSize: 1, refCount: false }),
    );
    return this.options$;
  }

  /** Call after a master list changed so the next form sees it. */
  refresh(): void {
    this.options$ = undefined;
  }
}
