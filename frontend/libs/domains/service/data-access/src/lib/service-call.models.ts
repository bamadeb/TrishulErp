import {
  EngineerWorkload,
  ListServiceCalls$Params,
  ServiceCallListItem,
  UnassignedCallItem,
} from '@trishul/core-api';
import { allOf } from '@trishul/shared-util';

// API types come from the generated client; only what the UI adds is defined here.
export type {
  ServiceCallListItem,
  ServiceCallDetail,
  ServiceCallCreate,
  ServiceCallStatusChange,
  ServiceCallTriageUpdate,
  CallStatusLogItem,
  MachineUnitOption,
  EngineerOption,
  EngineerWorkload,
  UnassignedCallItem,
  CustomerListItem,
  LookupValueOut,
} from '@trishul/core-api';
export type CallStatus = ServiceCallListItem['currentStatus'];
export type CallPriority = ServiceCallListItem['priority'];
export type CallCover = UnassignedCallItem['cover'];
export type EngineerAvailability = EngineerWorkload['availability'];

/** Log a new call / open the register. The API checks the same code. */
export const SERVICE_CALL_CREATE_PERMISSION = 'svc.call.create';
/** Assign an engineer and set priority from the register (team lead). */
export const SERVICE_CALL_ASSIGN_PERMISSION = 'svc.call.assign';
/** Set a call's site (and place its machine there). */
export const SERVICE_CALL_SITE_PERMISSION = 'svc.call.site.update';

/** Query of the call register; page and page size are always set. */
export type ServiceCallQuery = ListServiceCalls$Params &
  Required<Pick<ListServiceCalls$Params, 'page' | 'pageSize'>>;

/** Status filter options, in workflow order. Stops compiling if the API adds a status. */
export const CALL_STATUSES = allOf<CallStatus>()([
  'Logged',
  'Assigned',
  'Call ID linked',
  'Customer contacted',
  'Trip started',
  'Reached site',
  'In progress',
  'Report submitted',
  'Awaiting parts',
  'Quotation sent',
  'Parts ready',
  'Revisit scheduled',
  'Closed',
  'Pending OEM closure',
  'Completed',
  'Reopened',
  'Cancelled',
]);

export const CALL_PRIORITIES = allOf<CallPriority>()([
  'Critical',
  'High',
  'Normal',
  'Low',
]);

/**
 * Any of these may open the call register and a call's detail page. Used by the route guard and the menu.
 * The API decides which calls each sees: every call / the team lead's team and unassigned calls / the
 * engineer's own. Same codes as backend/src/trishul_api/modules/service/access.py (CAN_VIEW_CALLS).
 */
export const SERVICE_CALL_VIEW_PERMISSIONS = [
  'svc.call.view',
  'svc.call.view.team',
  'svc.call.view.assigned',
] as const;

/** Service manager view: everyone who oversees calls (all, or a team's). The API checks the same codes. */
export const SERVICE_MANAGER_PERMISSIONS = ['svc.call.view', 'svc.call.view.team'] as const;

export const SERVICE_CALL_OPEN_PERMISSIONS = SERVICE_CALL_VIEW_PERMISSIONS;
