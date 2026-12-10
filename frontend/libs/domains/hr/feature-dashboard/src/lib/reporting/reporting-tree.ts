import { DecimalPipe, NgTemplateOutlet } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, NgZone, OnDestroy, computed, effect, inject, output, signal, viewChild } from '@angular/core';
import { MatIconButton } from '@angular/material/button';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatDialog } from '@angular/material/dialog';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatIcon } from '@angular/material/icon';
import { AuthStore } from '@trishul/core-auth';
import { ReportingApi, ReportingPerson, ReportingTeam } from '@trishul/hr-data-access';
import { confirmAction } from '@trishul/shared-ui';
import { ReportingAssignDialog } from './reporting-assign.dialog';
import { ReportingHistoryDialog } from './reporting-history.dialog';
import { ReportingMoveDialog, ReportingMoveResult } from './reporting-move.dialog';
import { ReportingRemoveDialog } from './reporting-remove.dialog';
import { ReportingTeamActionDialog, TeamActionResult } from './reporting-team-action.dialog';
import { ReportingDemoStore, WIDE_SPAN, laterThanToday, reportsThrough } from './reporting.store';

interface DragCard {
  employeeId: number;
  teamId: number | null;
}

interface MoveAction {
  kind: 'manager' | 'team' | 'unteam';
  employeeId: number;
  managerId?: number;
  fromTeamId?: number | null;
  toTeamId?: number;
  teamId?: number;
}

interface DropHover {
  key: string;
  ok: boolean;
  label: string;
  action: MoveAction | null;
}

interface PersonNode {
  kind: 'person';
  key: string;
  person: ReportingPerson;
  depth: number;
  children: TreeNode[];
  direct: number;
  team: number;
}

interface TeamNode {
  kind: 'team';
  key: string;
  team: ReportingTeam;
  depth: number;
  children: TreeNode[];
  linked: ReportingPerson[];
  direct: number;
  size: number;
  /** Set when the configured lead is missing or inactive and cannot join this team's filtered tree. */
  leadWarning: string | null;
}

type TreeNode = PersonNode | TeamNode;

interface TreeCriteria {
  search: string;
  department: string;
  designation: string;
  managerId: number | 'All';
  location: string;
  status: 'All' | 'Active' | 'Inactive';
  teamId: number | 'All';
  /** Lead and members of the selected team. Null means every team. */
  selectedIds: ReadonlySet<number> | null;
  names: ReadonlyMap<number, string>;
  teamNames: ReadonlyMap<number, string>;
}

@Component({
  selector: 'trishul-reporting-tree',
  imports: [
    DecimalPipe,
    NgTemplateOutlet,
    MatIconButton,
    MatIcon,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './reporting-tree.html',
  styleUrl: './reporting-tree.scss',
})
export class ReportingTree implements AfterViewInit, OnDestroy {
  readonly inspectPerson = output<number>();
  readonly inspectTeam = output<number>();
  private readonly host = inject(ElementRef<HTMLElement>);
  private readonly zone = inject(NgZone);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  private readonly reporting = inject(ReportingApi);
  private readonly auth = inject(AuthStore);
  private readonly store = inject(ReportingDemoStore);
  private readonly canvas = viewChild<ElementRef<HTMLElement>>('canvas');
  private readonly stage = viewChild<ElementRef<HTMLElement>>('stage');
  private resize: ResizeObserver | null = null;
  private lastFit = 0;
  private layoutKey = '';

  protected readonly people = this.store.people;
  protected readonly orgTeams = this.store.teams;
  protected readonly kind = signal<'all' | 'manager' | 'team'>('all');
  protected readonly teamFilter = signal<number | 'All'>('All');
  protected readonly searchInput = signal('');
  protected readonly selectedTeam = signal<ReportingTeam | null>(null);
  protected readonly loading = this.store.loading;
  protected readonly loadError = this.store.error;
  private collapsedFor = '';
  protected readonly search = signal('');
  protected readonly department = signal('All');
  protected readonly designation = signal('All');
  protected readonly managerFilter = signal<number | 'All'>('All');
  protected readonly location = signal('All');
  protected readonly status = signal<'All' | 'Active' | 'Inactive'>('All');
  protected readonly collapsed = signal<ReadonlySet<string>>(new Set());
  protected readonly zoom = signal(1);
  protected readonly poolOpen = signal(false);
  private userZoom = false;
  protected readonly selectedId = signal<number | null>(null);
  protected readonly teamRoot = signal<number | null>(null);
  protected readonly cardWidth = signal(200);
  protected readonly wideSpan = WIDE_SPAN;
  protected readonly unassignedOpen = signal(true);
  protected readonly unassignedQuery = signal('');
  protected readonly dragEnabled = signal(false);
  protected readonly dragging = signal<DragCard | null>(null);
  protected readonly hover = signal<DropHover | null>(null);
  protected readonly menuPerson = signal<ReportingPerson | null>(null);
  protected readonly menuTeamId = signal<number | null>(null);
  private suppressClick = false;
  private preview: HTMLElement | null = null;
  private pointerMove: ((event: PointerEvent) => void) | null = null;
  private pointerUp: ((event: PointerEvent) => void) | null = null;
  protected canManagePeople(): boolean {
    return this.auth.hasAnyPermission(['core.employee.manage', 'hr.organization.manage']);
  }

  protected canManageTeam(): boolean {
    return this.auth.hasPermission('core.team.manage');
  }
  protected readonly links = signal<readonly string[]>([]);
  protected readonly board = signal({ w: 0, h: 0 });
  protected readonly scaled = computed(() => ({
    w: Math.max(1, Math.round((this.board().w || 1) * this.zoom())),
    h: Math.max(1, Math.round((this.board().h || 1) * this.zoom())),
  }));

  protected readonly departments = computed(() => choices(this.people().map((person) => person.department)));
  protected readonly designations = computed(() => choices(this.people().map((person) => person.designation)));
  protected readonly managers = computed(() =>
    this.people()
      .filter((person) => this.people().some((row) => row.managerId === person.id))
      .slice()
      .sort((left, right) => left.name.localeCompare(right.name)),
  );
  protected readonly locations = computed(() =>
    choices([...this.people().map((person) => person.location), ...this.orgTeams().map((team) => team.location)]),
  );
  protected readonly teamChoices = computed(() => [...this.orgTeams()].sort((left, right) => left.name.localeCompare(right.name)));

  /** Lead and member seats from the loaded teams. One employee can belong to more than one team. */
  protected readonly membership = computed(() => {
    const map = new Map<number, { id: number; name: string; lead: boolean }[]>();
    for (const team of this.orgTeams()) {
      const add = (id: number, lead: boolean): void => {
        const list = map.get(id) ?? [];
        if (!list.some((seat) => seat.id === team.id)) list.push({ id: team.id, name: team.name, lead });
        map.set(id, list);
      };
      add(team.teamLeadEmployeeId, true);
      for (const id of team.memberIds) add(id, false);
    }
    return map;
  });

  protected readonly view = computed(() => {
    const criteria = this.criteria();
    const mode = this.kind();
    const managerId = this.managerFilter();
    const focusId = mode === 'team' ? null : managerId === 'All' ? this.teamRoot() : managerId;
    const forest = scopeTeam(this.forest(), focusId);
    const active = isFiltering(criteria);
    const unassigned = mode === 'all' ? forest.unassigned.filter((person) => !active || personMatches(person, criteria, false)) : [];
    if (!active) return { roots: forest.roots, unassigned, active };
    return {
      roots: forest.roots.flatMap((root) => prune(root, criteria)).map(recount),
      unassigned,
      active,
    };
  });

  protected readonly detail = computed(() => {
    const id = this.selectedId();
    const person = this.people().find((row) => row.id === id);
    if (!person) return null;
    const node = findPerson(this.forest().roots, person.id);
    const manager = person.managerId == null ? null : this.people().find((row) => row.id === person.managerId) ?? null;
    return { person, manager, node };
  });

  constructor() {
    effect((onCleanup) => {
      const value = this.searchInput();
      const handle = setTimeout(() => {
        if (this.search() !== value) this.search.set(value);
      }, 300);
      onCleanup(() => clearTimeout(handle));
    });
    effect(() => {
      const mode = this.kind() === 'team' ? 'teams' : 'reporting';
      const people = this.people();
      const teams = this.orgTeams();
      const key = `${mode}|${people.length}|${teams.map((team) => team.id).join(',')}`;
      if (key === this.collapsedFor) return;
      this.collapsedFor = key;
      if (people.length <= 40) {
        this.collapsed.set(new Set());
        return;
      }
      if (mode === 'teams') {
        this.collapsed.set(new Set(teams.map((team) => `t-${team.id}`)));
        return;
      }
      const ids = new Set<string>();
      const walk = (node: TreeNode): void => {
        if (node.depth >= 2 && (node.children.length > 0 || (node.kind === 'team' && node.linked.length > 0))) ids.add(node.key);
        node.children.forEach(walk);
      };
      buildReportingForest(people).roots.forEach(walk);
      this.collapsed.set(ids);
    });
    effect(() => {
      this.view();
      this.collapsed();
      queueMicrotask(() => this.draw());
    });
    effect(() => {
      const id = this.teamRoot();
      if (id != null && !this.people().some((person) => person.id === id)) this.teamRoot.set(null);
    });
    effect(() => {
      const active = isFiltering(this.criteria());
      if (!active) return;
      queueMicrotask(() => {
        this.host.nativeElement.querySelector('.card.hit')?.scrollIntoView({ block: 'nearest', inline: 'center' });
      });
    });
  }

  ngAfterViewInit(): void {
    const canvas = this.canvas()?.nativeElement;
    const stage = this.stage()?.nativeElement;
    this.resize = new ResizeObserver(() => this.zone.run(() => this.draw()));
    if (canvas) {
      this.resize.observe(canvas);
      canvas.addEventListener('wheel', this.onWheel, { passive: false });
    }
    if (stage) this.resize.observe(stage);
    this.draw();
  }

  ngOnDestroy(): void {
    this.canvas()?.nativeElement.removeEventListener('wheel', this.onWheel);
    this.resize?.disconnect();
    this.resize = null;
    this.releasePointer();
    this.hidePreview();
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

  protected hit(person: ReportingPerson): boolean {
    return this.view().active && personMatches(person, this.criteria(), false);
  }

  protected teamHit(team: ReportingTeam): boolean {
    if (!this.view().active) return false;
    const criteria = this.criteria();
    return teamNameMatches(team, criteria) || this.teamMembers(team).some((person) => personMatches(person, criteria, false));
  }

  protected hierarchy(): 'reporting' | 'teams' {
    return this.kind() === 'team' ? 'teams' : 'reporting';
  }

  protected subtitle(person: ReportingPerson): string {
    if (this.kind() !== 'all') return person.designation;
    const teams = this.teamLabel(person.id);
    return teams ? `${person.designation} · ${teams}` : person.designation;
  }

  /** Designation plus the role on this team. Membership stays visible while the tree follows reporting lines. */
  protected teamSubtitle(person: ReportingPerson, teamId: number): string {
    const role = this.isTeamLead(person.id, teamId) ? 'Team Lead' : 'Member';
    return `${person.designation} · ${role}`;
  }

  protected isTeamLead(personId: number, teamId: number | null): boolean {
    if (teamId == null) return false;
    return this.orgTeams().some((team) => team.id === teamId && team.teamLeadEmployeeId === personId);
  }

  protected teamLabel(id: number): string {
    return (this.membership().get(id) ?? []).map((seat) => (seat.lead ? `${seat.name} (Lead)` : seat.name)).join(', ');
  }

  protected opened(node: TreeNode): boolean {
    const expandable = node.children.length > 0 || (node.kind === 'team' && node.linked.length > 0);
    if (this.view().active && expandable) return true;
    return !this.collapsed().has(node.key);
  }

  protected pick(id: number): void {
    this.selectedTeam.set(null);
    this.selectedId.set(id);
    const ancestors = new Set<string>();
    const walk = (node: TreeNode, parents: string[]): boolean => {
      if (node.kind === 'person' && node.person.id === id) {
        parents.forEach((parent) => ancestors.add(parent));
        return true;
      }
      if (node.kind === 'team' && node.linked.some((person) => person.id === id)) {
        parents.forEach((parent) => ancestors.add(parent));
        ancestors.add(node.key);
        return true;
      }
      return node.children.some((child) => walk(child, [...parents, node.key]));
    };
    this.forest().roots.forEach((root) => walk(root, []));
    if (ancestors.size) {
      this.collapsed.update((current) => {
        const next = new Set(current);
        ancestors.forEach((parent) => next.delete(parent));
        return next;
      });
    }
    queueMicrotask(() => this.focusCard(id));
    this.inspectPerson.emit(id);
  }

  protected closePanel(): void {
    this.selectedId.set(null);
  }

  protected toggle(event: Event, key: string): void {
    event.stopPropagation();
    this.collapsed.update((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  protected expandAll(): void {
    this.collapsed.set(new Set());
  }

  protected collapseAll(): void {
    const ids = new Set<string>();
    const walk = (node: TreeNode): void => {
      if (node.children.length > 0 || (node.kind === 'team' && node.linked.length > 0)) ids.add(node.key);
      node.children.forEach(walk);
    };
    this.forest().roots.forEach(walk);
    this.collapsed.set(ids);
  }

  protected zoomBy(delta: number): void {
    this.userZoom = true;
    this.zoom.update((value) => clamp(Math.round((value + delta) * 10) / 10));
  }

  protected resetZoom(): void {
    this.userZoom = true;
    this.zoom.set(1);
  }

  protected fit(): void {
    this.userZoom = false;
    const next = this.fitScale();
    if (next != null) this.zoom.set(next);
  }

  protected toggleFullscreen(): void {
    const element = this.host.nativeElement;
    if (document.fullscreenElement) void document.exitFullscreen();
    else void element.requestFullscreen();
  }

  protected startPan(event: PointerEvent): void {
    if (event.button !== 0 || this.dragging()) return;
    const target = event.target;
    if (target instanceof Element && target.closest('.card, .member-card, .who, button, a, input, select, textarea')) return;
    const canvas = this.canvas()?.nativeElement;
    if (!canvas) return;
    const originX = event.clientX;
    const originY = event.clientY;
    const left = canvas.scrollLeft;
    const top = canvas.scrollTop;
    const move = (ev: PointerEvent): void => {
      canvas.scrollLeft = left - (ev.clientX - originX);
      canvas.scrollTop = top - (ev.clientY - originY);
    };
    const up = (): void => {
      document.removeEventListener('pointermove', move);
      document.removeEventListener('pointerup', up);
    };
    document.addEventListener('pointermove', move);
    document.addEventListener('pointerup', up);
  }

  private readonly onWheel = (event: WheelEvent): void => {
    event.preventDefault();
    this.zone.run(() => this.zoomBy(event.deltaY > 0 ? -0.1 : 0.1));
  };

  private fitScale(): number | null {
    const canvas = this.canvas()?.nativeElement;
    const stage = this.stage()?.nativeElement;
    if (!canvas || !stage || stage.scrollWidth < 40 || canvas.clientWidth < 80) return null;
    const width = (canvas.clientWidth - 24) / stage.scrollWidth;
    const height = (canvas.clientHeight - 24) / Math.max(stage.scrollHeight, 1);
    return clamp(Math.min(1, width, height));
  }

  protected showTeam(id: number): void {
    this.teamRoot.set(id);
    this.collapsed.update((current) => {
      const next = new Set(current);
      next.delete(`e-${id}`);
      return next;
    });
  }

  protected clearTeam(): void {
    this.teamRoot.set(null);
  }

  protected canFocusTeam(): boolean {
    const id = this.selectedId();
    if (id == null || this.teamRoot() === id) return false;
    return (findPerson(this.forest().roots, id)?.direct ?? 0) > 0;
  }

  protected pickTeam(team: ReportingTeam): void {
    this.selectedId.set(null);
    this.selectedTeam.set(team);
    this.inspectTeam.emit(team.id);
  }

  protected closeTeam(): void {
    this.selectedTeam.set(null);
  }

  protected teamMembers(team: ReportingTeam): ReportingPerson[] {
    const rows = new Map(this.people().map((person) => [person.id, person]));
    const lead = rows.get(team.teamLeadEmployeeId);
    const members = team.memberIds.map((id) => rows.get(id)).filter((person): person is ReportingPerson => !!person);
    return lead ? [lead, ...members.filter((person) => person.id !== lead.id)] : members;
  }

  protected reportsTo(person: ReportingPerson): string {
    if (person.managerId == null) return 'No reporting manager';
    const manager = this.people().find((row) => row.id === person.managerId);
    return manager ? `Reports to ${this.shown(manager.name)}` : 'Reports to another manager';
  }

  protected teamName(id: number): string {
    const person = this.people().find((row) => row.id === id);
    return person ? this.shown(person.name) : 'this manager';
  }

  protected later(person: ReportingPerson): boolean {
    return laterThanToday(person.managerEffectiveFrom);
  }

  protected cardTitle(node: PersonNode): string | null {
    const notes: string[] = [];
    if (node.direct >= WIDE_SPAN) notes.push(`Wide span of control: ${node.direct} direct reports`);
    if (this.later(node.person)) notes.push(`Manager change starts ${this.day(node.person.managerEffectiveFrom)}`);
    return notes.length ? notes.join('. ') : null;
  }

  protected day(value: string | null | undefined): string {
    if (!value) return '';
    const [year, month, day] = value.slice(0, 10).split('-');
    return year && month && day ? `${day}-${month}-${year}` : value;
  }

  protected exportBranch(): void {
    const header = ['Employee ID', 'Name', 'Designation', 'Department', 'Location', 'Reporting Manager', 'Level', 'Direct Reports', 'Status'];
    const lines = this.exportPeople().map((row) => {
      const manager = row.managerId == null ? 'Not assigned' : this.people().find((person) => person.id === row.managerId)?.name ?? 'Not assigned';
      const direct = String(this.people().filter((person) => person.managerId === row.id).length);
      return [row.code, row.name, row.designation, row.department, row.location, manager, row.level, direct, row.status]
        .map((value) => `"${value.replaceAll('"', '""')}"`)
        .join(',');
    });
    const blob = new Blob([[header.join(','), ...lines].join('\n')], { type: 'text/csv' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'reporting-team.csv';
    link.click();
    URL.revokeObjectURL(link.href);
  }

  protected refresh(): void {
    this.store.reload(this.reporting);
  }

  protected filtering(): boolean {
    return this.loading() || this.searchInput() !== this.search();
  }

  protected reportsOf(node: PersonNode | null): ReportingPerson[] {
    return node?.children.flatMap((child) => (child.kind === 'person' ? [child.person] : [])) ?? [];
  }

  protected chain(person: ReportingPerson): ReportingPerson[] {
    const rows: ReportingPerson[] = [];
    const seen = new Set<number>();
    let current = person.managerId;
    while (current != null && !seen.has(current)) {
      seen.add(current);
      const manager = this.people().find((row) => row.id === current);
      if (!manager) break;
      rows.unshift(manager);
      current = manager.managerId;
    }
    return rows;
  }

  protected focusCard(id: number): void {
    this.host.nativeElement.querySelector(`[data-person="${id}"]`)?.scrollIntoView({ block: 'nearest', inline: 'center' });
  }

  protected clearFilters(): void {
    this.searchInput.set('');
    this.search.set('');
    this.department.set('All');
    this.designation.set('All');
    this.managerFilter.set('All');
    this.location.set('All');
    this.status.set('All');
    this.teamFilter.set('All');
    this.kind.set('all');
    this.selectedId.set(null);
    this.selectedTeam.set(null);
    this.teamRoot.set(null);
  }

  /** Hierarchy Type is the structure. All and Manager use reporting lines; Team nests each team's members by their reporting manager. */
  protected setKind(mode: 'all' | 'manager' | 'team'): void {
    if (this.kind() === mode) return;
    this.kind.set(mode);
    this.selectedId.set(null);
    this.selectedTeam.set(null);
    this.teamRoot.set(null);
  }

  protected setHierarchy(mode: 'reporting' | 'teams'): void {
    if (mode === 'teams') this.setKind('team');
    else if (this.kind() === 'team') this.setKind('all');
    else {
      this.selectedId.set(null);
      this.selectedTeam.set(null);
      this.teamRoot.set(null);
    }
  }

  private forest(): { roots: TreeNode[]; unassigned: ReportingPerson[] } {
    if (this.kind() === 'team') return buildTeamForest(this.people(), this.orgTeams());
    return buildReportingForest(this.people());
  }

  protected visibleUnassigned(): ReportingPerson[] {
    const term = this.unassignedQuery().trim().toLowerCase();
    const rows = this.view().unassigned;
    if (!term) return rows;
    return rows.filter((person) => `${person.code} ${person.name} ${person.designation} ${person.department}`.toLowerCase().includes(term));
  }

  protected teamSeat(personId: number): ReportingTeam | null {
    return this.orgTeams().find((team) => team.status === 'Active' && (team.teamLeadEmployeeId === personId || team.memberIds.includes(personId))) ?? null;
  }

  protected dropState(key: string): 'ok' | 'bad' | null {
    const hover = this.hover();
    if (!this.dragging() || !hover || hover.key !== key) return null;
    return hover.ok ? 'ok' : 'bad';
  }

  protected armDrag(event: PointerEvent, person: ReportingPerson, teamId: number | null): void {
    if (!this.dragEnabled() || event.button !== 0) return;
    const target = event.target;
    if (target instanceof Element && target.closest('.more, .chevron, input, select, textarea')) return;
    const startX = event.clientX;
    const startY = event.clientY;
    this.releasePointer();
    const move = (ev: PointerEvent): void => {
      if (!this.dragging()) {
        if (Math.hypot(ev.clientX - startX, ev.clientY - startY) < 6) return;
        this.suppressClick = true;
        this.zone.run(() => this.dragging.set({ employeeId: person.id, teamId }));
        this.showPreview(person, ev.clientX, ev.clientY);
      }
      ev.preventDefault();
      this.movePreview(ev.clientX, ev.clientY);
      const next = this.dropAt(ev.clientX, ev.clientY);
      const prev = this.hover();
      if (prev?.key === next?.key && prev?.ok === next?.ok && prev?.label === next?.label) return;
      this.zone.run(() => this.hover.set(next));
    };
    const up = (ev: PointerEvent): void => {
      this.releasePointer();
      if (!this.dragging()) return;
      const hit = this.dropAt(ev.clientX, ev.clientY);
      this.zone.run(() => {
        this.hover.set(null);
        this.dragging.set(null);
        this.hidePreview();
        if (!hit?.action) {
          if (hit && !hit.ok && hit.key) this.snackBar.open(hit.label, 'Close', { duration: 3500 });
          return;
        }
        this.confirmMove(hit.action);
      });
    };
    this.pointerMove = move;
    this.pointerUp = up;
    document.addEventListener('pointermove', move);
    document.addEventListener('pointerup', up);
    document.addEventListener('pointercancel', up);
  }

  protected openPerson(event: Event, id: number): void {
    if (this.suppressClick) {
      this.suppressClick = false;
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    this.pick(id);
  }

  private releasePointer(): void {
    if (this.pointerMove) document.removeEventListener('pointermove', this.pointerMove);
    if (this.pointerUp) {
      document.removeEventListener('pointerup', this.pointerUp);
      document.removeEventListener('pointercancel', this.pointerUp);
    }
    this.pointerMove = null;
    this.pointerUp = null;
  }

  private showPreview(person: ReportingPerson, x: number, y: number): void {
    this.hidePreview();
    const preview = document.createElement('div');
    preview.textContent = this.shown(person.name);
    preview.style.cssText = 'position:fixed;z-index:80;pointer-events:none;padding:6px 10px;background:#1d4ed8;color:#fff;border-radius:8px;font:600 12px Inter,sans-serif;box-shadow:0 8px 20px rgb(15 23 42 / 20%);';
    document.body.appendChild(preview);
    this.preview = preview;
    this.movePreview(x, y);
  }

  private movePreview(x: number, y: number): void {
    if (!this.preview) return;
    this.preview.style.left = `${x + 14}px`;
    this.preview.style.top = `${y + 14}px`;
  }

  private hidePreview(): void {
    this.preview?.remove();
    this.preview = null;
  }

  private dropAt(x: number, y: number): DropHover | null {
    const drag = this.dragging();
    if (!drag) return null;
    const point = document.elementFromPoint(x, y);
    const node = point instanceof Element ? point.closest<HTMLElement>('[data-drop]') : null;
    if (!node || !this.host.nativeElement.contains(node)) {
      return { key: '', ok: false, label: 'Drop here to reassign', action: null };
    }
    const key = node.dataset['key'] ?? '';
    const kind = node.dataset['drop'];
    if (kind === 'pool') return this.assessPool(drag, key);
    if (kind === 'person') return this.assessManager(drag, Number(node.dataset['person']), key);
    if (kind === 'team') return this.assessTeam(drag, Number(node.dataset['team']), key);
    return { key, ok: false, label: 'Drop here to reassign', action: null };
  }

  private assessManager(drag: DragCard, managerId: number, key: string): DropHover {
    const employee = this.people().find((row) => row.id === drag.employeeId);
    const manager = this.people().find((row) => row.id === managerId);
    const bad = (label: string): DropHover => ({ key, ok: false, label, action: null });
    if (!employee || !manager) return bad('That destination is not available.');
    if (!this.canManagePeople()) return bad('You do not have permission to change reporting managers.');
    if (employee.id === manager.id) return bad('An employee cannot report to themselves.');
    if (manager.status !== 'Active') return bad('Inactive employees cannot be reporting managers.');
    if (employee.managerId === manager.id) return bad('This employee already reports to that manager.');
    if (reportsThrough(this.people(), manager.id, employee.id)) return bad('That move would create a circular reporting line.');
    return {
      key,
      ok: true,
      label: `Drop here to report to ${this.shown(manager.name)}`,
      action: { kind: 'manager', employeeId: employee.id, managerId: manager.id },
    };
  }

  private assessTeam(drag: DragCard, teamId: number, key: string): DropHover {
    const employee = this.people().find((row) => row.id === drag.employeeId);
    const team = this.orgTeams().find((row) => row.id === teamId);
    const bad = (label: string): DropHover => ({ key, ok: false, label, action: null });
    if (!employee || !team) return bad('That team is not available.');
    if (!this.canManageTeam()) return bad('You do not have permission to change team assignments.');
    if (team.status !== 'Active') return bad('Inactive teams cannot take new members.');
    if (team.teamLeadEmployeeId === employee.id) return bad('This employee already leads that team.');
    if (team.memberIds.includes(employee.id)) return bad('This employee is already on that team.');
    return {
      key,
      ok: true,
      label: `Drop here to join ${team.name}`,
      action: { kind: 'team', employeeId: employee.id, fromTeamId: null, toTeamId: team.id },
    };
  }

  private assessPool(drag: DragCard, key: string): DropHover {
    const employee = this.people().find((row) => row.id === drag.employeeId);
    const bad = (label: string): DropHover => ({ key, ok: false, label, action: null });
    if (!employee) return bad('That employee is not available.');
    if (!this.canManageTeam()) return bad('You do not have permission to change team assignments.');
    const dragged = drag.teamId == null ? null : this.orgTeams().find((row) => row.id === drag.teamId) ?? null;
    if (dragged?.teamLeadEmployeeId === employee.id) return bad('Change the team lead before removing them.');
    const team = dragged && dragged.memberIds.includes(employee.id)
      ? dragged
      : this.orgTeams().find((row) => row.status === 'Active' && row.memberIds.includes(employee.id)) ?? null;
    if (!team) return bad('This employee has no team assignment to remove.');
    return {
      key,
      ok: true,
      label: `Drop here to remove from ${team.name}`,
      action: { kind: 'unteam', employeeId: employee.id, teamId: team.id },
    };
  }

  private confirmMove(action: MoveAction): void {
    const employee = this.people().find((row) => row.id === action.employeeId);
    if (!employee) return;
    if (action.kind === 'team' && action.toTeamId != null) {
      const destination = this.orgTeams().find((row) => row.id === action.toTeamId);
      const teamId = action.toTeamId;
      confirmAction(this.dialog, {
        title: 'Add to Another Team',
        message: `Add ${this.shown(employee.name)} to ${destination?.name ?? 'this team'}? Existing team memberships stay in place.`,
        confirmText: 'Confirm',
      }).subscribe((ok) => {
        if (ok) this.saveTeam(employee, teamId);
      });
      return;
    }
    const manager = employee.managerId == null ? null : this.people().find((row) => row.id === employee.managerId) ?? null;
    const nextManager = action.kind === 'manager' ? this.people().find((row) => row.id === action.managerId) ?? null : manager;
    const fromTeam = action.kind === 'team'
      ? this.orgTeams().find((row) => row.id === action.fromTeamId) ?? null
      : action.kind === 'unteam'
        ? this.orgTeams().find((row) => row.id === action.teamId) ?? null
        : this.teamSeat(employee.id);
    const toTeam = action.kind === 'team' ? this.orgTeams().find((row) => row.id === action.toTeamId) ?? null : action.kind === 'unteam' ? null : fromTeam;
    const reportingChange = action.kind === 'manager' && nextManager != null;
    this.dialog
      .open(ReportingMoveDialog, {
        width: '32rem',
        data: {
          title: action.kind === 'unteam' ? 'Remove from Team' : reportingChange ? 'Change Reporting Manager' : 'Confirm Reassignment',
          message: reportingChange
            ? `Are you sure you want to change ${this.shown(employee.name)}'s Reporting Manager to ${this.shown(nextManager.name)}?`
            : '',
          employeeName: this.shown(employee.name),
          employeeCode: employee.code,
          previousManager: manager ? this.shown(manager.name) : 'Unassigned',
          newManager: nextManager ? this.shown(nextManager.name) : 'Unassigned',
          previousTeam: fromTeam?.name ?? 'None',
          newTeam: action.kind === 'unteam' ? 'Unassigned' : toTeam?.name ?? 'Unchanged',
          showTeams: !reportingChange,
          confirmText: action.kind === 'unteam' ? 'Confirm Removal' : 'Confirm',
        },
      })
      .afterClosed()
      .subscribe((result: ReportingMoveResult | null) => {
        if (!result) return;
        if (action.kind === 'manager' && action.managerId != null) this.saveManager(employee, action.managerId, result);
        else if (action.kind === 'team' && action.toTeamId != null) this.saveTeam(employee, action.toTeamId);
        else if (action.kind === 'unteam' && action.teamId != null) this.saveUnteam(employee, action.teamId);
      });
  }

  private saveManager(employee: ReportingPerson, managerId: number, result: ReportingMoveResult, hrOverride = false): void {
    this.reporting
      .assign({
        employeeId: employee.id,
        reportingManagerId: managerId,
        effectiveFrom: result.effectiveFrom,
        remarks: result.reason,
        hrOverride,
      })
      .subscribe({
        next: () => {
          this.refresh();
          this.snackBar.open('Reporting Manager successfully updated.', 'Close', { duration: 2500 });
        },
        error: (error: HttpErrorResponse) => {
          if (!hrOverride && wantsOverride(error)) {
            confirmAction(this.dialog, {
              title: 'Approve hierarchy exception',
              message: `${this.shown(employee.name)} would report to a more junior rank. Approve this exception and save it in reporting history?`,
              confirmText: 'Approve override',
            }).subscribe((ok) => {
              if (ok) this.saveManager(employee, managerId, result, true);
            });
            return;
          }
          this.snackBar.open(problemText(error), 'Close', { duration: 4000 });
        },
      });
  }

  private saveTeam(employee: ReportingPerson, toTeamId: number): void {
    this.reporting.addMember(toTeamId, employee.id).subscribe({
      next: () => {
        this.refresh();
        const team = this.orgTeams().find((row) => row.id === toTeamId);
        this.snackBar.open(`${this.shown(employee.name)} was added to ${team?.name ?? 'the selected team'}.`, 'Close', { duration: 2500 });
      },
      error: (error: HttpErrorResponse) => this.snackBar.open(problemText(error), 'Close', { duration: 4000 }),
    });
  }

  private saveUnteam(employee: ReportingPerson, teamId: number): void {
    this.reporting.team(teamId).subscribe({
      next: (record) => {
        const members = record.members.map((row) => row.employeeId).filter((id) => id !== employee.id && id !== record.teamLeadEmployeeId);
        this.reporting.setTeamMembers(teamId, record.rowVersion, members).subscribe({
          next: () => {
            this.refresh();
            this.snackBar.open(`${this.shown(employee.name)} was removed from the team.`, 'Close', { duration: 2500 });
          },
          error: (error: HttpErrorResponse) => this.snackBar.open(problemText(error), 'Close', { duration: 4000 }),
        });
      },
      error: (error: HttpErrorResponse) => this.snackBar.open(problemText(error), 'Close', { duration: 4000 }),
    });
  }

  protected addToTeam(person: ReportingPerson): void {
    const destinations = this.joinableTeams(person);
    if (!destinations.length) {
      this.snackBar.open(`${this.shown(person.name)} is already on every active team.`, 'Close', { duration: 3500 });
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
    const destinations = this.orgTeams()
      .filter((team) => team.status === 'Active' && team.teamLeadEmployeeId !== person.id)
      .map((team) => ({ id: team.id, name: team.name }));
    const preferred = this.menuTeamId();
    const sourceTeamId = sources.some((team) => team.id === preferred) ? preferred : sources.length === 1 ? sources[0].id : null;
    this.openTeamAction(person, 'move', sources, destinations, sourceTeamId);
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
        data: {
          mode,
          employeeName: this.shown(person.name),
          sourceTeams,
          destinationTeams,
          sourceTeamId,
        },
      })
      .afterClosed()
      .subscribe((result: TeamActionResult | null) => {
        if (!result) return;
        const request = mode === 'add' || result.sourceTeamId == null
          ? this.reporting.addMember(result.destinationTeamId, person.id)
          : this.reporting.transferMember(result.sourceTeamId, person.id, result.destinationTeamId);
        request.subscribe({
          next: () => {
            this.refresh();
            const destination = destinationTeams.find((team) => team.id === result.destinationTeamId)?.name ?? 'the selected team';
            const source = sourceTeams.find((team) => team.id === result.sourceTeamId)?.name;
            const message = mode === 'move' && source
              ? `${this.shown(person.name)} was moved from ${source} to ${destination}.`
              : `${this.shown(person.name)} was added to ${destination}.`;
            this.snackBar.open(message, 'Close', { duration: 2500 });
          },
          error: (error: HttpErrorResponse) => this.snackBar.open(problemText(error), 'Close', { duration: 4000 }),
        });
      });
  }

  private memberTeams(person: ReportingPerson): { id: number; name: string }[] {
    return this.orgTeams()
      .filter((team) => team.status === 'Active' && team.memberIds.includes(person.id))
      .map((team) => ({ id: team.id, name: team.name }));
  }

  private joinableTeams(person: ReportingPerson): { id: number; name: string }[] {
    return this.orgTeams()
      .filter((team) => team.status === 'Active' && team.teamLeadEmployeeId !== person.id && !team.memberIds.includes(person.id))
      .map((team) => ({ id: team.id, name: team.name }));
  }

  protected removeFromTeam(person: ReportingPerson): void {
    const team = this.teamSeat(person.id);
    if (!team || team.teamLeadEmployeeId === person.id) {
      this.snackBar.open('Change the team lead from the team drawer before removing them.', 'Close', { duration: 3500 });
      return;
    }
    const manager = person.managerId == null ? null : this.people().find((row) => row.id === person.managerId);
    confirmAction(this.dialog, {
      title: 'Remove from Team',
      message: `${this.shown(person.name)} (${person.code}) will leave ${team.name}. Reporting manager stays ${manager ? this.shown(manager.name) : 'unassigned'}. The employee record is kept.`,
      confirmText: 'Confirm Removal',
      destructive: true,
    }).subscribe((ok) => {
      if (!ok) return;
      this.reporting.team(team.id).subscribe({
        next: (record) => {
          const members = record.members.map((row) => row.employeeId).filter((id) => id !== person.id && id !== record.teamLeadEmployeeId);
          this.reporting.setTeamMembers(team.id, record.rowVersion, members).subscribe({
            next: () => {
              this.refresh();
              this.snackBar.open(`${this.shown(person.name)} was removed from ${team.name}.`, 'Close', { duration: 2500 });
            },
            error: () => this.snackBar.open('The team assignment could not be ended.', 'Close', { duration: 3500 }),
          });
        },
        error: () => this.snackBar.open('The team could not be loaded.', 'Close', { duration: 3500 }),
      });
    });
  }

  protected assign(person: ReportingPerson): void {
    this.dialog
      .open(ReportingAssignDialog, { data: { employeeId: person.id }, width: '34rem', panelClass: 'reporting-assign-dialog' })
      .afterClosed()
      .subscribe((saved) => {
        if (!saved) return;
        this.refresh();
        this.snackBar.open('Reporting manager updated.', 'Close', { duration: 2500 });
      });
  }

  protected addReportee(person: ReportingPerson): void {
    this.dialog
      .open(ReportingAssignDialog, { data: { managerId: person.id }, width: '34rem', panelClass: 'reporting-assign-dialog' })
      .afterClosed()
      .subscribe((saved) => {
        if (!saved) return;
        this.refresh();
        this.snackBar.open('Reportee added. Team membership was not changed.', 'Close', { duration: 2500 });
      });
  }

  protected showHistory(person: ReportingPerson): void {
    this.dialog.open(ReportingHistoryDialog, {
      data: { employeeId: person.id, name: this.shown(person.name) },
      width: '40rem',
    });
  }

  protected remove(person: ReportingPerson): void {
    const manager = person.managerId == null ? null : this.people().find((row) => row.id === person.managerId) ?? null;
    if (!manager) return;
    const node = findPerson(this.forest().roots, person.id);
    this.dialog
      .open(ReportingRemoveDialog, {
        data: {
          employeeId: person.id,
          employeeName: this.shown(person.name),
          employeeCode: person.code,
          managerName: this.shown(manager.name),
          hasTeam: (node?.direct ?? 0) > 0,
        },
        width: '32rem',
      })
      .afterClosed()
      .subscribe((saved) => {
        if (!saved) return;
        this.refresh();
        this.snackBar.open('Reporting manager removed.', 'Close', { duration: 2500 });
      });
  }

  private criteria(): TreeCriteria {
    const names = new Map(this.people().map((person) => [person.id, person.name]));
    const teamNames = new Map<number, string>();
    for (const [id, seats] of this.membership()) teamNames.set(id, seats.map((seat) => seat.name).join(' '));
    let selectedIds: Set<number> | null = null;
    if (this.teamFilter() !== 'All') {
      selectedIds = new Set<number>();
      const team = this.orgTeams().find((row) => row.id === this.teamFilter());
      if (team) {
        selectedIds.add(team.teamLeadEmployeeId);
        for (const id of team.memberIds) selectedIds.add(id);
      }
    }
    return {
      search: this.search(),
      department: this.department(),
      designation: this.designation(),
      managerId: this.managerFilter(),
      location: this.location(),
      status: this.status(),
      teamId: this.teamFilter(),
      selectedIds,
      names,
      teamNames,
    };
  }

  private exportPeople(): ReportingPerson[] {
    const selected = this.selectedId();
    const full = this.forest();
    if (selected != null) {
      const node = findPerson(full.roots, selected);
      if (node) return flatten(node);
      const person = this.people().find((row) => row.id === selected);
      return person ? [person] : [];
    }
    const visible = this.view();
    return uniquePeople([...visible.roots.flatMap((node) => flatten(node)), ...visible.unassigned]);
  }

  private applyCardWidth(stage: HTMLElement): void {
    const canvas = this.canvas()?.nativeElement;
    if (!canvas || canvas.clientWidth < 240) return;
    const available = canvas.clientWidth - 32;
    const layout = `${this.teamRoot() ?? 0}|${[...this.collapsed()].sort((left, right) => left.localeCompare(right)).join(',')}|${this.view().active}`;
    if (layout === this.layoutKey && this.lastFit > 0 && Math.abs(available - this.lastFit) < 24) return;
    this.layoutKey = layout;
    const width = cardWidthFor(this.view().roots, (node) => this.opened(node), available);
    if (width === this.cardWidth()) {
      this.lastFit = available;
      return;
    }
    this.lastFit = available;
    this.cardWidth.set(width);
    stage.style.setProperty('--card', `${width}px`);
  }

  private draw(): void {
    const stage = this.stage()?.nativeElement;
    if (!stage) return;
    this.applyCardWidth(stage);
    const cards = [...stage.querySelectorAll<HTMLElement>('.card[data-id]')];
    const at = new Map<string, Box>();
    for (const card of cards) at.set(card.dataset['id'] ?? '', box(card, stage));
    const grouped = new Map<string, Box[]>();
    for (const card of cards) {
      const parentId = card.dataset['parent'];
      if (!parentId) continue;
      const child = at.get(card.dataset['id'] ?? '');
      if (!at.has(parentId) || !child) continue;
      const list = grouped.get(parentId) ?? [];
      list.push(child);
      grouped.set(parentId, list);
    }
    const paths: string[] = [];
    for (const [parentId, children] of grouped) {
      const parent = at.get(parentId);
      if (!parent) continue;
      const path = elbow(parent, children);
      if (path) paths.push(path);
    }
    const w = stage.offsetWidth;
    const h = stage.offsetHeight;
    const current = this.links();
    const size = this.board();
    if (size.w === w && size.h === h && current.length === paths.length && current.every((path, index) => path === paths[index])) {
      if (!this.userZoom) this.queueFit();
      return;
    }
    this.board.set({ w, h });
    this.links.set(paths);
    if (!this.userZoom) this.queueFit();
  }

  private queueFit(): void {
    requestAnimationFrame(() => {
      if (this.userZoom) return;
      const next = this.fitScale();
      if (next == null || Math.abs(next - this.zoom()) < 0.03) return;
      this.zone.run(() => this.zoom.set(next));
    });
  }
}

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

function box(el: HTMLElement, root: HTMLElement): Box {
  let x = 0;
  let y = 0;
  let node: HTMLElement | null = el;
  while (node && node !== root) {
    x += node.offsetLeft;
    y += node.offsetTop;
    node = node.offsetParent as HTMLElement | null;
  }
  return { x, y, w: el.offsetWidth, h: el.offsetHeight };
}

function elbow(parent: Box, kids: readonly Box[]): string {
  const start = parent.y + parent.h + 1;
  const stops = kids.map((kid) => kid.y - 1);
  const first = Math.min(...stops);
  if (first - start < 4) return '';
  const mid = Math.round((start + first) / 2);
  const px = Math.round(parent.x + parent.w / 2);
  const centers = kids.map((kid) => Math.round(kid.x + kid.w / 2));
  const left = Math.min(...centers);
  const right = Math.max(...centers);
  if (kids.length === 1 && Math.abs(centers[0] - px) <= 1) return `M ${px} ${start} V ${stops[0]}`;
  const parts = [`M ${px} ${start} V ${mid}`];
  parts.push(`M ${Math.min(left, px)} ${mid} H ${Math.max(right, px)}`);
  kids.forEach((_, index) => {
    if (stops[index] - mid < 1) return;
    parts.push(`M ${centers[index]} ${mid} V ${stops[index]}`);
  });
  return parts.join(' ');
}

function scopeTeam(
  forest: { roots: TreeNode[]; unassigned: ReportingPerson[] },
  id: number | null,
): { roots: TreeNode[]; unassigned: ReportingPerson[] } {
  if (id == null) return forest;
  const node = findPerson(forest.roots, id);
  return node ? { roots: [node], unassigned: [] } : { roots: [], unassigned: [] };
}

function flatten(node: TreeNode): ReportingPerson[] {
  const own = node.kind === 'person' ? [node.person] : [];
  const linked = node.kind === 'team' ? node.linked : [];
  return [...own, ...node.children.flatMap((child) => flatten(child)), ...linked];
}

function uniquePeople(rows: readonly ReportingPerson[]): ReportingPerson[] {
  const seen = new Set<number>();
  return rows.filter((row) => (seen.has(row.id) ? false : !!seen.add(row.id)));
}

function cardWidthFor(roots: readonly TreeNode[], opened: (node: TreeNode) => boolean, available: number): number {
  const fits = (card: number) => forestWidth(roots, opened, card) <= available;
  if (fits(220)) return 220;
  return 200;
}

function forestWidth(roots: readonly TreeNode[], opened: (node: TreeNode) => boolean, card: number): number {
  const width = (node: TreeNode): number => {
    const kids = opened(node) ? node.children : [];
    const inner = kids.reduce((sum, child) => sum + width(child), 0);
    const refs = opened(node) && node.kind === 'team' ? node.linked.length * (card + 8) : 0;
    return Math.max(card + 2, inner + refs) + 6;
  };
  return roots.reduce((sum, root) => sum + width(root), 0);
}

function buildReportingForest(people: readonly ReportingPerson[]): { roots: TreeNode[]; unassigned: ReportingPerson[] } {
  const known = new Set(people.map((person) => person.id));
  const grouped = new Map<number, ReportingPerson[]>();
  for (const person of people) {
    if (person.managerId == null || !known.has(person.managerId)) continue;
    const list = grouped.get(person.managerId) ?? [];
    list.push(person);
    grouped.set(person.managerId, list);
  }
  const reports = (id: number) => grouped.get(id)?.length ?? 0;
  const roots: TreeNode[] = people
    .filter((person) => (person.managerId == null || !known.has(person.managerId)) && reports(person.id) > 0)
    .sort(byName)
    .map((person) => personNode(person, 1, grouped));
  const unassigned = people.filter((person) => (person.managerId == null || !known.has(person.managerId)) && reports(person.id) === 0);
  const placed = new Set<number>();
  const mark = (node: TreeNode): void => {
    if (node.kind !== 'person' || placed.has(node.person.id)) return;
    placed.add(node.person.id);
    node.children.forEach(mark);
  };
  roots.forEach(mark);
  for (const person of people.slice().sort(byName)) {
    if (placed.has(person.id)) continue;
    const outside = person.managerId == null || !known.has(person.managerId);
    if (outside && reports(person.id) === 0) continue;
    const node = personNode(person, 1, grouped);
    roots.push(node);
    mark(node);
  }
  roots.sort(byNode);
  roots.forEach(measure);
  return { roots, unassigned: unassigned.sort(byName) };
}

function buildTeamForest(
  people: readonly ReportingPerson[],
  teams: readonly ReportingTeam[],
): { roots: TreeNode[]; unassigned: ReportingPerson[] } {
  const byId = new Map(people.map((person) => [person.id, person]));
  const roots: TreeNode[] = [];
  for (const team of [...teams].sort((left, right) => left.name.localeCompare(right.name) || left.id - right.id)) {
    const rosterIds = new Set<number>();
    for (const id of team.memberIds) {
      const person = byId.get(id);
      if (person?.status === 'Active') rosterIds.add(person.id);
    }
    // The lead is stored on the team, not as a team_member row. An active lead belongs in this filtered tree.
    const lead = byId.get(team.teamLeadEmployeeId) ?? null;
    const leadWarning = !lead
      ? 'Team lead is missing. Correct the team lead.'
      : lead.status !== 'Active'
        ? 'Team lead is inactive. Correct the team lead.'
        : null;
    if (lead?.status === 'Active') rosterIds.add(lead.id);
    const roster = [...rosterIds].map((id) => byId.get(id)).filter((person): person is ReportingPerson => !!person);
    const leadId = lead?.status === 'Active' ? lead.id : null;
    const parentOf = (person: ReportingPerson): number | null => {
      if (leadId != null && person.id === leadId) return null;
      const managerId = person.managerId;
      if (managerId != null && managerId !== person.id && rosterIds.has(managerId)) return managerId;
      return leadId;
    };
    const grouped = new Map<number, ReportingPerson[]>();
    for (const person of roster) {
      const parent = parentOf(person);
      if (parent == null) continue;
      const list = grouped.get(parent) ?? [];
      list.push(person);
      grouped.set(parent, list);
    }
    const keyOf = (person: ReportingPerson) => `p-${team.id}-${person.id}`;
    const placed = new Set<number>();
    const remember = (node: TreeNode): void => {
      if (node.kind === 'person') placed.add(node.person.id);
      node.children.forEach(remember);
    };
    const direct: PersonNode[] = [];
    for (const person of roster.filter((row) => parentOf(row) == null).sort(byName)) {
      const node = personNode(person, 2, grouped, new Set(), keyOf);
      direct.push(node);
      remember(node);
    }
    for (const person of roster.slice().sort(byName)) {
      if (placed.has(person.id)) continue;
      const node = personNode(person, 2, grouped, new Set(), keyOf);
      direct.push(node);
      remember(node);
    }
    roots.push({
      kind: 'team',
      key: `t-${team.id}`,
      team,
      depth: 1,
      children: direct,
      linked: [],
      direct: 0,
      size: roster.length,
      leadWarning,
    });
  }
  roots.forEach(measure);
  return { roots, unassigned: [] };
}

function personNode(
  person: ReportingPerson,
  depth: number,
  grouped: Map<number, ReportingPerson[]>,
  ancestors: ReadonlySet<number> = new Set(),
  keyOf: (person: ReportingPerson) => string = (row) => `e-${row.id}`,
): PersonNode {
  const next = new Set(ancestors);
  next.add(person.id);
  const children = (grouped.get(person.id) ?? [])
    .filter((child) => !next.has(child.id))
    .slice()
    .sort(byName)
    .map((child) => personNode(child, depth + 1, grouped, next, keyOf));
  return { kind: 'person', key: keyOf(person), person, depth, children, direct: children.length, team: 0 };
}

function measure(node: TreeNode): number {
  const below = node.children.reduce((sum, child) => sum + measure(child), 0);
  const linked = node.kind === 'team' ? node.linked.length : 0;
  const count = below + linked;
  if (node.kind === 'person') {
    node.direct = node.children.filter((child) => child.kind === 'person').length;
    node.team = count;
  } else {
    node.direct = node.children.length;
    node.size = count;
  }
  node.children.sort(byNode);
  return (node.kind === 'person' ? 1 : 0) + count;
}

function prune(node: TreeNode, criteria: TreeCriteria, inherited = false): TreeNode[] {
  if (node.kind === 'team') {
    if (criteria.teamId !== 'All' && node.team.id !== criteria.teamId) return [];
    const named = teamNameMatches(node.team, criteria);
    const children = node.children.flatMap((child) => prune(child, criteria, named));
    const linked = node.linked.filter((person) => personMatches(person, criteria, named));
    if (children.length === 0 && linked.length === 0 && !node.leadWarning) return [];
    return [{ ...node, children, linked }];
  }
  const children = node.children.flatMap((child) => prune(child, criteria, inherited));
  if (personMatches(node.person, criteria, inherited)) return [{ ...node, children }];
  return children;
}

function recount(node: TreeNode): TreeNode {
  const children = node.children.map(recount);
  if (node.kind === 'team') return { ...node, children, direct: children.length, size: children.length + node.linked.length };
  const direct = children.filter((child) => child.kind === 'person').length;
  return { ...node, children, direct, team: direct };
}

function findPerson(nodes: readonly TreeNode[], id: number): PersonNode | null {
  for (const node of nodes) {
    if (node.kind === 'person' && node.person.id === id) return node;
    const child = findPerson(node.children, id);
    if (child) return child;
  }
  return null;
}

function teamNameMatches(team: ReportingTeam, criteria: TreeCriteria): boolean {
  const term = criteria.search.trim().toLowerCase();
  if (!term) return false;
  return `${team.name} ${team.teamType} ${team.teamLeadName}`.toLowerCase().includes(term);
}

function attributesMatch(person: ReportingPerson, criteria: TreeCriteria): boolean {
  if (criteria.department !== 'All' && person.department !== criteria.department) return false;
  if (criteria.designation !== 'All' && person.designation !== criteria.designation) return false;
  if (criteria.location !== 'All' && person.location !== criteria.location) return false;
  if (criteria.status !== 'All' && person.status !== criteria.status) return false;
  if (criteria.selectedIds && !criteria.selectedIds.has(person.id)) return false;
  return true;
}

function nodeName(node: TreeNode): string {
  return node.kind === 'person' ? node.person.name : node.team.name;
}

function byNode(left: TreeNode, right: TreeNode): number {
  return nodeName(left).localeCompare(nodeName(right));
}

function personMatches(person: ReportingPerson, criteria: TreeCriteria, inherited: boolean): boolean {
  if (!attributesMatch(person, criteria)) return false;
  if (inherited) return true;
  const term = criteria.search.trim().toLowerCase();
  if (!term) return true;
  const manager = person.managerId == null ? '' : criteria.names.get(person.managerId) ?? '';
  const teams = criteria.teamNames.get(person.id) ?? '';
  return `${person.code} ${person.name} ${manager} ${teams}`.toLowerCase().includes(term);
}

function isFiltering(criteria: TreeCriteria): boolean {
  return (
    criteria.search.trim() !== '' ||
    criteria.department !== 'All' ||
    criteria.designation !== 'All' ||
    criteria.managerId !== 'All' ||
    criteria.location !== 'All' ||
    criteria.status !== 'All' ||
    criteria.teamId !== 'All'
  );
}

function byName(left: ReportingPerson, right: ReportingPerson): number {
  return left.name.localeCompare(right.name);
}

function choices(values: string[]): string[] {
  return [...new Set(values)].sort((left, right) => left.localeCompare(right));
}

function clamp(value: number): number {
  return Math.min(1.5, Math.max(0.35, Math.round(value * 100) / 100));
}

function wantsOverride(error: HttpErrorResponse): boolean {
  const problem = (error.error ?? {}) as { errors?: Record<string, string[]> };
  return (problem.errors?.['hrOverride']?.length ?? 0) > 0;
}

function problemText(error: HttpErrorResponse): string {
  const problem = (error.error ?? {}) as { detail?: string; errors?: Record<string, string[]> };
  const fields = Object.values(problem.errors ?? {}).flat();
  return fields.join(' ') || problem.detail || 'The assignment could not be saved.';
}
