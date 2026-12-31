import { computed, inject } from '@angular/core';
import {
  patchState,
  signalStore,
  withComputed,
  withMethods,
  withState,
} from '@ngrx/signals';
import { firstValueFrom } from 'rxjs';
import { ApiClient, getMe, withoutErrorToast } from '@trishul/core-api';
import { readStorage, writeStorage } from '@trishul/shared-util';
import { CurrentUser } from './auth.models';

const BRANCH_KEY = 'trishul.branchId';
const PRINCIPAL_KEY = 'trishul.principalId';

/** Role name as in Role Management (code TEAM_LEAD). Renaming the role there needs the same change here. */
export const SERVICE_TEAM_LEAD_ROLE = 'Service Team Lead';
/** Role name as in Role Management (code SERVICE_ENGINEER). Same rule on renaming. */
export const SERVICE_ENGINEER_ROLE = 'Service engineer';

interface AuthState {
  user: CurrentUser | null;
  /** Branch the user is working in; sent to the API on every call. */
  branchId: number | null;
  /** Selected brand, or null for all brands the user may see. */
  principalId: number | null;
}

export const AuthStore = signalStore(
  { providedIn: 'root' },
  withState<AuthState>({ user: null, branchId: null, principalId: null }),
  withComputed(({ user, branchId, principalId }) => {
    const permissions = computed(() => new Set(user()?.permissions ?? []));
    return {
      isLoggedIn: computed(() => user() !== null),
      permissions,
      currentBranch: computed(
        () => user()?.branches.find((b) => b.id === branchId()) ?? null,
      ),
      /**
       * Whether the selected brand uses the inspection report (Configuration > Inspection report). With all
       * brands selected: whether any of the user's brands does.
       */
      usesInspectionReport: computed(() => {
        const brands = user()?.principals ?? [];
        const selected = brands.filter((p) => p.id === principalId());
        const scope = selected.length ? selected : brands;
        return scope.length === 0 || scope.some((p) => p.inspectionReportRequired !== false);
      }),
      currentPrincipal: computed(
        () => user()?.principals.find((p) => p.id === principalId()) ?? null,
      ),
    };
  }),
  withMethods((store, api = inject(ApiClient)) => {
    /** True when the user holds the permission code (or the '*' super-permission). */
    const hasPermission = (code: string): boolean => {
      const granted = store.permissions();
      return granted.has('*') || granted.has(code);
    };

    return {
      hasPermission,

      hasAnyPermission(codes: readonly string[]): boolean {
        return codes.some(hasPermission);
      },

      /** True when this is the user's only role. Someone who also holds another role gets false. */
      hasOnlyRole(roleName: string): boolean {
        const roles = store.user()?.roleNames ?? [];
        return roles.length > 0 && roles.every((role) => role === roleName);
      },

      async loadCurrentUser(): Promise<void> {
        // The login page reports failures itself, so no global error toast.
        const user = await firstValueFrom(
          api.call(getMe, undefined, withoutErrorToast()),
        );
        const savedBranch = readNumber(BRANCH_KEY);
        const savedPrincipal = readNumber(PRINCIPAL_KEY);
        patchState(store, {
          user,
          branchId: user.branches.some((b) => b.id === savedBranch)
            ? savedBranch
            : (user.defaultBranchId ?? user.branches[0]?.id ?? null),
          principalId: user.principals.some((p) => p.id === savedPrincipal)
            ? savedPrincipal
            : null,
        });
      },

      /** Signed out: forget the user and their branch / brand context. */
      clear(): void {
        patchState(store, { user: null, branchId: null, principalId: null });
      },

      /** Configuration changed a brand's switch: the menu follows without signing in again. */
      setInspectionReportRequired(principalId: number, required: boolean): void {
        const user = store.user();
        if (!user) return;
        patchState(store, {
          user: {
            ...user,
            principals: user.principals.map((p) =>
              p.id === principalId ? { ...p, inspectionReportRequired: required } : p,
            ),
          },
        });
      },

      selectBranch(branchId: number): void {
        patchState(store, { branchId });
        writeStorage('local', BRANCH_KEY, String(branchId));
      },

      selectPrincipal(principalId: number | null): void {
        patchState(store, { principalId });
        writeStorage(
          'local',
          PRINCIPAL_KEY,
          principalId === null ? null : String(principalId),
        );
      },
    };
  }),
);

function readNumber(key: string): number | null {
  const value = readStorage('local', key);
  return value ? Number(value) : null;
}
