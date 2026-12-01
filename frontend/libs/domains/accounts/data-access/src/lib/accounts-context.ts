import { Injectable, computed, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { AccCompany, ApiClient, listAccCompanies } from '@trishul/core-api';
import { catchError, of } from 'rxjs';

const STORAGE_KEY = 'trishul.acc.companyId';

/** The companies the user may do accounting for, and the one picked on the accounting screens (remembered). */
@Injectable({ providedIn: 'root' })
export class AccountsContext {
  private readonly api = inject(ApiClient);

  readonly companies = toSignal(
    this.api
      .call(listAccCompanies)
      .pipe(catchError(() => of([] as AccCompany[]))),
    { initialValue: null },
  );

  private readonly picked = signal<number | null>(readStored());

  /** The picked company, else the only or first one the user may see. */
  readonly companyId = computed<number | null>(() => {
    const list = this.companies() ?? [];
    const picked = this.picked();
    if (picked && list.some((c) => c.id === picked)) {
      return picked;
    }
    return list[0]?.id ?? null;
  });

  readonly company = computed(
    () =>
      (this.companies() ?? []).find((c) => c.id === this.companyId()) ?? null,
  );

  pick(companyId: number): void {
    this.picked.set(companyId);
    try {
      localStorage.setItem(STORAGE_KEY, String(companyId));
    } catch {
      // Storage may be blocked; the pick still holds for this visit.
    }
  }
}

function readStored(): number | null {
  try {
    const value = Number(localStorage.getItem(STORAGE_KEY));
    return Number.isInteger(value) && value > 0 ? value : null;
  } catch {
    return null;
  }
}
