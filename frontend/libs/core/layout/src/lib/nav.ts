import { Injectable, InjectionToken, signal } from '@angular/core';

/** A side-menu entry. Hidden unless the user holds one of `permissions` (when given). */
export interface NavItem {
  label: string;
  /** Material Symbols name, e.g. 'build'. Shown beside the label (group header or item). */
  icon?: string;
  route?: string;
  /** Query kept on this link, such as the candidate drawer tab. */
  query?: Record<string, string>;
  permissions?: string[];
  /** Must be held as well as one of `permissions`. Hides the entry and everything under it. */
  requires?: string;
  /**
   * Role names that do not see this entry, whatever their permissions. A user who also holds a role not
   * listed here keeps it. Menu only: the pages still follow permissions.
   */
  hiddenForRoles?: string[];
  /** Shown only when the selected brand uses the inspection report (Configuration > Inspection report). */
  needsInspectionReport?: boolean;
  /** Hide this entry when the user already has one of these (a wider role). */
  excludePermissions?: string[];
  /**
   * Keep this heading when the user holds `permissions` even if every child is hidden.
   * Used when the heading itself is an explicit grant, such as HR Management.
   */
  showWithoutChildren?: boolean;
  /** Render this group's links as the candidate status timeline. */
  pipeline?: boolean;
  /** Label only. Not a link and not a status filter. */
  heading?: boolean;
  /** Workflow position. 0 is the candidate list; 1–8 are the stages. */
  stage?: number;
  /** Key for the candidate-status count shown beside the label. */
  badgeKey?: string;
  /** Key for an approval count, shown only when it is greater than zero. */
  alertKey?: string;
  children?: NavItem[];
}

/** True when every role the user holds is one this entry is hidden for. */
export function isHiddenForRoles(item: NavItem, roleNames: readonly string[]): boolean {
  const hidden = item.hiddenForRoles;
  return !!hidden && roleNames.length > 0 && roleNames.every((role) => hidden.includes(role));
}

/** The candidate currently open in recruitment, so the sidebar pipeline can follow their stage. */
@Injectable({ providedIn: 'root' })
export class NavPipelineState {
  readonly candidateId = signal<number | null>(null);
  /** 0 when no candidate is open. Otherwise the current stage, 1 through 8. */
  readonly stage = signal(0);
  /** Status counts from the candidates list, keyed the same way as the page tabs. */
  readonly counts = signal<Record<string, number>>({});
  /** The Candidates page tab chosen from the sidebar. Empty until a status is chosen. */
  readonly listStatus = signal('');

  setCandidate(id: number | null, applicationStatus = '', offerStatus = ''): void {
    this.candidateId.set(id);
    this.stage.set(id ? stageFor(applicationStatus, offerStatus) : 0);
  }

  setCounts(counts: Record<string, unknown>): void {
    const next: Record<string, number> = {};
    for (const [key, value] of Object.entries(counts)) next[key] = Number(value || 0);
    this.counts.set(next);
  }
}

function stageFor(applicationStatus: string, offerStatus: string): number {
  const status = applicationStatus.toLowerCase();
  const offer = offerStatus.toLowerCase();
  if (status.includes('induct')) return 8;
  if (status.includes('onboard') || status.includes('hired') || (status.includes('join') && !status.includes('pre'))) return 7;
  if (status.includes('pre-joining') || status.includes('prejoining')) return 6;
  if (offer === 'pending approval' || offer === 'approved' || offer === 'sent' || offer === 'released' || offer === 'accepted') return 5;
  if (status.includes('offer') || offer) return 4;
  if (status.includes('select')) return 3;
  if (status.includes('interview') || status.includes('shortlist')) return 2;
  return 1;
}

export const NAV_ITEMS = new InjectionToken<NavItem[]>('NAV_ITEMS');
