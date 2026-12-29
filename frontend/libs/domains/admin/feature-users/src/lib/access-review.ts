import { AccessReviewItem } from '@trishul/admin-data-access';

/** Why a login is offered for review, in plain words; one line per reason. */
export function reviewReasons(item: AccessReviewItem): string[] {
  const title = item.designation ?? 'no job title';
  return item.reasons.map((reason) => {
    switch (reason) {
      case 'JobTitleChanged':
        return `Job title changed from ${item.previousDesignation ?? 'none'} to ${title}.`;
      case 'BranchChanged':
        return `Branch changed from ${item.previousBranchName ?? 'none'} to ${item.branchName ?? 'none'}.`;
      case 'NoLoginNeeded':
        return `${title} usually needs no login.`;
      case 'RoleDiffers':
        return `The role is not the one suggested for ${title}.`;
    }
  });
}

export function suggestedText(item: AccessReviewItem): string {
  if (item.suggestedAccess === 'NoLogin') return 'No login needed';
  return item.suggestedRoleName ?? 'Choose manually';
}
