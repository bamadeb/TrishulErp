import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatTableModule } from '@angular/material/table';
import { RouterLink } from '@angular/router';
import { EMPTY, catchError, finalize } from 'rxjs';
import {
  AccessReviewItem,
  AccessReviewStatus,
  USER_MANAGE_PERMISSION,
  UsersApi,
  roleLabel,
} from '@trishul/admin-data-access';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import { reviewReasons, suggestedText } from './access-review';
import { UserActions } from './user-actions';

/** Logins to check after a job title or branch change, and those whose role differs from the suggestion. */
@Component({
  selector: 'trishul-access-review-page',
  imports: [
    DatePipe,
    RouterLink,
    MatTableModule,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatButton,
    MatIcon,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './access-review.page.html',
  styleUrl: './customer-list.page.scss',
})
export class AccessReviewPage {
  private readonly api = inject(UsersApi);
  private readonly actions = inject(UserActions);
  private readonly auth = inject(AuthStore);
  protected readonly canManage = this.auth.hasPermission(
    USER_MANAGE_PERMISSION,
  );

  protected readonly status = signal<AccessReviewStatus>('open');
  protected readonly loading = signal(false);
  protected readonly failed = signal(false);
  protected readonly items = signal<AccessReviewItem[]>([]);
  protected readonly columns = computed(() => [
    'person',
    'reason',
    'current',
    'suggested',
    this.status() === 'kept' ? 'reviewed' : 'actions',
  ]);
  protected readonly reasons = reviewReasons;
  protected readonly suggestedText = suggestedText;
  protected readonly roleLabel = roleLabel;

  constructor() {
    this.load();
  }

  protected show(status: AccessReviewStatus): void {
    this.status.set(status);
    this.items.set([]);
    this.load();
  }

  /** Nobody marks their own access as intended (the API refuses it too). */
  protected canKeep(item: AccessReviewItem): boolean {
    return this.canManage && item.userId !== this.auth.user()?.id;
  }

  protected keep(item: AccessReviewItem): void {
    this.actions.keepAccess(item).subscribe(() => this.load());
  }

  private load(): void {
    const status = this.status();
    this.loading.set(true);
    this.failed.set(false);
    this.api
      .accessReviews({ status })
      .pipe(
        finalize(() => {
          if (status === this.status()) this.loading.set(false);
        }),
        catchError(() => {
          this.failed.set(true); // the error toast has been shown
          return EMPTY;
        }),
      )
      .subscribe((items) => {
        if (status === this.status()) this.items.set(items);
      });
  }
}
