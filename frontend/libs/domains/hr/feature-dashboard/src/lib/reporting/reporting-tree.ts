import { DecimalPipe, NgTemplateOutlet } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, NgZone, OnDestroy, computed, effect, inject, signal, viewChild } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { HasPermission } from '@trishul/core-auth';
import { MatDialog } from '@angular/material/dialog';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatIcon } from '@angular/material/icon';
import { ReportingApi, ReportingPerson, ReportingTeam } from '@trishul/hr-data-access';
import { ReportingAssignDialog } from './reporting-assign.dialog';
import { ReportingDetail } from './reporting-detail';
import { ReportingRemoveDialog } from './reporting-remove.dialog';
import { ReportingDemoStore, WIDE_SPAN, laterThanToday } from './reporting.store';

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
}

type TreeNode = PersonNode | TeamNode;

interface TreeCriteria {
  search: string;
  department: string;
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
    RouterLink,
    HasPermission,
    MatButton,
    MatIconButton,
    MatIcon,
    ReportingDetail,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './reporting-tree.html',
  styleUrl: './reporting-tree.scss',
})
export class ReportingTree implements AfterViewInit, OnDestroy {
  private readonly host = inject(ElementRef<HTMLElement>);
  private readonly zone = inject(NgZone);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  private readonly reporting = inject(ReportingApi);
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
  protected readonly location = signal('All');
  protected readonly status = signal<'All' | 'Active' | 'Inactive'>('All');
  protected readonly collapsed = signal<ReadonlySet<string>>(new Set());
  protected readonly zoom = signal(1);
  protected readonly selectedId = signal<number | null>(null);
  protected readonly teamRoot = signal<number | null>(null);
  protected readonly cardWidth = signal(200);
  protected readonly wideSpan = WIDE_SPAN;
  protected readonly unassignedOpen = signal(true);
  protected readonly links = signal<readonly string[]>([]);
  protected readonly board = signal({ w: 0, h: 0 });

  protected readonly departments = computed(() => choices(this.people().map((person) => person.department)));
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
    const forest = scopeTeam(this.forest(), mode === 'team' ? null : this.teamRoot());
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
    if (canvas) this.resize.observe(canvas);
    if (stage) this.resize.observe(stage);
    this.draw();
  }

  ngOnDestroy(): void {
    this.resize?.disconnect();
    this.resize = null;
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
    this.zoom.update((value) => clamp(Math.round((value + delta) * 10) / 10));
  }

  protected fit(): void {
    this.zoom.set(1);
    requestAnimationFrame(() => this.zone.run(() => this.draw()));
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
    this.selectedTeam.set(this.selectedTeam()?.id === team.id ? null : team);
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
    this.location.set('All');
    this.status.set('All');
    this.teamFilter.set('All');
    this.kind.set('all');
    this.selectedId.set(null);
    this.selectedTeam.set(null);
    this.teamRoot.set(null);
  }

  /** Hierarchy Type is the structure. All and Manager use reporting lines; Team uses team membership. */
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
    if (size.w === w && size.h === h && current.length === paths.length && current.every((path, index) => path === paths[index])) return;
    this.board.set({ w, h });
    this.links.set(paths);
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
  if (fits(200)) return 200;
  if (!fits(148)) return 148;
  let low = 148;
  let high = 200;
  while (high - low > 1) {
    const mid = Math.round((low + high) / 2);
    if (fits(mid)) low = mid;
    else high = mid;
  }
  return low;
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
  for (const team of [...teams].sort((left, right) => left.name.localeCompare(right.name))) {
    const seen = new Set<number>();
    const members = team.memberIds
      .filter((id) => (seen.has(id) ? false : !!seen.add(id)))
      .map((id) => byId.get(id))
      .filter((person): person is ReportingPerson => !!person && person.id !== team.teamLeadEmployeeId)
      .sort(byName);
    const lead = byId.get(team.teamLeadEmployeeId) ?? null;
    const memberNodes: PersonNode[] = members.map((person) => ({
      kind: 'person',
      key: `m-${team.id}-${person.id}`,
      person,
      depth: 3,
      children: [],
      direct: 0,
      team: 0,
    }));
    const leadNode: PersonNode | null = lead
      ? {
          kind: 'person',
          key: `lead-${team.id}`,
          person: lead,
          depth: 2,
          children: memberNodes,
          direct: memberNodes.length,
          team: 0,
        }
      : null;
    roots.push({
      kind: 'team',
      key: `t-${team.id}`,
      team,
      depth: 1,
      children: leadNode ? [leadNode] : [],
      linked: lead ? [] : members,
      direct: leadNode ? 1 : 0,
      size: members.length,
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
): PersonNode {
  const next = new Set(ancestors);
  next.add(person.id);
  const children = (grouped.get(person.id) ?? [])
    .filter((child) => !next.has(child.id))
    .slice()
    .sort(byName)
    .map((child) => personNode(child, depth + 1, grouped, next));
  return { kind: 'person', key: `e-${person.id}`, person, depth, children, direct: children.length, team: 0 };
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
    if (children.length === 0 && linked.length === 0) return [];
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
  if (criteria.location !== 'All' && person.location !== criteria.location) return false;
  if (criteria.status !== 'All' && person.status !== criteria.status) return false;
  if (criteria.selectedIds && !criteria.selectedIds.has(person.id)) return false;
  return true;
}

function byNode(left: TreeNode, right: TreeNode): number {
  const name = (node: TreeNode) => (node.kind === 'person' ? node.person.name : node.team.name);
  return name(left).localeCompare(name(right));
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
  return Math.min(1.4, Math.max(0.5, value));
}
