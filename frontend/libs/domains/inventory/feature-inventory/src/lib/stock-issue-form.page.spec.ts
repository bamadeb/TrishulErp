import { TestBed } from '@angular/core/testing';
import {
  ApiClient,
  getIssueContext,
  listItems,
  listReservationOwners,
} from '@trishul/core-api';
import { InventoryLookups } from '@trishul/inventory-data-access';
import { of } from 'rxjs';
import { StockIssueFormPage } from './stock-issue-form.page';

const request = (id: number, itemId: number | null, quantity: string) => ({
  id,
  itemId,
  itemCode: itemId ? `P${itemId}` : null,
  description: 'Part',
  quantity,
  status: 'Requested',
});

const requests: Record<number, ReturnType<typeof request>[]> = {
  1: [request(11, 5, '2.000'), request(12, null, '1.000')],
  2: [request(21, 6, '3.000')],
};

function setup() {
  const call = vi.fn((fn: unknown, params: Record<string, unknown>) => {
    if (fn === getIssueContext) {
      const id = params['serviceCallId'] as number;
      return of({
        serviceCallId: id,
        engineers: [],
        partRequests: requests[id],
      });
    }
    if (fn === listItems) {
      const id = Number(String(params['search']).slice(1));
      return of({ items: [{ id, itemCode: `P${id}` }] });
    }
    return of(fn === listReservationOwners ? [] : null);
  });
  TestBed.configureTestingModule({
    providers: [
      { provide: ApiClient, useValue: { call } },
      { provide: InventoryLookups, useValue: { locations: () => of([]) } },
    ],
  });
  // The class alone: the template is not needed to check what the lines hold.
  const page = TestBed.runInInjectionContext(() => new StockIssueFormPage());
  const lines = () =>
    page['lines']().map((l) => [
      l.item.value?.id ?? null,
      l.quantity,
      l.partRequestId,
    ]);
  const pick = (id: number) =>
    page['pickCall']({ id, number: `SC/${id}` } as never);
  return { page, lines, pick };
}

describe('StockIssueFormPage requested parts', () => {
  it('lists the chosen call’s requested parts as lines', () => {
    const { lines, pick } = setup();
    pick(1);
    // The request with no item from the item list gets no line.
    expect(lines()).toEqual([[5, '2', 11]]);
  });

  it('replaces them when another call is chosen, keeping typed lines', () => {
    const { page, lines, pick } = setup();
    pick(1);
    page['add']();
    page['lines']()[1].item.setValue({ id: 9 } as never);
    pick(2);
    expect(lines()).toEqual([
      [6, '3', 21],
      [9, '1', null],
    ]);
  });

  it('drops them when the type is no longer a service call', () => {
    const { page, lines, pick } = setup();
    pick(1);
    page['setType']('Internal');
    expect(lines()).toEqual([[null, '1', null]]);
  });
});
