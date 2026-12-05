import { TestBed } from '@angular/core/testing';
import { MatDialog } from '@angular/material/dialog';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { provideRouter } from '@angular/router';
import { ApiClient } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { ActivitiesPage } from './activities.page';
import { ActivityHistoryDialog, EditActivityDialog } from './activity.dialogs';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const activity = (over: Record<string, unknown>) => ({
  id: 1,
  employeeId: 7,
  employeeName: 'Asha',
  activityType: 'Task',
  leadId: null,
  leadName: null,
  customerId: null,
  customerName: null,
  opportunityId: null,
  plannedAt: '2026-12-06T10:00:00Z',
  startedAt: null,
  endedAt: null,
  outcome: null,
  notes: null,
  nextFollowUpAt: null,
  title: null,
  priority: 'Normal',
  status: 'Pending',
  taskTypeId: 3,
  taskTypeName: 'Make customer calls',
  categoryId: 1,
  categoryName: 'Lead generation',
  rowVersion: 'v1',
  ...over,
});

async function render(items: unknown[], calls: string[]) {
  const dialog = {
    open: (component: { name: string }) => {
      calls.push('dialog:' + component.name);
      return { afterClosed: () => of(undefined) };
    },
  };
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      { provide: MatDialog, useValue: dialog },
      {
        provide: ApiClient,
        useValue: {
          call: (fn: { PATH: string }) => {
            calls.push(fn.PATH);
            return of(
              fn.PATH === '/pre/sales-activities'
                ? { items, total: items.length, page: 1, pageSize: 20 }
                : activity({}),
            );
          },
        },
      },
      {
        provide: AuthStore,
        useValue: {
          hasPermission: () => true,
          hasAnyPermission: () => true,
          user: () => ({ employeeId: 7 }),
        },
      },
    ],
  });
  const fixture = TestBed.createComponent(ActivitiesPage);
  await fixture.whenStable();
  fixture.detectChanges();
  await new Promise((resolve) => setTimeout(resolve, 500)); // the list loads after a short pause
  await fixture.whenStable();
  fixture.detectChanges();
  return fixture.nativeElement as HTMLElement;
}

const buttons = (root: HTMLElement) =>
  [...root.querySelectorAll('button')].map((b) => b.textContent?.trim());

describe('ActivitiesPage actions', () => {
  it('offers Start, Change and History on my planned task', async () => {
    const calls: string[] = [];
    const root = await render([activity({})], calls);
    expect(buttons(root)).toEqual(
      expect.arrayContaining(['Start', 'Change', 'History']),
    );
  });

  it('does not offer Start once it is started, nor Change once it is done', async () => {
    const started = await render(
      [activity({ startedAt: '2026-12-06T09:00:00Z', status: 'In Progress' })],
      [],
    );
    expect(buttons(started)).not.toContain('Start');
    expect(buttons(started)).toContain('Change');
    TestBed.resetTestingModule();
    const done = await render(
      [activity({ endedAt: '2026-12-06T11:00:00Z', status: 'Completed' })],
      [],
    );
    expect(buttons(done)).not.toContain('Change');
    expect(buttons(done)).toContain('History');
  });

  it('shows no Start or Change on a colleague’s task', async () => {
    const root = await render([activity({ employeeId: 9 })], []);
    expect(buttons(root)).not.toContain('Start');
    expect(buttons(root)).not.toContain('Change');
    expect(buttons(root)).toContain('History');
  });

  it('calls the API to start, and opens the change and history dialogs', async () => {
    const calls: string[] = [];
    const root = await render([activity({})], calls);
    const click = (label: string) =>
      (
        [...root.querySelectorAll('button')].find(
          (b) => b.textContent?.trim() === label,
        ) as HTMLButtonElement
      ).click();
    click('Start');
    expect(calls).toContain('/pre/sales-activities/{activityId}/start');
    click('Change');
    click('History');
    expect(calls).toContain('dialog:' + EditActivityDialog.name);
    expect(calls).toContain('dialog:' + ActivityHistoryDialog.name);
  });
});
