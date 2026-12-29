import { DataFreshness } from '@trishul/core-api';
import { MockRoute } from '@trishul/core-http';

const freshness: DataFreshness = {
  generatedAt: '2026-12-29T06:00:00Z',
  service: true,
  presales: false,
  checks: [
    {
      code: 'SVC_UNASSIGNED',
      module: 'Service',
      label: 'Call not assigned',
      rule: 'Open call with no engineer 4 hours after logging',
      count: 1,
      unowned: 1,
    },
    {
      code: 'SVC_NO_PROGRESS',
      module: 'Service',
      label: 'Call not progressing',
      rule: 'Open call with no status change or edit for 48 hours',
      count: 1,
      unowned: 0,
    },
    {
      code: 'SVC_AWAITING_PARTS',
      module: 'Service',
      label: 'Waiting for parts',
      rule: "Call in 'Awaiting parts' for more than 7 days",
      count: 0,
      unowned: 0,
    },
  ],
  records: [
    {
      check: 'SVC_NO_PROGRESS',
      module: 'Service',
      recordType: 'Service call',
      recordId: 2,
      recordNo: 'SC-0002',
      subject: 'Blue Earth Movers',
      status: 'Assigned',
      branchName: 'Pune',
      lastUpdatedAt: '2026-12-24T06:00:00Z',
      lastUpdatedBy: 'Rahul Patil',
      idleSince: '2026-12-24T06:00:00Z',
      idleHours: 120,
      responsibleEmployeeId: 2,
      responsibleName: 'Amit Joshi',
    },
    {
      check: 'SVC_UNASSIGNED',
      module: 'Service',
      recordType: 'Service call',
      recordId: 1,
      recordNo: 'SC-0001',
      subject: 'Shree Constructions',
      status: 'Logged',
      branchName: 'Pune',
      lastUpdatedAt: '2026-12-28T18:00:00Z',
      lastUpdatedBy: 'Rahul Patil',
      idleSince: '2026-12-28T18:00:00Z',
      idleHours: 12,
      responsibleEmployeeId: null,
      responsibleName: null,
    },
  ],
  recordsTruncated: false,
  feeds: null,
};

export const mockDataFreshnessRoutes: MockRoute[] = [
  { method: 'GET', path: '/rpt/data-freshness', handle: () => freshness },
];
