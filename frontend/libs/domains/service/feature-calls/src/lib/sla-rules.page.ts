import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTableModule } from '@angular/material/table';
import { EMPTY, catchError, filter, finalize } from 'rxjs';
import {
  SLA_PRIORITIES,
  SlaPriority,
  SlaRuleApi,
  SlaRuleFormOptions,
  SlaRuleItem,
  SlaRulePreview,
} from '@trishul/service-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { SlaRuleDialog, SlaRuleDialogData, formatHours } from './sla-rule.dialog';

type RuleFilter = 'active' | 'inactive' | 'all';
const ACTIVE_SEVERITY: Record<string, StatusSeverity> = {
  'In use': 'success',
  Stopped: 'neutral',
};

/** SLA rules: how fast a call must be closed, by brand, call type and priority. Admins maintain them. */
@Component({
  selector: 'trishul-sla-rules-page',
  imports: [
    DatePipe,
    MatTableModule,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatButton,
    MatIconButton,
    MatIcon,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './sla-rules.page.html',
  styleUrls: ['./machine-list.page.scss', './sla-rules.page.scss'],
})
export class SlaRulesPage {
  private readonly api = inject(SlaRuleApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly activeSeverity = ACTIVE_SEVERITY;
  protected readonly priorities = SLA_PRIORITIES;
  protected readonly formatHours = formatHours;

  protected readonly status = signal<RuleFilter>('active');
  protected readonly rules = signal<SlaRuleItem[]>([]);
  protected readonly options = signal<SlaRuleFormOptions>({
    brands: [],
    callTypes: [],
  });
  protected readonly loading = signal(false);
  protected readonly columns = [
    'brand',
    'callType',
    'priority',
    'close',
    'warn',
    'status',
    'actions',
  ];

  // "Which rule applies?" checker
  protected readonly checkBrand = signal<number | null>(null);
  protected readonly checkType = signal<number | null>(null);
  protected readonly checkPriority = signal<SlaPriority | null>(null);
  protected readonly preview = signal<SlaRulePreview | null>(null);
  protected readonly previewAt = signal<Date>(new Date());

  constructor() {
    this.load();
    this.api
      .formOptions()
      .pipe(catchError(() => EMPTY))
      .subscribe((options) => this.options.set(options));
  }

  protected setStatus(status: RuleFilter): void {
    this.status.set(status);
    this.load();
  }

  protected edit(rule: SlaRuleItem | null): void {
    const data: SlaRuleDialogData = { rule, options: this.options() };
    this.dialog
      .open(SlaRuleDialog, { data, autoFocus: 'first-tabbable' })
      .afterClosed()
      .pipe(filter((saved): saved is SlaRuleItem => !!saved))
      .subscribe(() => {
        this.notify(rule ? 'Rule saved' : 'Rule added');
        this.load();
      });
  }

  protected setActive(rule: SlaRuleItem, active: boolean): void {
    this.api
      .setActive(rule.id, active)
      .pipe(catchError(() => EMPTY))
      .subscribe(() => {
        this.notify(active ? 'Rule in use again' : 'Rule stopped');
        this.load();
      });
  }

  protected check(): void {
    this.api
      .preview({
        principalId: this.checkBrand(),
        callTypeLookupId: this.checkType(),
        priority: this.checkPriority(),
      })
      .pipe(catchError(() => EMPTY))
      .subscribe((preview) => {
        this.previewAt.set(new Date());
        this.preview.set(preview);
      });
  }

  protected setCheck(
    field: 'brand' | 'type' | 'priority',
    value: number | SlaPriority | null,
  ): void {
    if (field === 'brand') this.checkBrand.set(value as number | null);
    if (field === 'type') this.checkType.set(value as number | null);
    if (field === 'priority') this.checkPriority.set(value as SlaPriority | null);
    this.check();
  }

  /** Due and warning times for a call received now, under the previewed rule. */
  protected dueAt(preview: SlaRulePreview, warn = false): Date | null {
    if (preview.resolutionHours === null) return null;
    const due =
      this.previewAt().getTime() + Number(preview.resolutionHours) * 3_600_000;
    return new Date(warn ? due - (preview.warnBeforeMinutes ?? 60) * 60_000 : due);
  }

  protected ruleLabel(ruleId: number | null): string {
    const rule = this.rules().find((r) => r.id === ruleId);
    return rule ? describe(rule) : `rule #${ruleId}`;
  }

  private load(): void {
    this.loading.set(true);
    this.api
      .list(this.status())
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((rules) => {
        this.rules.set(rules);
        this.check();
      });
  }

  private notify(message: string): void {
    this.snackBar.open(message, 'OK', { duration: 5000 });
  }
}

function describe(rule: SlaRuleItem): string {
  return [
    rule.brandName ?? 'All brands',
    rule.callTypeName ?? 'all call types',
    rule.priority ?? 'all priorities',
  ].join(' · ');
}
