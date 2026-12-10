import { BreakpointObserver } from '@angular/cdk/layout';
import { NgTemplateOutlet } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatIconButton } from '@angular/material/button';
import { MatFormField } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import {
  MatListItem,
  MatListItemIcon,
  MatListItemTitle,
  MatNavList,
} from '@angular/material/list';
import {
  MatOptgroup,
  MatOption,
  MatSelect,
  MatSelectTrigger,
} from '@angular/material/select';
import {
  MatSidenav,
  MatSidenavContainer,
  MatSidenavContent,
} from '@angular/material/sidenav';
import { MatToolbar } from '@angular/material/toolbar';
import { MatTooltip } from '@angular/material/tooltip';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map, startWith } from 'rxjs';
import { MatDialog } from '@angular/material/dialog';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  AuthService,
  AuthSession,
  AuthStore,
  IdleTimeout,
  branchGroups,
} from '@trishul/core-auth';
import { AlertBell } from './alerts/alert-bell';
import { ChangePasswordDialog } from './change-password.dialog';
import { NAV_ITEMS, NavItem } from './nav';

/** Application frame: top bar with branch / brand context, permission-aware side menu, page outlet. */
@Component({
  selector: 'trishul-shell',
  imports: [
    NgTemplateOutlet,
    RouterOutlet,
    RouterLink,
    RouterLinkActive,
    MatToolbar,
    MatIconButton,
    MatIcon,
    MatTooltip,
    MatFormField,
    MatSelect,
    MatSelectTrigger,
    MatOptgroup,
    MatOption,
    MatSidenavContainer,
    MatSidenav,
    MatSidenavContent,
    MatNavList,
    MatListItem,
    MatListItemIcon,
    MatListItemTitle,
    AlertBell,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './shell.html',
  styleUrl: './shell.scss',
})
export class Shell {
  protected readonly auth = inject(AuthStore);
  private readonly authService = inject(AuthService);
  private readonly navItems = inject(NAV_ITEMS);
  private readonly router = inject(Router);

  /** Below 900px the menu slides over the page instead of sitting beside it. */
  protected readonly isCompact = toSignal(
    inject(BreakpointObserver)
      .observe('(max-width: 900px)')
      .pipe(map((state) => state.matches)),
    { initialValue: false },
  );
  protected readonly menuOpen = signal(false);

  /** mat-select shows a null value as blank, so "All brands" uses a sentinel id instead. */
  protected readonly ALL_BRANDS = 0;

  /** The user's branches grouped under the warehouse that supplies them, in one dropdown. */
  protected readonly branchGroups = computed(() =>
    branchGroups(this.auth.user()?.branches ?? []),
  );

  protected readonly menu = computed(() => this.filter(this.navItems));
  /** The header's branch and brand: the page is opened again when either changes. */
  protected readonly scopeKey = computed(
    () => `${this.auth.branchId()}:${this.auth.principalId()}`,
  );

  /** Current path, so an open group can stay highlighted on its child routes. */
  private readonly currentPath = toSignal(
    this.router.events.pipe(
      filter((event): event is NavigationEnd => event instanceof NavigationEnd),
      map((event) => event.urlAfterRedirects.split(/[?#]/)[0]),
      startWith(this.router.url.split(/[?#]/)[0]),
    ),
    { initialValue: this.router.url.split(/[?#]/)[0] },
  );

  /** The user's role beside their name: the only one, or the first and how many more. */
  protected readonly roleLabel = computed(() => {
    const roles = this.auth.user()?.roleNames ?? [];
    if (roles.length <= 1) return roles[0] ?? '';
    return `${roles[0]} +${roles.length - 1}`;
  });
  protected readonly roleTooltip = computed(() =>
    (this.auth.user()?.roleNames ?? []).join(', '),
  );

  /**
   * Labels of the menu sections the user has opened. All start collapsed; the section holding the page
   * on screen opens by itself (on sign-in and on each navigation), so the user still sees where they are.
   */
  private readonly expanded = signal<ReadonlySet<string>>(new Set());

  protected isCollapsed(label: string): boolean {
    return !this.expanded().has(label);
  }

  /** Labels of the sections (and sub-sections) that lead to the current page. */
  private activeSections(items: NavItem[]): string[] {
    return items.flatMap((item) =>
      item.children && this.sectionActive(item)
        ? [item.label, ...this.activeSections(item.children)]
        : [],
    );
  }

  /** True when this group, or one of its links, is the page on screen. */
  protected sectionActive(item: NavItem): boolean {
    const path = this.currentPath();
    return this.routesOf(item).some((route) => path === route || path.startsWith(`${route}/`));
  }

  private routesOf(item: NavItem): string[] {
    const own = item.route ? [item.route] : [];
    return [...own, ...(item.children ?? []).flatMap((child) => this.routesOf(child))];
  }

  protected toggleGroup(label: string): void {
    this.expanded.update((current) => {
      const next = new Set(current);
      if (!next.delete(label)) next.add(label);
      return next;
    });
  }

  protected closeMenuOnCompact(): void {
    if (this.isCompact()) this.menuOpen.set(false);
  }

  protected logout(): void {
    void this.authService.signOut();
  }

  /** Development sign-in has no passwords, so the button only shows with Cognito. */
  protected readonly canChangePassword = inject(AuthSession).usesPassword;
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);

  protected changePassword(): void {
    this.dialog
      .open(ChangePasswordDialog, { autoFocus: 'dialog', maxWidth: '95vw' })
      .afterClosed()
      .subscribe((changed?: boolean) => {
        if (changed) {
          this.snackBar.open(
            'Password changed. Use the new password next time you sign in.',
            'OK',
            { duration: 6000 },
          );
        }
      });
  }

  constructor() {
    // The shell is only shown to a signed-in user, so it owns the idle sign-out.
    inject(DestroyRef).onDestroy(inject(IdleTimeout).start());
    // Open the section of the page on screen; the user's other open/closed choices are kept.
    effect(() => {
      const open = this.activeSections(this.menu());
      if (open.length === 0) return;
      untracked(() =>
        this.expanded.update((current) =>
          open.every((label) => current.has(label))
            ? current
            : new Set([...current, ...open]),
        ),
      );
    });
    // Role edits clear the API cache. The next navigation reloads /me so this menu matches.
    this.router.events
      .pipe(
        filter((event): event is NavigationEnd => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe(() => {
        void this.auth.loadCurrentUser().catch(() => undefined);
      });
  }

  private filter(items: NavItem[]): NavItem[] {
    return items
      .filter((item) => {
        if (item.excludePermissions && this.auth.hasAnyPermission(item.excludePermissions)) return false;
        return !item.permissions || this.auth.hasAnyPermission(item.permissions);
      })
      .flatMap((item) => {
        if (!item.children) return item.route ? [item] : [];
        const children = this.filter(item.children);
        // A heading declared with no links stays visible. A heading whose
        // links were all removed by permissions does not, unless this heading
        // is itself an explicit grant (showWithoutChildren).
        const keep = children.length > 0 || item.children.length === 0 || item.showWithoutChildren === true;
        return keep ? [{ ...item, children }] : [];
      });
  }
}
