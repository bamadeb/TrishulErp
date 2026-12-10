import { Route } from '@angular/router';
import { permissionGuard } from '@trishul/core-auth';
import { HR_MANAGEMENT_VIEW, RECRUITMENT_CONFIGURE, RECRUITMENT_VIEW } from '@trishul/hr-data-access';
import { ManpowerPlanPage } from './manpower-plan.page';

import { OnboardingPage } from './onboarding.page';
import { RecruitmentBoardPage } from './recruitment-board.page';
import { RecruitmentConfigPage } from './recruitment-config.page';
import { RecruitmentDashboardPage } from './recruitment-dashboard.page';
import { RecruitmentReportsPage } from './recruitment-reports.page';

const view = [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(RECRUITMENT_VIEW)];

export const recruitmentRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  { path: 'dashboard', title: 'Recruitment Dashboard', canActivate: view, component: RecruitmentDashboardPage },
  { path: 'plans', title: 'Manpower Planning', canActivate: view, component: ManpowerPlanPage },
  { path: 'requests', title: 'Manpower Requests', canActivate: view, data: { section: 'requests' }, component: RecruitmentBoardPage },
  { path: 'requisitions', title: 'Job Requisitions', canActivate: view, data: { section: 'requisitions' }, component: RecruitmentBoardPage },
  { path: 'postings', title: 'Job Postings', canActivate: view, data: { section: 'postings' }, component: RecruitmentBoardPage },
  { path: 'candidates', title: 'Candidates', canActivate: view, data: { section: 'candidates' }, component: RecruitmentBoardPage },
  { path: 'screening', title: 'Screening & Shortlisting', canActivate: view, data: { section: 'screening' }, component: RecruitmentBoardPage },
  { path: 'interviews', title: 'Interview Management', canActivate: view, data: { section: 'interviews' }, component: RecruitmentBoardPage },
  { path: 'offers', title: 'Offer Management', canActivate: view, data: { section: 'offers' }, component: RecruitmentBoardPage },
  { path: 'prejoining', title: 'Pre-Joining', canActivate: view, data: { section: 'prejoining' }, component: RecruitmentBoardPage },
  { path: 'onboarding', title: 'Onboarding', canActivate: view, component: OnboardingPage },
  { path: 'reports', title: 'Recruitment Reports', canActivate: view, component: RecruitmentReportsPage },
  {
    path: 'configuration',
    title: 'Recruitment Configuration',
    canActivate: [permissionGuard(HR_MANAGEMENT_VIEW), permissionGuard(RECRUITMENT_CONFIGURE)],
    component: RecruitmentConfigPage,
  },
];
