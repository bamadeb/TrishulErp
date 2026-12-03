import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { AuthStore, HasPermission } from '@trishul/core-auth';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatFormField, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatDialog } from '@angular/material/dialog';
import { MatSnackBar } from '@angular/material/snack-bar';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { ReportingApi, ReportingPerson, ReportingTeam } from '@trishul/hr-data-access';
import { EMPTY, catchError, concatMap, from, last } from 'rxjs';
import { ReportingAssignDialog } from './reporting-assign.dialog';
import { MembershipHistoryDialog } from './reporting-membership-history.dialog';
import { ReportingTeamActionDialog, TeamActionResult } from './reporting-team-action.dialog';
import { ReportingTeamAssignDialog } from './reporting-team-assign.dialog';
import { ReportingDemoStore } from './reporting.store';
import { ReportingDrawer, ReportingDrawerMode } from './reporting-drawer';
import { ReportingTree } from './reporting-tree';

type ListTab = 'mapping' | 'teams';
type MappingView = 'list' | 'tree' | 'membership';
type SortKey = 'name' | 'manager' | 'team' | 'level' | 'status';
type HealthFilter = 'all' | 'manager' | 'team' | 'lead' | 'issues';

interface TeamSeat {
  teamId: number;
  name: string;
  type: string;
  lead: boolean;
}

const STATUS_SEVERITY: Record<string, StatusSeverity> = {
  Active: 'success',
  Inactive: 'neutral',
};

@Component({
  selector: 'trishul-reporting-structure-page',
  imports: [
    PageHeader,
    StatusBadge,
    RouterLink,
    HasPermission,
    MatButton,
    MatIconButton,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatIcon,
    MatInput,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatSelect,
    MatOption,
    ReportingTree,
    ReportingDrawer,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './reporting-structure.page.html',
  styleUrl: './reporting-structure.page.scss',
})
export class ReportingStructurePage {
  private readonly snackBar = inject(MatSnackBar);
  private readonly dialog = inject(MatDialog);
  private readonly store = inject(ReportingDemoStore);
  private readonly reporting = inject(ReportingApi);
  private readonly auth = inject(AuthStore);
  protected readonly severities = STATUS_SEVERITY;
  protected readonly tab = signal<ListTab>('mapping');
  protected readonly mappingView = signal<MappingView>('list');
  protected readonly menuPerson = signal<ReportingPerson | null>(null);
  protected readonly teamRows = this.store.teams;
  protected readonly searchInput = signal('');
  protected readonly search = signal('');
  protected readonly department = signal('All');
  protected readonly designation = signal('All');
  protected readonly location = signal('All');
  protected readonly status = signal<'All' | 'Active' | 'Inactive'>('All');
  protected readonly teamFilter = signal<number | 'none' | 'All'>('All');
  protected readonly health = signal<HealthFilter>('all');
  protected readonly page = signal(0);
  protected readonly pageSize = signal(10);
  protected readonly sortKey = signal<SortKey>('name');
  protected readonly sortDir = signal<1 | -1>(1);
  protected readonly selected = signal<number[]>([]);
  protected readonly drawer = signal<{ mode: ReportingDrawerMode; personId: number | null; teamId: number | null } | null>(null);

  protected readonly people = this.store.people;
  protected readonly loading = this.store.loading;
  protected readonly loadError = this.store.error;
  protected readonly departments = computed(() => unique(this.people().map((person) => person.department)));
  protected readonly designations = computed(() => unique(this.people().map((person) => person.designation)));
  protected readonly locations = computed(() => unique(this.people().map((person) => person.location)));

  constructor() {
    effect((onCleanup) => {
      const value = this.searchInput();
      const handle = setTimeout(() => {
        if (this.search() !== value) this.search.set(value);
      }, 300);
      onCleanup(() => clearTimeout(handle));
    });
    effect(() => {
      this.search();
      this.department();
      this.designation();
      this.location();
      this.status();
      this.teamFilter();
      this.health();
      this.page.set(0);
    });
    this.reload();
  }

  protected readonly seats = computed(() => {
    const map = new Map<number, TeamSeat[]>();
    for (const team of this.teamRows()) {
      if (team.status !== 'Active') continue;
      const add = (id: number, lead: boolean): void => {
        const list = map.get(id) ?? [];
        if (!list.some((seat) => seat.teamId === team.id)) {
          list.push({ teamId: team.id, name: team.name, type: team.teamType, lead });
        }
        map.set(id, list);
      };
      add(team.teamLeadEmployeeId, true);
      for (const id of team.memberIds) add(id, false);
    }
    return map;
  });

  protected readonly healthCards = computed(() => {
    const people = this.people();
    return [
      { id: 'all' as const, label: 'Total Employees', count: people.length, icon: 'groups', tone: 'blue' },
      { id: 'manager' as const, label: 'Missing Manager', count: people.filter((person) => !this.activeManager(person)).length, icon: 'person_off', tone: 'rose' },
      { id: 'team' as const, label: 'Missing Team', count: people.filter((person) => this.teamSeats(person.id).length === 0).length, icon: 'groups', tone: 'amber' },
      { id: 'lead' as const, label: 'Team Lead Missing', count: this.teamRows().filter((team) => !this.leadIsActive(team)).length, icon: 'supervisor_account', tone: 'cyan' },
      { id: 'issues' as const, label: 'Mapping Issues', count: people.filter((person) => this.hasMappingIssue(person)).length, icon: 'link_off', tone: 'violet' },
    ];
  });

  protected readonly visibleTeams = computed(() => {
    const rows = this.health() === 'lead' ? this.teamRows().filter((team) => !this.leadIsActive(team)) : this.teamRows();
    if (this.health() !== 'lead') return rows;
    return rows.filter((team) => this.teamMatchesFilters(team));
  });

  protected readonly employeeRows = computed(() => this.applyFilters(this.people()));

  protected readonly managerRows = computed(() =>
    this.applyFilters(this.people().filter((person) => this.directReports(person.id) > 0)),
  );

  protected readonly orderedRows = computed(() => {
    const dir = this.sortDir();
    const key = this.sortKey();
    return this.employeeRows().slice().sort((left, right) => dir * this.sortValue(left, key).localeCompare(this.sortValue(right, key)));
  });

  protected readonly pageCount = computed(() => Math.max(1, Math.ceil(this.orderedRows().length / this.pageSize())));
  protected readonly currentPage = computed(() => Math.min(this.page(), this.pageCount() - 1));

  protected readonly pagedRows = computed(() => {
    const size = this.pageSize();
    const start = this.currentPage() * size;
    return this.orderedRows().slice(start, start + size);
  });

  protected readonly pageStart = computed(() => (this.orderedRows().length === 0 ? 0 : this.currentPage() * this.pageSize() + 1));

  protected readonly pageEnd = computed(() => Math.min(this.pageStart() + this.pagedRows().length - (this.orderedRows().length ? 1 : 0), this.orderedRows().length));

  protected readonly visibleRows = computed(() => this.orderedRows());

  protected readonly allSelected = computed(() => {
    const rows = this.pagedRows();
    return rows.length > 0 && rows.every((row) => this.selected().includes(row.id));
  });

  protected cardCount(count: number): string {
    return this.loading() && !this.people().length ? '…' : String(count);
  }

  protected healthLabel(): string {
    return this.healthCards().find((card) => card.id === this.health())?.label ?? 'Employees';
  }

  protected resultCount(): string {
    if (this.health() === 'lead' && this.tab() === 'teams') {
      const count = this.visibleTeams().length;
      return `${count} team${count === 1 ? '' : 's'}`;
    }
    const count = this.orderedRows().length;
    return `${count} employee${count === 1 ? '' : 's'}`;
  }

  protected selectHealth(id: HealthFilter): void {
    this.health.set(id);
    if (id === 'lead') this.tab.set('teams');
    else {
      this.tab.set('mapping');
      this.mappingView.set('list');
    }
  }

  protected clearHealth(): void {
    this.selectHealth('all');
  }

  /** A primary manager counts only when that employee is present and Active. */
  protected activeManager(person: ReportingPerson): boolean {
    const manager = this.managerOf(person.managerId);
    return !!manager && manager.status === 'Active';
  }

  /** A team lead counts only when that employee is present and Active. */
  protected leadIsActive(team: ReportingTeam): boolean {
    const lead = this.managerOf(team.teamLeadEmployeeId);
    return !!lead && lead.status === 'Active';
  }

  /** Incomplete assignment or a reporting chain that does not resolve. */
  protected hasMappingIssue(person: ReportingPerson): boolean {
    if (!this.activeManager(person) || this.teamSeats(person.id).length === 0 || this.reportingLevel(person) === 'Invalid') return true;
    return this.teamSeats(person.id).some((seat) => {
      const team = this.teamRows().find((row) => row.id === seat.teamId);
      return !team || !this.leadIsActive(team);
    });
  }

  protected managerOf(id: number | null): ReportingPerson | null {
    if (id === null) return null;
    return this.people().find((person) => person.id === id) ?? null;
  }

  protected managerName(id: number | null): string {
    return this.managerOf(id)?.name ?? 'Unassigned';
  }

  protected teamSeats(id: number): TeamSeat[] {
    return this.seats().get(id) ?? [];
  }

  protected reportingLevel(person: ReportingPerson): string {
    const seen = new Set<number>([person.id]);
    let depth = 1;
    let current = person.managerId;
    while (current != null) {
      if (seen.has(current)) return 'Invalid';
      const manager = this.managerOf(current);
      if (!manager) return 'Invalid';
      seen.add(current);
      depth += 1;
      if (depth > this.people().length) return 'Invalid';
      current = manager.managerId;
    }
    return `L${depth}`;
  }

  protected directReports(id: number): number {
    return this.people().filter((person) => person.managerId === id).length;
  }

  protected isSelected(id: number): boolean {
    return this.selected().includes(id);
  }

  protected setTab(tab: ListTab): void {
    this.tab.set(tab);
  }

  protected onSearch(value: string): void {
    this.searchInput.set(value);
  }

  protected toggle(id: number, checked: boolean): void {
    this.selected.update((ids) => (checked ? [...ids, id] : ids.filter((item) => item !== id)));
  }

  protected toggleAll(checked: boolean): void {
    const pageIds = this.pagedRows().map((row) => row.id);
    this.selected.update((ids) => (checked ? [...new Set([...ids, ...pageIds])] : ids.filter((id) => !pageIds.includes(id))));
  }

  protected setPage(index: number): void {
    this.page.set(Math.min(Math.max(index, 0), this.pageCount() - 1));
  }

  protected setPageSize(size: number): void {
    this.pageSize.set(size);
    this.page.set(0);
  }

  protected sort(key: SortKey): void {
    if (this.sortKey() === key) this.sortDir.update((dir) => (dir === 1 ? -1 : 1));
    else {
      this.sortKey.set(key);
      this.sortDir.set(1);
    }
  }

  protected clearSelection(): void {
    this.selected.set([]);
  }

  protected clearFilters(): void {
    this.searchInput.set('');
    this.search.set('');
    this.department.set('All');
    this.designation.set('All');
    this.location.set('All');
    this.status.set('All');
    this.teamFilter.set('All');
    this.health.set('all');
  }

  protected editManager(row: ReportingPerson): void {
    this.changeManager(row);
  }

  protected changeManager(person: ReportingPerson): void {
    this.dialog
      .open(ReportingAssignDialog, { data: { employeeId: person.id }, width: '34rem', panelClass: 'reporting-assign-dialog' })
      .afterClosed()
      .subscribe((saved) => {
        if (!saved) return;
        this.reload();
        this.snackBar.open('Reporting manager updated. Team membership was not changed.', 'Close', { duration: 2500 });
      });
  }

  protected addToTeam(person: ReportingPerson): void {
    const destinations = this.joinableTeams(person);
    if (!destinations.length) {
      this.snackBar.open(`${person.name} is already on every active team.`, 'Close', { duration: 3500 });
      return;
    }
    this.openTeamAction(person, 'add', [], destinations, null);
  }

  protected moveBetweenTeams(person: ReportingPerson): void {
    const sources = this.memberTeams(person);
    if (!sources.length) {
      this.snackBar.open('Change the team lead from the team drawer before moving them.', 'Close', { duration: 3500 });
      return;
    }
    const destinations = this.teamRows()
      .filter((team) => team.status === 'Active' && team.teamLeadEmployeeId !== person.id)
      .map((team) => ({ id: team.id, name: team.name }));
    this.openTeamAction(person, 'move', sources, destinations, sources.length === 1 ? sources[0].id : null);
  }

  protected removeFromTeam(person: ReportingPerson): void {
    const sources = this.memberTeams(person);
    if (!sources.length) {
      this.snackBar.open('Change the team lead from the team drawer before removing them.', 'Close', { duration: 3500 });
      return;
    }
    this.dialog
      .open(ReportingTeamActionDialog, {
        width: '32rem',
        data: {
          mode: 'remove',
          employeeName: person.name,
          sourceTeams: sources,
          destinationTeams: [],
          sourceTeamId: sources.length === 1 ? sources[0].id : null,
        },
      })
      .afterClosed()
      .subscribe((result: TeamActionResult | null) => {
        if (!result?.sourceTeamId) return;
        const teamId = result.sourceTeamId;
        const teamName = sources.find((team) => team.id === teamId)?.name ?? 'the team';
        this.reporting.team(teamId).subscribe({
          next: (record) => {
            const members = record.members.map((row) => row.employeeId).filter((id) => id !== person.id && id !== record.teamLeadEmployeeId);
            this.reporting.setTeamMembers(teamId, record.rowVersion, members).subscribe({
              next: () => {
                this.reload();
                this.snackBar.open(`${person.name} was removed from ${teamName}. Reporting manager was not changed.`, 'Close', { duration: 2500 });
              },
              error: () => this.snackBar.open('The team assignment could not be ended.', 'Close', { duration: 3500 }),
            });
          },
          error: () => this.snackBar.open('The team could not be loaded.', 'Close', { duration: 3500 }),
        });
      });
  }

  protected showMembershipHistory(person: ReportingPerson): void {
    this.dialog.open(MembershipHistoryDialog, { data: { employeeId: person.id, name: person.name }, width: '36rem' });
  }

  private openTeamAction(
    person: ReportingPerson,
    mode: 'add' | 'move',
    sourceTeams: { id: number; name: string }[],
    destinationTeams: { id: number; name: string }[],
    sourceTeamId: number | null,
  ): void {
    this.dialog
      .open(ReportingTeamActionDialog, {
        width: '32rem',
        data: { mode, employeeName: person.name, sourceTeams, destinationTeams, sourceTeamId },
      })
      .afterClosed()
      .subscribe((result: TeamActionResult | null) => {
        if (!result) return;
        const request = mode === 'add' || result.sourceTeamId == null
          ? this.reporting.addMember(result.destinationTeamId, person.id)
          : this.reporting.transferMember(result.sourceTeamId, person.id, result.destinationTeamId);
        request.subscribe({
          next: () => {
            this.reload();
            const destination = destinationTeams.find((team) => team.id === result.destinationTeamId)?.name ?? 'the selected team';
            const source = sourceTeams.find((team) => team.id === result.sourceTeamId)?.name;
            const message = mode === 'move' && source
              ? `${person.name} was moved from ${source} to ${destination}. Reporting manager was not changed.`
              : `${person.name} was added to ${destination}. Reporting manager was not changed.`;
            this.snackBar.open(message, 'Close', { duration: 2500 });
          },
          error: (error: HttpErrorResponse) => {
            const detail = error.error?.detail;
            const fields = Object.values((error.error?.errors ?? {}) as Record<string, string[]>).flat();
            this.snackBar.open(fields.join(' ') || (typeof detail === 'string' ? detail : 'The team could not be updated.'), 'Close', { duration: 4000 });
          },
        });
      });
  }

  private memberTeams(person: ReportingPerson): { id: number; name: string }[] {
    return this.teamRows()
      .filter((team) => team.status === 'Active' && team.memberIds.includes(person.id))
      .map((team) => ({ id: team.id, name: team.name }));
  }

  private joinableTeams(person: ReportingPerson): { id: number; name: string }[] {
    return this.teamRows()
      .filter((team) => team.status === 'Active' && team.teamLeadEmployeeId !== person.id && !team.memberIds.includes(person.id))
      .map((team) => ({ id: team.id, name: team.name }));
  }

  protected openDrawer(mode: ReportingDrawerMode, personId: number | null, teamId: number | null): void {
    this.drawer.set({ mode, personId, teamId });
  }

  protected closeDrawer(): void {
    this.drawer.set(null);
  }

  protected onDrawerSaved(): void {
    this.drawer.set(null);
    this.reload();
    this.snackBar.open('Mapping saved.', 'Close', { duration: 2500 });
  }

  protected assignTeam(employeeIds: readonly number[]): void {
    if (!this.auth.hasPermission('core.team.manage') || employeeIds.length === 0) return;
    const teams = this.teamRows().filter((team) => team.status === 'Active');
    if (!teams.length) {
      this.snackBar.open('There is no active team to assign.', 'Close', { duration: 2500 });
      return;
    }
    this.dialog
      .open(ReportingTeamAssignDialog, { data: { count: employeeIds.length, teams }, width: '28rem' })
      .afterClosed()
      .subscribe((teamId: number | null) => {
        if (teamId == null) return;
        this.placeOnTeam([...employeeIds], teamId);
      });
  }

  protected assignOne(): void {
    const count = this.selected().length;
    if (count !== 1) {
      this.snackBar.open('Select one employee to assign a manager.', 'Close', { duration: 2500 });
      return;
    }
    this.openDrawer('mapping', this.selected()[0], null);
  }

  private reload(): void {
    this.store.reload(this.reporting);
  }

  protected assignBulk(): void {
    const employeeIds = this.selected();
    if (employeeIds.length < 2) {
      this.snackBar.open('Select at least two employees for a bulk assign.', 'Close', { duration: 2500 });
      return;
    }
    this.dialog
      .open(ReportingAssignDialog, { data: { employeeIds }, width: '34rem', panelClass: 'reporting-assign-dialog' })
      .afterClosed()
      .subscribe((saved) => {
        if (!saved) return;
        this.selected.set([]);
        this.reload();
        this.snackBar.open('Reporting managers updated.', 'Close', { duration: 2500 });
      });
  }

  protected exportRows(): void {
    const header = ['Employee ID', 'Name', 'Designation', 'Department', 'Location', 'Reporting Manager', 'Manager ID', 'Team', 'Level', 'Status'];
    const lines = this.visibleRows().map((row) =>
      [
        row.code,
        row.name,
        row.designation,
        row.department,
        row.location,
        this.managerName(row.managerId),
        this.managerOf(row.managerId)?.code ?? '',
        this.teamSeats(row.id).map((seat) => seat.name).join(', ') || 'Unassigned',
        this.reportingLevel(row),
        row.status,
      ]
        .map((value) => `"${value.replaceAll('"', '""')}"`)
        .join(','),
    );
    const blob = new Blob([[header.join(','), ...lines].join('\n')], { type: 'text/csv' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'reporting-structure.csv';
    link.click();
    URL.revokeObjectURL(link.href);
  }

  private applyFilters(rows: readonly ReportingPerson[]): ReportingPerson[] {
    const term = this.search().trim().toLowerCase();
    return rows.filter((row) => {
      if (this.department() !== 'All' && row.department !== this.department()) return false;
      if (this.designation() !== 'All' && row.designation !== this.designation()) return false;
      if (this.location() !== 'All' && row.location !== this.location()) return false;
      if (this.status() !== 'All' && row.status !== this.status()) return false;
      const seats = this.teamSeats(row.id);
      if (this.teamFilter() === 'none' && seats.length > 0) return false;
      if (typeof this.teamFilter() === 'number' && !seats.some((seat) => seat.teamId === this.teamFilter())) return false;
      if (this.health() === 'manager' && this.activeManager(row)) return false;
      if (this.health() === 'team' && seats.length > 0) return false;
      if (this.health() === 'lead' && !this.onTeamWithoutLead(row.id)) return false;
      if (this.health() === 'issues' && !this.hasMappingIssue(row)) return false;
      if (!term) return true;
      const manager = this.managerOf(row.managerId);
      return `${row.code} ${row.name} ${manager?.name ?? ''} ${manager?.code ?? ''}`.toLowerCase().includes(term);
    });
  }

  private onTeamWithoutLead(employeeId: number): boolean {
    return this.teamRows().some(
      (team) => !this.leadIsActive(team) && (team.teamLeadEmployeeId === employeeId || team.memberIds.includes(employeeId)),
    );
  }

  private teamMatchesFilters(team: ReportingTeam): boolean {
    if (this.location() !== 'All' && team.location !== this.location()) return false;
    if (this.teamFilter() === 'none') return false;
    if (typeof this.teamFilter() === 'number' && team.id !== this.teamFilter()) return false;
    const lead = this.managerOf(team.teamLeadEmployeeId);
    if (this.department() !== 'All' && lead?.department !== this.department()) return false;
    if (this.designation() !== 'All' && lead?.designation !== this.designation()) return false;
    if (this.status() !== 'All' && (lead?.status ?? 'Inactive') !== this.status()) return false;
    const term = this.search().trim().toLowerCase();
    if (!term) return true;
    return `${team.name} ${team.teamType} ${team.teamLeadName} ${lead?.code ?? ''}`.toLowerCase().includes(term);
  }

  private sortValue(row: ReportingPerson, key: SortKey): string {
    if (key === 'manager') return this.managerName(row.managerId);
    if (key === 'team') return this.teamSeats(row.id)[0]?.name ?? '';
    if (key === 'level') return this.reportingLevel(row);
    if (key === 'status') return row.status;
    return row.name;
  }

  private placeOnTeam(employeeIds: number[], teamId: number): void {
    const target = this.teamRows().find((team) => team.id === teamId);
    if (!target) return;
    const moving = employeeIds.filter((id) => id !== target.teamLeadEmployeeId && !target.memberIds.includes(id));
    if (!moving.length) {
      this.snackBar.open('Those employees are already on this team.', 'Close', { duration: 2500 });
      return;
    }
    const steps: { teamId: number; add: boolean; ids: number[] }[] = [{ teamId, add: true, ids: moving }];
    from(steps)
      .pipe(
        concatMap((step) =>
          this.reporting.team(step.teamId).pipe(
            concatMap((record) => {
              const members = new Set(record.members.map((member) => member.employeeId));
              for (const id of step.ids) {
                if (step.add && id !== record.teamLeadEmployeeId) members.add(id);
                if (!step.add) members.delete(id);
              }
              return this.reporting.setTeamMembers(step.teamId, record.rowVersion, [...members]);
            }),
          ),
        ),
        last(),
        catchError((error: HttpErrorResponse) => {
          const detail = error.error?.detail;
          this.snackBar.open(typeof detail === 'string' ? detail : 'The team could not be updated.', 'Close', { duration: 4000 });
          this.reload();
          return EMPTY;
        }),
      )
      .subscribe(() => {
        this.selected.set([]);
        this.reload();
        this.snackBar.open('Team assignment saved. Reporting managers were not changed.', 'Close', { duration: 2500 });
      });
  }
}

function unique(values: string[]): string[] {
  return [...new Set(values)].sort((left, right) => left.localeCompare(right));
}
