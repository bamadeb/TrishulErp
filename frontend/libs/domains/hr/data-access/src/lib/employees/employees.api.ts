import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  ApiConfiguration,
  EmployeeDirectoryPage,
  activateEmployee,
  createEmployee,
  deactivateEmployee,
  getEmployee,
  listCompanies,
  listDepartments,
  listDesignationDuties,
  listDesignations,
  listEmployees,
  listEmploymentHistory,
  updateEmployee,
  withRowVersion,
  withoutErrorToast,
} from '@trishul/core-api';
import {
  CompanyOption,
  DepartmentOption,
  DesignationChoice,
  EmployeeCreate,
  EmployeeDetail,
  EmployeeQuery,
  EmployeeUpdate,
  EmploymentEvent,
} from './employees.models';

/** /core/employees and the form's option lists, through ApiClient and the generated functions. */
@Injectable({ providedIn: 'root' })
export class EmployeesApi {
  private readonly api = inject(ApiClient);
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  list(query: EmployeeQuery): Observable<EmployeeDirectoryPage> {
    return this.api.call(listEmployees, query);
  }

  get(employeeId: number): Observable<EmployeeDetail> {
    return this.api.call(getEmployee, { employeeId });
  }

  employmentHistory(employeeId: number): Observable<EmploymentEvent[]> {
    return this.api.call(listEmploymentHistory, { employeeId });
  }

  /** Records one Confirmed employment event. Leave can be applied on or after this date. */
  confirmEmployee(
    employeeId: number,
    effectiveDate: string,
    remarks: string | null,
  ): Observable<EmploymentEvent> {
    return this.http.post<EmploymentEvent>(
      `${this.config.rootUrl}/core/employees/${employeeId}/confirm`,
      { effectiveDate, remarks },
    );
  }

  create(body: EmployeeCreate): Observable<EmployeeDetail> {
    return this.api.call(createEmployee, { body });
  }

  /** rowVersion from when the employee was loaded; a newer change by someone else gives 409. */
  update(
    employeeId: number,
    rowVersion: string,
    body: EmployeeUpdate,
  ): Observable<EmployeeDetail> {
    return this.api.call(
      updateEmployee,
      { employeeId, body },
      withRowVersion(rowVersion),
    );
  }

  deactivate(employeeId: number): Observable<EmployeeDetail> {
    return this.api.call(deactivateEmployee, { employeeId });
  }

  activate(employeeId: number): Observable<EmployeeDetail> {
    return this.api.call(activateEmployee, { employeeId });
  }

  companies(): Observable<CompanyOption[]> {
    return this.api.call(listCompanies);
  }

  /** Live duplicate check. Does not return the other employee's identity. */
  checkUniqueness(body: {
    mobile?: string | null;
    email?: string | null;
    aadhaarNumber?: string | null;
    panNumber?: string | null;
    employeeId?: number | null;
  }): Observable<{
    mobileTaken: boolean;
    emailTaken: boolean;
    aadhaarTaken: boolean;
    panTaken: boolean;
  }> {
    return this.http.post<{
      mobileTaken: boolean;
      emailTaken: boolean;
      aadhaarTaken: boolean;
      panTaken: boolean;
    }>(`${this.config.rootUrl}/core/employees/uniqueness`, body);
  }

  /** Next code for the company. Does not reserve the number. */
  previewEmployeeCode(companyId: number): Observable<{ companyId: number; employeeCode: string }> {
    return this.http.get<{ companyId: number; employeeCode: string }>(
      `${this.config.rootUrl}/core/companies/${companyId}/employee-code-preview`,
    );
  }

  departments(): Observable<DepartmentOption[]> {
    return this.api.call(listDepartments);
  }

  designations(): Observable<DesignationChoice[]> {
    return this.api.call(listDesignations) as Observable<DesignationChoice[]>;
  }

  /** The work of a job title, in order; empty when HR has not written it. */
  duties(designationId: number): Observable<string[]> {
    return this.api.call(listDesignationDuties, { designationId }, withoutErrorToast()); // the panel says it itself
  }
}
