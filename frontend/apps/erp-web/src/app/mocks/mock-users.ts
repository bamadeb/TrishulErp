import { HttpErrorResponse, HttpRequest } from '@angular/common/http';
import {
  AccessReviewItem,
  EmployeeOption,
  JobTitleAccess,
  JobTitleAccessUpdate,
  PageUserListItem,
  RoleGrant,
  RoleListItem,
  UserCreate,
  UserCreated,
  UserDetail,
  UserUpdate,
} from '@trishul/core-api';
import { MockRoute } from '@trishul/core-http';

/** In-memory /core/users, /core/roles and the user form's employee picker, for mock mode and e2e. */

const roles: RoleListItem[] = (
  [
    [1, 'ADMIN', 'Administrator'],
    [2, 'BACK_OFFICE', 'Back office'],
    [3, 'TEAM_LEAD', 'Service Team Lead'],
    [4, 'SERVICE_ENGINEER', 'Service engineer'],
  ] as const
).map(([id, code, name]) => ({
  id,
  code,
  name,
  description: null,
  isSystem: true,
  isActive: true,
  userCount: 0,
  permissionCount: 0,
}));
const branchNames: Record<number, string> = {
  1: 'Pune',
  2: 'Mumbai',
  3: 'Nagpur',
};

let nextId = 3;
let version = 1;
const rowVersion = () => btoa(`mock-rv-${version++}`);
const now = () => new Date().toISOString();

function grant(roleId: number, branchId: number | null): RoleGrant {
  const role = roles.find((r) => r.id === roleId) ?? roles[0];
  return {
    roleId,
    roleCode: role.code,
    roleName: role.name,
    branchId,
    branchName: branchId ? (branchNames[branchId] ?? null) : null,
  };
}

type MockEmployee = Omit<
  EmployeeOption,
  'linkedUserId' | 'suggestedAccess' | 'suggestedRoleId'
>;

const employees: MockEmployee[] = [
  {
    id: 10,
    employeeCode: 'EMP0010',
    firstName: 'Rahul',
    lastName: 'Patil',
    mobile: '9822000010',
    email: 'rahul.patil@trishul.co',
    designation: 'Team Lead',
    department: 'Service',
    branchId: 1,
    branchName: 'Pune',
    isDepartmentHead: false,
  },
  {
    id: 11,
    employeeCode: 'EMP0011',
    firstName: 'Sneha',
    lastName: 'Kulkarni',
    mobile: '9822000011',
    email: 'sneha.k@trishul.co',
    designation: 'Back office executive',
    department: 'Service',
    branchId: 1,
    branchName: 'Pune',
    isDepartmentHead: false,
  },
  {
    id: 12,
    employeeCode: 'EMP0012',
    firstName: 'Amit',
    lastName: 'Joshi',
    mobile: null,
    email: null,
    designation: 'Service engineer',
    department: 'Service',
    branchId: 2,
    branchName: 'Mumbai',
    isDepartmentHead: false,
  },
];

const jobTitles: JobTitleAccess[] = [
  ['Back office executive', 'Manual', null],
  ['Driver', 'NoLogin', null],
  ['Service engineer', 'Role', 4],
  ['Team Lead', 'Role', 3],
].map(([designation, access, roleId], index) => ({
  designationId: index + 1,
  designation: designation as string,
  grade: null,
  employeeCount: 1,
  access: access as JobTitleAccess['access'],
  roleId: roleId as number | null,
  roleName: roles.find((r) => r.id === roleId)?.name ?? null,
}));

function suggestionFor(
  designation: string | null,
): Pick<EmployeeOption, 'suggestedAccess' | 'suggestedRoleId'> {
  const row = jobTitles.find((t) => t.designation === designation);
  return {
    suggestedAccess: row?.access ?? 'Manual',
    suggestedRoleId: row?.roleId ?? null,
  };
}

const NOT_LINKED = {
  employeeId: null,
  employeeCode: null,
  firstName: null,
  lastName: null,
  designation: null,
  department: null,
};

/** The user's employee fields, phone and display name, as the API derives them. */
function linkEmployee(user: UserDetail, employeeId: number | null): void {
  const employee = employees.find((e) => e.id === employeeId);
  Object.assign(
    user,
    employee
      ? {
          employeeId: employee.id,
          employeeCode: employee.employeeCode,
          firstName: employee.firstName,
          lastName: employee.lastName,
          designation: employee.designation,
          department: employee.department,
        }
      : NOT_LINKED,
  );
  user.phone = user.mobile ?? employee?.mobile ?? null;
  user.displayName = employee
    ? [employee.firstName, employee.lastName].filter(Boolean).join(' ')
    : user.username;
}

const users: UserDetail[] = [
  {
    id: 1,
    username: 'demo.admin',
    email: 'demo.admin@example.com',
    mobile: null,
    phone: null,
    displayName: 'Demo Admin',
    ...NOT_LINKED,
    isActive: true,
    isLocked: false,
    createdAt: now(),
    roles: [grant(1, null)],
    defaultBranchId: 1,
    principalIds: [1, 2],
    signInStatus: 'development',
    rowVersion: rowVersion(),
  },
  {
    id: 2,
    username: 'rahul.patil@trishul.co',
    email: 'rahul.patil@trishul.co',
    mobile: '9876543210',
    phone: '9876543210',
    displayName: 'Rahul Patil',
    employeeId: 10,
    employeeCode: 'EMP0010',
    firstName: 'Rahul',
    lastName: 'Patil',
    designation: 'Team Lead',
    department: 'Service',
    isActive: true,
    isLocked: false,
    createdAt: now(),
    roles: [grant(3, 1)],
    defaultBranchId: 1,
    principalIds: [1],
    signInStatus: 'active',
    rowVersion: rowVersion(),
  },
];

/** Logins marked as intended, by user id, with the key they were marked for. */
const kept = new Map<number, string>();

/** The mock has no history of job titles, so it reports only roles that differ from the suggestion. */
function accessReviews(): AccessReviewItem[] {
  return users.flatMap((user): AccessReviewItem[] => {
    const employee = employees.find((e) => e.id === user.employeeId);
    if (!employee || !user.isActive) return [];
    const { suggestedAccess, suggestedRoleId } = suggestionFor(
      employee.designation,
    );
    const matches =
      user.roles.length > 0 &&
      user.roles.every((g) => g.roleId === suggestedRoleId);
    if (suggestedAccess === 'Manual' || matches) return [];
    const reviewKey = `${suggestedRoleId}/${user.roles.map((g) => g.roleId)}`;
    return [
      {
        userId: user.id,
        username: user.username,
        displayName: user.displayName,
        employeeId: employee.id,
        employeeCode: employee.employeeCode,
        designation: employee.designation,
        previousDesignation: null,
        branchName: employee.branchName,
        previousBranchName: null,
        roles: user.roles,
        suggestedAccess: suggestedAccess ?? 'Manual',
        suggestedRoleId: suggestedRoleId ?? null,
        suggestedRoleName:
          roles.find((r) => r.id === suggestedRoleId)?.name ?? null,
        reasons: [
          suggestedAccess === 'NoLogin' ? 'NoLoginNeeded' : 'RoleDiffers',
        ],
        kept: kept.get(user.id) === reviewKey,
        reviewedAt: kept.has(user.id) ? now() : null,
        reviewedBy: kept.has(user.id) ? 'Demo Admin' : null,
        reviewKey,
      },
    ];
  });
}

function checkEmployee(
  req: HttpRequest<unknown>,
  employeeId: number | null | undefined,
  userId?: number,
): void {
  const other = users.find(
    (u) => employeeId && u.employeeId === employeeId && u.id !== userId,
  );
  if (other) {
    problem(
      req,
      409,
      'Already exists',
      `This employee is already linked to user ${other.username}.`,
    );
  }
}

function find(
  params: Record<string, string>,
  req: HttpRequest<unknown>,
): UserDetail {
  const user = users.find((u) => u.id === Number(params['userId']));
  if (!user) {
    throw new HttpErrorResponse({
      status: 404,
      url: req.url,
      error: { status: 404, title: 'Not found', detail: 'User not found.' },
    });
  }
  return user;
}

function problem(
  req: HttpRequest<unknown>,
  status: number,
  title: string,
  detail: string,
): never {
  throw new HttpErrorResponse({
    status,
    url: req.url,
    error: { status, title, detail },
  });
}

export const mockUserRoutes: MockRoute[] = [
  {
    method: 'GET',
    path: '/core/users',
    handle: (req): PageUserListItem => {
      const page = Number(req.params.get('page') ?? 1);
      const pageSize = Number(req.params.get('pageSize') ?? 20);
      const search = (req.params.get('search') ?? '').toLowerCase();
      const status = req.params.get('status') ?? 'active';
      const roleId = req.params.get('roleId');
      const rows = users.filter(
        (u) =>
          (status === 'all' || u.isActive === (status === 'active')) &&
          (!roleId || u.roles.some((g) => g.roleId === Number(roleId))) &&
          (!search ||
            [u.username, u.displayName, u.phone, u.employeeCode].some((v) =>
              v?.toLowerCase().includes(search),
            )),
      );
      return {
        items: rows.slice((page - 1) * pageSize, page * pageSize),
        total: rows.length,
        page,
        pageSize,
      };
    },
  },
  {
    // Before /core/users/:userId so "employee-options" is not parsed as a user id.
    method: 'GET',
    path: '/core/users/employee-options',
    handle: (req): EmployeeOption[] => {
      const search = (req.params.get('search') ?? '').toLowerCase();
      return employees
        .filter((e) =>
          [
            e.employeeCode,
            `${e.firstName} ${e.lastName ?? ''}`,
            e.mobile,
            e.email,
          ].some((v) => !search || v?.toLowerCase().includes(search)),
        )
        .filter(
          (e) =>
            !req.params.get('employeeId') ||
            e.id === Number(req.params.get('employeeId')),
        )
        .map((e) => ({
          ...e,
          ...suggestionFor(e.designation),
          linkedUserId: users.find((u) => u.employeeId === e.id)?.id ?? null,
        }));
    },
  },
  {
    method: 'GET',
    path: '/core/users/:userId',
    handle: (req, params) => find(params, req),
  },
  {
    method: 'POST',
    path: '/core/users',
    handle: (req): UserCreated => {
      const body = req.body as UserCreate;
      const email = body.email.trim().toLowerCase();
      if (users.some((u) => u.username === email)) {
        problem(
          req,
          409,
          'Already exists',
          'A user with this email already exists.',
        );
      }
      checkEmployee(req, body.employeeId);
      const user: UserDetail = {
        id: nextId++,
        username: email,
        email,
        mobile: body.mobile ?? null,
        phone: null,
        displayName: email,
        ...NOT_LINKED,
        isActive: true,
        isLocked: false,
        createdAt: now(),
        roles: body.roles.map((r) => grant(r.roleId, r.branchId ?? null)),
        defaultBranchId: body.defaultBranchId ?? null,
        principalIds: body.principalIds ?? [],
        signInStatus: 'password-change-required',
        rowVersion: rowVersion(),
      };
      linkEmployee(user, body.employeeId ?? null);
      users.push(user);
      return {
        ...user,
        temporaryPassword: body.delivery === 'show' ? 'Mock#Temp12345' : null,
      };
    },
  },
  {
    method: 'PATCH',
    path: '/core/users/:userId',
    handle: (req, params) => {
      const user = find(params, req);
      if (req.headers.get('If-Match') !== `"${user.rowVersion}"`) {
        problem(
          req,
          409,
          'Record changed',
          'Another user changed this record after you opened it.',
        );
      }
      const body = req.body as UserUpdate;
      checkEmployee(req, body.employeeId, user.id);
      if ('mobile' in body) user.mobile = body.mobile ?? null;
      if ('defaultBranchId' in body)
        user.defaultBranchId = body.defaultBranchId ?? null;
      if (body.roles)
        user.roles = body.roles.map((r) => grant(r.roleId, r.branchId ?? null));
      if (body.principalIds) user.principalIds = body.principalIds;
      linkEmployee(
        user,
        'employeeId' in body ? (body.employeeId ?? null) : user.employeeId,
      );
      user.rowVersion = rowVersion();
      return user;
    },
  },
  {
    method: 'POST',
    path: '/core/users/:userId/deactivate',
    handle: (req, params) => {
      const user = find(params, req);
      if (user.id === 1)
        problem(
          req,
          400,
          'Bad request',
          "You can't deactivate your own account.",
        );
      Object.assign(user, {
        isActive: false,
        signInStatus: 'disabled',
        rowVersion: rowVersion(),
      });
      return user;
    },
  },
  {
    method: 'POST',
    path: '/core/users/:userId/activate',
    handle: (req, params) => {
      const user = find(params, req);
      Object.assign(user, {
        isActive: true,
        signInStatus: 'active',
        rowVersion: rowVersion(),
      });
      return user;
    },
  },
  {
    method: 'POST',
    path: '/core/users/:userId/reset-password',
    handle: (req, params) => {
      const user = find(params, req);
      const delivery = (req.body as { delivery: 'email' | 'show' }).delivery;
      user.signInStatus =
        delivery === 'show' ? 'password-change-required' : 'reset-required';
      return {
        delivery,
        temporaryPassword: delivery === 'show' ? 'Mock#Reset12345' : null,
        signInStatus: user.signInStatus,
      };
    },
  },
  {
    method: 'GET',
    path: '/core/access-reviews',
    handle: (req): AccessReviewItem[] =>
      accessReviews().filter(
        (item) =>
          item.kept === (req.params.get('status') === 'kept') &&
          (!req.params.get('userId') ||
            item.userId === Number(req.params.get('userId'))),
      ),
  },
  {
    method: 'POST',
    path: '/core/access-reviews/:userId/keep',
    handle: (req, params) => {
      const { reviewKey } = req.body as { reviewKey: string };
      kept.set(Number(params['userId']), reviewKey);
      return null;
    },
  },
  { method: 'GET', path: '/core/roles', handle: () => roles },
  { method: 'GET', path: '/core/job-title-access', handle: () => jobTitles },
  {
    method: 'PUT',
    path: '/core/job-title-access/:designationId',
    handle: (req, params): JobTitleAccess => {
      const row = jobTitles.find(
        (t) => t.designationId === Number(params['designationId']),
      );
      if (!row) return problem(req, 404, 'Not found', 'Job title not found.');
      const body = req.body as JobTitleAccessUpdate;
      const role = roles.find((r) => r.id === body.roleId);
      row.access = body.access;
      row.roleId = body.access === 'Role' ? (role?.id ?? null) : null;
      row.roleName = body.access === 'Role' ? (role?.name ?? null) : null;
      return { ...row };
    },
  },
];
