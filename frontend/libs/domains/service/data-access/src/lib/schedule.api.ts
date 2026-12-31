import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';
import {
  ApiClient,
  PagePlannedServiceItem,
  assignPlannedService,
  createSchedule,
  getPlannedServiceCallDraft,
  getPlannedServiceCounts,
  listPlannedServiceHistory,
  getScheduleCalendar,
  getScheduleExport,
  getScheduleReport,
  getScheduleSettings,
  listPlannedServices,
  listScheduleEngineers,
  getSchedulePreview,
  reschedulePlannedService,
  updateScheduleSettings,
  skipPlannedService,
  undoSkipPlannedService,
  withRowVersion,
} from '@trishul/core-api';
import {
  PlannedServiceCallDraft,
  PlannedServiceCounts,
  PlannedServiceHistory,
  PlannedServiceItem,
  ScheduleCalendar,
  ScheduleEngineer,
  SchedulePlan,
  ScheduleQuery,
  ScheduleReport,
  ScheduleSettings,
} from './schedule.models';

/** /svc/planned-services: the service schedule made from warranties and ASCs. */
@Injectable({ providedIn: 'root' })
export class ScheduleApi {
  private readonly api = inject(ApiClient);

  list(query: Partial<ScheduleQuery>): Observable<PagePlannedServiceItem> {
    return this.api.call(listPlannedServices, query);
  }

  /** Per status, with the list's filters other than status and paging. */
  counts(query: Partial<ScheduleQuery>): Observable<PlannedServiceCounts> {
    const { search, branchId, engineerId, source, dueFrom, dueTo } = query;
    return this.api.call(getPlannedServiceCounts, {
      search,
      branchId,
      engineerId,
      source,
      dueFrom,
      dueTo,
    });
  }

  /** Figures per branch, engineer, source and month. */
  report(query: Partial<ScheduleQuery>): Observable<ScheduleReport> {
    return this.api.call(getScheduleReport, query);
  }

  /** A month (yyyy-mm) per day, with the list's filters other than status and dates. */
  calendar(
    month: string,
    query: Partial<ScheduleQuery>,
  ): Observable<ScheduleCalendar> {
    const { search, branchId, engineerId, source } = query;
    return this.api.call(getScheduleCalendar, {
      month,
      search,
      branchId,
      engineerId,
      source,
    });
  }

  /** The filtered services and their summary as an Excel file. The request is signed in, so a plain link can't be used. */
  saveExcel(query: Partial<ScheduleQuery>): Observable<void> {
    const { search, branchId, engineerId, source, dueFrom, dueTo, status } =
      query;
    const request = this.api.call(getScheduleExport, {
      search,
      branchId,
      engineerId,
      source,
      dueFrom,
      dueTo,
      status,
    }) as Observable<Blob>;
    return request.pipe(
      map((blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = 'planned-services.xlsx';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 10_000);
      }),
    );
  }

  engineers(): Observable<ScheduleEngineer[]> {
    return this.api.call(listScheduleEngineers, {});
  }

  settings(): Observable<ScheduleSettings> {
    return this.api.call(getScheduleSettings, {});
  }

  setAutomatic(automatic: boolean): Observable<ScheduleSettings> {
    return this.api.call(updateScheduleSettings, { body: { automatic } });
  }

  /** What creating the schedule would do. Nothing is saved. */
  preview(branchId?: number): Observable<SchedulePlan> {
    return this.api.call(getSchedulePreview, { branchId });
  }

  generate(branchId?: number): Observable<SchedulePlan> {
    return this.api.call(createSchedule, {
      body: { branchId: branchId ?? null },
    });
  }

  /** A new call for this service, filled in. Nothing is saved: the call form logs it. */
  callDraft(serviceId: number): Observable<PlannedServiceCallDraft> {
    return this.api.call(getPlannedServiceCallDraft, { serviceId });
  }

  history(serviceId: number): Observable<PlannedServiceHistory[]> {
    return this.api.call(listPlannedServiceHistory, { serviceId });
  }

  reschedule(
    item: PlannedServiceItem,
    dueDate: string,
    reason: string,
  ): Observable<PlannedServiceItem> {
    return this.api.call(
      reschedulePlannedService,
      { serviceId: item.id, body: { dueDate, reason } },
      withRowVersion(item.rowVersion),
    );
  }

  assign(
    item: PlannedServiceItem,
    engineerId: number | null,
  ): Observable<PlannedServiceItem> {
    return this.api.call(
      assignPlannedService,
      { serviceId: item.id, body: { engineerId } },
      withRowVersion(item.rowVersion),
    );
  }

  skip(
    item: PlannedServiceItem,
    reason: string,
  ): Observable<PlannedServiceItem> {
    return this.api.call(
      skipPlannedService,
      { serviceId: item.id, body: { reason } },
      withRowVersion(item.rowVersion),
    );
  }

  undoSkip(item: PlannedServiceItem): Observable<PlannedServiceItem> {
    return this.api.call(
      undoSkipPlannedService,
      { serviceId: item.id },
      withRowVersion(item.rowVersion),
    );
  }
}
