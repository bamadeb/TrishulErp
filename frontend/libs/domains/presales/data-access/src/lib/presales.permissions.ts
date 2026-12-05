/** Permission codes of the pre-sales module (backend: modules/presales/common.py). */
export const PRE_LEAD_VIEW = 'pre.lead.view';
export const PRE_LEAD_VIEW_TEAM = 'pre.lead.view.team';
export const PRE_LEAD_MANAGE = 'pre.lead.manage';
export const PRE_LEAD_ASSIGN = 'pre.lead.assign';
export const PRE_ACTIVITY_MANAGE = 'pre.activity.manage';
export const PRE_ACTIVITY_VIEW_ASSIGNED = 'pre.activity.view.assigned';
export const PRE_ACTIVITY_VIEW_TEAM = 'pre.activity.view.team';
export const PRE_CHECKIN_MANAGE = 'pre.checkin.manage';
export const PRE_MASTER_MANAGE = 'pre.master.manage';
export const PRE_OPPORTUNITY_VIEW = 'pre.opportunity.view';
export const PRE_OPPORTUNITY_VIEW_TEAM = 'pre.opportunity.view.team';
export const PRE_OPPORTUNITY_MANAGE = 'pre.opportunity.manage';
export const PRE_OPPORTUNITY_OVERRIDE = 'pre.opportunity.stage.override';
export const PRE_SOP_MANAGE = 'pre.sop.manage';
export const PRE_FINANCE_MANAGE = 'pre.finance.manage';
export const PRE_ADVANCE_MANAGE = 'pre.advance.manage';
export const PRE_TARGET_MANAGE = 'pre.target.manage';
export const PRE_TRACKING_VIEW_TEAM = 'pre.tracking.view.team';
export const PRE_RATING_MANAGE = 'pre.rating.manage';
export const PRE_PERFORMANCE_VIEW = 'pre.performance.view';

/** Who may open the deals screens. */
export const PRE_OPPORTUNITY_PERMISSIONS = [
  PRE_OPPORTUNITY_VIEW,
  PRE_OPPORTUNITY_VIEW_TEAM,
  PRE_OPPORTUNITY_MANAGE,
];

/** Who may open the leads screens. */
export const PRE_LEAD_PERMISSIONS = [
  PRE_LEAD_VIEW,
  PRE_LEAD_VIEW_TEAM,
  PRE_LEAD_MANAGE,
  PRE_LEAD_ASSIGN,
];

/** Who may open the activities screens. */
export const PRE_ACTIVITY_PERMISSIONS = [
  PRE_ACTIVITY_MANAGE,
  PRE_ACTIVITY_VIEW_ASSIGNED,
  PRE_ACTIVITY_VIEW_TEAM,
];

/** Any pre-sales permission (the menu group). */
export const PRE_USER_PERMISSIONS = [
  ...PRE_LEAD_PERMISSIONS,
  ...PRE_ACTIVITY_PERMISSIONS,
  ...PRE_OPPORTUNITY_PERMISSIONS,
  PRE_CHECKIN_MANAGE,
  PRE_MASTER_MANAGE,
  PRE_SOP_MANAGE,
  PRE_FINANCE_MANAGE,
  PRE_ADVANCE_MANAGE,
  PRE_TARGET_MANAGE,
  PRE_TRACKING_VIEW_TEAM,
  PRE_RATING_MANAGE,
  PRE_PERFORMANCE_VIEW,
];
