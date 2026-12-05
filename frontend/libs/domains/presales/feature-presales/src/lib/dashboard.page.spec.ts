import { TestBed } from '@angular/core/testing';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { provideRouter } from '@angular/router';
import { ApiClient } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { PresalesDashboardPage } from './dashboard.page';
import { MachineLinesEditor, linesComplete } from './machine-lines.editor';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const page = (items: unknown[]) => ({
  items,
  total: items.length,
  page: 1,
  pageSize: 6,
});

const RESPONSES: Record<string, unknown> = {
  '/pre/reports/overview': {
    month: '2026-12-01',
    tiles: [
      {
        label: 'Open deals',
        value: '4',
        detail: 'worth 90 lakh',
        tone: 'neutral',
      },
    ],
  },
  '/pre/leads': page([
    {
      id: 1,
      leadNo: 'LD-1',
      prospectName: 'Mr Dash',
      status: 'Contacted',
      assignedToName: null,
    },
  ]),
  '/pre/follow-ups': page([
    {
      id: 5,
      activityType: 'Call',
      leadName: 'Mr Dash',
      nextFollowUpAt: '2026-12-05T10:00:00Z',
      employeeName: 'Asha',
    },
  ]),
  '/pre/sales-activities': page([]),
  '/pre/opportunities': page([
    {
      id: 9,
      opportunityNo: 'OP-9',
      customerName: 'Mahanadi Coal',
      stageName: 'Quotation',
      daysInStage: 12,
      estimatedValue: '2500000',
    },
  ]),
  '/pre/quotations/outstanding': [
    {
      id: 3,
      quotationNo: 'QT-3',
      customerName: 'Mahanadi Coal',
      opportunityId: 9,
      status: 'Sent',
      daysLeft: 3,
      total: '2400000',
    },
  ],
  '/pre/performance/dashboard': {
    fromDate: '2026-12-01',
    toDate: '2026-12-05',
    insights: [],
    rows: [
      {
        employeeName: 'Asha Rao',
        tasksCreated: 8,
        tasksCompleted: 6,
        taskCompletionPct: '75.0',
        leadsGenerated: 4,
        leadsQualified: 3,
        opportunitiesGenerated: 3,
        opportunitiesLost: 1,
        ordersWon: 1,
        actualSalesValue: '1250000',
        leadToOpportunityPct: '75.0',
      },
    ],
    team: { employeeName: 'Team' },
  },
};

describe('PresalesDashboardPage', () => {
  it('shows the queues that need action and the month so far', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        {
          provide: ApiClient,
          useValue: {
            call: (fn: { PATH: string }) => of(RESPONSES[fn.PATH] ?? []),
          },
        },
        {
          provide: AuthStore,
          useValue: { hasPermission: () => true, hasAnyPermission: () => true },
        },
      ],
    });
    const fixture = TestBed.createComponent(PresalesDashboardPage);
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Open deals');
    expect(text).toContain('Leads to qualify');
    expect(text).toContain('LD-1');
    expect(text).toContain('Follow-ups due');
    expect(text).toContain('OP-9');
    expect(text).toContain('QT-3');
    expect(text).toContain('3 d left');
    expect(text).toContain('6 of 8 (75.0%)');
  });
});

describe('MachineLinesEditor', () => {
  it('offers only models of the brand already chosen', async () => {
    TestBed.configureTestingModule({});
    const fixture = TestBed.createComponent(MachineLinesEditor);
    fixture.componentRef.setInput('models', [
      { id: 1, name: 'EX210', principalId: 10 },
      { id: 2, name: 'ZX80', principalId: 10 },
      { id: 3, name: 'Other', principalId: 20 },
    ]);
    fixture.componentRef.setInput('lines', [
      { machineModelId: 1, quantity: 1 },
    ]);
    await fixture.whenStable();
    fixture.detectChanges();
    const allowed = (
      fixture.componentInstance as unknown as {
        allowed: () => { name: string }[];
      }
    ).allowed();
    expect(allowed.map((m) => m.name)).toEqual(['EX210', 'ZX80']);
    expect(linesComplete([{ machineModelId: 0, quantity: 1 }])).toBe(false);
    expect(linesComplete([{ machineModelId: 2, quantity: 3 }])).toBe(true);
  });
});
