import { test as base, expect, Page } from '@playwright/test';
import { signIn } from './sign-in';

/**
 * Interactive checks of the Inventory screens in a real browser against the REAL API (development sign-in):
 * scan & find, item search and detail, and posting a GRN through the form with its rack history.
 * Needs the E2E-STD sample data from backend/scripts/e2e_inventory_dev.py.
 *
 *   LIVE_API=http://127.0.0.1:8001/api/v1 CHROME=1 npx playwright test -c apps/erp-web-e2e/playwright.config.mts inventory-ui
 */
const API = process.env['LIVE_API'] ?? '/api/v1';
const LIVE_CONFIG = {
  apiBaseUrl: API,
  useMockApi: false,
  auth: { mode: 'dev', userPoolId: '', userPoolClientId: '' },
};
const AUTH = { Authorization: 'Bearer dev:demo.admin' };

const test = base.extend({
  page: async ({ page }, use) => {
    await page.route('**/config.json', (route) =>
      route.fulfill({ json: LIVE_CONFIG }),
    );
    await use(page);
  },
});
if (process.env['CHROME']) test.use({ channel: 'chrome' });

/** EAN-13 check digit, so the test needs no hard-coded barcode. */
function ean13(body12: string): string {
  const total = [...body12].reduce(
    (sum, c, i) => sum + Number(c) * (i % 2 ? 3 : 1),
    0,
  );
  return body12 + String((10 - (total % 10)) % 10);
}

async function open(page: Page, route: string): Promise<void> {
  await page.goto(route);
  // The app redirects to /login a moment after it starts, so wait for the page to settle before checking.
  await page.waitForLoadState('networkidle');
  if (/\/login/.test(page.url())) {
    await signIn(page);
    await page.goto(route);
    await page.waitForLoadState('networkidle');
  }
}

async function onHand(page: Page, code: string): Promise<number> {
  const r = await page.request.get(
    `${API}/inv/items?search=${code}&pageSize=5`,
    { headers: AUTH },
  );
  const body = await r.json();
  return Number(
    body.items.find((i: { itemCode: string }) => i.itemCode === code).qtyOnHand,
  );
}

test('scanning the manufacturer barcode finds the item and its batches', async ({
  page,
}) => {
  await open(page, '/inventory/scan');
  await page.getByRole('textbox', { name: 'Code to find' }).fill(ean13('890123450001'));
  await page.keyboard.press('Enter');
  await expect(page.getByText('E2E-STD-PLAIN-TH').first()).toBeVisible();
  await expect(page.getByText(/GRN\//).first()).toBeVisible(); // the receipt batches, oldest first
  await page.screenshot({ path: 'test-results/ui-scan-barcode.png' });
});

test('an item with no barcode is found by its item code', async ({ page }) => {
  await open(page, '/inventory/scan');
  await page.getByRole('textbox', { name: 'Code to find' }).fill('E2E-STD-NOCODE');
  await page.keyboard.press('Enter');
  await expect(page.getByText('E2E-STD-NOCODE').first()).toBeVisible();
});

test('an unknown code says nothing matched', async ({ page }) => {
  await open(page, '/inventory/scan');
  await page.getByRole('textbox', { name: 'Code to find' }).fill('NO-SUCH-CODE-123');
  await page.keyboard.press('Enter');
  await expect(page.getByText(/no match|nothing|not found|no item/i).first()).toBeVisible();
});

test('item search and the item page', async ({ page }) => {
  await open(page, '/inventory/items');
  await page.getByRole('searchbox', { name: 'Search items' }).fill('E2E-STD-SERIAL');
  await expect(page.getByRole('link', { name: 'E2E-STD-SERIAL-AC' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'E2E-STD-PLAIN-TH' })).toHaveCount(0);
  await page.getByRole('link', { name: 'E2E-STD-SERIAL-AC' }).click();
  await expect(page.getByRole('heading', { name: /E2E-STD-SERIAL-AC/ }).first()).toBeVisible();
  await page.screenshot({ path: 'test-results/ui-item-detail.png' });
});

test('a GRN posted through the form adds stock, and the rack list shows where the item has been', async ({
  page,
}) => {
  test.setTimeout(3 * 60_000);
  const before = await onHand(page, 'E2E-STD-PLAIN-TH');
  await open(page, '/purchases/grns/new');

  await page.getByRole('combobox', { name: 'Supplier' }).click();
  await page.getByRole('option', { name: /Tata Hitachi/ }).first().click();
  await page.getByRole('combobox', { name: 'Received at' }).click();
  await page.getByRole('option', { name: /Main store/ }).first().click();

  await page.getByPlaceholder('Code, description or part no').first().fill('E2E-STD-PLAIN');
  await page.getByRole('option', { name: /E2E-STD-PLAIN-TH/ }).first().click();
  await page.getByLabel('Accepted qty').first().fill('3');
  await page.getByLabel('Cost / unit (₹)').first().fill('101');

  // The rack choice leads with the racks this item is or has been in, with what is there now.
  await page.getByRole('combobox', { name: 'Rack' }).first().click();
  await expect(page.getByText('Where this item is or has been')).toBeVisible();
  await expect(page.getByText(/here now/).first()).toBeVisible();
  await page.screenshot({ path: 'test-results/ui-grn-rack-history.png' });
  await page.getByRole('option').nth(1).click();

  await page.getByRole('button', { name: 'Post GRN' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Post GRN' }).click();
  await expect(page).toHaveURL(/\/purchases\/grns\/\d+/);
  await expect(page.getByText(/GRN\/\d+/).first()).toBeVisible();
  expect(await onHand(page, 'E2E-STD-PLAIN-TH')).toBe(before + 3);
});

test('a GRN with no quantity is refused on the form', async ({ page }) => {
  await open(page, '/purchases/grns/new');
  await expect(page.getByRole('combobox', { name: 'Supplier' })).toBeVisible();
  await page.getByRole('button', { name: 'Post GRN' }).click();
  await expect(page).toHaveURL(/\/purchases\/grns\/new/);
});
