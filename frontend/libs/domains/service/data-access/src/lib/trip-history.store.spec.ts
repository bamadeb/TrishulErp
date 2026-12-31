import { TestBed } from '@angular/core/testing';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { TripApi } from './trip.api';
import { TripHistoryStore } from './trip-history.store';

const ENGINEER = 7;

function setup(employeeId: number, permissions: string[]) {
  const api = {
    callTrips: vi.fn(() => of([{ id: 275, engineerEmployeeId: ENGINEER }])),
    manualTravel: vi.fn(() => of([])),
    adjustments: vi.fn(() => of([])),
    route: vi.fn(() => of(null)),
    diagnostics: vi.fn(() => of([])),
    syncStatus: vi.fn(() => of(null)),
  };
  const auth = {
    user: () => ({ employeeId }),
    hasAnyPermission: (codes: string[]) => codes.some((code) => permissions.includes(code)),
  };
  TestBed.configureTestingModule({
    providers: [
      TripHistoryStore,
      { provide: TripApi, useValue: api },
      { provide: AuthStore, useValue: auth },
    ],
  });
  const store = TestBed.inject(TripHistoryStore);
  store.load(63);
  return { api, store };
}

describe('TripHistoryStore', () => {
  it("does not request the GPS details of a colleague's trip", () => {
    const { api, store } = setup(8, ['trk.trip.manage']);

    expect(store.selectedTrip()?.id).toBe(275);
    expect(store.canSeeDetails()).toBe(false);
    for (const call of [api.route, api.diagnostics, api.syncStatus, api.adjustments]) {
      expect(call).not.toHaveBeenCalled();
    }
    expect(store.evidenceLoading()).toBe(false);
    expect(store.adjustmentsLoading()).toBe(false);
  });

  it.each([
    ['the engineer who made the trip', ENGINEER, ['trk.trip.manage']],
    ['a reviewer', 8, ['trk.trip.view.team']],
  ])('loads the GPS details for %s', (_who, employeeId, permissions) => {
    const { api, store } = setup(employeeId, permissions);

    expect(store.canSeeDetails()).toBe(true);
    expect(api.route).toHaveBeenCalledWith(275);
    expect(api.adjustments).toHaveBeenCalledWith(275);
  });
});
