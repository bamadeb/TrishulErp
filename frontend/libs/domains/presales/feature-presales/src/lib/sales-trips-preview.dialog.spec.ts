import { TestBed } from '@angular/core/testing';
import { MAT_DIALOG_DATA } from '@angular/material/dialog';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { provideRouter } from '@angular/router';
import { ApiClient } from '@trishul/core-api';
import { of } from 'rxjs';
import { SalesTripsPreviewDialog } from './sales-trips-preview.dialog';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const trip = (id: number, day: number, km: number | null) => ({
  id,
  engineerName: 'Asha Rao',
  activityType: 'Visit',
  startAt: `2026-12-${String(day).padStart(2, '0')}T04:00:00Z`,
  status: 'Completed',
  effectiveDistanceKm: km,
});

function render(trips: unknown[], data: object) {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      { provide: MAT_DIALOG_DATA, useValue: data },
      { provide: ApiClient, useValue: { call: () => of(trips) } },
    ],
  });
  return TestBed.createComponent(SalesTripsPreviewDialog);
}

describe('SalesTripsPreviewDialog', () => {
  it('lists the latest five trips, newest first, and says how many there are', async () => {
    const fixture = render(
      [1, 2, 3, 4, 5, 6, 7].map((d) => trip(d, d, d)),
      { leadId: 4, label: 'Lead LD-4' },
    );
    await fixture.whenStable();
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    const rows = el.querySelectorAll('tbody tr');
    expect(rows.length).toBe(5);
    expect(rows[0].textContent).toContain('07 Dec 2026');
    expect(rows[4].textContent).toContain('03 Dec 2026');
    const text = (el.textContent ?? '').replace(/\s+/g, ' ');
    expect(text).toContain('7 trips · latest 5');
    expect(text).toContain('Lead LD-4');
  });

  it('says so when there are no trips', async () => {
    const fixture = render([], { opportunityId: 9, label: 'Deal DL-9' });
    await fixture.whenStable();
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain(
      'No trips yet',
    );
  });
});
