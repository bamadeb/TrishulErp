import {
  ListPlannedServices$Params,
  PlannedServiceCounts,
  PlannedServiceItem,
} from '@trishul/core-api';

export type {
  PlannedServiceCallDraft,
  PlannedServiceCounts,
  PlannedServiceHistory,
  PlannedServiceItem,
  ScheduleCalendar,
  ScheduleChange,
  ScheduleDay,
  ScheduleEngineer,
  ScheduleFigures,
  SchedulePlan,
  ScheduleReport,
  ScheduleSettings,
} from '@trishul/core-api';

/** The filters of the service schedule. engineerId 0 = services without an engineer. */
export type ScheduleQuery = ListPlannedServices$Params & {
  page: number;
  pageSize: number;
};
export type ScheduleStatusFilter = NonNullable<ScheduleQuery['status']>;

/**
 * Who may open the service schedule / create it and move, assign and skip services. The API checks the same codes:
 * backend/src/trishul_api/modules/service/scheduling/router.py.
 */
export const SCHEDULE_VIEW_PERMISSIONS = [
  'svc.schedule.view',
  'svc.schedule.manage',
] as const;
export const SCHEDULE_MANAGE_PERMISSION = 'svc.schedule.manage';

export const SCHEDULE_STATUS_LABELS: Record<ScheduleStatusFilter, string> = {
  open: 'All open',
  Overdue: 'Overdue',
  Due: 'Due in 15 days',
  Upcoming: 'Upcoming',
  'Call raised': 'Call raised',
  Done: 'Done',
  Skipped: 'Skipped',
  Cancelled: 'Cancelled',
  all: 'All',
};

/** A count tile above the schedule: clicking it shows those services. */
export interface ScheduleTile {
  count: keyof PlannedServiceCounts;
  status: ScheduleStatusFilter;
  label: string;
  icon: string;
  /** Only services without an engineer. */
  unassigned?: boolean;
  tone?: 'danger' | 'warn';
}

export const SCHEDULE_TILES: readonly ScheduleTile[] = [
  { count: 'open', status: 'open', label: 'Open', icon: 'event_note' },
  {
    count: 'overdue',
    status: 'Overdue',
    label: 'Overdue',
    icon: 'event_busy',
    tone: 'danger',
  },
  {
    count: 'due',
    status: 'Due',
    label: 'Due in 15 days',
    icon: 'schedule',
    tone: 'warn',
  },
  { count: 'upcoming', status: 'Upcoming', label: 'Upcoming', icon: 'event' },
  {
    count: 'unassigned',
    status: 'open',
    label: 'No engineer',
    icon: 'person_off',
    unassigned: true,
    tone: 'warn',
  },
];

/** What the service is: "Visit 2 of 6", the model's service, or both. */
export function plannedServiceName(
  item: Pick<PlannedServiceItem, 'periodNo' | 'visitsIncluded' | 'serviceName'>,
): string {
  const visit =
    item.periodNo === null
      ? null
      : `Visit ${item.periodNo}${item.visitsIncluded === null ? '' : ` of ${item.visitsIncluded}`}`;
  return [visit, item.serviceName].filter(Boolean).join(' · ') || 'Service';
}
