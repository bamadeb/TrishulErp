import { HttpErrorResponse, HttpParams } from '@angular/common/http';
import { CurrentUser } from '@trishul/core-auth';
import { MockRoute } from '@trishul/core-http';
import { mockCustomerRoutes } from './mock-customers';
import { mockEmployeeRoutes } from './mock-employees';
import { mockDataFreshnessRoutes } from './mock-data-freshness';
import { mockOrganizationRoutes } from './mock-organization';
import { mockServiceImportRoutes } from './mock-service-import';
import { mockTeamRoutes } from './mock-teams';
import { mockUserRoutes } from './mock-users';
import {
  PageServiceCallListItem,
  PageUnassignedCallItem,
} from '@trishul/core-api';
import {
  CALL_STATUSES,
  CallPriority,
  CallStatusLogItem,
  EngineerOption,
  EngineerWorkload,
  LookupValueOut,
  MachineUnitOption,
  ServiceCallCreate,
  ServiceCallDetail,
  ServiceCallListItem,
  ServiceCallStatusChange,
  ServiceCallTriageUpdate,
} from '@trishul/service-data-access';

/** Status changes made in mock mode, per call id (newest first), shown in the detail page's history. */
const mockHistory = new Map<number, CallStatusLogItem[]>();
let mockHistoryId = 1;

const MOCK_ENGINEERS: EngineerOption[] = [
  { id: 10, name: 'Rahul Patil', employeeCode: 'EMP0010', openCalls: 2 },
  { id: 11, name: 'Sneha Kulkarni', employeeCode: 'EMP0011', openCalls: 5 },
  { id: 12, name: 'Imran Shaikh', employeeCode: 'EMP0012', openCalls: 0 },
];

// Mirrors the mock customer seeds (see mock-customers.ts) so the triage PATCH can echo a name.
const MOCK_CUSTOMER_NAMES: Record<number, string> = {
  10: 'Blue Earth Movers',
  11: 'Deccan Fabricators Pvt Ltd',
  12: 'Ravi Kumar',
};

const LOOKUPS: Record<string, LookupValueOut[]> = {
  CALL_TYPE: [
    { id: 1, code: 'BREAKDOWN', name: 'Breakdown', sortOrder: 1 },
    { id: 2, code: 'PERIODIC_SERVICE', name: 'Periodic service', sortOrder: 2 },
    { id: 3, code: 'INSTALLATION', name: 'Installation', sortOrder: 3 },
    { id: 4, code: 'INSPECTION', name: 'Inspection', sortOrder: 4 },
  ],
  CALL_SOURCE: [
    { id: 11, code: 'PHONE', name: 'Phone', sortOrder: 1 },
    { id: 12, code: 'WHATSAPP', name: 'WhatsApp', sortOrder: 2 },
    { id: 13, code: 'EMAIL', name: 'Email', sortOrder: 3 },
  ],
};

const MOCK_MACHINES: MachineUnitOption[] = [
  {
    id: 1,
    serialNumber: 'THX600123',
    modelName: 'EX 200LC',
    customerName: 'Shree Ganesh Infra',
    customerSiteId: null,
    siteName: null,
    engineerName: 'Satyajit Tung',
    asc: {
      contractId: 1,
      contractNo: 'ANGUL/ASC/00001',
      state: 'Active',
      planName: 'ASC 12 months - 20 Ton',
      startDate: '2026-04-01',
      endDate: '2027-03-31',
      visitsIncluded: 12,
      visitsUsed: 5,
      visitsRemaining: 7,
    },
  },
  { id: 2, serialNumber: 'THB700456', modelName: 'SHINRAI BX80', customerName: 'Deccan Fabricators', customerSiteId: null, siteName: null, engineerName: null, asc: null },
  { id: 3, serialNumber: 'API300789', modelName: 'GA 37 VSD+', customerName: 'Sahyadri Pharma', customerSiteId: null, siteName: null, engineerName: null, asc: null },
];

/** Fixtures used when config.json has "useMockApi": true. They mirror the API contract, not real data. */

const currentUser: CurrentUser = {
  id: 1,
  username: 'demo.admin',
  displayName: 'Demo Admin',
  roleNames: ['Administrator'],
  email: 'demo.admin@example.com',
  defaultBranchId: 1,
  employeeId: null,
  permissions: ['*'],
  branches: [
    { id: 1, code: 'PUN', name: 'Pune', branchType: 'Branch', warehouseId: null, warehouseName: null, regionId: null, regionName: null },
    { id: 2, code: 'MUM', name: 'Mumbai', branchType: 'Branch', warehouseId: null, warehouseName: null, regionId: null, regionName: null },
    { id: 3, code: 'NGP', name: 'Nagpur', branchType: 'Branch', warehouseId: null, warehouseName: null, regionId: null, regionName: null },
  ],
  principals: [
    { id: 1, code: 'ATLAS_COPCO', name: 'Atlas Copco', companyName: null, inspectionReportRequired: true },
    { id: 2, code: 'TATA_HITACHI', name: 'Tata Hitachi', companyName: null, inspectionReportRequired: false },
  ],
};

const customers = [
  'Shree Ganesh Infra',
  'Deccan Fabricators',
  'Sahyadri Pharma',
  'Konkan Stone Crushers',
  'Vidarbha Textiles',
  'Pune Auto Components',
  'Marathwada Agro Foods',
];
const machines = [
  ['Atlas Copco', 'GA 37 VSD+', 'API'],
  ['Atlas Copco', 'GA 75', 'AII'],
  ['Atlas Copco', 'FD 300 dryer', 'ITR'],
  ['Tata Hitachi', 'EX 200LC', 'THX'],
  ['Tata Hitachi', 'SHINRAI BX80', 'THB'],
];
const complaints = [
  'High discharge temperature, unit tripping after 20 minutes',
  'Oil carry-over in compressed air line',
  'Service due at 4000 running hours',
  'Hydraulic oil leakage near boom cylinder',
  'Engine not starting, battery checked OK',
  'Abnormal noise from air end',
  'Dryer dew point alarm',
];
const engineers = [
  'Rahul Patil',
  'Sneha Kulkarni',
  'Imran Shaikh',
  'Amit Deshmukh',
  null,
];
const priorities: CallPriority[] = [
  'Critical',
  'High',
  'Normal',
  'Normal',
  'Low',
];

const now = Date.now();
const calls: (ServiceCallListItem & {
  branchId: number;
  principalId: number;
})[] = Array.from({ length: 87 }, (_, i) => {
  const [brand, model, serialPrefix] = machines[i % machines.length];
  const receivedAt = new Date(now - i * 5.5 * 3600_000);
  const status = CALL_STATUSES[(i * 7) % CALL_STATUSES.length];
  return {
    id: 1000 + i,
    callNo: `SC/25-26/${String(4210 - i).padStart(5, '0')}`,
    receivedAt: receivedAt.toISOString(),
    principalCode: brand === 'Atlas Copco' ? 'ATLAS_COPCO' : 'TATA_HITACHI',
    principalId: brand === 'Atlas Copco' ? 1 : 2,
    branchId: (i % 3) + 1,
    customerId: (i % customers.length) + 1,
    customerName: customers[i % customers.length],
    customerPhone: `98765${String(10000 + (i % customers.length) * 111)}`,
    machineUnitId: 1000 + i,
    machineSerialNo: `${serialPrefix}${String(600000 + i * 37)}`,
    machineModel: model,
    complaintDescription: complaints[i % complaints.length],
    priority: priorities[i % priorities.length],
    isMachineDown: i % 4 === 0,
    isAscPriority: i % 5 === 0,
    coverageType: (['Warranty', 'Contract', 'Chargeable'] as const)[i % 3],
    currentStatus: status,
    assignedEngineerId: null,
    assignedEngineerName:
      status === 'Logged' ? null : engineers[i % engineers.length],
    supportEngineers: [],
    oemCallId: i % 3 === 0 ? `BYD-${700100 + i}` : null,
    slaDueAt: new Date(receivedAt.getTime() + 24 * 3600_000).toISOString(),
    isTripOngoing: false,
    plannedVisitDate: null,
    rowVersion: btoa(`rv-${i}`),
  };
});

function listCalls(
  params: HttpParams,
  branchId: string | null,
  principalId: string | null,
): PageServiceCallListItem {
  const page = Number(params.get('page') ?? 1);
  const pageSize = Number(params.get('pageSize') ?? 20);
  const search = (params.get('search') ?? '').toLowerCase();
  const statuses = params.getAll('status') ?? [];
  const priorityFilter = params.getAll('priority') ?? [];
  const sort = params.get('sort') ?? '-receivedAt';

  let rows = calls.filter(
    (c) =>
      (!branchId || c.branchId === Number(branchId)) &&
      (!principalId || c.principalId === Number(principalId)) &&
      (!statuses.length || statuses.includes(c.currentStatus)) &&
      (!priorityFilter.length || priorityFilter.includes(c.priority)) &&
      (!search ||
        [c.callNo, c.customerName, c.machineSerialNo, c.oemCallId].some((v) =>
          v?.toLowerCase().includes(search),
        )),
  );

  const desc = sort.startsWith('-');
  const field = (desc ? sort.slice(1) : sort) as keyof ServiceCallListItem;
  rows = [...rows].sort((a, b) => {
    const result = String(a[field] ?? '').localeCompare(String(b[field] ?? ''));
    return desc ? -result : result;
  });

  return {
    items: rows.slice((page - 1) * pageSize, page * pageSize),
    total: rows.length,
    page,
    pageSize,
  };
}

export const mockRoutes: MockRoute[] = [
  { method: 'GET', path: '/me', handle: () => currentUser },
  ...mockDataFreshnessRoutes,
  {
    method: 'GET',
    path: '/rpt/dashboard',
    handle: () => ({
      myWork: null,
      calls: {
        scope: 'all',
        openCalls: 42,
        unassigned: 6,
        machineDown: 4,
        slaBreached: 3,
        slaDueSoon: 5,
        visitsToday: 7,
        visitsTomorrow: 9,
        overdueVisits: 2,
        completedThisMonth: 31,
        byStatus: [
          { status: 'Logged', count: 6 },
          { status: 'Assigned', count: 14 },
          { status: 'Reached site', count: 12 },
          { status: 'Awaiting parts', count: 10 },
        ],
        engineers: [
          { engineerId: 1, name: 'Satyajit Tung', openCalls: 9, visitsToday: 2 },
          { engineerId: 2, name: 'Parsuram Samal', openCalls: 7, visitsToday: 3 },
        ],
        overdue: [],
      },
      asc: null,
    }),
  },
  {
    method: 'GET',
    path: '/svc/service-calls',
    handle: (req) =>
      listCalls(
        req.params,
        req.headers.get('X-Branch-Id'),
        req.headers.get('X-Principal-Id'),
      ),
  },
  {
    method: 'GET',
    path: '/core/lookups/:typeCode/values',
    handle: (_req, params) => LOOKUPS[params['typeCode']] ?? [],
  },
  {
    method: 'GET',
    path: '/svc/service-calls/engineer-options',
    handle: (req): EngineerOption[] => {
      const search = (req.params.get('search') ?? '').toLowerCase();
      return MOCK_ENGINEERS.filter(
        (e) => !search || e.name.toLowerCase().includes(search),
      );
    },
  },
  {
    method: 'GET',
    path: '/svc/service-calls/unassigned',
    handle: (): PageUnassignedCallItem => {
      const rows = calls.filter((c) => c.assignedEngineerName === null);
      return {
        items: rows.slice(0, 20).map((c) => ({
          id: c.id,
          callNo: c.callNo,
          receivedAt: c.receivedAt,
          principalCode: c.principalCode,
          branchName: 'Bhubaneswar',
          customerName: c.customerName,
          location: 'Plot 12, Industrial Estate',
          machineUnitId: c.machineUnitId,
          machineSerialNo: c.machineSerialNo,
          machineModel: c.machineModel,
          machineWarrantyEndDate: null,
          complaintDescription: c.complaintDescription,
          priority: c.priority,
          isMachineDown: c.isMachineDown,
          isAscPriority: c.isAscPriority,
          coverageType: c.coverageType,
          cover: c.isAscPriority ? 'ASC' : 'Not covered',
          slaDueAt: c.slaDueAt,
          rowVersion: c.rowVersion,
        })),
        total: rows.length,
        page: 1,
        pageSize: 20,
      };
    },
  },
  {
    method: 'GET',
    path: '/svc/service-calls/engineer-workload',
    handle: (): EngineerWorkload[] =>
      MOCK_ENGINEERS.map((e, i) => ({
        ...e,
        branchName: 'Bhubaneswar',
        availability: i === 2 ? 'On leave' : 'Available',
        callsOnDate: i,
        openCalls: i + 2,
        distanceKm: null,
        sameBranch: true,
      })),
  },
  {
    method: 'PATCH',
    path: '/svc/service-calls/:callId',
    handle: (req, params): ServiceCallListItem => {
      const call = calls.find((c) => c.id === Number(params['callId']));
      if (!call) {
        throw new HttpErrorResponse({
          status: 404,
          url: req.url,
          error: { status: 404, title: 'Not found', detail: 'Call not found.' },
        });
      }
      const body = req.body as ServiceCallTriageUpdate;
      if (body.priority) call.priority = body.priority;
      if (body.customerId != null) {
        call.customerId = body.customerId;
        call.customerName =
          MOCK_CUSTOMER_NAMES[body.customerId] ?? `Customer #${body.customerId}`;
      }
      if ('machineUnitId' in body) {
        const machine = MOCK_MACHINES.find((m) => m.id === body.machineUnitId);
        call.machineUnitId = machine?.id ?? null;
        call.machineSerialNo = machine?.serialNumber ?? null;
        call.machineModel = machine?.modelName ?? null;
      }
      if ('engineerId' in body) {
        call.assignedEngineerId = body.engineerId ?? null;
        call.supportEngineers = MOCK_ENGINEERS.filter((e) =>
          body.supportEngineerIds?.includes(e.id),
        ).map(({ id, name }) => ({ id, name }));
        if (body.engineerId == null) {
          call.assignedEngineerName = null;
          if (call.currentStatus === 'Assigned') call.currentStatus = 'Logged';
        } else {
          call.assignedEngineerName =
            MOCK_ENGINEERS.find((e) => e.id === body.engineerId)?.name ?? null;
          if (call.currentStatus === 'Logged') call.currentStatus = 'Assigned';
        }
      }
      call.rowVersion = btoa(`rv-${call.id}-${Date.now()}`);
      return call;
    },
  },
  {
    method: 'GET',
    path: '/svc/service-calls/machine-options',
    handle: (req): MachineUnitOption[] => {
      const search = (req.params.get('search') ?? '').toLowerCase();
      return MOCK_MACHINES.filter(
        (m) =>
          !search ||
          m.serialNumber.toLowerCase().includes(search) ||
          (m.modelName ?? '').toLowerCase().includes(search),
      );
    },
  },
  {
    method: 'GET',
    path: '/svc/service-calls/:callId',
    handle: (req, params): ServiceCallDetail => {
      const call = calls.find((c) => c.id === Number(params['callId']));
      if (!call) {
        throw new HttpErrorResponse({
          status: 404,
          url: req.url,
          error: { status: 404, title: 'Not found', detail: 'Call not found.' },
        });
      }
      const branches: Record<number, string> = { 1: 'Pune', 2: 'Mumbai', 3: 'Nagpur' };
      return {
        id: call.id,
        callNo: call.callNo,
        receivedAt: call.receivedAt,
        branchName: branches[call.branchId] ?? null,
        principalCode: call.principalCode,
        principalName:
          call.principalCode === 'ATLAS_COPCO' ? 'Atlas Copco' : 'Tata Hitachi',
        customerId: 10,
        customerName: call.customerName,
        customerPhone: '9820000000',
        machineUnitId: null,
        machineSerialNo: call.machineSerialNo,
        machineModel: call.machineModel,
        machineModelCode: null,
        machineProductLine: null,
        machineEngineNumber: null,
        machineRegistrationNumber: null,
        machineWarrantyEndDate: null,
        machineHmr: null,
        machineIsActive: null,
        complaintDescription: call.complaintDescription,
        callType: 'Breakdown',
        callSource: 'Phone',
        priority: call.priority,
        isMachineDown: call.isMachineDown,
        isAscPriority: call.isAscPriority,
        coverageType: call.coverageType,
        currentStatus: call.currentStatus,
        assignedEngineerId: null,
        assignedEngineerName: call.assignedEngineerName,
        supportEngineers: call.supportEngineers,
        callerName: 'Nilamadhab Sahoo',
        callerPhone: '7894435328',
        oemCallId: call.oemCallId,
        sourceReference: null,
        slaDueAt: call.slaDueAt,
        firstResponseAt: null,
        closedAt: null,
        customerSiteId: null,
        siteName: null,
        siteType: null,
        siteAddress: null,
        siteLatitude: null,
        siteLongitude: null,
        needsMasterLinking: false,
        asc: null,
        allowedStatuses: CALL_STATUSES.filter(
          (s) =>
            s !== call.currentStatus &&
            !['Closed', 'Completed', 'Cancelled', 'Reopened'].includes(s),
        ),
        openPartRequests: 0,
        plannedService: null,
        overrideStatuses: [],
        rowVersion: call.rowVersion,
      };
    },
  },
  {
    method: 'GET',
    path: '/svc/service-calls/:callId/status-history',
    handle: (_req, params): CallStatusLogItem[] =>
      mockHistory.get(Number(params['callId'])) ?? [
        {
          id: 0,
          fromStatus: null,
          toStatus: 'Logged',
          changedAt: new Date(Date.now() - 86_400_000).toISOString(),
          changedByName: 'Demo Admin',
          remarks: 'Call logged',
        },
      ],
  },
  {
    method: 'POST',
    path: '/svc/service-calls/:callId/status',
    handle: (req, params): ServiceCallDetail => {
      const call = calls.find((c) => c.id === Number(params['callId']));
      if (!call) {
        throw new HttpErrorResponse({
          status: 404,
          url: req.url,
          error: { status: 404, title: 'Not found', detail: 'Call not found.' },
        });
      }
      const body = req.body as ServiceCallStatusChange;
      const rows = mockHistory.get(call.id) ?? [];
      rows.unshift({
        id: mockHistoryId++,
        fromStatus: call.currentStatus,
        toStatus: body.status,
        changedAt: new Date().toISOString(),
        changedByName: 'Demo Admin',
        remarks: body.remarks ?? null,
      });
      mockHistory.set(call.id, rows);
      call.currentStatus = body.status;
      call.rowVersion = btoa(`rv-${call.id}-${Date.now()}`);
      return {
        id: call.id,
        callNo: call.callNo,
        receivedAt: call.receivedAt,
        branchName: null,
        principalCode: call.principalCode,
        principalName: null,
        customerId: 10,
        customerName: call.customerName,
        customerPhone: null,
        machineUnitId: null,
        machineSerialNo: call.machineSerialNo,
        machineModel: call.machineModel,
        machineModelCode: null,
        machineProductLine: null,
        machineEngineNumber: null,
        machineRegistrationNumber: null,
        machineWarrantyEndDate: null,
        machineHmr: null,
        machineIsActive: null,
        complaintDescription: call.complaintDescription,
        callType: null,
        callSource: null,
        priority: call.priority,
        isMachineDown: call.isMachineDown,
        isAscPriority: call.isAscPriority,
        coverageType: call.coverageType,
        currentStatus: call.currentStatus,
        assignedEngineerId: null,
        assignedEngineerName: call.assignedEngineerName,
        supportEngineers: call.supportEngineers,
        callerName: null,
        callerPhone: '7894435328',
        oemCallId: call.oemCallId,
        sourceReference: null,
        slaDueAt: call.slaDueAt,
        firstResponseAt: null,
        closedAt: null,
        customerSiteId: null,
        siteName: null,
        siteType: null,
        siteAddress: null,
        siteLatitude: null,
        siteLongitude: null,
        needsMasterLinking: false,
        asc: null,
        allowedStatuses: CALL_STATUSES.filter(
          (s) =>
            s !== call.currentStatus &&
            !['Closed', 'Completed', 'Cancelled', 'Reopened'].includes(s),
        ),
        openPartRequests: 0,
        plannedService: null,
        overrideStatuses: [],
        rowVersion: call.rowVersion,
      };
    },
  },
  {
    method: 'POST',
    path: '/svc/service-calls',
    handle: (req): ServiceCallListItem => {
      const body = req.body as ServiceCallCreate;
      const machine = MOCK_MACHINES.find((m) => m.id === body.machineUnitId);
      return {
        id: Math.floor(Math.random() * 100000),
        callNo: `SC/25-26/${String(Math.floor(Math.random() * 90000) + 10000)}`,
        receivedAt: body.receivedAt ?? new Date().toISOString(),
        principalCode: 'TATA_HITACHI',
        customerId: body.customerId,
        customerName: `Customer #${body.customerId}`,
        customerPhone: null,
        machineUnitId: machine?.id ?? null,
        machineSerialNo: machine?.serialNumber ?? null,
        machineModel: machine?.modelName ?? null,
        complaintDescription: body.complaintDescription,
        priority: body.priority ?? 'Normal',
        isMachineDown: body.isMachineDown ?? false,
        isAscPriority: false,
        coverageType: null,
        currentStatus: 'Logged',
        assignedEngineerId: null,
        assignedEngineerName: null,
        supportEngineers: [],
        oemCallId: null,
        slaDueAt: null,
        isTripOngoing: false,
        plannedVisitDate: null,
        rowVersion: btoa(`new-${Date.now()}`),
      };
    },
  },
  ...mockServiceImportRoutes,
  ...mockUserRoutes,
  ...mockEmployeeRoutes,
  ...mockOrganizationRoutes,
  ...mockTeamRoutes,
  ...mockCustomerRoutes,
];
