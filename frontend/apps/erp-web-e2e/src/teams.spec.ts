import { expect, test } from './fixtures';
import { signIn } from './sign-in';

// Mock team 1 is a Service team; its member Sneha Kulkarni now belongs to Sales.

test('a new team offers only people of the chosen department', async ({
  page,
}) => {
  await page.goto('/admin/teams/new');
  await signIn(page);
  await expect(
    page.getByText('Choose a department to see its employees.'),
  ).toBeVisible();

  const department = page.getByRole('combobox', { name: 'Department' });
  await department.click();
  await page.getByRole('option', { name: 'Service' }).click();
  await expect(page.getByRole('checkbox')).toHaveCount(2);
  await page.getByRole('checkbox', { name: /Amit Joshi/ }).check();
  const lead = page.getByRole('combobox', { name: 'Team lead' });
  await lead.click();
  await expect(page.getByRole('option')).toHaveCount(2);
  await page.getByRole('option', { name: /Rahul Patil/ }).click();
  await expect(page.getByText('1 selected.')).toBeVisible();

  // Another department: its own people, and nobody left selected from the first.
  await department.click();
  await page.getByRole('option', { name: 'Sales' }).click();
  await expect(page.getByRole('checkbox', { name: /Neha Rao/ })).toBeVisible();
  await expect(page.getByRole('checkbox', { name: /Amit Joshi/ })).toHaveCount(
    0,
  );
  await expect(page.getByText('0 selected.')).toBeVisible();
  await expect(lead).not.toContainText('Rahul Patil');
});

test('an existing team still shows a member from another department', async ({
  page,
}) => {
  await page.goto('/admin/teams/1');
  await signIn(page);
  await expect(page.getByRole('combobox', { name: 'Team lead' })).toContainText(
    'Rahul Patil',
  );
  await expect(
    page.getByRole('checkbox', { name: /Amit Joshi/ }),
  ).toBeChecked();
  await expect(page.getByRole('checkbox', { name: /Neha Rao/ })).toHaveCount(0);
  const sneha = page.getByRole('checkbox', {
    name: /Sneha Kulkarni.*Not in this department/,
  });
  await expect(sneha).toBeChecked();
  await sneha.uncheck();
  await expect(sneha).toBeVisible(); // a wrong click can be undone before saving
  await expect(page.getByText('1 selected.')).toBeVisible();
});
