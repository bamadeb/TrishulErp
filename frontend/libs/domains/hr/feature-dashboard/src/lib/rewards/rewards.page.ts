import { DatePipe, KeyValuePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  AwardAudience,
  AwardDashboard,
  AwardDetail,
  AwardNewsletter,
  AwardNotice,
  AwardPerson,
  AwardPolicy,
  AwardRow,
  AwardsApi,
  Committee,
  CommitteeWrite,
} from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';

const TONES = ['champion', 'excellence', 'great', 'good', 'swachhata', 'kriyasheel'];

function toneFor(index: number): string {
  return TONES[index] ?? 'good';
}

@Component({
  selector: 'trishul-rewards-page',
  imports: [DatePipe, KeyValuePipe, MatButton, MatIconButton, MatIcon, MatProgressBar, PageHeader, StatusBadge],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './rewards.page.html',
  styleUrl: './rewards.page.scss',
})
export class RewardsPage implements OnInit {
  private readonly api = inject(AwardsApi);
  private readonly route = inject(ActivatedRoute);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly audience = signal<AwardAudience>('hr');
  protected readonly tab = signal('dashboard');
  protected readonly year = signal(fiscalYear(new Date()));
  protected readonly years = [0, 1, 2].map((offset) => fiscalYear(new Date(new Date().getFullYear() - offset, 5, 1)));
  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly board = signal<AwardDashboard | null>(null);
  protected readonly rows = signal<AwardRow[]>([]);
  protected readonly notices = signal<AwardNotice[]>([]);
  protected readonly letters = signal<AwardNewsletter[]>([]);
  protected readonly reportRows = signal<Record<string, string | number>[]>([]);
  protected readonly reportTitle = signal('');
  protected readonly reportKind = signal('category');
  protected readonly people = signal<AwardPerson[]>([]);
  protected readonly peopleLoading = signal(false);
  protected readonly employeesByRole = computed(() =>
    [...this.people()].sort((left, right) => this.personLabel(left).localeCompare(this.personLabel(right))),
  );
  protected readonly search = signal('');
  protected readonly categoryFilter = signal('');
  protected readonly statusFilter = signal('');
  protected readonly periodFilter = signal('');
  protected readonly workflowSteps = [
    { icon: 'description', title: 'Nomination', detail: 'Employee / Manager' },
    { icon: 'groups', title: 'HOD', detail: 'Review' },
    { icon: 'person', title: 'HR', detail: 'Verification' },
    { icon: 'groups', title: 'Management', detail: 'Selection Committee' },
    { icon: 'emoji_events', title: 'Award &', detail: 'Recognition' },
  ];
  protected readonly filteredRecent = computed(() => {
    const recent = this.board()?.recent ?? [];
    const search = this.search().trim().toLowerCase();
    return recent.filter((row) => {
      const haystack = `${row.nominationNo} ${row.employeeName} ${row.employeeCode} ${row.category}`.toLowerCase();
      return (!search || haystack.includes(search))
        && (!this.categoryFilter() || row.category === this.categoryFilter())
        && (!this.statusFilter() || row.status === this.statusFilter())
        && (!this.periodFilter() || row.periodLabel === this.periodFilter());
    });
  });
  protected readonly detail = signal<AwardDetail | null>(null);
  protected readonly configSection = signal('Committee Management');
  protected readonly committees = signal<Committee[]>([]);
  protected readonly selectedCommittee = signal<Committee | null>(null);
  protected readonly committeeFormOpen = signal(false);
  protected readonly committeeForm = signal<CommitteeWrite>(blankCommittee());
  protected readonly committeeEmployeeIds = signal<number[]>([]);
  protected readonly committeeErrors = signal<Record<string, string>>({});
  protected readonly memberEmployeeId = signal('');
  protected readonly memberRole = signal('Voting Member');
  protected readonly configSections = ['Award Categories', 'Committee Management', 'Approval Workflow', 'Nomination Settings', 'Certificate Templates', 'Policy & Rules'];
  protected readonly nominating = signal(false);
  protected readonly remarks = signal('');
  protected readonly form = signal(blankNomination());
  protected readonly fieldErrors = signal<Record<string, string>>({});
  protected readonly severities: Record<string, StatusSeverity> = {
    'With manager': 'warn',
    'With HOD': 'warn',
    'With HR': 'info',
    'With committee': 'info',
    Clarification: 'warn',
    Selected: 'success',
    Rejected: 'danger',
  };
  protected readonly heading = computed(() => this.audience() === 'team' ? 'Team Rewards & Recognition' : this.audience() === 'mine' ? 'My Awards & Recognition' : 'Rewards & Recognition');
  protected readonly subheading = computed(() => this.audience() === 'mine' ? 'Your awards, certificates and published recognition.' : 'Recognize and celebrate employee contributions and achievements.');
  protected readonly tabs = computed(() => {
    const audience = this.audience();
    if (audience === 'mine') return ['My Awards', 'My Certificates', 'Company Award Winners', 'Notice Board'];
    if (audience === 'team') return ['Team Nominations', 'Pending Team Reviews', 'Approved Nominations', 'Team Award History'];
    if (audience === 'hod') return ['Pending Reviews', 'Nominations'];
    if (audience === 'committee') return ['Pending Reviews', 'Completed Reviews', 'All Assigned Nominations'];
    return ['Dashboard', 'Nominations', 'Award Winners', 'Certificates', 'Notice Board', 'Newsletter', 'Reports', 'Configuration'];
  });
  protected readonly change = computed(() => {
    const board = this.board();
    if (!board || !board.previousTotal) return '';
    const delta = Math.round(((board.total - board.previousTotal) / board.previousTotal) * 100);
    return `${delta > 0 ? '+' : ''}${delta}%`;
  });
  protected readonly periodOptions = computed(() => periodsFor(this.selectedFrequency(), this.year()));
  protected readonly periods = computed(() => [...new Set((this.board()?.recent ?? []).map((row) => row.periodLabel))]);

  ngOnInit(): void {
    const data = this.route.snapshot.data;
    const audience = data['audience'];
    if (audience === 'hr' || audience === 'team' || audience === 'hod' || audience === 'committee' || audience === 'mine') {
      this.audience.set(audience);
    }
    const tab = data['tab'];
    if (typeof tab === 'string' && this.tabs().includes(tab)) this.tab.set(tab);
    else this.tab.set(this.tabs()[0]);
    this.reload();
  }

  protected tone(index: number): string {
    return toneFor(index);
  }

  protected categoryIcon(name: string): string {
    if (name.startsWith('TTPL')) return 'emoji_events';
    if (name.startsWith('Excellence')) return 'star';
    if (name.startsWith('Great')) return 'workspace_premium';
    if (name.startsWith('Good')) return 'military_tech';
    if (name.startsWith('Swachhata')) return 'eco';
    if (name.startsWith('Kriyasheel')) return 'lightbulb';
    return 'emoji_events';
  }

  protected initials(name: string): string {
    return name.split(' ').filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  }

  protected openTab(tab: string): void {
    this.tab.set(tab);
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    const audience = this.audience();
    const year = this.year();
    this.api.dashboard(audience, year).subscribe({
      next: (board) => this.board.set(board),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
    const tab = this.listTab();
    if (tab) {
      this.api.list(audience, tab, year, this.search().trim(), 1).subscribe({
        next: (page) => {
          this.rows.set(page.items);
          this.loading.set(false);
        },
        error: (error: HttpErrorResponse) => this.fail(error),
      });
    } else {
      this.loading.set(false);
    }
    if (this.tab() === 'Notice Board' || this.tab() === 'Company Award Winners' || this.tab() === 'Recognition Notice Board') {
      this.api.notices(audience).subscribe({ next: (rows) => this.notices.set(rows), error: () => this.notices.set([]) });
    }
    if (this.tab() === 'Configuration') this.loadCommittees();
    if (this.tab() === 'Newsletter') {
      this.api.newsletters().subscribe({ next: (rows) => this.letters.set(rows), error: () => this.letters.set([]) });
    }
    if (this.tab() === 'Reports') this.loadReport();
  }

  protected loadReport(): void {
    this.api.report(this.reportKind(), this.year()).subscribe({
      next: (report) => {
        this.reportTitle.set(report.title);
        this.reportRows.set(report.rows);
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected startNomination(): void {
    const source = this.audience() === 'hod' ? 'HOD' : this.audience() === 'hr' ? 'HR' : 'Manager';
    const categoryId = String(this.board()?.categories.find((item) => item.isActive)?.id ?? '');
    const frequency = this.board()?.categories.find((item) => String(item.id) === categoryId)?.frequency ?? 'Annual';
    const options = periodsFor(frequency, this.year());
    this.form.set({ ...blankNomination(), source, categoryId, periodLabel: defaultPeriod(options, frequency) });
    this.fieldErrors.set({});
    this.people.set([]);
    this.peopleLoading.set(true);
    this.nominating.set(true);
    this.api.people(this.audience() === 'committee' ? 'hr' : this.audience()).subscribe({
      next: (people) => {
        this.people.set(people);
        this.peopleLoading.set(false);
      },
      error: (error: HttpErrorResponse) => {
        this.peopleLoading.set(false);
        this.fail(error);
      },
    });
  }

  protected setForm<K extends keyof ReturnType<typeof blankNomination>>(key: K, value: ReturnType<typeof blankNomination>[K]): void {
    this.form.set({ ...this.form(), [key]: value });
    this.fieldErrors.update((errors) => {
      const next = { ...errors };
      delete next[key];
      return next;
    });
  }

  protected submit(): void {
    const form = this.form();
    const errors: Record<string, string> = {};
    if (!form.employeeId) errors['employeeId'] = 'Select an employee.';
    if (!form.categoryId) errors['categoryId'] = 'Select an award.';
    if (!form.periodLabel.trim()) errors['periodLabel'] = 'Enter the award period.';
    if (!form.achievementTitle.trim()) errors['achievementTitle'] = 'Enter an achievement title.';
    if (form.achievement.trim().length < 2) errors['achievement'] = 'Describe the achievement.';
    this.fieldErrors.set(errors);
    if (Object.keys(errors).length) return;
    const body = new FormData();
    body.set('employeeId', form.employeeId);
    body.set('categoryId', form.categoryId);
    body.set('periodLabel', form.periodLabel);
    body.set('achievementTitle', form.achievementTitle);
    body.set('achievement', form.achievement);
    body.set('impact', form.impact);
    body.set('evidenceNote', form.evidenceNote);
    body.set('source', form.source);
    if (form.file) body.set('file', form.file);
    this.api.submit(body).subscribe({
      next: () => {
        this.nominating.set(false);
        this.snackBar.open('Nomination submitted', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error, true),
    });
  }

  protected open(row: AwardRow): void {
    this.api.detail(row.id).subscribe({
      next: (detail) => {
        this.detail.set(detail);
        this.remarks.set('');
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected act(action: string): void {
    const detail = this.detail();
    if (!detail) return;
    this.api.review(detail.id, action, this.remarks()).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open(saved.status, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected vote(decision: string): void {
    const detail = this.detail();
    if (!detail) return;
    this.api.vote(detail.id, decision, this.remarks()).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open(saved.status, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected loadCommittees(): void {
    this.api.committees().subscribe({
      next: (rows) => {
        this.committees.set(rows);
        const selected = this.selectedCommittee();
        this.selectedCommittee.set(selected ? rows.find((item) => item.id === selected.id) ?? rows[0] ?? null : rows[0] ?? null);
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
    if (!this.people().length) {
      this.api.people('hr').subscribe({ next: (rows) => this.people.set(rows), error: () => this.people.set([]) });
    }
  }

  protected openCommitteeForm(item?: Committee): void {
    const today = new Date().toISOString().slice(0, 10);
    this.committeeForm.set(item ? {
      code: item.code,
      name: item.name,
      description: item.description,
      purpose: item.purpose,
      effectiveFrom: item.effectiveFrom,
      effectiveTo: item.effectiveTo,
      decisionRule: item.decisionRule,
      outcome: item.outcome,
      quorum: item.quorum,
      minApprovals: item.minApprovals,
      deadlineDays: item.deadlineDays,
      allowAbstain: item.allowAbstain,
      tieBreak: item.tieBreak,
      reminderDays: item.reminderDays,
      escalateDays: item.escalateDays,
      categoryIds: this.board()?.categories.filter((category) => item.categories.includes(category.name)).map((category) => category.id) ?? [],
      fiscalYear: this.year(),
    } : { ...blankCommittee(), effectiveFrom: today, fiscalYear: this.year() });
    this.selectedCommittee.set(item ?? null);
    this.committeeEmployeeIds.set(item?.memberRows.filter((member) => member.status === 'Active').map((member) => member.employeeId) ?? []);
    this.committeeFormOpen.set(true);
    if (!this.people().length) {
      this.api.people('hr').subscribe({ next: (rows) => this.people.set(rows), error: () => this.people.set([]) });
    }
  }

  protected personLabel(person: AwardPerson): string {
    const roles = (person.roles || '').split(',').map((part) => part.trim()).filter(Boolean);
    const designation = person.designation && person.designation !== '—' && !roles.some((role) => role.toLowerCase() === person.designation.toLowerCase())
      ? person.designation
      : '';
    const role = [designation, ...roles].filter(Boolean).join(', ');
    return role ? `${role} — ${person.employeeName}` : person.employeeName;
  }

  protected patchCommittee(patch: Partial<CommitteeWrite>): void {
    this.committeeForm.update((form) => ({ ...form, ...patch }));
  }

  protected toggleCommitteeCategory(id: number, checked: boolean): void {
    const ids = this.committeeForm().categoryIds.filter((item) => item !== id);
    this.patchCommittee({ categoryIds: checked ? [...ids, id] : ids });
  }

  protected toggleCommitteeEmployee(id: number, checked: boolean): void {
    const ids = this.committeeEmployeeIds().filter((item) => item !== id);
    const next = checked ? [...ids, id] : ids;
    this.committeeEmployeeIds.set(next);
    const person = this.people().find((item) => item.id === id);
    if (checked && person && !this.committeeForm().code.trim()) {
      this.patchCommittee({ code: person.employeeCode.replace(/[^A-Za-z0-9]/g, '').slice(0, 20).toUpperCase() });
    }
    this.committeeErrors.update((errors) => {
      const cleared = { ...errors };
      delete cleared['name'];
      return cleared;
    });
  }

  protected saveCommittee(): void {
    const form = this.committeeForm();
    const selected = this.people().filter((person) => this.committeeEmployeeIds().includes(person.id));
    const errors: Record<string, string> = {};
    if (!selected.length) errors['name'] = 'Select at least one employee.';
    if (form.code.trim().length < 2) errors['code'] = 'Enter a code of at least 2 characters.';
    if (form.purpose.trim().length < 2) errors['purpose'] = 'Enter the purpose.';
    if (!form.effectiveFrom) errors['effectiveFrom'] = 'Enter the start date.';
    if (!form.categoryIds.length) errors['categoryIds'] = 'Select at least one award.';
    if (form.decisionRule === 'Majority') {
      if (!form.quorum) errors['quorum'] = 'Enter how many members must vote.';
      if (!form.minApprovals) errors['minApprovals'] = 'Enter how many must recommend the employee.';
    }
    this.committeeErrors.set(errors);
    if (Object.keys(errors).length) return;
    const editing = this.selectedCommittee() && this.committees().some((item) => item.id === this.selectedCommittee()?.id && item.code === form.code)
      ? this.selectedCommittee()?.id
      : undefined;
    const body: CommitteeWrite = {
      ...form,
      code: form.code.trim().toUpperCase(),
      name: selected.map((person) => person.employeeName).join(', ').slice(0, 120),
      purpose: form.purpose.trim(),
      description: form.description.trim(),
      categoryIds: form.categoryIds.map(Number).filter((id) => Number.isInteger(id) && id > 0),
      quorum: form.quorum || null,
      minApprovals: form.minApprovals || null,
      deadlineDays: form.deadlineDays || null,
      reminderDays: form.reminderDays || null,
      escalateDays: form.escalateDays || null,
      effectiveTo: form.effectiveTo || null,
    };
    this.api.saveCommittee(body, typeof editing === 'number' ? editing : undefined).subscribe({
      next: (saved) => this.attachMembers(saved, selected.map((person) => person.id)),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  private attachMembers(committee: Committee, ids: number[]): void {
    const existing = new Set(committee.memberRows.filter((member) => member.status === 'Active').map((member) => member.employeeId));
    const pending = ids.filter((id) => !existing.has(id));
    const hasChair = committee.memberRows.some((member) => member.status === 'Active' && member.role === 'Chairperson');
    const startOn = this.committeeForm().effectiveFrom || new Date().toISOString().slice(0, 10);
    const finish = (saved: Committee): void => {
      this.committeeFormOpen.set(false);
      this.selectedCommittee.set(saved);
      this.snackBar.open(`${saved.name} saved`, 'OK', { duration: 3000 });
      this.loadCommittees();
    };
    const addNext = (index: number, current: Committee): void => {
      if (index >= pending.length) {
        finish(current);
        return;
      }
      this.api.addCommitteeMember(current.id, {
        employeeId: pending[index],
        role: !hasChair && index === 0 ? 'Chairperson' : 'Voting Member',
        canVote: true,
        startOn,
      }).subscribe({
        next: (saved) => addNext(index + 1, saved),
        error: (error: HttpErrorResponse) => this.fail(error),
      });
    };
    addNext(0, committee);
  }

  protected activateCommittee(item: Committee, active: boolean): void {
    this.api.committeeStatus(item.id, active).subscribe({
      next: (saved) => {
        this.selectedCommittee.set(saved);
        this.snackBar.open(saved.status, 'OK', { duration: 3000 });
        this.loadCommittees();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected addMember(): void {
    const committee = this.selectedCommittee();
    const employeeId = Number(this.memberEmployeeId());
    if (!committee || !employeeId) return;
    const canVote = this.memberRole() !== 'Non-voting Member';
    this.api.addCommitteeMember(committee.id, {
      employeeId,
      role: this.memberRole(),
      canVote,
      startOn: new Date().toISOString().slice(0, 10),
    }).subscribe({
      next: (saved) => {
        this.selectedCommittee.set(saved);
        this.memberEmployeeId.set('');
        this.snackBar.open('Member added', 'OK', { duration: 3000 });
        this.loadCommittees();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected endMember(memberId: number): void {
    const committee = this.selectedCommittee();
    const reason = this.remarks().trim();
    if (!committee || reason.length < 2) {
      this.snackBar.open('Enter a reason in Remarks before ending a membership.', 'Dismiss', { duration: 4000 });
      return;
    }
    this.api.endCommitteeMember(committee.id, memberId, reason, null).subscribe({
      next: (saved) => {
        this.selectedCommittee.set(saved);
        this.loadCommittees();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected memberCount(): number {
    return this.committees().reduce((sum, item) => sum + item.members, 0);
  }

  protected activeCommittees(): number {
    return this.committees().filter((item) => item.status === 'Active').length;
  }

  protected numberOrNull(value: string): number | null {
    const parsed = Number(value);
    return value && Number.isFinite(parsed) ? parsed : null;
  }

  protected onRule(rule: string): void {
    const outcome = rule === 'Chairperson' ? 'Chair' : rule === 'All' ? 'Unanimous' : 'Majority';
    this.patchCommittee({ decisionRule: rule, outcome });
  }

  protected ruleLabel(rule: string, item?: Committee): string {
    if (rule === 'All') return item?.outcome === 'Unanimous' ? 'Unanimous' : 'All members';
    if (rule === 'Majority' && item?.minApprovals && item.members) return `Majority (≥ ${item.minApprovals} of ${item.members})`;
    if (rule === 'Majority') return 'Majority approval';
    if (rule === 'Chairperson') return 'Chairperson decision';
    return rule || 'Not set';
  }

  protected configIcon(section: string): string {
    if (section.startsWith('Award')) return 'emoji_events';
    if (section.startsWith('Committee')) return 'groups';
    if (section.startsWith('Approval')) return 'account_tree';
    if (section.startsWith('Nomination')) return 'tune';
    if (section.startsWith('Certificate')) return 'description';
    return 'menu_book';
  }

  protected overdueCount(): number {
    const today = new Date().toISOString().slice(0, 10);
    return this.rows().filter((row) => row.dueOn && row.dueOn < today && row.status.startsWith('Pending')).length;
  }

  protected download(row: AwardRow): void {
    this.api.certificate(row.id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `${row.nominationNo}.pdf`;
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.snackBar.open('The certificate could not be downloaded.', 'Dismiss', { duration: 4000 }),
    });
  }

  protected publishNotice(row: AwardRow): void {
    this.api.publishNotice(row.id, {
      scope: 'Office',
      title: `${row.employeeName} — ${row.category}`,
      body: row.achievementTitle,
      publishedOn: new Date().toISOString().slice(0, 10),
    }).subscribe({
      next: () => {
        this.snackBar.open('Notice published', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected publishLetter(row: AwardRow): void {
    this.api.publishNewsletter(row.id, {
      title: `${row.employeeName} receives ${row.category}`,
      body: row.achievementTitle,
      publishedOn: new Date().toISOString().slice(0, 10),
    }).subscribe({
      next: () => this.snackBar.open('Newsletter announcement published', 'OK', { duration: 3000 }),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected savePolicy(): void {
    const policy = this.board()?.policy;
    if (!policy) return;
    this.api.savePolicy(policy).subscribe({
      next: (saved) => {
        this.board.update((board) => board ? { ...board, policy: saved } : board);
        this.snackBar.open(`Policy version ${saved.version} saved`, 'OK', { duration: 3000 });
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected toggleCategory(id: number, frequency: string, isActive: boolean): void {
    this.api.saveCategory(id, frequency, isActive).subscribe({
      next: () => this.reload(),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected patchPolicy(patch: Partial<AwardPolicy>): void {
    this.board.update((board) => board ? { ...board, policy: { ...board.policy, ...patch } } : board);
  }

  protected chooseAward(categoryId: string): void {
    const frequency = this.board()?.categories.find((item) => String(item.id) === categoryId)?.frequency ?? 'Annual';
    const options = periodsFor(frequency, this.year());
    this.form.set({ ...this.form(), categoryId, periodLabel: defaultPeriod(options, frequency) });
    this.fieldErrors.update((errors) => {
      const next = { ...errors };
      delete next['categoryId'];
      delete next['periodLabel'];
      return next;
    });
  }

  protected changeYear(value: string): void {
    this.year.set(value);
    if (this.nominating()) {
      const options = periodsFor(this.selectedFrequency(), value);
      this.setForm('periodLabel', defaultPeriod(options, this.selectedFrequency()));
    }
    this.reload();
  }

  private selectedFrequency(): string {
    return this.board()?.categories.find((item) => String(item.id) === this.form().categoryId)?.frequency ?? 'Annual';
  }

  private listTab(): string {
    const tab = this.tab();
    if (tab === 'Dashboard') return 'all';
    if (['Nominations', 'Team Nominations'].includes(tab)) return 'all';
    if (['Pending Reviews', 'Pending Team Reviews', 'Management Selection'].includes(tab)) return 'pending';
    if (tab === 'Completed Reviews') return 'completed';
    if (tab === 'All Assigned Nominations') return 'all';
    if (['Award Winners', 'Approved Nominations', 'My Awards', 'Company Award Winners'].includes(tab)) return 'winners';
    if (['Certificates', 'My Certificates'].includes(tab)) return 'certificates';
    if (['Team Award History'].includes(tab)) return 'history';
    if (tab === 'Rejected') return 'rejected';
    return '';
  }

  private fail(error: HttpErrorResponse, onForm = false): void {
    this.loading.set(false);
    const body = error.error as { detail?: string; errors?: Record<string, string[]> } | null;
    if (onForm && body?.errors) {
      const next: Record<string, string> = {};
      for (const [field, messages] of Object.entries(body.errors)) {
        const key = field.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase());
        const message = messages[0] === 'Field required' ? 'This field is required.' : messages[0];
        next[key] = message ?? 'This field is required.';
      }
      this.fieldErrors.set(next);
    }
    const detail = body?.detail;
    this.error.set(typeof detail === 'string' && detail !== 'Some values are not valid.' ? detail : '');
  }
}

function periodsFor(frequency: string, fiscalYearLabel: string): { value: string; label: string }[] {
  const match = /^FY (\d{4})-\d{2}$/.exec(fiscalYearLabel);
  const start = match ? Number(match[1]) : new Date().getFullYear();
  if (frequency === 'Monthly') {
    return [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3].map((month) => {
      const year = month >= 4 ? start : start + 1;
      const value = `${year}-${String(month).padStart(2, '0')}`;
      const label = new Date(year, month - 1, 1).toLocaleString('en-IN', { month: 'short', year: 'numeric' });
      return { value, label };
    });
  }
  if (frequency === 'Quarterly') {
    return [
      { value: `${start}-Q2`, label: `Apr–Jun ${start}` },
      { value: `${start}-Q3`, label: `Jul–Sep ${start}` },
      { value: `${start}-Q4`, label: `Oct–Dec ${start}` },
      { value: `${start + 1}-Q1`, label: `Jan–Mar ${start + 1}` },
    ];
  }
  return [{ value: fiscalYearLabel, label: fiscalYearLabel }];
}

function defaultPeriod(options: { value: string }[], frequency: string): string {
  const now = new Date();
  const month = now.getMonth() + 1;
  const year = now.getFullYear();
  const current = frequency === 'Monthly'
    ? `${year}-${String(month).padStart(2, '0')}`
    : frequency === 'Quarterly'
      ? `${year}-Q${Math.ceil(month / 3)}`
      : '';
  return options.find((option) => option.value === current)?.value ?? options[0]?.value ?? '';
}

function fiscalYear(day: Date): string {
  const start = day.getMonth() >= 3 ? day.getFullYear() : day.getFullYear() - 1;
  return `FY ${start}-${String(start + 1).slice(-2)}`;
}

function blankNomination() {
  return {
    employeeId: '',
    categoryId: '',
    periodLabel: '',
    achievementTitle: '',
    achievement: '',
    impact: '',
    evidenceNote: '',
    source: 'Manager',
    file: null as File | null,
  };
}

function blankCommittee(): CommitteeWrite {
  return {
    code: '',
    name: '',
    description: '',
    purpose: '',
    effectiveFrom: '',
    effectiveTo: null,
    decisionRule: 'Majority',
    outcome: 'Majority',
    quorum: null,
    minApprovals: null,
    deadlineDays: null,
    allowAbstain: false,
    tieBreak: 'None',
    reminderDays: null,
    escalateDays: null,
    categoryIds: [],
    fiscalYear: '',
  };
}
