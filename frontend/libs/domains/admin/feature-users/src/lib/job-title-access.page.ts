import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import {
  MatOption,
  MatSelect,
  MatSelectChange,
} from '@angular/material/select';
import { MatTableModule } from '@angular/material/table';
import { RouterLink } from '@angular/router';
import { EMPTY, catchError, finalize, map, of } from 'rxjs';
import {
  ADMIN_ROLE_CODE,
  JobTitleAccess,
  JobTitleAccessUpdate,
  ROLE_MANAGE_PERMISSION,
  USER_MANAGE_PERMISSION,
  RolesApi,
} from '@trishul/admin-data-access';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import { RoleActions } from './role-actions';

/** What the suggestion list holds: "Manual", "NoLogin" or the id of a role. */
type Choice = 'Manual' | 'NoLogin' | number;

function choiceOf(row: JobTitleAccess): Choice {
  if (row.access === 'Role') return row.roleId ?? 'Manual';
  return row.access;
}

/** The role suggested for each job title when a login is added. Changing it changes nobody's access. */
@Component({
  selector: 'trishul-job-title-access-page',
  imports: [
    RouterLink,
    MatTableModule,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatButton,
    MatIcon,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './job-title-access.page.html',
  styleUrl: './customer-list.page.scss',
})
export class JobTitleAccessPage {
  private readonly api = inject(RolesApi);
  private readonly actions = inject(RoleActions);
  /** A suggestion gives nobody access, so those who add logins keep it up to date too. */
  protected readonly canManage = inject(AuthStore).hasAnyPermission([
    ROLE_MANAGE_PERMISSION,
    USER_MANAGE_PERMISSION,
  ]);

  protected readonly columns = ['title', 'employees', 'access'];
  protected readonly choiceOf = choiceOf;
  protected readonly loading = signal(true);
  /** Job titles being saved; their list is disabled meanwhile. */
  protected readonly saving = signal<ReadonlySet<number>>(new Set());
  protected readonly search = signal('');
  protected readonly onlyManual = signal(false);
  private readonly titles = signal<JobTitleAccess[]>([]);

  /** Administrator is never suggested for a job title (the API refuses it too). */
  protected readonly roles = toSignal(
    this.api.list({ status: 'active' }).pipe(
      map((roles) => roles.filter((role) => role.code !== ADMIN_ROLE_CODE)),
      catchError(() => of([])),
    ),
    { initialValue: [] },
  );

  protected readonly rows = computed(() => {
    const term = this.search().trim().toLowerCase();
    return this.titles().filter(
      (row) =>
        (!term || row.designation.toLowerCase().includes(term)) &&
        (!this.onlyManual() || row.access === 'Manual'),
    );
  });

  constructor() {
    this.api
      .jobTitles()
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((rows) => this.titles.set(rows));
  }

  protected accessText(row: JobTitleAccess): string {
    if (row.access === 'NoLogin') return 'No login needed';
    return row.roleName ?? 'Choose manually';
  }

  protected change(row: JobTitleAccess, event: MatSelectChange): void {
    const choice = event.value as Choice;
    const body: JobTitleAccessUpdate =
      typeof choice === 'number'
        ? { access: 'Role', roleId: choice }
        : { access: choice };
    const id = row.designationId;
    this.saving.update((ids) => new Set(ids).add(id));
    this.api
      .setJobTitle(id, body)
      .pipe(
        finalize(() =>
          this.saving.update(
            (ids) => new Set([...ids].filter((other) => other !== id)),
          ),
        ),
        catchError(() => {
          event.source.value = choiceOf(row); // not saved: show what still applies
          return EMPTY;
        }),
      )
      .subscribe((saved) => {
        this.titles.update((rows) =>
          rows.map((other) => (other.designationId === id ? saved : other)),
        );
        this.actions.notify(
          `${saved.designation}: ${this.accessText(saved)}. No user's access changed.`,
        );
      });
  }
}
