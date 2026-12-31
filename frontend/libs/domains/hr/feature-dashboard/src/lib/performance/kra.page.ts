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

/** KRA Master under Goals & KPIs. KPI Library and Scorecard stay on their own screens. */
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
  protected readonly tab = signal<'kra' | 'kpa'>('kra');
  protected readonly rows = signal<Row[]>([]);
  protected readonly kpaRows = signal<Row[]>([]);
  protected readonly kraOptions = signal<Row[]>([]);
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
  protected readonly editorOpen = signal(false);
  protected readonly viewOnly = signal(false);
  protected draft: Row = this.blank();
  protected readonly canConfigure = this.auth.hasPermission('hr.performance.configure');
  private readonly allDesignationChoice: Array<number | 'all'> = ['all'];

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
  }

  protected drawerSubtitle(): string {
    if (this.draft['code']) return String(this.draft['code']);
    return this.tab() === 'kpa' ? 'KPA code is generated on save.' : 'KRA code is generated on save.';
  }

  ngOnInit(): void {
    this.reload();
  }

  protected subtitle(): string {
    const weight = this.allocation()['weight'];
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
        this.loading.set(false);
      },
      error: (err) => {
        this.kpaReady.set(false);
        this.kpaRows.set([]);
        this.loading.set(false);
        if (this.tab() === 'kpa') this.error.set(err?.error?.detail || 'KPA Master could not be loaded.');
      },
    });
  }

  protected chooseTab(tab: 'kra' | 'kpa'): void {
    this.tab.set(tab);
    this.close();
    this.reload();
  }

  protected open(row?: Row, view = false): void {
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
    if (this.tab() !== 'kpa' || !this.canConfigure) return;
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

  protected onKpaKra(kraId: unknown): void {
    this.draft['kraId'] = kraId;
    const kra = this.kraOptions().find((item) => Number(item['id']) === Number(kraId));
    this.draft['departmentId'] = kra?.['departmentId'] || '';
    this.draft['perspectiveName'] = kra?.['perspectiveName'] || '';
    this.draft['perspectiveCode'] = kra?.['perspectiveCode'] || '';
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

  private today(): string {
    return new Date().toISOString().slice(0, 10);
  }
}
