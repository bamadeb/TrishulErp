import { TestBed } from '@angular/core/testing';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { provideRouter } from '@angular/router';
import { ApiClient } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { DealOrderCard } from './deal-order.card';

try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

const order = (status: string) => ({
  orderId: 4,
  orderNo: 'SO/004',
  status,
  total: '2000000',
  advanceReceived: '0',
  creditCheckStatus: 'Passed',
  financeMode: 'Cash',
  financeApplicationNo: null,
  customerPoNo: 'PO-1',
  expectedDeliveryDate: null,
  serviceCallId: null,
  serviceCallNo: null,
  exchange: null,
  wonAt: '2026-12-01T10:00:00Z',
});

async function render(status: string, dealStatus = 'Won') {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      {
        provide: ApiClient,
        useValue: { call: () => of(order(status)) },
      },
      {
        provide: AuthStore,
        useValue: { hasPermission: () => true, hasAnyPermission: () => true },
      },
    ],
  });
  const fixture = TestBed.createComponent(DealOrderCard);
  fixture.componentRef.setInput('deal', {
    id: 9,
    status: dealStatus,
    wonSalesOrderId: 4,
  });
  await fixture.whenStable();
  fixture.detectChanges();
  await fixture.whenStable();
  fixture.detectChanges();
  return (fixture.nativeElement as HTMLElement).textContent ?? '';
}

describe('DealOrderCard', () => {
  it('offers to reopen the deal when its order was cancelled', async () => {
    const text = await render('Cancelled');
    expect(text).toContain('SO/004');
    expect(text).toContain('Reopen the deal');
    expect(text).toContain('cancelled in Sales');
  });

  it('does not offer it while the order is live', async () => {
    TestBed.resetTestingModule();
    const text = await render('Approved');
    expect(text).toContain('SO/004');
    expect(text).not.toContain('Reopen the deal');
  });

  it('shows nothing once the deal is open again', async () => {
    TestBed.resetTestingModule();
    const text = await render('Cancelled', 'Open');
    expect(text).not.toContain('SO/004');
  });
});
