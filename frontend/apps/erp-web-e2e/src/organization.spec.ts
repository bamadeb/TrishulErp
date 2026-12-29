import { expect, test } from './fixtures';
import { signIn } from './sign-in';

test('a job title can be set to take service calls', async ({ page }) => {
  await page.goto('/hr/organization');
  await signIn(page);
  await page.getByRole('button', { name: 'Job titles (Designations)' }).click();
  const senior = page.getByRole('row', { name: /SRSE/ });
  await expect(page.getByRole('row', { name: /SERVICE_ENG/ })).toContainText(
    'Takes service calls',
  );
  await expect(senior).not.toContainText('Takes service calls');

  await senior.getByRole('button', { name: 'Actions for SRSE' }).click();
  await page.getByRole('menuitem', { name: 'Edit' }).click();
  const setting = page.getByRole('checkbox', {
    name: 'Can take service calls',
  });
  await expect(setting).not.toBeChecked();
  await setting.check();
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(senior).toContainText('Takes service calls');
});
