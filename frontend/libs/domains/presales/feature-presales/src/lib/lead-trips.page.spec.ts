import { TestBed } from '@angular/core/testing';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { provideRouter } from '@angular/router';
import { ApiClient } from '@trishul/core-api';
import { of } from 'rxjs';
import { LeadTripsPage } from './lead-trips.page';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const trip = (id: number, km: number, status = 'Completed') => ({
  id,
  engineerName: 'Asha Rao',
  activityType: 'Visit',
  startAt: '2026-12-05T04:00:00Z',
  endAt: status === 'In progress' ? null : '2026-12-05T05:00:00Z',
  status,
  effectiveDistanceKm: km,
  durationMinutes: 60,
  vehicleType: 'Own bike',
  isGpsTracked: true,
  needsReview: false,
  untrackedKm: null,
  remarks: null,
});

function render(
  trips: unknown[],
  subject: 'leadId' | 'opportunityId' = 'leadId',
) {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      {
        provide: ApiClient,
        useValue: {
          call: (fn: { PATH: string }) =>
            of(
              fn.PATH.endsWith('/trips')
                ? trips
                : subject === 'leadId'
                  ? { id: 4, leadNo: 'LD-4', prospectName: 'Mr Rao' }
                  : { id: 4, opportunityNo: 'DL-4', customerName: 'Acme' },
            ),
        },
      },
    ],
  });
  const fixture = TestBed.createComponent(LeadTripsPage);
  fixture.componentRef.setInput(subject, '4');
  return fixture;
}

describe('LeadTripsPage', () => {
  it('lists each salesperson trip with the total distance', async () => {
    const fixture = render([trip(1, 12.5), trip(2, 7.5, 'In progress')]);
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('LD-4');
    expect(text).toContain('Asha Rao');
    expect(text).toContain('2 trips');
    expect(text).toContain('20 km in total');
    expect(text).toContain('On a trip now');
  });

  it('says so when the lead has no trips', async () => {
    const fixture = render([]);
    await fixture.whenStable();
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain(
      'No trips yet',
    );
  });

  it('shows the trips of a deal under its own number', async () => {
    const fixture = render([trip(1, 5)], 'opportunityId');
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('DL-4');
    expect(text).toContain('Back to deal');
    expect(text).toContain('1 trips');
  });
});
