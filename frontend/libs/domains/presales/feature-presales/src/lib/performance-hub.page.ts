import { ChangeDetectionStrategy, Component } from '@angular/core';
import { MatTabLink, MatTabNav, MatTabNavPanel } from '@angular/material/tabs';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { PageHeader } from '@trishul/shared-ui';

/**
 * Performance: one screen for the rating of each salesperson, team or manager, the work behind it and what predicts
 * results. Each tab is a route of its own, so a tab can be bookmarked and the old addresses redirect to it.
 */
@Component({
  selector: 'trishul-performance-hub-page',
  imports: [
    RouterLink,
    RouterLinkActive,
    RouterOutlet,
    MatTabNav,
    MatTabLink,
    MatTabNavPanel,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .tabs {
      margin-bottom: 1rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Performance"
      subtitle="How salespeople, teams and managers are rated, the work behind it, and what leads to results"
    />
    <nav mat-tab-nav-bar class="tabs" [tabPanel]="panel">
      @for (t of tabs; track t.path) {
        <a
          mat-tab-link
          [routerLink]="t.path"
          routerLinkActive
          #active="routerLinkActive"
          [active]="active.isActive"
          >{{ t.label }}</a
        >
      }
    </nav>
    <mat-tab-nav-panel #panel>
      <router-outlet />
    </mat-tab-nav-panel>
  `,
})
export class PerformanceHubPage {
  protected readonly tabs = [
    { path: 'ratings', label: 'Ratings' },
    { path: 'work', label: 'Work and results' },
    { path: 'insights', label: 'What leads to results' },
  ];
}
