import { TestBed } from '@angular/core/testing';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { ApiClient } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { ReportsPage } from './reports.page';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const RESPONSES: Record<string, unknown> = {
  '/pre/reports/overview': {
    month: '2026-12-01',
    tiles: [
      {
        label: 'Open deals',
        value: '4',
        detail: 'worth Rs 9,000,000',
        tone: 'neutral',
      },
      {
        label: 'Late deals',
        value: '1',
        detail: 'over their stage allowance',
        tone: 'bad',
      },
    ],
  },
  '/pre/reports/funnel': {
    fromDate: '2026-12-01',
    toDate: '2026-12-04',
    steps: [
      { label: 'Leads captured', count: 10 },
      { label: 'Qualified', count: 6 },
    ],
    leadToDealPct: '40.0',
    dealToWonPct: '25.0',
    bySource: [{ sourceName: 'Expo', leads: 6, converted: 3, won: 1, lost: 1 }],
  },
};

describe('ReportsPage', () => {
  it('shows the headline tiles and the funnel from the API', async () => {
    const api = {
      call: (fn: { PATH: string }) => of(RESPONSES[fn.PATH] ?? []),
    };
    const auth = { hasPermission: () => true, hasAnyPermission: () => true };
    TestBed.configureTestingModule({
      providers: [
        { provide: ApiClient, useValue: api },
        { provide: AuthStore, useValue: auth },
      ],
    });
    const fixture = TestBed.createComponent(ReportsPage);
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Open deals');
    expect(text).toContain('over their stage allowance');
    expect(text).toContain('Leads captured');
    expect(text).toContain('Expo');
    expect(text).toContain('lead to deal 40.0%');
  });
});
