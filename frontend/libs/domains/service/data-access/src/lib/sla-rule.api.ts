import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  SlaRuleCreate,
  SlaRuleFormOptions,
  SlaRuleItem,
  SlaRulePreview,
  activateSlaRule,
  createSlaRule,
  deactivateSlaRule,
  getSlaRuleFormOptions,
  listSlaRules,
  previewSlaRule,
  updateSlaRule,
  withRowVersion,
} from '@trishul/core-api';

export type {
  SlaOption,
  SlaRuleCreate,
  SlaRuleFormOptions,
  SlaRuleItem,
  SlaRulePreview,
} from '@trishul/core-api';

/** Add and change SLA rules: the service settings permission (Admin by default). */
export const SLA_RULES_PERMISSION = 'svc.config.manage';

export type SlaPriority = NonNullable<SlaRuleItem['priority']>;
export const SLA_PRIORITIES: readonly SlaPriority[] = [
  'Critical',
  'High',
  'Normal',
  'Low',
];

/** /svc/sla-rules: how fast calls must be closed, by brand, call type and priority. */
@Injectable({ providedIn: 'root' })
export class SlaRuleApi {
  private readonly api = inject(ApiClient);

  list(status: 'active' | 'inactive' | 'all'): Observable<SlaRuleItem[]> {
    return this.api.call(listSlaRules, { status });
  }

  formOptions(): Observable<SlaRuleFormOptions> {
    return this.api.call(getSlaRuleFormOptions);
  }

  /** The rule a call with these values would get (ruleId null: none fits). */
  preview(query: {
    principalId?: number | null;
    callTypeLookupId?: number | null;
    priority?: SlaPriority | null;
  }): Observable<SlaRulePreview> {
    return this.api.call(previewSlaRule, {
      principalId: query.principalId ?? undefined,
      callTypeLookupId: query.callTypeLookupId ?? undefined,
      priority: query.priority ?? undefined,
    });
  }

  create(body: SlaRuleCreate): Observable<SlaRuleItem> {
    return this.api.call(createSlaRule, { body });
  }

  /** rowVersion from when the rule was loaded; a newer change by someone else gives 409. */
  update(
    ruleId: number,
    rowVersion: string,
    body: SlaRuleCreate,
  ): Observable<SlaRuleItem> {
    return this.api.call(
      updateSlaRule,
      { ruleId, body },
      withRowVersion(rowVersion),
    );
  }

  setActive(ruleId: number, active: boolean): Observable<SlaRuleItem> {
    return this.api.call(active ? activateSlaRule : deactivateSlaRule, {
      ruleId,
    });
  }
}
