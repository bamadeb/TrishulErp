import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, HostListener, computed, effect, inject, input, output, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { AuthStore } from '@trishul/core-auth';
import { ReportingApi, ReportingPerson, ReportingTeam } from '@trishul/hr-data-access';
import { confirmAction } from '@trishul/shared-ui';
import { EMPTY, Observable, catchError, concatMap, from, last } from 'rxjs';
import { ReportingDemoStore, reportsThrough } from './reporting.store';

export type ReportingDrawerMode = 'tree' | 'mapping' | 'team';

/** Right-side editor shared by Organization Tree, Employee Mapping and Teams. */
@Component({
  selector: 'trishul-reporting-drawer',
  imports: [MatButton, MatIconButton, MatIcon, MatMenu, MatMenuItem, MatMenuTrigger],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './reporting-drawer.html',
  styleUrl: './reporting-drawer.scss',
})
export class ReportingDrawer {
  private readonly store = inject(ReportingDemoStore);
  private readonly api = inject(ReportingApi);
  private readonly auth = inject(AuthStore);
  private readonly dialog = inject(MatDialog);
  private seenPerson = -1;
  private seenTeam = -1;

  readonly mode = input.required<ReportingDrawerMode>();
  readonly personId = input<number | null>(null);
  readonly teamId = input<number | null>(null);
  readonly closed = output<void>();
  readonly saved = output<void>();

  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly managerId = signal<number | null>(null);
  protected readonly managerQuery = signal('');
  protected readonly managerOpen = signal(false);
  protected readonly effective = signal(today());
  protected readonly remarks = signal('');
  protected readonly hierarchyView = signal<'chart' | 'list'>('chart');
  protected readonly assignOpen = signal(false);
  protected readonly addTeamId = signal<number | null>(null);
  protected readonly removedTeamIds = signal<number[]>([]);
  protected readonly rowVersion = signal('');
  protected readonly leadId = signal<number | null>(null);
  protected readonly memberIds = signal<number[]>([]);
  private originalLead = 0;
  private originalMembers = '';

  protected readonly canManagePeople = computed(() =>
    this.auth.hasAnyPermission(['core.employee.manage', 'hr.organization.manage']),
  );
  protected readonly canManageTeam = computed(() => this.auth.hasPermission('core.team.manage'));

  protected readonly person = computed(() => this.store.people().find((row) => row.id === this.personId()) ?? null);
  protected readonly team = computed(() => this.store.teams().find((row) => row.id === this.teamId()) ?? null);

  protected readonly title = computed(() => {
    if (this.mode() === 'tree') return 'Organization Tree';
    if (this.mode() === 'team') return 'Teams';
    return 'Employee Mapping';
  });

  protected readonly saveLabel = computed(() => (this.mode() === 'mapping' ? 'Save Mapping' : this.mode() === 'team' ? 'Save Team' : 'Save'));

  protected readonly seats = computed(() => {
    const id = this.personId();
    if (id == null) return [];
    return this.store.teams().filter(
      (team) => team.status === 'Active' && (team.teamLeadEmployeeId === id || team.memberIds.includes(id)) && !this.removedTeamIds().includes(team.id),
    );
  });

  protected readonly pendingTeam = computed(() => this.store.teams().find((team) => team.id === this.addTeamId()) ?? null);

  protected readonly reports = computed(() => {
    const id = this.personId();
    return id == null ? [] : this.store.people().filter((row) => row.managerId === id);
  });

  protected readonly path = computed(() => this.chainFrom(this.person()?.managerId ?? null));

  /** Chain for the manager currently chosen in the drawer, falling back to the saved manager. */
  protected readonly previewPath = computed(() => this.chainFrom(this.managerId()));

  protected readonly totalReports = computed(() => {
    const id = this.personId();
    if (id == null) return 0;
    return this.store.people().filter((row) => row.id !== id && reportsThrough(this.store.people(), row.id, id)).length;
  });

  protected readonly aboutLines = computed(() => {
    const employee = this.person();
    const chain = this.previewPath();
    if (!employee) return [];
    if (!chain.length) return [`${this.shown(employee.name)} has no reporting manager.`];
    const direct = chain[chain.length - 1];
    const lines = [`${this.shown(direct.name)} is the Direct Reporting Manager for ${this.shown(employee.name)}.`];
    for (let index = chain.length - 2; index >= 0; index -= 1) {
      const upper = chain[index];
      const lower = chain[index + 1];
      lines.push(`${this.shown(upper.name)} is shown in the hierarchy because ${this.shown(lower.name)} reports to ${this.shown(upper.name)}.`);
    }
    lines.push(`Leave, attendance and approval requests will be routed to ${this.shown(direct.name)}.`);
    return lines;
  });

  protected readonly managerChoices = computed(() => {
    const person = this.person();
    if (!person) return [];
    const term = this.managerQuery().trim().toLowerCase();
    return this.store.people().filter((row) => {
      if (!this.canLead(person, row)) return false;
      if (!term) return true;
      return `${row.code} ${row.name} ${row.designation}`.toLowerCase().includes(term);
    });
  });

  protected readonly memberChoices = computed(() => {
    const lead = this.leadId();
    const taken = new Set(this.memberIds());
    return this.store.people().filter((row) => row.status === 'Active' && row.id !== lead && !taken.has(row.id));
  });

  constructor() {
    effect(() => {
      const id = this.personId() ?? -1;
      if (this.mode() === 'team' || id === this.seenPerson) return;
      this.seenPerson = id;
      const person = this.store.people().find((row) => row.id === id);
      this.managerId.set(person?.managerId ?? null);
      this.managerQuery.set('');
      this.managerOpen.set(false);
      this.remarks.set('');
      this.effective.set(today());
      this.addTeamId.set(null);
      this.removedTeamIds.set([]);
      this.error.set('');
    });
    effect(() => {
      const id = this.teamId();
      if (this.mode() !== 'team' || id == null || id === this.seenTeam) return;
      this.seenTeam = id;
      this.loadTeam(id);
    });
  }

  @HostListener('document:keydown.escape')
  protected onEscape(): void {
    if (this.managerOpen()) {
      this.closeManagerList();
      return;
    }
    this.requestClose();
  }

  @HostListener('document:mousedown', ['$event'])
  protected onPointerDown(event: MouseEvent): void {
    if (!this.managerOpen()) return;
    const target = event.target as HTMLElement | null;
    if (target?.closest('.manager-field')) return;
    this.closeManagerList();
  }

  protected shown(name: string): string {
    const trimmed = name.trim();
    if (trimmed !== trimmed.toUpperCase()) return trimmed;
    return trimmed.toLowerCase().replace(/(^|[\s'-])([a-z])/g, (_, lead: string, letter: string) => `${lead}${letter.toUpperCase()}`);
  }

  protected initials(name: string): string {
    const parts = this.shown(name).split(' ').filter(Boolean);
    return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase();
  }

  protected leadOf(team: ReportingTeam): ReportingPerson | null {
    return this.personById(team.teamLeadEmployeeId);
  }

  private chainFrom(start: number | null): ReportingPerson[] {
    const rows: ReportingPerson[] = [];
    const seen = new Set<number>();
    let current = start;
    while (current != null && !seen.has(current)) {
      seen.add(current);
      const manager = this.personById(current);
      if (!manager) break;
      rows.unshift(manager);
      current = manager.managerId;
    }
    return rows;
  }

  protected currentManager(): ReportingPerson | null {
    const id = this.person()?.managerId;
    return id == null ? null : this.personById(id);
  }

  protected chosenManager(): ReportingPerson | null {
    const id = this.managerId();
    return id == null ? null : this.personById(id);
  }

  protected requestClose(): void {
    if (!this.dirty()) {
      this.closed.emit();
      return;
    }
    confirmAction(this.dialog, {
      title: 'Discard unsaved changes?',
      message: 'The reporting or team changes in this drawer have not been saved.',
      confirmText: 'Discard',
      destructive: true,
    }).subscribe((ok) => {
      if (ok) this.closed.emit();
    });
  }

  protected pickManager(id: number): void {
    this.managerId.set(id);
    const person = this.personById(id);
    this.managerQuery.set(person ? `${this.shown(person.name)} · ${person.code}` : '');
    this.managerOpen.set(false);
  }

  protected closeManagerList(): void {
    this.managerOpen.set(false);
    const chosen = this.chosenManager();
    const original = this.person()?.managerId ?? null;
    if (chosen && chosen.id !== original) {
      this.managerQuery.set(`${this.shown(chosen.name)} · ${chosen.code}`);
      return;
    }
    this.managerQuery.set('');
  }

  protected onManagerQuery(value: string): void {
    this.managerQuery.set(value);
    this.managerOpen.set(true);
    const chosen = this.chosenManager();
    const label = chosen ? `${this.shown(chosen.name)} · ${chosen.code}` : '';
    if (chosen && label.toLowerCase() !== value.trim().toLowerCase() && chosen.id !== this.person()?.managerId) {
      this.managerId.set(this.person()?.managerId ?? null);
    }
  }

  protected stageTeam(): void {
    const teamId = this.addTeamId();
    const person = this.person();
    const team = this.pendingTeam();
    if (!person || !team) return;
    if (team.teamLeadEmployeeId === person.id) {
      this.addTeamId.set(null);
      this.error.set('This employee already leads that team.');
      return;
    }
    const sameType = this.seats().some((seat) => seat.teamType === team.teamType);
    if (sameType) {
      this.addTeamId.set(null);
      this.error.set('Remove the current team of this type before assigning another.');
      return;
    }
    this.error.set('');
  }

  protected dropTeam(teamId: number): void {
    const team = this.store.teams().find((row) => row.id === teamId);
    if (team?.teamLeadEmployeeId === this.personId()) {
      this.error.set('Change the team lead from the Teams drawer.');
      return;
    }
    this.removedTeamIds.update((ids) => [...ids, teamId]);
    if (this.addTeamId() === teamId) this.addTeamId.set(null);
  }

  protected addMember(id: number): void {
    if (!id || this.memberIds().includes(id) || id === this.leadId()) return;
    this.memberIds.update((ids) => [...ids, id]);
  }

  protected dropMember(id: number): void {
    this.memberIds.update((ids) => ids.filter((item) => item !== id));
  }

  protected save(): void {
    if (this.saving() || !this.dirty()) return;
    this.error.set('');
    if (this.mode() === 'team') {
      this.saveTeam();
      return;
    }
    this.savePerson();
  }

  private savePerson(): void {
    const person = this.person();
    if (!person) return;
    const managerChanged = this.managerId() !== person.managerId;
    if (managerChanged) {
      if (!this.canManagePeople()) return;
      if (this.managerId() == null) {
        this.error.set('Choose a reporting manager, or leave the current one unchanged.');
        return;
      }
      if (!this.effective() || !this.remarks().trim()) {
        this.error.set('Enter the effective date and the reason for the manager change.');
        return;
      }
    }
    const steps: (() => Observable<unknown>)[] = [];
    if (managerChanged && this.managerId() != null) {
      const managerId = this.managerId()!;
      steps.push(() =>
        this.api.assign({
          employeeId: person.id,
          reportingManagerId: managerId,
          effectiveFrom: this.effective(),
          remarks: this.remarks().trim(),
        }),
      );
    }
    if (this.mode() === 'mapping' && this.canManageTeam()) {
      for (const teamId of this.removedTeamIds()) steps.push(() => this.patchMembers(teamId, person.id, false));
      const addId = this.addTeamId();
      if (addId != null) steps.push(() => this.patchMembers(addId, person.id, true));
    }
    this.run(steps);
  }

  private saveTeam(): void {
    const teamId = this.teamId();
    const leadId = this.leadId();
    if (teamId == null || leadId == null || !this.canManageTeam()) return;
    const members = this.memberIds().filter((id) => id !== leadId);
    this.saving.set(true);
    this.api.updateTeam(teamId, this.rowVersion(), { teamLeadEmployeeId: leadId, memberEmployeeIds: members }).subscribe({
      next: () => {
        this.saving.set(false);
        this.saved.emit();
      },
      error: (error: HttpErrorResponse) => {
        this.saving.set(false);
        this.error.set(problem(error));
      },
    });
  }

  private patchMembers(teamId: number, employeeId: number, add: boolean) {
    return this.api.team(teamId).pipe(
      concatMap((record) => {
        const members = new Set(record.members.map((member) => member.employeeId));
        if (add && employeeId !== record.teamLeadEmployeeId) members.add(employeeId);
        if (!add) members.delete(employeeId);
        return this.api.setTeamMembers(teamId, record.rowVersion, [...members]);
      }),
    );
  }

  private run(steps: (() => Observable<unknown>)[]): void {
    if (!steps.length) {
      this.saved.emit();
      return;
    }
    this.saving.set(true);
    from(steps)
      .pipe(
        concatMap((step) => step()),
        last(),
        catchError((error: HttpErrorResponse) => {
          this.saving.set(false);
          this.error.set(problem(error));
          return EMPTY;
        }),
      )
      .subscribe(() => {
        this.saving.set(false);
        this.saved.emit();
      });
  }

  private loadTeam(id: number): void {
    this.loading.set(true);
    this.error.set('');
    this.api.team(id).subscribe({
      next: (record) => {
        const members = record.members.map((member) => member.employeeId).filter((memberId) => memberId !== record.teamLeadEmployeeId);
        this.rowVersion.set(record.rowVersion);
        this.leadId.set(record.teamLeadEmployeeId);
        this.memberIds.set(members);
        this.originalLead = record.teamLeadEmployeeId;
        this.originalMembers = members.slice().sort((left, right) => left - right).join(',');
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('The team could not be loaded.');
      },
    });
  }

  protected dirty(): boolean {
    if (this.mode() === 'team') {
      const members = this.memberIds().slice().sort((left, right) => left - right).join(',');
      return this.leadId() !== this.originalLead || members !== this.originalMembers;
    }
    const person = this.person();
    if (!person) return false;
    return this.managerId() !== person.managerId || this.removedTeamIds().length > 0 || this.addTeamId() != null;
  }

  private canLead(employee: ReportingPerson, manager: ReportingPerson): boolean {
    if (manager.status !== 'Active' || manager.id === employee.id) return false;
    return !reportsThrough(this.store.people(), manager.id, employee.id);
  }

  private personById(id: number): ReportingPerson | null {
    return this.store.people().find((row) => row.id === id) ?? null;
  }

  protected storeTeams(): readonly ReportingTeam[] {
    return this.store.teams();
  }

  protected storePeople(): readonly ReportingPerson[] {
    return this.store.people();
  }

  protected addMemberFrom(event: Event): void {
    const select = event.target as HTMLSelectElement;
    const id = Number(select.value);
    if (id) this.addMember(id);
    select.value = '';
  }

  protected leadName(id: number | null): string {
    if (id == null) return '—';
    const person = this.personById(id);
    return person ? this.shown(person.name) : '—';
  }
}

function today(): string {
  const date = new Date();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
}

function problem(error: HttpErrorResponse): string {
  const body = (error.error ?? {}) as { detail?: string; errors?: Record<string, string[]> };
  const fields = Object.values(body.errors ?? {}).flat();
  return fields.join(' ') || (typeof body.detail === 'string' ? body.detail : 'The change could not be saved.');
}
