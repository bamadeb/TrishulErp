import { Route } from '@angular/router';
import { permissionGuard } from '@trishul/core-auth';
import { RECRUITMENT_CONFIGURE } from '@trishul/hr-data-access';
import { ManpowerPlanPage } from './manpower-plan.page';

import { OfferApprovalsPage } from './offer-approvals.page';
import { OfferManagementPage } from './offer-management.page';
import { BackgroundVerificationPage } from './background-verification.page';
import { PrejoiningPage } from './prejoining.page';
import { OnboardingPage } from './onboarding.page';
import { InductionPage } from './induction.page';
import { RecruitmentBoardPage } from './recruitment-board.page';
import { RecruitmentConfigPage } from './recruitment-config.page';
import { RecruitmentDashboardPage } from './recruitment-dashboard.page';
import { RecruitmentReportsPage } from './recruitment-reports.page';

/** The screen's own recruitment permission. */
function open(...codes: string[]) {
  return [permissionGuard(...codes)];
}

export const recruitmentRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  { path: 'dashboard', title: 'Recruitment Dashboard', canActivate: [permissionGuard('hr.recruitment.dashboard.view', 'hr.team.recruitment.view')], component: RecruitmentDashboardPage },
  { path: 'plans', title: 'Manpower Planning', canActivate: open('hr.manpower.view', 'hr.manpower.manage'), component: ManpowerPlanPage },
  { path: 'requests', title: 'Manpower Requests', canActivate: open('hr.manpower.request.view', 'hr.manpower.request.manage'), data: { section: 'requests' }, component: RecruitmentBoardPage },
  { path: 'requisitions', title: 'Job Requisitions', canActivate: open('hr.job_requisition.view', 'hr.job_requisition.manage'), data: { section: 'requisitions' }, component: RecruitmentBoardPage },
  { path: 'postings', title: 'Job Postings', canActivate: open('hr.job_posting.view', 'hr.job_posting.manage'), data: { section: 'postings' }, component: RecruitmentBoardPage },
  { path: 'candidates', title: 'Candidates', canActivate: open('hr.candidate.view', 'hr.candidate.manage', 'hr.team.recruitment.view', 'hr.recruitment.approve'), data: { section: 'candidates' }, component: RecruitmentBoardPage },
  { path: 'selection', title: 'Selection', canActivate: open('hr.candidate.view', 'hr.candidate.manage', 'hr.selection.view', 'hr.selection.manage', 'hr.team.recruitment.view', 'hr.recruitment.approve'), data: { section: 'candidates', pipelineStage: 'selection' }, component: RecruitmentBoardPage },
  { path: 'screening', title: 'Candidate Screening', canActivate: open('hr.candidate.screen.view', 'hr.candidate.screen.manage'), data: { section: 'screening' }, component: RecruitmentBoardPage },
  { path: 'interviews', title: 'Interview Management', canActivate: open('hr.interview.view', 'hr.interview.manage', 'hr.interview.feedback'), data: { section: 'interviews' }, component: RecruitmentBoardPage },
  { path: 'offers', title: 'Offer Management', canActivate: open('hr.offer.view', 'hr.offer.manage', 'hr.recruitment.approve'), component: OfferManagementPage },
  { path: 'offer-approvals', title: 'Offer Approvals', canActivate: open('hr.offer.view', 'hr.offer.manage', 'hr.recruitment.approve', 'hr.recruitment.reject'), component: OfferApprovalsPage },
  { path: 'background', title: 'Background Verification', canActivate: open('hr.background.view', 'hr.background.manage'), component: BackgroundVerificationPage },
  { path: 'prejoining', title: 'Pre-Joining', canActivate: open('hr.prejoining.view', 'hr.prejoining.manage', 'hr.background.view', 'hr.background.manage'), component: PrejoiningPage },
  { path: 'onboarding', title: 'Onboarding', canActivate: open('hr.onboarding.view', 'hr.onboarding.manage'), component: OnboardingPage },
  { path: 'induction', title: 'Induction', canActivate: open('hr.induction.view', 'hr.induction.manage', 'hr.onboarding.view', 'hr.onboarding.manage'), component: InductionPage },
  { path: 'reports', title: 'Recruitment Reports', canActivate: open('hr.recruitment.report.view'), component: RecruitmentReportsPage },
  {
    path: 'configuration',
    title: 'Recruitment Configuration',
    canActivate: [permissionGuard(RECRUITMENT_CONFIGURE)],
    component: RecruitmentConfigPage,
  },
];
