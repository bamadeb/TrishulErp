import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import {
  BrowserTestingModule,
  platformBrowserTesting,
} from '@angular/platform-browser/testing';
import { provideRouter } from '@angular/router';
import { ApiClient } from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { of } from 'rxjs';
import { OpportunityDetailPage } from './opportunity-detail.page';

/** What the API returns for each path; anything else is an empty list. */
const DEAL = {
  id: 7,
  opportunityNo: 'BBSR/OP/00007',
  principalId: 1,
  principalName: 'Tata Hitachi',
  branchId: 1,
  branchName: 'Bhubaneswar',
  leadId: null,
  leadNo: null,
  customerId: 5,
  customerName: 'Mahanadi Coal',
  contactId: 9,
  contactName: 'Ramesh',
  contactPhone: '9437012345',
  machineModelId: 3,
  machineModelName: 'EX210',
  quantity: 2,
  items: [
    {
      id: 1,
      lineNo: 1,
      machineModelId: 3,
      machineModelName: 'EX210',
      quantity: 2,
      expectedUnitPrice: '1200000',
      remarks: null,
    },
    {
      id: 2,
      lineNo: 2,
      machineModelId: 4,
      machineModelName: 'ZX80',
      quantity: 1,
      expectedUnitPrice: null,
      remarks: null,
    },
  ],
  estimatedValue: '2500000.00',
  probabilityPct: null,
  expectedCloseDate: null,
  salespersonEmployeeId: 4,
  salespersonName: 'Asha Das',
  financeMode: 'Financed',
  isExchangeOffered: false,
  competitorId: null,
  competitorName: null,
  competitorPrice: null,
  status: 'Open',
  lostReason: null,
  lostToCompetitorName: null,
  wonSalesOrderId: null,
  closedAt: null,
  currentStageId: 1,
  currentStageName: 'Enquiry',
  stageEnteredAt: null,
  daysInStage: 1,
  expectedDays: 2,
  isOverdue: false,
  canAdvance: true,
  openTasks: [],
  stages: [
    {
      id: 1,
      code: 'ENQ',
      name: 'Enquiry',
      sequence: 1,
      expectedDays: 2,
      state: 'Current',
      items: [],
    },
  ],
  activityCount: 0,
  createdAt: '2026-12-01T00:00:00Z',
  rowVersion: 'AAAA',
};

const RESPONSES: Record<string, unknown> = {
  '/pre/ratings/{subject}/{entityId}': {
    subject: 'Opportunity',
    entityId: 1,
    stars: 3,
    source: 'Calculated',
    calculatedStars: 3,
    calculatedScore: '3.0',
    criteriaUsed: 0,
    criteriaTotal: 8,
    manualStars: null,
    manualReason: null,
    manualAt: null,
    calculatedAt: null,
    criteria: [],
    history: [],
  },
  '/pre/sales-activities': { items: [], total: 0, page: 1, pageSize: 100 },
  '/pre/opportunities/{opportunityId}': DEAL,
  '/pre/opportunities/{opportunityId}/quotations': [
    {
      id: 11,
      quotationNo: 'QT-0011',
      quotationDate: '2026-12-02',
      validUntil: null,
      currentVersion: 1,
      status: 'Submitted',
      state: 'Submitted',
      quotationType: 'Machine',
      total: '2400000.00',
    },
  ],
  '/pre/opportunities/{opportunityId}/availability': {
    machineModelName: 'EX210',
    quantityNeeded: 2,
    totalOnHand: '3',
    isEnough: true,
    items: [
      {
        itemId: 1,
        itemCode: 'EX210-STD',
        description: 'Excavator',
        matchedBy: 'Model',
        uomCode: 'NOS',
        gstPct: '18',
        price: '1200000',
        priceList: 'Retail',
        totalOnHand: '3',
        stock: [
          {
            locationId: 1,
            locationName: 'Main yard',
            branchName: 'Bhubaneswar',
            qtyOnHand: '3',
          },
        ],
      },
    ],
    note: null,
    lines: [
      {
        machineModelName: 'EX210',
        quantityNeeded: 2,
        totalOnHand: '3',
        isEnough: true,
        items: [
          {
            itemId: 1,
            itemCode: 'EX210-STD',
            description: 'Excavator',
            matchedBy: 'Model',
            uomCode: 'NOS',
            gstPct: '18',
            price: '1200000',
            priceList: 'Retail',
            totalOnHand: '3',
            stock: [
              {
                locationId: 1,
                locationName: 'Main yard',
                branchName: 'Bhubaneswar',
                qtyOnHand: '3',
              },
            ],
          },
        ],
        note: null,
      },
      {
        machineModelName: 'ZX80',
        quantityNeeded: 1,
        totalOnHand: '0',
        isEnough: false,
        items: [],
        note: 'No stock item is linked to ZX80.',
      },
    ],
  },
  '/pre/opportunities/{opportunityId}/customer-account': {
    balance: '10000.00',
    creditLimit: '50000.00',
    availableCredit: '40000.00',
    overdue: '0.00',
    unallocated: '0.00',
    openOrders: 1,
  },
  '/pre/opportunities/{opportunityId}/finance-applications': [
    {
      id: 21,
      applicationNo: 'BBSR/FA/00001',
      opportunityId: 7,
      financerId: 1,
      financerName: 'HDFC Bank',
      financerType: 'Bank',
      loanAmount: '1500000.00',
      downPayment: null,
      tenureMonths: 48,
      interestRate: null,
      appliedOn: null,
      status: 'Docs pending',
      sanctionedAmount: null,
      sanctionedOn: null,
      disbursedAmount: null,
      disbursedOn: null,
      financerReference: null,
      history: [],
      rowVersion: 'AAAA',
    },
  ],
  '/pre/opportunities/{opportunityId}/advances': {
    items: [
      {
        receiptId: 31,
        receiptNo: 'BBSR/RC/001',
        receiptDate: '2026-12-03',
        paymentMode: 'NEFT',
        referenceNo: 'UTR1',
        amount: '100000.00',
        allocated: '0.00',
        status: 'Received',
        salesOrderId: null,
        orderNo: null,
      },
    ],
    totalReceived: '100000.00',
    dealValue: '2500000.00',
    percentOfDeal: '4.0',
  },
  '/pre/opportunities/{opportunityId}/timeline': [
    {
      at: '2026-12-01T00:00:00Z',
      kind: 'Stage',
      title: 'Started at Enquiry',
      detail: null,
      by: 'asha',
    },
  ],
};

// The workspace setup file initialises its own copy of the test bed; make sure this one is ready too.
try {
  TestBed.initTestEnvironment(BrowserTestingModule, platformBrowserTesting());
} catch {
  // already initialised
}

describe('OpportunityDetailPage', () => {
  beforeEach(() => {
    const api = {
      call: (fn: { PATH: string }) => of(RESPONSES[fn.PATH] ?? []),
    };
    const auth = {
      hasPermission: () => true,
      hasAnyPermission: () => true,
      user: () => ({ employeeId: 4 }),
    };
    TestBed.configureTestingModule({
      providers: [
        provideZonelessChangeDetection(),
        provideRouter([]),
        { provide: ApiClient, useValue: api },
        { provide: AuthStore, useValue: auth },
      ],
    });
  });

  it('fills every card of the deal from the API', async () => {
    const fixture = TestBed.createComponent(OpportunityDetailPage);
    fixture.componentRef.setInput('opportunityId', '7');
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(text).toContain('BBSR/OP/00007');
    // Quotations, stock and price, customer account (phase 3)
    expect(text).toContain('QT-0011');
    expect(text).toContain('EX210-STD');
    expect(text).toContain('Main yard');
    expect(text).toContain('ZX80 × 1'); // the second machine of the deal
    expect(text).toContain('No stock item is linked to ZX80.');
    expect(text).toContain('Customer account');
    expect(text).toContain('Credit left');
    // Loan application and booking advance (phase 4)
    expect(text).toContain('BBSR/FA/00001');
    expect(text).toContain('HDFC Bank');
    expect(text).toContain('BBSR/RC/001');
    // Timeline
    expect(text).toContain('Started at Enquiry');
  });
});
