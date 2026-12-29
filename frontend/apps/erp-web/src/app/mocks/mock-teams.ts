import {
  TeamDepartmentOption,
  TeamDetail,
  TeamEmployeeOption,
} from '@trishul/core-api';
import { MockRoute } from '@trishul/core-http';

/** One team and the people to pick from, for mock mode and e2e. Everyone is in one branch. */

const departments: TeamDepartmentOption[] = [
  { id: 1, code: 'SAL', name: 'Sales' },
  { id: 2, code: 'SVC', name: 'Service' },
];
const people: (TeamEmployeeOption & { departmentId: number })[] = (
  [
    [10, 'Rahul Patil', 'Service Team Lead', 2],
    [11, 'Sneha Kulkarni', 'Salesperson', 1],
    [12, 'Amit Joshi', 'Service Engineer', 2],
    [13, 'Neha Rao', 'Sales manager', 1],
  ] as const
).map(([id, name, designation, departmentId]) => ({
  id,
  name,
  designation,
  departmentId,
  employeeCode: `EMP00${id}`,
  designationCode: null,
  canTakeServiceCalls: designation === 'Service Engineer',
  assignedTeams: [],
}));

const team: TeamDetail = {
  id: 1,
  name: 'Service team',
  departmentId: 2,
  departmentName: 'Service',
  branchId: 1,
  branchName: 'Pune',
  teamLeadEmployeeId: 10,
  teamLeadName: 'Rahul Patil',
  memberCount: 2,
  members: [11, 12].map((id) => {
    const person = people.find((p) => p.id === id) ?? people[0];
    return {
      employeeId: id,
      employeeCode: person.employeeCode,
      name: person.name,
      designation: person.designation,
      fromDate: '2026-01-01',
    };
  }),
  isActive: true,
  createdAt: new Date().toISOString(),
  updatedAt: null,
  rowVersion: btoa('team-rv-1'),
};

export const mockTeamRoutes: MockRoute[] = [
  { method: 'GET', path: '/core/teams', handle: () => [team] },
  {
    // The two option lists come before /core/teams/:teamId.
    method: 'GET',
    path: '/core/teams/department-options',
    handle: () => departments,
  },
  {
    method: 'GET',
    path: '/core/teams/employee-options',
    handle: (req) =>
      people.filter(
        (p) => p.departmentId === Number(req.params.get('departmentId')),
      ),
  },
  { method: 'GET', path: '/core/teams/:teamId', handle: () => team },
];
