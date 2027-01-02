import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { AuthStore } from '@trishul/core-auth';
import { PerformanceApi } from '@trishul/hr-data-access';
import { PerformanceDetailDrawer, PerformanceFilterBar, PerformancePageHeader } from './performance.ui';

interface Row {
  [key: string]: unknown;
}

/** KRA Master under Goals & KPIs. Scorecard stays on its own screen. */
@Component({
  selector: 'trishul-kra-page',
  imports: [
    FormsModule,
    MatButton,
    MatIconButton,
    MatFormField,
    MatIcon,
    MatInput,
    MatLabel,
    MatOption,
    MatProgressBar,
    MatSelect,
    MatSlideToggle,
    PerformanceDetailDrawer,
    PerformanceFilterBar,
    PerformancePageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './kra.page.html',
  styleUrl: './kra.page.scss',
})
export class KraPage implements OnInit {
  private readonly api = inject(PerformanceApi);
  private readonly auth = inject(AuthStore);

  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly error = signal('');
  protected readonly message = signal('');
  protected readonly tab = signal<'kra' | 'kpa' | 'kpi'>('kra');
  protected readonly rows = signal<Row[]>([]);
  protected readonly kpaRows = signal<Row[]>([]);
  protected readonly kpiRows = signal<Row[]>([]);
  protected readonly kraOptions = signal<Row[]>([]);
  protected readonly kraFilterOptions = signal<Row[]>([]);
  protected readonly kpaFilterOptions = signal<Row[]>([]);
  protected readonly categories = signal<Row[]>([]);
  protected readonly kpaReady = signal(true);
  protected readonly departments = signal<Row[]>([]);
  protected readonly designations = signal<Row[]>([]);
  protected readonly perspectives = signal<Row[]>([]);
  protected readonly allocation = signal<Row>({});
  protected readonly search = signal('');
  protected readonly departmentId = signal<number | ''>('');
  protected readonly designationId = signal<number | ''>('');
  protected readonly status = signal('active');
  protected readonly kraId = signal<number | ''>('');
  protected readonly kpaId = signal<number | ''>('');
  protected readonly editorOpen = signal(false);
  protected readonly viewOnly = signal(false);
  protected draft: Row = this.blank();
  protected readonly canConfigure = this.auth.hasPermission('hr.performance.configure');
  private readonly allDesignationChoice: Array<number | 'all'> = ['all'];
  private kpiLibrary: Row[] = [];

  protected departmentDesignations(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    return this.designations().filter((item) => {
      const mapped = Number(item['departmentId'] || 0);
      return !mapped || !departmentId || mapped === departmentId;
    });
  }

  protected designationChoice(): Array<number | 'all'> {
    const ids = (this.draft['designationIds'] as Array<number | 'all'>) || [];
    return ids.length ? ids : this.allDesignationChoice;
  }

  protected onDesignationChoice(values: Array<number | 'all'>): void {
    const picked = values || [];
    if (!picked.length || picked[picked.length - 1] === 'all') {
      this.draft['designationIds'] = [];
      return;
    }
    this.draft['designationIds'] = picked.filter((value) => value !== 'all').map(Number);
  }

  protected onDepartmentChange(departmentId: unknown): void {
    this.draft['departmentId'] = departmentId || '';
    const allowed = new Set(this.departmentDesignations().map((item) => Number(item['id'])));
    this.draft['designationIds'] = ((this.draft['designationIds'] as number[]) || []).filter((id) => allowed.has(Number(id)));
    if (this.tab() === 'kpi') {
      const categoryId = Number(this.draft['categoryId'] || 0);
      if (categoryId && !this.kpiCategories().some((item) => Number(item['id']) === categoryId)) {
        this.draft['categoryId'] = '';
      }
    }
  }

  protected addLabel(): string {
    if (this.tab() === 'kpi') return 'Add KPI';
    if (this.tab() === 'kpa') return 'Add KPA';
    return 'Add KRA';
  }

  protected drawerKind(): string {
    if (this.tab() === 'kpi') return 'KPI';
    if (this.tab() === 'kpa') return 'KPA';
    return 'KRA';
  }

  protected drawerSubtitle(): string {
    if (this.draft['code']) return String(this.draft['code']);
    return `${this.drawerKind()} code is generated on save.`;
  }

  ngOnInit(): void {
    this.reload();
  }

  protected subtitle(): string {
    const weight = this.allocation()['weight'];
    if (this.tab() === 'kpi') return 'Each KPI belongs to one KPA. KPI weightages under a KPA total 100%.';
    if (this.tab() === 'kpa') return 'Each KPA belongs to one KRA. KPIs are mapped to a KPA.';
    return weight
      ? `Department and designation KRAs. KPI weightages under a KPA total 100%. Goal Achievement is ${weight}% of the appraisal.`
      : 'Department and designation KRAs mapped to KPAs and the KPI Library.';
  }

  protected kpis(row: Row | null = this.draft): Row[] {
    return ((row?.['kpis'] as Row[]) || []);
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.get('/dashboard').subscribe({
      next: (data) => {
        this.departments.set((data['departments'] as Row[]) || []);
        this.designations.set((data['designations'] as Row[]) || []);
      },
    });
    this.api.get('/kras', {
      search: this.tab() === 'kra' ? this.search() : '',
      departmentId: this.departmentId(),
      designationId: this.designationId(),
      status: this.tab() === 'kra' ? this.status() : '',
    }).subscribe({
      next: (data) => {
        this.rows.set((data['items'] as Row[]) || []);
        this.kraOptions.set(((data['items'] as Row[]) || []).filter((item) => item['isActive'] !== false));
        this.kraFilterOptions.set((data['items'] as Row[]) || []);
        this.perspectives.set((data['perspectives'] as Row[]) || []);
        this.allocation.set((data['performanceAllocation'] as Row) || {});
        if (this.tab() === 'kra') this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(err?.error?.detail || 'KRA Master could not be loaded.');
      },
    });
    this.api.get('/kpas', {
      search: this.tab() === 'kpa' ? this.search() : '',
      departmentId: this.departmentId(),
      designationId: this.designationId(),
      status: this.tab() === 'kpa' ? this.status() : '',
      kraId: this.tab() === 'kpa' ? this.kraId() : '',
    }).subscribe({
      next: (data) => {
        this.kpaReady.set(true);
        this.kpaRows.set((data['items'] as Row[]) || []);
        if ((data['kras'] as Row[])?.length) this.kraOptions.set(((data['kras'] as Row[]) || []).filter((item) => item['isActive'] !== false));
        this.refreshKpiFilterOptions();
        if (this.tab() === 'kpa') this.loading.set(false);
      },
      error: (err) => {
        this.kpaReady.set(false);
        this.kpaRows.set([]);
        if (this.tab() === 'kpa') {
          this.loading.set(false);
          this.error.set(err?.error?.detail || 'KPA Master could not be loaded.');
        }
      },
    });
    this.api.get('/settings', { includeInactiveParents: true }).subscribe({
      next: (data) => {
        const items = (data['items'] as Row[]) || [];
        this.categories.set(items.filter((item) => item['kind'] === 'category' && item['isActive'] !== false));
        this.kpiLibrary = items.filter((item) => item['kind'] === 'kpi');
        this.kpiRows.set(this.filterKpis(this.kpiLibrary));
        this.refreshKpiFilterOptions();
        if (this.tab() === 'kpi') this.loading.set(false);
      },
      error: (err) => {
        this.kpiLibrary = [];
        this.kpiRows.set([]);
        if (this.tab() === 'kpi') {
          this.loading.set(false);
          this.error.set(err?.error?.detail || 'KPI Master could not be loaded.');
        }
      },
    });
  }

  protected chooseTab(tab: 'kra' | 'kpa' | 'kpi'): void {
    this.tab.set(tab);
    this.close();
    this.reload();
  }

  protected open(row?: Row, view = false): void {
    if (this.tab() === 'kpi') {
      this.openKpi(row, view);
      return;
    }
    if (this.tab() === 'kpa') {
      this.openKpa(row, view);
      return;
    }
    this.viewOnly.set(view);
    this.draft = row
      ? {
          ...row,
          departmentId: row['departmentId'] || '',
          designationIds: (row['designationIds'] as number[]) || [],
          effectiveFrom: String(row['effectiveFrom'] || '').slice(0, 10),
          effectiveTo: String(row['effectiveTo'] || '').slice(0, 10),
          perspectiveCode: row['perspectiveCode'] || '',
        }
      : this.blank();
    this.editorOpen.set(true);
    if (row?.['id']) {
      this.api.get(`/kras/${row['id']}`).subscribe({
        next: (data) => {
          this.draft = {
            ...data,
            departmentId: data['departmentId'] || '',
            designationIds: (data['designationIds'] as number[]) || [],
            effectiveFrom: String(data['effectiveFrom'] || '').slice(0, 10),
            effectiveTo: String(data['effectiveTo'] || '').slice(0, 10),
            perspectiveCode: data['perspectiveCode'] || '',
          };
        },
      });
    }
  }

  protected close(): void {
    this.editorOpen.set(false);
    this.viewOnly.set(false);
    this.draft = this.blank();
  }

  protected save(): void {
    if (this.tab() === 'kpi') {
      this.saveKpi();
      return;
    }
    if (this.tab() === 'kpa') {
      this.saveKpa();
      return;
    }
    if (!String(this.draft['name'] || '').trim()) {
      this.error.set('KRA name is required.');
      return;
    }
    this.busy.set(true);
    const kraDraft = { ...this.draft };
    delete kraDraft['weight'];
    this.api.post('/kras', {
      ...kraDraft,
      departmentId: this.draft['departmentId'] || null,
      effectiveFrom: this.draft['effectiveFrom'] || this.today(),
      effectiveTo: this.draft['effectiveTo'] || '',
      isActive: this.draft['isActive'] !== false,
      designationIds: ((this.draft['designationIds'] as number[]) || []).filter((id) => Number(id) > 0),
    }).subscribe({
      next: () => {
        this.busy.set(false);
        this.message.set('KRA saved.');
        this.error.set('');
        this.close();
        this.reload();
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(err?.error?.detail || 'The KRA was not saved.');
      },
    });
  }

  protected remove(row: Row): void {
    if (!this.canConfigure) return;
    if (this.tab() === 'kpi') {
      this.busy.set(true);
      this.api.post('/settings', { items: [{ kind: 'kpi', id: row['id'], name: row['name'], remove: true }] }).subscribe({
        next: () => {
          this.busy.set(false);
          this.message.set('KPI removed.');
          this.error.set('');
          this.reload();
        },
        error: (err) => {
          this.busy.set(false);
          this.error.set(err?.error?.detail || 'The KPI was not removed.');
        },
      });
      return;
    }
    if (this.tab() !== 'kpa') return;
    this.busy.set(true);
    this.api.post('/kpas', { id: row['id'], remove: true }).subscribe({
      next: () => {
        this.busy.set(false);
        this.message.set('KPA removed.');
        this.error.set('');
        this.reload();
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(err?.error?.detail || 'The KPA was not removed.');
      },
    });
  }

  protected toggle(row: Row): void {
    if (this.tab() === 'kpi') {
      this.api.post('/settings', { items: [this.kpiPayload({ ...row, isActive: row['isActive'] === false })] }).subscribe({
        next: () => {
          this.message.set(row['isActive'] === false ? 'KPI activated.' : 'KPI deactivated.');
          this.error.set('');
          this.reload();
        },
        error: (err) => this.error.set(err?.error?.detail || 'The KPI status was not changed.'),
      });
      return;
    }
    if (this.tab() === 'kpa') {
      this.api.post(`/kpas/${row['id']}/status`, { isActive: row['isActive'] === false }).subscribe({
        next: () => {
          this.message.set(row['isActive'] === false ? 'KPA activated.' : 'KPA deactivated.');
          this.error.set('');
          this.reload();
        },
        error: (err) => this.error.set(err?.error?.detail || 'The KPA status was not changed.'),
      });
      return;
    }
    this.api.post(`/kras/${row['id']}/status`, { isActive: row['isActive'] === false }).subscribe({
      next: () => {
        this.message.set(row['isActive'] === false ? 'KRA activated.' : 'KRA deactivated.');
        this.error.set('');
        this.reload();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The KRA status was not changed.'),
    });
  }

  protected kpasForKra(): Row[] {
    const kraId = Number(this.draft['id'] || 0);
    return this.kpaRows().filter((item) => Number(item['kraId'] || 0) === kraId);
  }

  protected krasForDepartment(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    return this.kraOptions().filter((item) => item['isActive'] !== false && (!departmentId || Number(item['departmentId'] || 0) === departmentId));
  }

  protected kpiCategories(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    return this.categories().filter((item) => !departmentId || Number(item['departmentId'] || 0) === departmentId);
  }

  protected kpiKras(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    const currentId = Number(this.draft['kraId'] || 0);
    const rows = this.kraOptions().filter((item) => item['isActive'] !== false && (!departmentId || !item['departmentId'] || Number(item['departmentId']) === departmentId));
    if (currentId && !rows.some((item) => Number(item['id']) === currentId)) {
      return [...rows, { id: currentId, code: this.draft['kraCode'] || '', name: this.draft['kraName'] || 'Current KRA' }];
    }
    return rows;
  }

  protected kpiKpas(): Row[] {
    const kraId = Number(this.draft['kraId'] || 0);
    const departmentId = Number(this.draft['departmentId'] || 0);
    const currentId = Number(this.draft['kpaId'] || 0);
    const rows = this.kpaRows().filter((item) => item['isActive'] !== false
      && item['kraIsActive'] !== false
      && (!kraId || Number(item['kraId'] || 0) === kraId)
      && (!departmentId || !item['departmentId'] || Number(item['departmentId']) === departmentId));
    if (currentId && !rows.some((item) => Number(item['id']) === currentId)) {
      return [...rows, { id: currentId, code: this.draft['kpaCode'] || '', name: this.draft['kpaName'] || 'Current KPA', kraId: this.draft['kraId'] }];
    }
    return rows;
  }

  protected krasForFilter(): Row[] {
    return this.tab() === 'kpi' ? this.kraFilterOptions() : this.kraOptions();
  }

  protected kpasForFilter(): Row[] {
    const kraId = Number(this.kraId() || 0);
    return this.kpaFilterOptions().filter((item) => !kraId || Number(item['kraId'] || 0) === kraId);
  }

  protected onKpaKra(kraId: unknown): void {
    this.draft['kraId'] = kraId;
    const kra = this.kraOptions().find((item) => Number(item['id']) === Number(kraId));
    this.draft['departmentId'] = kra?.['departmentId'] || '';
    this.draft['perspectiveName'] = kra?.['perspectiveName'] || '';
    this.draft['perspectiveCode'] = kra?.['perspectiveCode'] || '';
  }

  protected onKpiKra(kraId: unknown): void {
    this.draft['kraId'] = kraId;
    const kpa = this.kpaRows().find((item) => Number(item['id']) === Number(this.draft['kpaId'] || 0));
    if (kpa && Number(kpa['kraId'] || 0) !== Number(kraId)) this.draft['kpaId'] = '';
  }

  protected onKpiKpa(kpaId: unknown): void {
    this.draft['kpaId'] = kpaId;
    const kpa = this.kpaRows().find((item) => Number(item['id']) === Number(kpaId));
    if (kpa?.['kraId']) this.draft['kraId'] = kpa['kraId'];
    if (kpa?.['departmentId'] && !this.draft['departmentId']) this.draft['departmentId'] = kpa['departmentId'];
  }

  private openKpa(row?: Row, view = false): void {
    this.viewOnly.set(view);
    this.draft = row
      ? {
          ...row,
          kraId: row['kraId'] || '',
          departmentId: row['departmentId'] || '',
          designationIds: (row['designationIds'] as number[]) || [],
          weight: row['weight'] || '',
          effectiveFrom: String(row['effectiveFrom'] || '').slice(0, 10),
          effectiveTo: String(row['effectiveTo'] || '').slice(0, 10),
          perspectiveName: row['perspectiveName'] || '',
        }
      : { name: '', description: '', kraId: '', departmentId: '', designationIds: [], weight: '', effectiveFrom: this.today(), effectiveTo: '', isActive: true, kpis: [], perspectiveName: '' };
    this.editorOpen.set(true);
    if (row?.['id']) {
      this.api.get(`/kpas/${row['id']}`).subscribe({
        next: (data) => {
          this.draft = {
            ...data,
            kraId: data['kraId'] || '',
            departmentId: data['departmentId'] || '',
            designationIds: (data['designationIds'] as number[]) || [],
            weight: data['weight'] || '',
            effectiveFrom: String(data['effectiveFrom'] || '').slice(0, 10),
            effectiveTo: String(data['effectiveTo'] || '').slice(0, 10),
            perspectiveName: data['perspectiveName'] || '',
          };
        },
      });
    }
  }

  private openKpi(row?: Row, view = false): void {
    this.viewOnly.set(view);
    this.draft = row ? this.kpiDraft(row) : this.blankKpi();
    this.editorOpen.set(true);
  }

  private saveKpa(): void {
    if (!String(this.draft['name'] || '').trim()) {
      this.error.set('KPA name is required.');
      return;
    }
    if (!this.draft['kraId']) {
      this.error.set('Choose a parent KRA.');
      return;
    }
    if (!Number(this.draft['weight'])) {
      this.error.set('KPA weightage is required.');
      return;
    }
    this.busy.set(true);
    this.api.post('/kpas', {
      ...this.draft,
      departmentId: this.draft['departmentId'] || null,
      effectiveFrom: this.draft['effectiveFrom'] || this.today(),
      effectiveTo: this.draft['effectiveTo'] || '',
      isActive: this.draft['isActive'] !== false,
      designationIds: ((this.draft['designationIds'] as number[]) || []).filter((id) => Number(id) > 0),
    }).subscribe({
      next: () => {
        this.busy.set(false);
        this.message.set('KPA saved.');
        this.error.set('');
        this.close();
        this.reload();
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(err?.error?.detail || 'The KPA was not saved.');
      },
    });
  }

  private saveKpi(): void {
    if (!String(this.draft['name'] || '').trim()) {
      this.error.set('KPI name is required.');
      return;
    }
    if (!this.draft['categoryId']) {
      this.error.set('Choose an active goal category for this KPI.');
      return;
    }
    if (!this.draft['kraId']) {
      this.error.set('Choose a KRA for this KPI.');
      return;
    }
    if (!this.draft['kpaId'] && !this.draft['id']) {
      this.error.set('Choose a KPA for this KPI.');
      return;
    }
    if (this.draft['isActive'] !== false && !Number(this.draft['weight'])) {
      this.error.set('KPI weightage is required.');
      return;
    }
    this.busy.set(true);
    this.api.post('/settings', { items: [this.kpiPayload(this.draft)] }).subscribe({
      next: () => {
        this.busy.set(false);
        this.message.set('KPI saved.');
        this.error.set('');
        this.close();
        this.reload();
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(err?.error?.detail || 'The KPI was not saved.');
      },
    });
  }

  private refreshKpiFilterOptions(): void {
    const kras = new Map<number, Row>();
    for (const item of this.kraFilterOptions()) kras.set(Number(item['id']), item);
    const kpas = new Map<number, Row>();
    for (const item of this.kpaRows()) kpas.set(Number(item['id']), item);
    for (const item of this.kpiLibrary) {
      const kraId = Number(item['kraId'] || 0);
      if (kraId && !kras.has(kraId)) {
        kras.set(kraId, { id: kraId, code: item['kraCode'] || '', name: item['kraName'] || 'KRA' });
      }
      const kpaId = Number(item['kpaId'] || 0);
      if (kpaId && !kpas.has(kpaId)) {
        kpas.set(kpaId, { id: kpaId, kraId: item['kraId'], code: item['kpaCode'] || '', name: item['kpaName'] || 'KPA' });
      }
    }
    this.kraFilterOptions.set([...kras.values()]);
    this.kpaFilterOptions.set([...kpas.values()]);
  }

  private filterKpis(items: Row[]): Row[] {
    const term = this.search().trim().toLowerCase();
    const departmentId = Number(this.departmentId() || 0);
    const designationId = Number(this.designationId() || 0);
    const kraId = Number(this.kraId() || 0);
    const kpaId = Number(this.kpaId() || 0);
    const status = this.status();
    return items.filter((item) => {
      if (departmentId && item['departmentId'] && Number(item['departmentId']) !== departmentId) return false;
      const mapped = ((item['designationIds'] as number[]) || []).map(Number);
      if (designationId && mapped.length && !mapped.includes(designationId)) return false;
      if (kraId && Number(item['kraId'] || 0) !== kraId) return false;
      if (kpaId && Number(item['kpaId'] || 0) !== kpaId) return false;
      if (status === 'active' && item['isActive'] === false) return false;
      if (status === 'inactive' && item['isActive'] !== false) return false;
      const haystack = `${item['code']} ${item['name']} ${item['kraName']} ${item['kpaName']} ${item['departmentName']} ${item['designationLabel']}`.toLowerCase();
      return !term || haystack.includes(term);
    });
  }

  private kpiDraft(row: Row): Row {
    return {
      ...row,
      departmentId: row['departmentId'] || '',
      categoryId: row['categoryId'] || '',
      kraId: row['kraId'] || '',
      kpaId: row['kpaId'] || '',
      designationIds: (row['designationIds'] as number[]) || [],
      weight: row['weight'] || '',
      measureType: row['measureType'] || 'Percentage',
      direction: row['direction'] || 'Higher is Better',
      dataSource: row['dataSource'] || 'Manual',
      frequency: row['frequency'] || 'Monthly',
      isActive: row['isActive'] !== false,
    };
  }

  private kpiPayload(row: Row): Row {
    return {
      ...row,
      kind: 'kpi',
      departmentId: row['departmentId'] || null,
      categoryId: row['categoryId'] || null,
      kraId: row['kraId'] || null,
      kpaId: row['kpaId'] || null,
      designationIds: ((row['designationIds'] as number[]) || []).filter((id) => Number(id) > 0),
      isActive: row['isActive'] !== false,
    };
  }

  private blank(): Row {
    return {
      name: '',
      description: '',
      departmentId: '',
      designationIds: [],
      perspectiveCode: '',
      effectiveFrom: this.today(),
      effectiveTo: '',
      isActive: true,
      kpis: [],
    };
  }

  private blankKpi(): Row {
    return {
      name: '',
      description: '',
      departmentId: '',
      categoryId: '',
      kraId: '',
      kpaId: '',
      designationIds: [],
      weight: '',
      defaultTarget: '',
      trackingMechanism: '',
      measureType: 'Percentage',
      measureUnit: '',
      direction: 'Higher is Better',
      dataSource: 'Manual',
      formula: '',
      frequency: 'Monthly',
      isActive: true,
    };
  }

  private today(): string {
    return new Date().toISOString().slice(0, 10);
  }
}
