import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatDateRangeInput, MatDateRangePicker, MatEndDate, MatStartDate } from '@angular/material/datepicker';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import { RecruitmentApi } from '@trishul/hr-data-access';

interface Row { [key: string]: unknown }
interface Metric { value: number; previous: number; changePercent: number | null }

@Component({
  selector: 'trishul-recruitment-dashboard-page',
  imports: [DecimalPipe, FormsModule, MatButton, MatIconButton, MatFormField, MatLabel, MatInput, MatSelect, MatOption, MatIcon, MatProgressBar, MatDateRangeInput, MatDateRangePicker, MatStartDate, MatEndDate, RouterLink],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './recruitment-dashboard.page.html',
  styleUrl: './recruitment-dashboard.page.scss',
})
export class RecruitmentDashboardPage {
  private readonly api = inject(RecruitmentApi);
  protected readonly loading = signal(true);
  protected readonly error = signal('');
  protected readonly data = signal<Row>({});
  protected readonly jobSearch = signal('');
  protected readonly jobStatus = signal('Open');
  protected readonly jobDepartment = signal<number | ''>('');
  protected readonly jobPage = signal(1);
  protected readonly fromDate = signal<Date | null>(null);
  protected readonly toDate = signal<Date | null>(null);
  private readonly picker = viewChild(MatDateRangePicker);

  constructor() {
    const end = new Date();
    this.fromDate.set(new Date(end.getFullYear(), end.getMonth(), end.getDate() - 29));
    this.toDate.set(end);
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.dashboard({
      dateFrom: this.iso(this.fromDate()),
      dateTo: this.iso(this.toDate()),
      jobStatus: this.jobStatus(),
      jobSearch: this.jobSearch().trim(),
      jobDepartment: this.jobDepartment(),
      jobPage: this.jobPage(),
    }).subscribe({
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

  protected cards(): { label: string; icon: string; value: number; change: string; tone: string; hint: string }[] {
    const metrics = (this.data()['comparisons'] as Row) || {};
    return [
      ['Open Positions', 'work', 'openPositions', 'Currently open'],
      ['Total Applicants', 'groups', 'applicants', 'vs previous period'],
      ['Interviews Scheduled', 'event', 'interviews', 'vs previous period'],
      ['Offers Accepted', 'task_alt', 'offersAccepted', 'vs previous period'],
      ['Candidates Joined', 'how_to_reg', 'joined', 'vs previous period'],
    ].map(([label, icon, key, hint]) => {
      const metric = (metrics[key] as Metric) || { value: 0, previous: 0, changePercent: 0 };
      const change = metric.changePercent;
      return {
        label,
        icon,
        value: Number(metric.value || 0),
        change: key === 'openPositions' ? 'Current' : change == null ? 'New' : `${change > 0 ? '+' : ''}${change}%`,
        tone: change == null || change > 0 ? 'up' : change < 0 ? 'down' : 'flat',
        hint,
      };
    });
  }

  protected pipeline(): Row[] {
    return (this.data()['pipeline'] as Row[]) || [];
  }

  protected trend(): Row[] {
    return (this.data()['trend'] as Row[]) || [];
  }

  protected trendMax(): number {
    return Math.max(1, ...this.trend().map((row) => Number(row['applications'] || 0)));
  }

  protected points(key: string): string {
    const rows = this.trend();
    const max = Math.max(1, ...rows.map((row) => Number(row[key] || 0)));
    return rows.map((row, index) => {
      const x = rows.length === 1 ? 50 : (index / (rows.length - 1)) * 100;
      const y = 36 - (Number(row[key] || 0) / max) * 30;
      return `${x},${y}`;
    }).join(' ');
  }

  protected performance(): { label: string; value: string; icon: string }[] {
    const row = (this.data()['performance'] as Row) || {};
    const days = (key: string) => row[key] == null || row[key] === '' ? '—' : `${row[key]} days`;
    const rate = row['offerAcceptanceRate'];
    return [
      { label: 'Average Time to Hire', value: days('timeToHireDays'), icon: 'schedule' },
      { label: 'Offer Acceptance Rate', value: rate == null || rate === '' ? '—' : `${rate}%`, icon: 'verified' },
      { label: 'Average Time to Shortlist', value: days('timeToShortlistDays'), icon: 'fact_check' },
    ];
  }

  protected jobs(): Row[] {
    return ((this.data()['openJobs'] as Row)?.['items'] as Row[]) || [];
  }

  protected jobTotal(): number {
    return Number((this.data()['openJobs'] as Row)?.['total'] || 0);
  }

  protected jobPages(): number {
    return Math.max(1, Math.ceil(this.jobTotal() / 5));
  }

  protected departments(): Row[] {
    return (this.data()['departments'] as Row[]) || [];
  }

  protected sources(): Row[] {
    return (this.data()['sources'] as Row[]) || [];
  }

  protected sourceTotal(): number {
    return this.sources().reduce((sum, row) => sum + Number(row['value'] || 0), 0);
  }

  protected donut(): string {
    const total = this.sourceTotal();
    if (!total) return 'conic-gradient(#e2e8f0 0 100%)';
    const colors = ['var(--mat-sys-primary)', '#7c6bb5', '#9b8ec4', '#64748b', '#94a3b8', '#cbd5e1'];
    let cursor = 0;
    const stops = this.sources().map((row, index) => {
      const start = cursor;
      cursor += (Number(row['value'] || 0) / total) * 100;
      return `${colors[index]} ${start}% ${cursor}%`;
    });
    return `conic-gradient(${stops.join(', ')})`;
  }

  protected timeline(): Row[] {
    return (this.data()['timeline'] as Row[]) || [];
  }

  protected when(value: unknown): string {
    const text = String(value || '');
    if (text.length < 10) return text || '—';
    const date = new Date(`${text.slice(0, 10)}T00:00:00`);
    const day = Number.isNaN(date.getTime()) ? text.slice(0, 10) : date.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' });
    const time = text.length >= 16 ? text.slice(11, 16) : '';
    return time && time !== '00:00' ? `${day}, ${time}` : day;
  }

  protected loaded(): boolean {
    return this.data()['comparisons'] != null;
  }

  protected rangeLabel(): string {
    const period = (this.data()['period'] as Row) || {};
    if (!period['from']) return '';
    return `${this.when(period['from'])} – ${this.when(period['to'])}`;
  }

  protected dateLabel(): string {
    return `${this.pretty(this.fromDate())} – ${this.pretty(this.toDate())}`;
  }

  protected openPicker(): void {
    this.picker()?.open();
  }

  protected onRangeStart(value: Date | null): void {
    if (!value || this.sameDay(value, this.fromDate())) return;
    this.fromDate.set(value);
    const end = this.toDate();
    if (end && value <= end) this.applyRange();
  }

  protected onRangeEnd(value: Date | null): void {
    if (!value || this.sameDay(value, this.toDate())) return;
    this.toDate.set(value);
    const start = this.fromDate();
    if (start && start <= value) this.applyRange();
  }

  protected searchJobs(): void {
    this.jobPage.set(1);
    this.load();
  }

  protected ageing(days: unknown): string {
    const value = Number(days || 0);
    return `${value} ${value === 1 ? 'Day' : 'Days'}`;
  }

  private applyRange(): void {
    this.jobPage.set(1);
    this.load();
  }

  private sameDay(left: Date, right: Date | null): boolean {
    return !!right && this.iso(left) === this.iso(right);
  }

  private pretty(value: Date | null): string {
    if (!value) return 'Select date';
    return value.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  private iso(value: Date | null): string {
    if (!value) return '';
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    return `${value.getFullYear()}-${month}-${day}`;
  }
}
