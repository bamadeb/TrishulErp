import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  PageServiceContractListItem,
  activateContractPlan,
  applyServiceContractImport,
  cancelServiceContract,
  getServiceContractCounts,
  createContractPlan,
  createServiceContract,
  deactivateContractPlan,
  getServiceContract,
  getServiceContractFormOptions,
  listContractCallVisits,
  listContractPlans,
  listContractVisitDays,
  listServiceContracts,
  previewServiceContractImport,
  renewServiceContract,
  updateContractCallVisits,
  updateContractPlan,
  updateServiceContract,
  withRowVersion,
} from '@trishul/core-api';
import {
  AscCallVisit,
  AscCallVisitSet,
  AscCountQuery,
  AscImportResult,
  AscQuery,
  AscVisitDay,
  ContractFormOptions,
  ContractPlanCreate,
  ContractPlanItem,
  ContractPlanUpdate,
  ServiceContractCounts,
  ServiceContractCreate,
  ServiceContractDetail,
  ServiceContractRenew,
  ServiceContractUpdate,
} from './asc.models';

/** /svc/service-contracts (ASC), /svc/contract-plans and the register upload. */
@Injectable({ providedIn: 'root' })
export class AscApi {
  private readonly api = inject(ApiClient);

  list(query: AscQuery): Observable<PageServiceContractListItem> {
    return this.api.call(listServiceContracts, query);
  }

  /** The count tiles above the list: all / expiring in 7, 15, 30 days / inactive. */
  counts(query: AscCountQuery): Observable<ServiceContractCounts> {
    return this.api.call(getServiceContractCounts, query);
  }

  get(contractId: number): Observable<ServiceContractDetail> {
    return this.api.call(getServiceContract, { contractId });
  }

  create(body: ServiceContractCreate): Observable<ServiceContractDetail> {
    return this.api.call(createServiceContract, { body });
  }

  /** rowVersion from when the contract was loaded; a newer change by someone else gives 409. */
  update(
    contractId: number,
    rowVersion: string,
    body: ServiceContractUpdate,
  ): Observable<ServiceContractDetail> {
    return this.api.call(
      updateServiceContract,
      { contractId, body },
      withRowVersion(rowVersion),
    );
  }

  renew(
    contractId: number,
    body: ServiceContractRenew,
  ): Observable<ServiceContractDetail> {
    return this.api.call(renewServiceContract, { contractId, body });
  }

  cancel(contractId: number): Observable<ServiceContractDetail> {
    return this.api.call(cancelServiceContract, { contractId });
  }

  /** Finished service calls under the ASC and the visits counted for each. */
  callVisits(contractId: number): Observable<AscCallVisit[]> {
    return this.api.call(listContractCallVisits, { contractId });
  }

  /** Visit history: each day engineers were on site for a call (one ASC visit), newest first. */
  visitDays(contractId: number): Observable<AscVisitDay[]> {
    return this.api.call(listContractVisitDays, { contractId });
  }

  /** Records the actual visits of a completed call (0 takes it off the count). */
  setCallVisits(
    contractId: number,
    callId: number,
    rowVersion: string,
    body: AscCallVisitSet,
  ): Observable<ServiceContractDetail> {
    return this.api.call(
      updateContractCallVisits,
      { contractId, callId, body },
      withRowVersion(rowVersion),
    );
  }

  /** Active plans of the selected brand and the engineers of a branch. */
  formOptions(branchId?: number): Observable<ContractFormOptions> {
    return this.api.call(getServiceContractFormOptions, { branchId });
  }

  plans(
    status: 'active' | 'inactive' | 'all' = 'active',
  ): Observable<ContractPlanItem[]> {
    return this.api.call(listContractPlans, { status });
  }

  createPlan(body: ContractPlanCreate): Observable<ContractPlanItem> {
    return this.api.call(createContractPlan, { body });
  }

  updatePlan(
    planId: number,
    rowVersion: string,
    body: ContractPlanUpdate,
  ): Observable<ContractPlanItem> {
    return this.api.call(
      updateContractPlan,
      { planId, body },
      withRowVersion(rowVersion),
    );
  }

  setPlanActive(planId: number, active: boolean): Observable<ContractPlanItem> {
    return this.api.call(
      active ? activateContractPlan : deactivateContractPlan,
      { planId },
    );
  }

  /** Dry run: what uploading the register would do. Nothing is saved. */
  previewImport(file: File, branchId: number): Observable<AscImportResult> {
    return this.api.call(previewServiceContractImport, {
      body: this.body(file, branchId),
    });
  }

  applyImport(file: File, branchId: number): Observable<AscImportResult> {
    return this.api.call(applyServiceContractImport, {
      body: this.body(file, branchId),
    });
  }

  // The generated body types the file as string (OpenAPI binary); at runtime it is sent as the File.
  private body(
    file: File,
    branchId: number,
  ): { file: string; branchId: number } {
    return { file: file as unknown as string, branchId };
  }
}
