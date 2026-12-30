import { DesignationDetail, DesignationUpdate } from '@trishul/core-api';
import { MockRoute } from '@trishul/core-http';

/** The job titles of Organization Management for mock mode and e2e; its other lists are empty. */

const titles: DesignationDetail[] = [
  ['SERVICE_ENG', 'Service Engineer', 'G3', true],
  ['SRSE', 'Sr. Service Engineer', 'G4', false],
].map(([code, name, grade, canTakeServiceCalls], index) => ({
  id: index + 1,
  code: code as string,
  name: name as string,
  grade: grade as string,
  hierarchyRank: null,
  canTakeServiceCalls: canTakeServiceCalls as boolean,
  duties: [],
  departmentId: null,
  departmentName: null,
  employeeCount: 1,
  isActive: true,
  createdAt: new Date().toISOString(),
  updatedAt: null,
  rowVersion: btoa(`org-rv-${index}`),
}));

const find = (params: Record<string, string>) =>
  titles.find((title) => title.id === Number(params['designationId'])) ??
  titles[0];

export const mockOrganizationRoutes: MockRoute[] = [
  ...['departments', 'grades', 'branches', 'companies', 'hierarchy'].map(
    (list): MockRoute => ({
      method: 'GET',
      path: `/hr/${list}`,
      handle: () => ({ items: [], total: 0, page: 1, pageSize: 20 }),
    }),
  ),
  {
    method: 'GET',
    path: '/hr/designations',
    handle: () => ({
      items: titles,
      total: titles.length,
      page: 1,
      pageSize: 20,
    }),
  },
  {
    method: 'GET',
    path: '/hr/designations/:designationId',
    handle: (_req, params) => find(params),
  },
  {
    method: 'PATCH',
    path: '/hr/designations/:designationId',
    handle: (req, params) =>
      Object.assign(find(params), req.body as DesignationUpdate),
  },
];
