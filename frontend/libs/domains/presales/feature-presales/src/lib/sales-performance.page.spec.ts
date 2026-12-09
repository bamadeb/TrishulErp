import { TestBed } from '@angular/core/testing';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { ApiClient } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { RatingChip } from './rating-chip.component';
import { SalesPerformancePage } from './sales-performance.page';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const performance = (score: number | null, band: string | null) => ({
  score: score === null ? null : score.toFixed(1),
  band,
  label: band ?? 'Not rated',
  scaled: false,
  groups: [
    { group: 'ACTIVITY', name: 'Activity', points: '20.0', outOf: '40.0' },
    { group: 'QUALITY', name: 'Quality', points: '10.0', outOf: '20.0' },
    { group: 'RESULTS', name: 'Results', points: '30.0', outOf: '40.0' },
  ],
  metrics: [
    {
      code: 'WIN_RATE_PCT',
      name: 'Deals won',
      group: 'RESULTS',
      unit: 'pct',
      value: '50.0',
      targetValue: '50',
      weight: '15.00',
      points: '15.00',
      achievementPct: '100.0',
      note: null,
    },
  ],
});

const card = (id: number, name: string, score: number, band: string) => ({
  kind: 'Person',
  id,
  name,
  parent: 'SALES / Chitra Das',
  people: 1,
  performance: performance(score, band),
  members: null,
  leadFigures: {
    leadsGenerated: 8,
    leadsQualified: 4,
    leadsConverted: 2,
    activities: 12,
    activitiesCompleted: 9,
    calls: 6,
    meetings: 2,
    emails: 1,
    otherInteractions: 3,
    averageLeadRating: '3.5',
  },
  dealFigures: {
    opportunitiesCreated: 3,
    inProgress: 1,
    underNegotiation: 1,
    won: 1,
    lost: 1,
    potentialValue: '3000000',
    pipelineValue: '1000000',
    wonValue: '1250000',
    lostValue: '500000',
    conversionPct: '33.3',
    winRatePct: '50.0',
    averageDealRating: '4.0',
  },
});

const DASHBOARD = {
  fromDate: '2026-12-01',
  toDate: '2026-12-05',
  months: '0.16',
  everyone: card(0, 'Everyone in view', 74, 'Good'),
  people: [card(7, 'Asha Rao', 74, 'Good')],
  teams: [{ ...card(1, 'SALES', 74, 'Good'), kind: 'Team' }],
  managers: [
    {
      ...card(9, 'Chitra Das', 55, 'Average'),
      kind: 'Manager',
      members: {
        excellent: 1,
        good: 0,
        average: 0,
        needsImprovement: 1,
        unrated: 0,
      },
    },
  ],
  options: {
    teams: [{ id: 1, name: 'SALES' }],
    managers: [{ id: 9, name: 'Chitra Das' }],
    people: [{ id: 7, name: 'Asha Rao' }],
  },
};

function setup(): {
  fixture: ReturnType<typeof TestBed.createComponent<SalesPerformancePage>>;
  calls: unknown[];
} {
  const calls: unknown[] = [];
  TestBed.configureTestingModule({
    imports: [SalesPerformancePage],
    providers: [
      {
        provide: ApiClient,
        useValue: {
          call: (fn: { PATH?: string }, params?: unknown) => {
            calls.push([fn.PATH, params]);
            return of(
              fn.PATH === '/pre/performance/sales-rating'
                ? DASHBOARD
                : fn.PATH === '/pre/performance/rules'
                  ? []
                  : { sources: [] },
            );
          },
        },
      },
      { provide: AuthStore, useValue: { hasAnyPermission: () => false } },
    ],
  });
  const fixture = TestBed.createComponent(SalesPerformancePage);
  fixture.detectChanges();
  return { fixture, calls };
}

describe('SalesPerformancePage', () => {
  it('shows the overall score and the teams with the points of each group', () => {
    const { fixture } = setup();
    const text: string = fixture.nativeElement.textContent;
    expect(text).toContain('Overall score');
    expect(text).toContain('SALES');
    expect(text).toContain('74.0 / 100');
    expect(text).toContain('Good');
    expect(text).toContain('20.0 / 40.0'); // activity points
  });

  it('shows how many people of each manager are in each band', () => {
    const { fixture } = setup();
    fixture.nativeElement.querySelectorAll('.views button')[2].click();
    fixture.detectChanges();
    const text: string = fixture.nativeElement.textContent;
    expect(text).toContain('Chitra Das');
    expect(text).toContain('🟢 1 · 🔵 0 · 🟡 0 · 🔴 1');
  });

  it('opens the figures and how the score was worked out for a picked row', () => {
    const { fixture } = setup();
    fixture.nativeElement.querySelector('tr.pickable').click();
    fixture.detectChanges();
    const text: string = fixture.nativeElement.textContent;
    expect(text).toContain("How SALES's score was worked out");
    expect(text).toContain('Under negotiation');
    expect(text).toContain('Actual revenue');
    expect(text).toContain('Deals won');
    expect(text).toContain('50%'); // the target
    expect(text).toContain('100.0%'); // reached
  });

  it('asks the server again when a filter changes', () => {
    const { fixture, calls } = setup();
    const before = calls.length;
    fixture.componentInstance['status'].set('Won');
    fixture.detectChanges();
    expect(calls.length).toBeGreaterThan(before);
    expect(JSON.stringify(calls[calls.length - 1])).toContain(
      '"opportunityStatus":"Won"',
    );
  });
});

describe('RatingChip', () => {
  it('shows the score and the band as a word as well as a colour', () => {
    const cases: [
      string,
      'Excellent' | 'Good' | 'Average' | 'Needs improvement',
    ][] = [
      ['90.0', 'Excellent'],
      ['74.0', 'Good'],
      ['55.0', 'Average'],
      ['20.0', 'Needs improvement'],
    ];
    for (const [score, band] of cases) {
      const f = TestBed.createComponent(RatingChip);
      f.componentRef.setInput('score', score);
      f.componentRef.setInput('band', band);
      f.detectChanges();
      expect(f.nativeElement.querySelector('.chip').className).toContain(
        band.replace(' ', '-'),
      );
      expect(f.nativeElement.textContent).toContain(`${score} / 100`);
      expect(f.nativeElement.textContent).toContain(band);
    }
  });

  it('says so when there is nothing to rate', () => {
    const f = TestBed.createComponent(RatingChip);
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('Not rated');
  });
});
