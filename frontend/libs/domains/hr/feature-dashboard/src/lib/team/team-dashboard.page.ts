import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatIcon } from '@angular/material/icon';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { TeamApi, TeamOverview } from '@trishul/hr-data-access';

@Component({
  selector: 'trishul-team-dashboard-page',
  imports: [MatIcon, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './team-dashboard.page.html',
  styleUrl: './team.scss',
})
export class TeamDashboardPage {
  private readonly api = inject(TeamApi);
  private readonly auth = inject(AuthStore);

  protected canDirectory(): boolean {
    return this.auth.hasAnyPermission([
      'hr.team.directory.view',
      'hr.team.hierarchy.view',
      'hr.team.attendance.view',
      'hr.team.employee.view',
    ]);
  }

  protected canPending(): boolean {
    return this.auth.hasAnyPermission(['hr.team.approvals.view', 'hr.team.leave.view']);
  }

  protected canRegularization(): boolean {
    return this.auth.hasPermission('hr.team.regularization.view');
  }

  protected canCompOff(): boolean {
    return this.auth.hasAnyPermission(['hr.team.comp_off.view', 'hr.team.comp_off.approve']);
  }

  protected canClaims(): boolean {
    return this.auth.hasPermission('hr.team.tada.view');
  }

  protected canLoans(): boolean {
    return this.auth.hasPermission('hr.team.approvals.view');
  }

  protected readonly data = signal<TeamOverview | null>(null);
  protected readonly error = signal('');

  constructor() {
    this.api.overview().subscribe({
      next: (overview) => this.data.set(overview),
      error: () => this.error.set('Team strength could not be loaded.'),
    });
  }

  protected scopeText(overview: TeamOverview): string {
    if (overview.scope === 'organization') return 'Organization';
    if (overview.scope === 'department') return 'Your department';
    return 'Your reporting line and teams you lead';
  }
}
