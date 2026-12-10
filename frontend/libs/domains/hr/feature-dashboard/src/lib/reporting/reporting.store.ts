import { Injectable, signal } from '@angular/core';
import { catchError, finalize, forkJoin, of } from 'rxjs';
import { ReportingApi, ReportingPerson, ReportingTeam } from '@trishul/hr-data-access';

/** Employees and teams loaded for the reporting screen. Assignments are saved on the server. */
@Injectable({ providedIn: 'root' })
export class ReportingDemoStore {
  readonly people = signal<ReportingPerson[]>([]);
  readonly teams = signal<ReportingTeam[]>([]);
  readonly loading = signal(false);
  readonly error = signal('');
  private request = 0;

  /** One employees call and one teams call. A newer reload supersedes an older one. */
  reload(api: ReportingApi): void {
    const ticket = ++this.request;
    this.loading.set(true);
    this.error.set('');
    forkJoin({ people: api.list(), teams: api.teams() })
      .pipe(
        catchError(() => {
          if (ticket === this.request) this.error.set('The hierarchy could not be loaded. Try Refresh.');
          return of(null);
        }),
        finalize(() => {
          if (ticket === this.request) this.loading.set(false);
        }),
      )
      .subscribe((result) => {
        if (!result || ticket !== this.request) return;
        this.replace(result.people);
        this.replaceTeams(result.teams);
      });
  }

  replace(rows: ReportingPerson[]): void {
    this.people.set(rows.map((person) => ({ ...person })));
  }

  replaceTeams(rows: ReportingTeam[]): void {
    this.teams.set(
      rows
        .filter((team) => !HIDDEN_TEAMS.has(team.name.trim().toLowerCase()))
        .map((team) => ({ ...team, memberIds: [...team.memberIds] })),
    );
  }
}

/** Teams kept off the reporting Teams tab and the assign-team list. */
const HIDDEN_TEAMS = new Set(['admin & hr team', 'ttq', 'ttaq']);

/** Direct-report count at which a manager card is marked. */
export const WIDE_SPAN = 8;

/** True when a date-only value is after the local calendar day. */
export function laterThanToday(value: string | null | undefined): boolean {
  if (!value) return false;
  const today = new Date();
  const month = String(today.getMonth() + 1).padStart(2, '0');
  const day = String(today.getDate()).padStart(2, '0');
  return value.slice(0, 10) > `${today.getFullYear()}-${month}-${day}`;
}

/** True when walking upward from `startId` reaches `targetId`. */
export function reportsThrough(rows: readonly ReportingPerson[], startId: number, targetId: number): boolean {
  const seen = new Set<number>();
  let current: number | null = startId;
  while (current !== null) {
    if (current === targetId) return true;
    if (seen.has(current)) return true;
    seen.add(current);
    current = rows.find((person) => person.id === current)?.managerId ?? null;
  }
  return false;
}
