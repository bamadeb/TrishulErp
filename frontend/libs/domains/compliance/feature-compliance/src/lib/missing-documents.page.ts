import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  inject,
  input,
  signal,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTableModule } from '@angular/material/table';
import { MatTab, MatTabGroup } from '@angular/material/tabs';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import { Subject, debounceTime, distinctUntilChanged, filter, switchMap } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  CompanyDocumentApi,
  CompanyDocumentFormOptions,
  ComplianceApi,
  ComplianceGap,
  ComplianceGapQuery,
  DocumentRequirementOut,
  EXEMPTION_STATUSES,
  EXEMPTION_STATUS_SEVERITY,
  ExemptionOut,
  ExemptionQuery,
  ExemptionStatus,
  GAP_STATES,
  GAP_STATE_SEVERITY,
  GapState,
} from '@trishul/compliance-data-access';
import { PageHeader, StatusBadge, confirmAction } from '@trishul/shared-ui';
import { openCompanyDocumentForm } from './company-document-form.dialog';
import { openExemptionDecision, openExemptionRequest } from './exemption.dialogs';

/**
 * Assets & Compliance > Missing documents: what the document rules require and the register does not hold (or holds
 * only expired), with the exemptions asked for and given. Add the document straight from a line, or ask for an
 * exemption where it does not apply.
 */
@Component({
  selector: 'trishul-missing-documents-page',
  imports: [
    DatePipe,
    RouterLink,
    MatTableModule,
    MatPaginator,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatCheckbox,
    MatButton,
    MatIconButton,
    MatIcon,
    MatTooltip,
    MatTabGroup,
    MatTab,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './missing-documents.page.html',
  styleUrl: './compliance-table.scss',
})
export class MissingDocumentsPage implements OnInit {
  /** From the query string (dashboard links): ?branchId=, ?requirementId=, ?mine=true, ?tab=exemptions. */
  readonly branchId = input<string>();
  readonly requirementId = input<string>();
  readonly mine = input<string>();
  readonly tab = input<string>();

  private readonly api = inject(ComplianceApi);
  private readonly documents = inject(CompanyDocumentApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);

  protected readonly gapStates = GAP_STATES;
  protected readonly gapSeverity = GAP_STATE_SEVERITY;
  protected readonly exemptionStatuses = EXEMPTION_STATUSES;
  protected readonly exemptionSeverity = EXEMPTION_STATUS_SEVERITY;
  protected readonly gapColumns = ['document', 'target', 'state', 'responsible', 'actions'];
  protected readonly exemptionColumns = ['document', 'target', 'reason', 'status', 'requested', 'decision', 'actions'];

  protected readonly selectedTab = signal(0);
  protected readonly options = signal<CompanyDocumentFormOptions | null>(null);
  protected readonly rules = signal<DocumentRequirementOut[]>([]);

  protected readonly gapQuery = signal<ComplianceGapQuery>({ page: 1, pageSize: 50 });
  protected readonly gaps = signal<ComplianceGap[]>([]);
  protected readonly gapTotal = signal(0);
  protected readonly gapsLoading = signal(false);
  protected readonly gapsFailed = signal(false);

  protected readonly exemptionQuery = signal<ExemptionQuery>({ page: 1, pageSize: 50, status: 'Pending' });
  protected readonly exemptions = signal<ExemptionOut[]>([]);
  protected readonly exemptionTotal = signal(0);
  protected readonly exemptionsLoading = signal(false);

  private readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.updateGaps({ search: search || undefined }));
    this.documents.options().subscribe({ next: (o) => this.options.set(o), error: () => this.options.set(null) });
    this.api.rules().subscribe({ next: (r) => this.rules.set(r), error: () => this.rules.set([]) });
  }

  ngOnInit(): void {
    this.gapQuery.update((q) => ({
      ...q,
      branchId: Number(this.branchId()) || undefined,
      documentRequirementId: Number(this.requirementId()) || undefined,
      mine: this.mine() === 'true' || undefined,
    }));
    if (this.tab() === 'exemptions') this.selectedTab.set(1);
    this.loadGaps();
    this.loadExemptions();
  }

  // ------------------------------------------------------------------ gaps
  protected updateGaps(change: Partial<ComplianceGapQuery>): void {
    this.gapQuery.update((q) => ({ ...q, ...change, ...('page' in change ? {} : { page: 1 }) }));
    this.loadGaps();
  }

  protected onSearch(value: string): void {
    this.search$.next(value.trim());
  }

  protected onGapPage(event: PageEvent): void {
    this.updateGaps({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  private loadGaps(): void {
    this.gapsLoading.set(true);
    this.api.gaps(this.gapQuery()).subscribe({
      next: (page) => {
        this.gaps.set(page.items);
        this.gapTotal.set(page.total);
        this.gapsFailed.set(false);
        this.gapsLoading.set(false);
      },
      error: () => {
        this.gapsFailed.set(true);
        this.gapsLoading.set(false);
      },
    });
  }

  protected stateOf(gap: ComplianceGap): GapState {
    return gap.state as GapState;
  }

  /** Add the missing document, with its type and owner filled in. */
  protected addDocument(gap: ComplianceGap): void {
    const options = this.options();
    if (!options) return;
    openCompanyDocumentForm(this.dialog, {
      mode: 'add',
      options,
      documentTypeId: gap.documentTypeId,
      branchId: gap.branchId,
      regionId: gap.regionId,
      principalId: gap.principalId,
      companyId: gap.companyId,
    })
      .pipe(filter(Boolean))
      .subscribe(() => {
        this.snackBar.open('Document added. Upload its scanned copy from the document page.', 'OK', {
          duration: 5000,
        });
        this.loadGaps();
      });
  }

  protected askExemption(gap: ComplianceGap): void {
    openExemptionRequest(this.dialog, gap)
      .pipe(filter(Boolean))
      .subscribe(() => {
        this.snackBar.open('Exemption asked for', 'OK', { duration: 4000 });
        this.loadGaps();
        this.loadExemptions();
      });
  }

  // ------------------------------------------------------------------ exemptions
  protected updateExemptions(change: Partial<ExemptionQuery>): void {
    this.exemptionQuery.update((q) => ({ ...q, ...change, ...('page' in change ? {} : { page: 1 }) }));
    this.loadExemptions();
  }

  protected onExemptionPage(event: PageEvent): void {
    this.updateExemptions({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  private loadExemptions(): void {
    this.exemptionsLoading.set(true);
    this.api.exemptions(this.exemptionQuery()).subscribe({
      next: (page) => {
        this.exemptions.set(page.items);
        this.exemptionTotal.set(page.total);
        this.exemptionsLoading.set(false);
      },
      error: () => this.exemptionsLoading.set(false),
    });
  }

  protected statusOf(e: ExemptionOut): ExemptionStatus {
    return e.status as ExemptionStatus;
  }

  protected decide(exemption: ExemptionOut, approve: boolean): void {
    openExemptionDecision(this.dialog, { exemption, approve })
      .pipe(filter(Boolean))
      .subscribe((saved) => {
        this.snackBar.open(`Exemption ${saved.status.toLowerCase()}`, 'OK', { duration: 4000 });
        this.loadExemptions();
        this.loadGaps();
      });
  }

  protected withdraw(exemption: ExemptionOut): void {
    const approved = exemption.status === 'Approved';
    confirmAction(this.dialog, {
      title: approved ? 'End this exemption?' : 'Withdraw this request?',
      message: approved
        ? `${exemption.documentTypeName} for ${exemption.targetLabel} will show as missing again.`
        : 'The request is taken back; you can ask again later.',
      confirmText: approved ? 'End exemption' : 'Withdraw',
      destructive: approved,
    })
      .pipe(
        filter(Boolean),
        switchMap(() => this.api.withdraw(exemption.id)),
      )
      .subscribe(() => {
        this.snackBar.open(approved ? 'Exemption ended' : 'Request withdrawn', 'OK', { duration: 4000 });
        this.loadExemptions();
        this.loadGaps();
      });
  }
}
