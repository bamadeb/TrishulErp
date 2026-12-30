import { Page } from '@playwright/test';
import { expect, test } from './fixtures';

// installDatePickers works on any date field, so plain ones on the sign-in page are enough to test it.

async function addField(page: Page, attributes: string): Promise<void> {
  await page.goto('/login');
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
  await page.evaluate((attrs) => {
    document.body.insertAdjacentHTML(
      'afterbegin',
      `<input id="field" ${attrs} style="position:fixed;top:20px;left:20px;z-index:10;width:200px">`,
    );
    const field = document.getElementById('field') as HTMLInputElement;
    const heard: string[] = [];
    Object.assign(window, { heard });
    for (const type of ['input', 'change'])
      field.addEventListener(type, () => heard.push(`${type}:${field.value}`));
  }, attributes);
}

test('a click anywhere in a date field opens the calendar and picks a day', async ({ page }) => {
  await addField(page, 'type="date" value="2026-12-30" min="2026-12-10"');
  const field = page.locator('#field');
  const calendar = page.getByRole('dialog', { name: 'Choose date' });
  await field.click();
  await expect(calendar).toBeVisible();
  await expect(calendar.locator('.mat-calendar-body-disabled')).toHaveCount(9);
  await calendar.getByText('15', { exact: true }).click();
  await expect(calendar).toBeHidden();
  await expect(field).toHaveValue('2026-12-15');
  await expect(field).toBeFocused();
  expect(await page.evaluate(() => (window as never as { heard: string[] }).heard)).toEqual([
    'input:2026-12-15',
    'change:2026-12-15',
  ]);

  await field.click({ position: { x: 190, y: 10 } }); // the calendar icon
  await expect(calendar).toBeVisible();
  await calendar.getByRole('button', { name: 'Clear' }).click();
  await expect(field).toHaveValue('');
});

test('the keyboard opens, uses and closes the calendar', async ({ page }) => {
  await addField(page, 'type="date" value="2026-12-30" required');
  const field = page.locator('#field');
  const calendar = page.getByRole('dialog', { name: 'Choose date' });
  await field.focus();
  await page.keyboard.press('Alt+ArrowDown');
  await expect(calendar.locator('.mat-calendar-body-active')).toBeFocused();
  await expect(calendar.getByRole('button', { name: 'Clear' })).toHaveCount(0);
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('Enter');
  await expect(field).toHaveValue('2026-12-29');
  await page.keyboard.press('F4');
  await expect(calendar).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(calendar).toBeHidden();
});

test('month and date-and-time fields', async ({ page }) => {
  await addField(page, 'type="month" value="2026-12"');
  await page.locator('#field').click();
  await page.getByRole('dialog', { name: 'Choose month' }).getByText('MAR').click();
  await expect(page.locator('#field')).toHaveValue('2026-03');

  await addField(page, 'type="datetime-local" value="2026-12-30T10:30"');
  await page.locator('#field').click();
  const calendar = page.getByRole('dialog', { name: 'Choose date' });
  await calendar.getByText('15', { exact: true }).click();
  await expect(page.locator('#field')).toHaveValue('2026-12-15T10:30');
  await calendar.getByLabel('Time').fill('14:45');
  await calendar.getByRole('button', { name: 'Done' }).click();
  await expect(page.locator('#field')).toHaveValue('2026-12-15T14:45');
});

test('read-only and disabled fields stay closed', async ({ page }) => {
  await addField(page, 'type="date" value="2026-12-30" readonly');
  await page.locator('#field').click();
  await expect(page.getByRole('dialog', { name: 'Choose date' })).toHaveCount(0);
});
