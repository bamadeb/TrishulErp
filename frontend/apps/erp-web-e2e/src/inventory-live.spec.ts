import { test as base, expect, Page } from '@playwright/test';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { signIn } from './sign-in';

/**
 * Walks the Inventory, Purchases and Sales screens in a real browser against the REAL API (no mock) with
 * development sign-in. Needs the API running with TRISHUL_AUTH_MODE=dev and the E2E-STD sample data from
 * backend/scripts/e2e_inventory_dev.py. Screenshots go to SHOT_DIR (default test-results/screens).
 */
const API = process.env['LIVE_API'] ?? '/api/v1';
const LIVE_CONFIG = {
  apiBaseUrl: API,
  useMockApi: false,
  auth: { mode: 'dev', userPoolId: '', userPoolClientId: '' },
};
const SHOTS = process.env['SHOT_DIR'] ?? 'test-results/screens';

const test = base.extend({
  // Uses the Google Chrome installed on this machine when CHROME=1 (the bundled browser may be a different version).
  page: async ({ page }, use) => {
    await page.route('**/config.json', (route) =>
      route.fulfill({ json: LIVE_CONFIG }),
    );
    await use(page);
  },
});

const SCREENS: string[] = [
  '/inventory/items',
  '/inventory/locations',
  '/inventory/bin-stock',
  '/inventory/bin-moves',
  '/inventory/stock-counts',
  '/inventory/scan',
  '/inventory/labels',
  '/inventory/opening-stock',
  '/inventory/transfers',
  '/inventory/adjustments',
  '/inventory/reservations',
  '/inventory/stock-issues',
  '/inventory/defective-returns',
  '/inventory/serials',
  '/inventory/reorder',
  '/inventory/setup',
  '/inventory/reports',
  '/inventory/valuation',
  '/inventory/stock-summary',
  '/inventory/movements',
  '/inventory/stock',
  '/inventory/item-status',
  '/inventory/reports/item-sales',
  '/inventory/reports/purchases',
  '/inventory/ageing',
  '/inventory/expiry',
  '/inventory/movement',
  '/purchases/orders',
  '/purchases/outstanding',
  '/purchases/grns',
  '/purchases/invoices',
  '/purchases/payments',
  '/purchases/credit-notes',
  '/purchases/allocations',
  '/purchases/suppliers',
  '/sales/orders',
  '/sales/outstanding',
  '/sales/deliveries',
  '/sales/invoices',
  '/sales/credit-notes',
  '/sales/receipts',
  '/sales/allocations',
  '/sales/customers',
];

interface Problem {
  screen: string;
  kind: string;
  detail: string;
}

function watch(page: Page, problems: Problem[], screen: () => string) {
  page.on('pageerror', (e) =>
    problems.push({ screen: screen(), kind: 'js-error', detail: e.message }),
  );
  page.on('console', (m) => {
    if (m.type() === 'error')
      problems.push({
        screen: screen(),
        kind: 'console',
        detail: m.text().slice(0, 200),
      });
  });
  page.on('response', (r) => {
    if (r.url().includes('/api/') && r.status() >= 400)
      problems.push({
        screen: screen(),
        kind: `http-${r.status()}`,
        detail: `${r.request().method()} ${r.url().replace(/^https?:\/\/[^/]+/, '')}`,
      });
  });
}

if (process.env['CHROME']) test.use({ channel: 'chrome' });

test('every inventory, purchase and sales screen opens without errors', async ({
  page,
}) => {
  test.setTimeout(10 * 60_000);
  mkdirSync(SHOTS, { recursive: true });
  const problems: Problem[] = [];
  let current = 'login';
  watch(page, problems, () => current);

  await page.goto('/');
  await signIn(page);

  const blank: string[] = [];
  for (const route of SCREENS) {
    current = route;
    await page.goto(route);
    await page.waitForLoadState('networkidle');
    const body = ((await page.locator('main, body').first().innerText()) ?? '').trim();
    if (body.length < 40) blank.push(route);
    if (/something went wrong|unexpected error|not found/i.test(body.slice(0, 600)))
      problems.push({ screen: route, kind: 'error-text', detail: body.slice(0, 120) });
    await page.screenshot({
      path: join(SHOTS, route.replace(/\W+/g, '_').replace(/^_/, '') + '.png'),
      fullPage: false,
    });
  }
  console.log('SCREENS VISITED:', SCREENS.length);
  console.log('PROBLEMS:', JSON.stringify(problems, null, 1));
  console.log('NEAR-BLANK SCREENS:', JSON.stringify(blank));
  expect(blank).toEqual([]);
  expect(problems).toEqual([]);
});
