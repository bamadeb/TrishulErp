import { ChangeDetectionStrategy, Component, input, output } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatDialog } from '@angular/material/dialog';
import {
  ConfirmDialogData,
  PageHeader,
  StatusBadge,
  StatusSeverity,
  confirmAction,
} from '@trishul/shared-ui';
import { Observable } from 'rxjs';

const SEVERITIES: Record<string, StatusSeverity> = {
  Draft: 'neutral',
  Scheduled: 'info',
  Open: 'info',
  Pending: 'warn',
  'In Progress': 'info',
  Active: 'success',
  Published: 'success',
  Completed: 'success',
  Closed: 'success',
  Approved: 'success',
  Hold: 'warn',
  Rejected: 'danger',
  GOAL: 'info',
  CONFIRM: 'info',
  SELF: 'warn',
  MANAGER: 'warn',
  HOD: 'warn',
  CALIBRATION: 'info',
  APPROVAL: 'warn',
  LETTER: 'info',
  DEVELOPMENT: 'info',
  CLOSED: 'success',
  Outstanding: 'success',
  'Exceeds Expectations': 'success',
  'Meets Expectations': 'info',
  'Needs Improvement': 'warn',
  Unsatisfactory: 'danger',
};

/** Page title row. Uses the shared HRMS page header. */
@Component({
  selector: 'trishul-performance-page-header',
  imports: [PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '[class]': 'tone()' },
  template: `
    <p class="crumb">HR Management / Performance Management / {{ title() }}</p>
    <trishul-page-header [title]="title()" [subtitle]="subtitle()">
      <ng-content />
    </trishul-page-header>
  `,
  styles: `
    .crumb { margin: 0 0 0.15rem; color: var(--mat-sys-on-surface-variant); font: var(--mat-sys-body-small); }
    :host.primary ::ng-deep h1 { color: var(--mat-sys-primary); }
  `,
})
export class PerformancePageHeader {
  readonly title = input.required<string>();
  readonly subtitle = input('');
  readonly tone = input('');
}

/** Filter row. Project outline form fields into it. */
@Component({
  selector: 'trishul-performance-filter-bar',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `<div class="bar"><ng-content /></div>`,
  styles: `
    .bar { display: flex; flex-wrap: wrap; align-items: center; gap: 0.75rem; margin-bottom: 0.75rem; }
    :host ::ng-deep mat-form-field { flex: 1 1 11rem; max-width: 16rem; margin: 0; }
  `,
})
export class PerformanceFilterBar {}

/** Summary card matching the leave and payroll dashboards. */
@Component({
  selector: 'trishul-performance-kpi-card',
  imports: [MatIcon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <article>
      <mat-icon>{{ icon() }}</mat-icon>
      <span>{{ label() }}</span>
      <strong>{{ value() }}</strong>
    </article>
  `,
  styles: `
    article {
      display: flex;
      flex-direction: column;
      gap: 0.2rem;
      min-width: 0;
      padding: 0.85rem 0.9rem;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      box-shadow: 0 1px 3px rgb(0 0 0 / 6%);
    }
    mat-icon { color: var(--mat-sys-primary); }
    span { font: var(--mat-sys-label-medium); color: var(--mat-sys-on-surface-variant); }
    strong { font: var(--mat-sys-headline-small); font-weight: 600; }
  `,
})
export class PerformanceKpiCard {
  readonly label = input.required<string>();
  readonly value = input.required<string | number>();
  readonly icon = input('insights');
}

/** Bordered table shell with the standard pager. */
@Component({
  selector: 'trishul-performance-data-table',
  imports: [MatButton],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section>
      <ng-content />
      <footer>
        <span>Showing {{ from() }}–{{ to() }} of {{ total() }}</span>
        <span class="pages">
          <button mat-button type="button" [disabled]="page() <= 1" (click)="pageChange.emit(page() - 1)">Previous</button>
          <button mat-button type="button" [disabled]="page() >= pageCount()" (click)="pageChange.emit(page() + 1)">Next</button>
        </span>
      </footer>
    </section>
  `,
  styles: `
    section {
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      padding: 0.35rem 0.9rem 0.7rem;
    }
    footer { display: flex; justify-content: space-between; align-items: center; margin-top: 0.35rem; color: var(--mat-sys-on-surface-variant); font: var(--mat-sys-body-small); }
    :host ::ng-deep table { width: 100%; border-collapse: collapse; }
    :host ::ng-deep th, :host ::ng-deep td { padding: 0.65rem 0.4rem; text-align: left; border-bottom: 1px solid var(--mat-sys-outline-variant); vertical-align: middle; }
    :host ::ng-deep th { color: var(--mat-sys-on-surface-variant); font: var(--mat-sys-label-medium); font-weight: 600; }
    :host ::ng-deep td small { display: block; color: var(--mat-sys-on-surface-variant); }
    :host ::ng-deep .empty { color: var(--mat-sys-on-surface-variant); }
  `,
})
export class PerformanceDataTable {
  readonly total = input(0);
  readonly from = input(0);
  readonly to = input(0);
  readonly page = input(1);
  readonly pageCount = input(1);
  readonly pageChange = output<number>();
}

/** Status pill. Reuses the shared badge and its theme colours. */
@Component({
  selector: 'trishul-performance-status-badge',
  imports: [StatusBadge],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `<trishul-status-badge [status]="status()" [severities]="severities" />`,
})
export class PerformanceStatusBadge {
  readonly status = input.required<string>();
  protected readonly severities = SEVERITIES;
}

/** Card section used by forms, progress and reports. */
@Component({
  selector: 'trishul-performance-form-section',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section>
      @if (title()) { <h2>{{ title() }}</h2> }
      <ng-content />
    </section>
  `,
  styles: `
    section {
      min-width: 0;
      padding: 0.9rem 1rem;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      box-shadow: 0 1px 3px rgb(0 0 0 / 6%);
    }
    h2 { margin: 0 0 0.65rem; color: var(--mat-sys-primary); font: var(--mat-sys-title-small); font-weight: 700; }
    :host ::ng-deep mat-form-field { width: 100%; }
  `,
})
export class PerformanceFormSection {
  readonly title = input('');
}

/** Right-hand detail drawer used by every appraisal screen. */
@Component({
  selector: 'trishul-performance-detail-drawer',
  imports: [MatIcon, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (open()) {
      <div class="backdrop" (click)="!busy() && closed.emit()"></div>
      <aside>
        <header>
          <div>
            <h2>{{ title() }}</h2>
            @if (subtitle()) { <p>{{ subtitle() }}</p> }
          </div>
          <button mat-icon-button type="button" aria-label="Close" [disabled]="busy()" (click)="closed.emit()"><mat-icon>close</mat-icon></button>
        </header>
        @if (busy()) { <mat-progress-bar class="drawer-loader" mode="indeterminate" /> }
        <div class="body"><ng-content /></div>
        <footer><ng-content select="[drawerActions]" /></footer>
      </aside>
    }
  `,
  styles: `
    .backdrop { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.28); z-index: 30; }
    aside {
      position: fixed; top: 0; right: 0; z-index: 31; width: min(40rem, 100vw); height: 100vh;
      display: flex; flex-direction: column; background: var(--mat-sys-surface);
      box-shadow: -8px 0 24px rgba(15, 23, 42, 0.12);
    }
    .drawer-loader {
      flex: 0 0 auto; height: 4px;
      --mdc-linear-progress-active-indicator-color: #2563eb;
      --mat-progress-bar-active-indicator-color: #2563eb;
      --mdc-linear-progress-track-color: #dbeafe;
      --mat-progress-bar-track-color: #dbeafe;
    }
    header, footer { display: flex; align-items: flex-start; justify-content: space-between; gap: 0.5rem; padding: 0.9rem 1rem; border-bottom: 1px solid var(--mat-sys-outline-variant); }
    footer { border-bottom: 0; border-top: 1px solid var(--mat-sys-outline-variant); justify-content: flex-end; flex-wrap: wrap; }
    header button[aria-label="Close"] { position: relative; overflow: hidden; }
    header button[aria-label="Close"] ::ng-deep .mat-mdc-button-persistent-ripple,
    header button[aria-label="Close"] ::ng-deep .mat-ripple { inset: 0; }
    h2 { margin: 0; font-size: 1.05rem; }
    header p { margin: 0.15rem 0 0; color: var(--mat-sys-on-surface-variant); font: var(--mat-sys-body-small); }
    .body { overflow: auto; padding: 0.4rem 1rem 1rem; }
  `,
})
export class PerformanceDetailDrawer {
  readonly open = input(false);
  readonly busy = input(false);
  readonly title = input('');
  readonly subtitle = input('');
  readonly closed = output<void>();
}

/** Opens the shared confirmation dialog. No second modal design. */
export class PerformanceConfirmationDialog {
  static open(dialog: MatDialog, data: ConfirmDialogData): Observable<boolean> {
    return confirmAction(dialog, data);
  }
}
