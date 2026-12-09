import { TestBed } from '@angular/core/testing';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { provideRouter } from '@angular/router';
import { ApiClient } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { PerformancePage } from './performance.page';
import { RatingCard, starsText } from './rating-card.component';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const ROW = {
  employeeId: 7,
  employeeName: 'Asha Rao',
  tasksCreated: 12,
  tasksCompleted: 9,
  tasksPending: 2,
  tasksOverdue: 1,
  taskCompletionPct: '75.0',
  leadGenerationTasks: 5,
  opportunityDevelopmentTasks: 7,
  calls: 6,
  meetings: 2,
  followUps: 4,
  leadsGenerated: 8,
  leadsQualified: 4,
  opportunitiesGenerated: 3,
  opportunitiesProgressed: 2,
  opportunitiesLost: 0,
  quotationsSubmitted: 2,
  ordersWon: 1,
  estimatedValue: '5000000',
  actualSalesValue: '2500000',
  activityRating: 4,
  averageLeadRating: '3.5',
  averageOpportunityRating: '4.0',
  leadToOpportunityPct: '37.5',
  opportunityToOrderPct: '33.3',
  tasksPerOpportunity: '4.0',
  weakestStage: 'Quotation',
};

const RESPONSES: Record<string, unknown> = {
  '/pre/performance/dashboard': {
    fromDate: '2026-12-01',
    toDate: '2026-12-04',
    rows: [ROW],
    team: { ...ROW, employeeId: 0, employeeName: 'Team' },
    insights: [
      { employeeId: 7, kind: 'Best lead quality', text: 'Asha Rao leads.' },
    ],
  },
  '/pre/performance/rating-analysis': {
    fromDate: '2026-12-01',
    toDate: '2026-12-04',
    leadsByRating: [],
    dealsByRating: [],
    taskYield: [],
    activityYield: [],
    highRatedWinRatePct: '50.0',
    lowRatedWinRatePct: '10.0',
    answer: 'Better rated deals win more often.',
  },
  '/pre/performance/drill': {
    kind: 'tasks',
    total: 1,
    rows: [
      {
        id: 1,
        link: '/presales/leads/1',
        reference: 'LD-1',
        title: 'Cold call',
        subtitle: null,
        owner: 'Asha Rao',
        when: '2026-12-02T00:00:00Z',
        status: 'Completed',
        stars: 4,
        value: null,
      },
    ],
  },
  '/pre/ratings/{subject}/{entityId}': {
    subject: 'Lead',
    entityId: 1,
    stars: 4,
    source: 'Calculated',
    calculatedStars: 4,
    calculatedScore: '3.8',
    criteriaUsed: 1,
    criteriaTotal: 8,
    manualStars: null,
    manualReason: null,
    manualAt: null,
    calculatedAt: null,
    criteria: [
      {
        criterionId: 1,
        code: 'INTEREST',
        name: 'Customer interest',
        description: null,
        weight: '12.5',
        dataScore: 4,
        manualScore: null,
        manualRemarks: null,
        usedScore: 4,
        usedFrom: 'Data',
      },
    ],
    history: [],
  },
};

const asked: { path: string; params?: Record<string, unknown> }[] = [];

function setup() {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      {
        provide: ApiClient,
        useValue: {
          call: (fn: { PATH: string }, params?: Record<string, unknown>) => {
            asked.push({ path: fn.PATH, params });
            return of(RESPONSES[fn.PATH] ?? []);
          },
        },
      },
      {
        provide: AuthStore,
        useValue: { hasPermission: () => true, hasAnyPermission: () => true },
      },
    ],
  });
}

describe('starsText', () => {
  it('shows what predicts results on the insights tab, without the work tables', async () => {
    setup();
    const fixture = TestBed.createComponent(PerformancePage);
    fixture.componentRef.setInput('section', 'insights');
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Better rated deals win more often.');
    expect(text).toContain('Cold call');
    expect(text).not.toContain('Weakest stage');
  });

  it('fills the stars it has and outlines the rest', () => {
    expect(starsText(3)).toBe('★★★☆☆');
    expect(starsText(null)).toBe('—');
  });
});

describe('PerformancePage', () => {
  it('shows input, output and quality per salesperson, the answer and the drill-down', async () => {
    setup();
    const fixture = TestBed.createComponent(PerformancePage);
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Asha Rao');
    expect(text).toContain('Input');
    expect(text).toContain('Quality');
    expect(text).toContain('Weakest stage');
    expect(text).toContain('Quotation');
    expect(text).toContain('Best lead quality');
    expect(text).not.toContain('Better rated deals win more often.'); // that is the other tab
    expect(text).toContain('75.0%'); // task completion
    const done = [
      ...(fixture.nativeElement as HTMLElement).querySelectorAll('button.pick'),
    ].find((b) => b.textContent?.trim() === '9') as HTMLButtonElement;
    done.click(); // the 9 completed tasks open their records
    fixture.detectChanges();
    await fixture.whenStable();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain(
      'Asha Rao · Completed · tasks',
    );
  });
});

describe('RatingCard', () => {
  it('shows the stars and what each criterion contributed', async () => {
    setup();
    const fixture = TestBed.createComponent(RatingCard);
    fixture.componentRef.setInput('subject', 'Lead');
    fixture.componentRef.setInput('entityId', 1);
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('★★★★☆');
    expect(text).toContain('Customer interest');
    expect(text).toContain('worked out from the criteria');
    // The API's URL says leads / opportunities, not Lead / Opportunity.
    const rating = asked.find(
      (a) => a.path === '/pre/ratings/{subject}/{entityId}',
    );
    expect(rating?.params).toEqual({ subject: 'leads', entityId: 1 });
  });
});
