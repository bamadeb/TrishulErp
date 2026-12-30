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

test('the duties of a job title are written one per line', async ({ page }) => {
  await page.goto('/hr/organization');
  await signIn(page);
  await page.getByRole('button', { name: 'Job titles (Designations)' }).click();
  const actions = page.getByRole('button', { name: 'Actions for SRSE' });
  await actions.click();
  await page.getByRole('menuitem', { name: 'Edit' }).click();
  const duties = page.getByRole('textbox', { name: 'Duties' });
  const save = page.getByRole('button', { name: 'Save' });
  await duties.fill('x'.repeat(501));
  await expect(page.getByRole('alert')).toContainText('Duty 1 is longer');
  await expect(save).toBeDisabled();
  await duties.fill('Repair machines at site\n\n  Write the service report  ');
  await save.click();
  await expect(page.getByRole('dialog')).toBeHidden();

  await actions.click();
  await page.getByRole('menuitem', { name: 'View' }).click();
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveText([
    'Repair machines at site',
    'Write the service report',
  ]);
});
