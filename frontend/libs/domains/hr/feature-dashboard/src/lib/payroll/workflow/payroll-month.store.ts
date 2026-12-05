import { Injectable, signal } from '@angular/core';

const KEY = 'trishul.payroll.month';

/** The payroll month selected anywhere in the module, so every page shows the same cycle. */
@Injectable({ providedIn: 'root' })
export class PayrollMonthStore {
  private readonly value = signal(readMonth());
  private readonly tick = signal(0);
  readonly month = this.value.asReadonly();
  readonly revision = this.tick.asReadonly();

  select(month: string): void {
    if (!/^\d{4}-\d{2}$/.test(month)) return;
    sessionStorage.setItem(KEY, month);
    this.value.set(month);
  }

  touch(): void {
    this.tick.update((value) => value + 1);
  }
}

function readMonth(): string {
  const saved = sessionStorage.getItem(KEY) ?? '';
  if (/^\d{4}-\d{2}$/.test(saved)) return saved;
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}
