import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { RecruitmentApi } from '@trishul/hr-data-access';

interface ConfigSection {
  key: string;
  label: string;
  note: string;
  icon: string;
  tone: string;
  lookup: string;
  kind: string;
  addLabel: string;
}

interface ConfigRow {
  id: number;
  code?: string;
  name?: string;
  sequenceNo?: number;
  isActive?: boolean;
  eventCode?: string;
  inApp?: boolean;
  email?: boolean;
  kind?: string;
  levelNo?: number;
  approverName?: string;
  departmentName?: string;
  description?: string;
  dueDays?: number;
  priority?: string;
  validityDays?: number;
}

const SECTIONS: ConfigSection[] = [
  { key: 'sources', label: 'Recruitment Sources', note: 'Sources stored for candidate applications.', icon: 'campaign', tone: 'kpi-blue', lookup: 'sources', kind: 'sources', addLabel: 'Add Source' },
  { key: 'institutions', label: 'Institutions', note: 'Institutions shown on the candidate education step. A name that is not listed can still be entered as Other.', icon: 'school', tone: 'kpi-green', lookup: 'institutions', kind: 'institutions', addLabel: 'Add Institution' },
  { key: 'rounds', label: 'Interview Rounds', note: 'Rounds used when an interview is scheduled.', icon: 'account_tree', tone: 'kpi-amber', lookup: 'rounds', kind: 'rounds', addLabel: 'Add Round' },
  { key: 'criteria', label: 'Evaluation Criteria', note: 'Criteria stored for interview feedback.', icon: 'fact_check', tone: 'kpi-lilac', lookup: 'criteria', kind: 'criteria', addLabel: 'Add Criterion' },
  { key: 'documents', label: 'Document Checklist', note: 'Document types used in pre-joining. Codes starting with BGV- are the background verification checks.', icon: 'description', tone: 'kpi-green', lookup: 'documentTypes', kind: 'documents', addLabel: 'Add Document' },
  { key: 'tasks', label: 'Onboarding Tasks', note: 'Task templates copied when onboarding starts.', icon: 'checklist', tone: 'kpi-rose', lookup: 'taskTemplates', kind: 'tasks', addLabel: 'Add Task' },
  { key: 'templates', label: 'Offer Templates', note: 'Letter templates used when an offer is generated.', icon: 'mail', tone: 'kpi-violet', lookup: 'offerTemplates', kind: 'templates', addLabel: 'Add Template' },
  { key: 'approvals', label: 'Approval Workflow', note: 'Approvers for manpower requests and offers. A reporting manager is not assumed.', icon: 'schema', tone: 'kpi-blue', lookup: 'approvalRules', kind: 'approvals', addLabel: 'Add Approver' },
  { key: 'notifications', label: 'Notification Settings', note: 'Existing notification rules. A rule is updated, not created here.', icon: 'notifications', tone: 'kpi-amber', lookup: 'notifyRules', kind: 'notifications', addLabel: 'Edit Rule' },
];

@Component({
  selector: 'trishul-recruitment-config-page',
  imports: [FormsModule, MatButton, MatFormField, MatIcon, MatIconButton, MatInput, MatLabel, MatOption, MatProgressBar, MatSelect, MatSlideToggle],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './recruitment-config.page.html',
  styleUrl: './recruitment.scss',
})
export class RecruitmentConfigPage {
  private readonly api = inject(RecruitmentApi);
  protected readonly sections = SECTIONS;
  protected readonly section = signal(SECTIONS[0]);
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly search = signal('');
  protected readonly status = signal('');
  protected readonly page = signal(1);
  protected readonly pageSize = 6;
  protected readonly lookups = signal<Record<string, ConfigRow[]>>({});
  protected readonly employees = signal<{ id: number; name: string }[]>([]);
  protected readonly departments = signal<{ id: number; name: string }[]>([]);
  protected readonly drawer = signal(false);
  protected form: Record<string, unknown> = this.blank();

  constructor() {
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.lookups().subscribe({
      next: (data) => {
        const mapped: Record<string, ConfigRow[]> = {};
        for (const [key, value] of Object.entries(data)) {
          if (Array.isArray(value)) mapped[key] = value as ConfigRow[];
        }
        this.lookups.set(mapped);
        this.employees.set((mapped['employees'] || []) as { id: number; name: string }[]);
        this.departments.set((mapped['departments'] || []) as { id: number; name: string }[]);
        this.loading.set(false);
      },
      error: () => {
        this.error.set('Recruitment configuration could not be loaded.');
        this.loading.set(false);
      },
    });
  }

  protected rows(): ConfigRow[] {
    const all = this.lookups()[this.section().lookup] || [];
    const term = this.search().trim().toLowerCase();
    return all.filter((row) => {
      const active = row.isActive !== false;
      if (this.status() === 'Active' && !active) return false;
      if (this.status() === 'Inactive' && active) return false;
      if (!term) return true;
      return `${row.name || ''} ${row.code || ''} ${row.eventCode || ''} ${row.approverName || ''}`.toLowerCase().includes(term);
    });
  }

  protected pageRows(): ConfigRow[] {
    const start = (this.page() - 1) * this.pageSize;
    return this.rows().slice(start, start + this.pageSize);
  }

  protected pages(): number[] {
    return Array.from({ length: Math.max(1, Math.ceil(this.rows().length / this.pageSize)) }, (_, index) => index + 1);
  }

  protected choose(section: ConfigSection): void {
    this.section.set(section);
    this.search.set('');
    this.status.set('');
    this.page.set(1);
    this.drawer.set(false);
  }

  protected open(row?: ConfigRow): void {
    this.error.set('');
    const source = row as (ConfigRow & { isMandatory?: boolean; mandatory?: boolean }) | undefined;
    this.form = source
      ? { ...source, isActive: source.isActive !== false, mandatory: source.mandatory !== false && source.isMandatory !== false }
      : this.blank();
    this.drawer.set(true);
  }

  protected close(): void {
    if (!this.saving()) this.drawer.set(false);
  }

  protected save(): void {
    const section = this.section();
    const body: Record<string, unknown> = { ...this.form, isActive: this.form['isActive'] !== false };
    if (section.kind !== 'notifications' && section.kind !== 'approvals') {
      if (!String(body['code'] || '').trim() || !String(body['name'] || '').trim()) {
        this.error.set('Enter a code and a name.');
        return;
      }
    }
    if (section.kind === 'approvals' && !body['approverEmployeeId']) {
      this.error.set('Choose the approver.');
      return;
    }
    this.saving.set(true);
    const id = typeof body['id'] === 'number' ? body['id'] : undefined;
    const request = section.kind === 'notifications'
      ? this.api.post('/configuration/notifications', body)
      : this.api.save(`/configuration/${section.kind}`, body, id);
    request.subscribe({
      next: () => {
        this.saving.set(false);
        this.drawer.set(false);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        const detail = err?.error?.detail || err?.error?.title;
        this.error.set(detail || 'The setting could not be saved.');
      },
    });
  }

  private blank(): Record<string, unknown> {
    return { code: '', name: '', isActive: true, mandatory: true, sequenceNo: 0, kind: 'manpower', levelNo: 1, inApp: true, email: true };
  }
}
