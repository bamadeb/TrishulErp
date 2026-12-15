import { ChangeDetectionStrategy, Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { TeamApi, TeamDirectory, TeamDirectoryItem, TeamEmployeeDetail } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-team-directory-page',
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './team-directory.page.html',
  styleUrl: './team.scss',
})
export class TeamDirectoryPage {
  private readonly api = inject(TeamApi);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  protected readonly data = signal<TeamDirectory | null>(null);
  protected readonly detail = signal<TeamEmployeeDetail | null>(null);
  protected readonly error = signal('');
  protected readonly search = signal('');
  protected readonly departmentId = signal<number | null>(null);
  protected readonly branchId = signal<number | null>(null);
  protected readonly designationId = signal<number | null>(null);
  protected readonly managerId = signal<number | null>(null);
  protected readonly teamId = signal<number | null>(null);
  protected readonly status = signal('');
  protected readonly page = signal(1);

  constructor() {
    this.route.queryParamMap.pipe(takeUntilDestroyed(inject(DestroyRef))).subscribe((params) => {
      this.search.set(params.get('search') ?? '');
      this.departmentId.set(this.num(params.get('departmentId')));
      this.branchId.set(this.num(params.get('branchId')));
      this.designationId.set(this.num(params.get('designationId')));
      this.managerId.set(this.num(params.get('managerId')));
      this.teamId.set(this.num(params.get('teamId')));
      this.status.set(params.get('status') ?? '');
      this.page.set(this.num(params.get('page')) ?? 1);
      this.load();
    });
  }

  protected apply(): void {
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: {
        search: this.search().trim() || null,
        departmentId: this.departmentId(),
        branchId: this.branchId(),
        designationId: this.designationId(),
        managerId: this.managerId(),
        teamId: this.teamId(),
        status: this.status() || null,
        page: 1,
      },
    });
  }

  protected goto(page: number): void {
    void this.router.navigate([], { relativeTo: this.route, queryParams: { page }, queryParamsHandling: 'merge' });
  }

  protected open(row: TeamDirectoryItem): void {
    this.detail.set(null);
    this.api.employee(row.id).subscribe({
      next: (detail) => this.detail.set(detail),
      error: () => this.error.set('That employee is outside your team.'),
    });
  }

  protected close(): void {
    this.detail.set(null);
  }

  private load(): void {
    this.error.set('');
    this.api.directory({
      search: this.search(),
      departmentId: this.departmentId(),
      branchId: this.branchId(),
      designationId: this.designationId(),
      managerId: this.managerId(),
      teamId: this.teamId(),
      status: this.status(),
      page: this.page(),
      pageSize: 20,
    }).subscribe({
      next: (page) => this.data.set(page),
      error: () => this.error.set('The team directory could not be loaded.'),
    });
  }

  private num(value: string | null): number | null {
    const parsed = Number(value);
    return value && Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  }
}
