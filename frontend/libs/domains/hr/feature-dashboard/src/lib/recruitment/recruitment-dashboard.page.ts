import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RecruitmentApi } from '@trishul/hr-data-access';

interface ChartRow {
  label: string;
  value: number;
}

@Component({
  selector: 'trishul-recruitment-dashboard-page',
  imports: [MatIcon, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './recruitment-dashboard.page.html',
  styleUrl: './recruitment.scss',
})
export class RecruitmentDashboardPage {
  private readonly api = inject(RecruitmentApi);
  protected readonly loading = signal(true);
  protected readonly error = signal('');
  protected readonly data = signal<Record<string, unknown>>({});

  constructor() {
    this.api.dashboard().subscribe({
      next: (data) => {
        this.data.set(data);
        this.loading.set(false);
      },
      error: () => {
        this.error.set('The recruitment dashboard could not be loaded.');
        this.loading.set(false);
      },
    });
  }

  protected kpis(): { label: string; value: unknown; tone: string; icon: string }[] {
    const kpis = (this.data()['kpis'] as Record<string, unknown>) || {};
    return [
      ['Total requisitions', 'totalRequisitions', 'kpi-blue', 'assignment'],
      ['Open positions', 'approvedVacancies', 'kpi-amber', 'work'],
      ['Total candidates', 'candidates', 'kpi-green', 'groups'],
      ['Interviews scheduled', 'interviews', 'kpi-lilac', 'event'],
      ['Offers released', 'offersReleased', 'kpi-rose', 'mail'],
      ['Hires completed', 'positionsFilled', 'kpi-violet', 'how_to_reg'],
    ].map(([label, key, tone, icon]) => ({ label, value: kpis[key] ?? 0, tone, icon }));
  }

  protected charts(): { title: string; rows: ChartRow[] }[] {
    const data = this.data();
    return [
      ['Recruitment funnel', 'funnel'],
      ['Department-wise hiring', 'vacanciesByDepartment'],
      ['Branch-wise vacancies', 'vacanciesByBranch'],
      ['Monthly hiring trends', 'monthlyHiring'],
      ['Requisition status', 'requisitionStatus'],
      ['Interview status', 'interviewStatus'],
      ['Offer outcome', 'offerOutcome'],
      ['Recruiter performance', 'recruiterPerformance'],
    ].map(([title, key]) => ({
      title,
      rows: ((data[key] as ChartRow[]) || []).map((row) => ({
        label: String(row.label ?? '—'),
        value: Number(row.value ?? 0),
      })),
    }));
  }

  protected max(rows: ChartRow[]): number {
    return Math.max(1, ...rows.map((row) => row.value));
  }

  protected lists(): { title: string; rows: Record<string, unknown>[] }[] {
    const data = this.data();
    return [
      ['Recent applications', 'recentApplications'],
      ['Upcoming interviews', 'upcomingInterviews'],
      ['Pending feedback', 'pendingFeedback'],
      ['Pending approvals', 'pendingApprovals'],
      ['Upcoming joining', 'upcomingJoining'],
      ['Recent activity', 'activity'],
    ].map(([title, key]) => ({ title, rows: (data[key] as Record<string, unknown>[]) || [] }));
  }

  protected line(row: Record<string, unknown>): string {
    return Object.entries(row)
      .filter(([key]) => key !== 'id')
      .map(([, value]) => value ?? '')
      .filter((value) => value !== '')
      .join(' · ');
  }

  protected days(): string {
    const value = this.data()['averageTimeToHireDays'];
    return value == null || value === '' ? 'No completed hires yet' : `${value} days`;
  }
}
