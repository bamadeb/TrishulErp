import { expect, test } from './fixtures';
import { signIn } from './sign-in';

test('Pending follow-up shows each rule on its tile and filters the list', async ({
  page,
}) => {
  await page.goto('/data-freshness');
  await signIn(page);
  await expect(
    page.getByRole('heading', { name: 'Pending follow-up' }),
  ).toBeVisible();
  await expect(page).toHaveTitle(/Pending follow-up/);
  await expect(
    page.getByRole('link', { name: 'Pending follow-up' }),
  ).toBeVisible();
  await expect(
    page.getByText('Work nobody has updated for too long'),
  ).toBeVisible();

  const tile = page.getByRole('button', { name: /Call not assigned/ });
  await expect(tile).toContainText(
    'Open call with no engineer 4 hours after logging',
  );
  await expect(page.getByRole('link', { name: 'SC-0002' })).toBeVisible();
  await tile.click();
  await expect(page.getByRole('link', { name: 'SC-0001' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'SC-0002' })).toHaveCount(0);
});
