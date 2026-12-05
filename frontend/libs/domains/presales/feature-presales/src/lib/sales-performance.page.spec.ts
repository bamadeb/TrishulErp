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

const section = (rating: number | null, indicator: string | null) => ({
  score: rating === null ? null : `${rating}.00`,
  rating,
  indicator,
  label: indicator ?? 'Not rated',
  metrics: [
    {
      code: 'WIN_RATE_PCT',
      name: 'Deals won',
      unit: 'pct',
      value: '50.0',
      score: '5.00',
      weight: '30',
      floorValue: '10',
      targetValue: '50',
    },
  ],
});

const card = (id: number, name: string, lead: number, deal: number) => ({
  kind: 'Person',
  id,
  name,
  parent: 'SALES / Chitra Das',
  people: 1,
  lead: section(lead, lead >= 4 ? 'Green' : lead === 3 ? 'Yellow' : 'Red'),
  deal: section(deal, deal >= 4 ? 'Green' : deal === 3 ? 'Yellow' : 'Red'),
  overall: section(3, 'Yellow'),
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
  everyone: card(0, 'Everyone in view', 4, 2),
  people: [card(7, 'Asha Rao', 4, 2)],
  teams: [{ ...card(1, 'SALES', 4, 2), kind: 'Team' }],
  managers: [
    {
      ...card(9, 'Chitra Das', 3, 3),
      kind: 'Manager',
      members: { green: 1, yellow: 0, red: 1, unrated: 0 },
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
  it('shows the overall rating and the teams with both section ratings', () => {
    const { fixture } = setup();
    const text: string = fixture.nativeElement.textContent;
    expect(text).toContain('Overall rating');
    expect(text).toContain('SALES');
    expect(text).toContain('4/5');
    expect(text).toContain('2/5');
    expect(text).toContain('Good');
    expect(text).toContain('Poor');
  });

  it('shows the green, yellow and red people of each manager', () => {
    const { fixture } = setup();
    fixture.nativeElement.querySelectorAll('.views button')[2].click();
    fixture.detectChanges();
    const text: string = fixture.nativeElement.textContent;
    expect(text).toContain('Chitra Das');
    expect(text).toContain('🟢 1 · 🟡 0 · 🔴 1');
  });

  it('opens the figures and how each rating was worked out for a picked row', () => {
    const { fixture } = setup();
    fixture.nativeElement.querySelector('tr.pickable').click();
    fixture.detectChanges();
    const text: string = fixture.nativeElement.textContent;
    expect(text).toContain('lead generation and follow-up');
    expect(text).toContain('Under negotiation');
    expect(text).toContain('Actual revenue');
    expect(text).toContain('10% → 50%');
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
  it('is green for 4-5, yellow for 3 and red for 1-2, with the word as well as the colour', () => {
    const cases: [number, 'Green' | 'Yellow' | 'Red', string][] = [
      [5, 'Green', 'Good'],
      [4, 'Green', 'Good'],
      [3, 'Yellow', 'Average'],
      [2, 'Red', 'Poor'],
      [1, 'Red', 'Poor'],
    ];
    for (const [rating, indicator, word] of cases) {
      const f = TestBed.createComponent(RatingChip);
      f.componentRef.setInput('rating', rating);
      f.componentRef.setInput('indicator', indicator);
      f.detectChanges();
      expect(f.nativeElement.querySelector('.chip').className).toContain(
        indicator,
      );
      expect(f.nativeElement.textContent).toContain(`${rating}/5`);
      expect(f.nativeElement.textContent).toContain(word);
    }
  });

  it('says so when there is nothing to rate', () => {
    const f = TestBed.createComponent(RatingChip);
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('Not rated');
  });
});
