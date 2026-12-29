import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  ListAccessReviews$Params,
  PageUserListItem,
  RoleListItem,
  activateUser,
  createUser,
  deactivateUser,
  getUser,
  keepAccess,
  listAccessReviews,
  listEmployeeOptions,
  listRoles,
  listUsers,
  resetUserPassword,
  updateUser,
  withRowVersion,
} from '@trishul/core-api';
import {
  AccessReviewItem,
  EmployeeOption,
  PasswordDelivery,
  PasswordResetResult,
  UserCreate,
  UserCreated,
  UserDetail,
  UserQuery,
  UserUpdate,
} from './users.models';

/** /core/users and /core/roles, through ApiClient and the generated functions. */
@Injectable({ providedIn: 'root' })
export class UsersApi {
  private readonly api = inject(ApiClient);

  list(query: UserQuery): Observable<PageUserListItem> {
    return this.api.call(listUsers, query);
  }

  get(userId: number): Observable<UserDetail> {
    return this.api.call(getUser, { userId });
  }

  create(body: UserCreate): Observable<UserCreated> {
    return this.api.call(createUser, { body });
  }

  /** rowVersion from when the user was loaded; a newer change by someone else gives 409. */
  update(
    userId: number,
    rowVersion: string,
    body: UserUpdate,
  ): Observable<UserDetail> {
    return this.api.call(
      updateUser,
      { userId, body },
      withRowVersion(rowVersion),
    );
  }

  deactivate(userId: number): Observable<UserDetail> {
    return this.api.call(deactivateUser, { userId });
  }

  activate(userId: number): Observable<UserDetail> {
    return this.api.call(activateUser, { userId });
  }

  resetPassword(
    userId: number,
    delivery: PasswordDelivery,
  ): Observable<PasswordResetResult> {
    return this.api.call(resetUserPassword, { userId, body: { delivery } });
  }

  /** Active roles, for the role picker. */
  roles(): Observable<RoleListItem[]> {
    return this.api.call(listRoles);
  }

  /** Active employees matching code, name, mobile or email (at most 20). */
  employees(search: string): Observable<EmployeeOption[]> {
    return this.api.call(listEmployeeOptions, { search: search || undefined });
  }

  /** One active employee as the picker shows them; empty if there is none. */
  employee(employeeId: number): Observable<EmployeeOption[]> {
    return this.api.call(listEmployeeOptions, { employeeId });
  }

  /** Logins to review, or those marked as intended. */
  accessReviews(
    query: ListAccessReviews$Params = {},
  ): Observable<AccessReviewItem[]> {
    return this.api.call(listAccessReviews, query);
  }

  /** Marks the present access as intended; 409 if anything about it changed since it was loaded. */
  keepAccess(item: AccessReviewItem): Observable<void> {
    return this.api.call(keepAccess, {
      userId: item.userId,
      body: { reviewKey: item.reviewKey },
    });
  }
}
