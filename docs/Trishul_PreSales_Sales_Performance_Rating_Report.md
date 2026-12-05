# Trishul ERP — Pre-Sales: Sales Performance Rating Dashboard

Status: built and tested locally on `Development`. Nothing is committed, pushed or deployed.
Database change applied to **TrishulDev** only (migration `20261210_0075`, applied with `backend/scripts/apply_sales_performance_rules.py`; do not use `alembic upgrade head`, the version table is stale).

## 1. What it is

*Pre-Sales > Performance rating* rates every salesperson, sales team and sales manager from 1 to 5 in two sections and overall:

| Section | Measures (each scored 1-5 by a rule) |
|---|---|
| Lead generation and follow-up | leads per month, follow-up activities per month (calls, meetings, emails, visits, demos, other tasks), tasks completed %, average lead rating, leads qualified % |
| Opportunity and deal conversion | opportunities per month, deal progression %, win rate %, value won %, average deal rating |
| Overall | weighted average of the two sections (default 40 % / 60 %) |

Indicator: 4-5 green (good), 3 yellow (average), 1-2 red (poor). The word is shown next to the colour.

The page shows, per person / team / manager: both ratings and the overall one, and on a click the figures behind them (leads, qualified, calls, meetings, emails, opportunities created, in progress, under negotiation, won, lost, potential value, pipeline value, actual revenue, value lost, conversion rate, win rate) and a table of every measure: actual value, the 1-star and 5-star values, the score and the weight. A manager row also shows how many of their people are green, yellow and red.

Filters: date range, sales team, sales manager, sales person, lead source, opportunity status (the status filter narrows the deal section only).

## 2. The rules are configurable

`pre.performance_rule` holds, for each measure, a weight, the value that scores 1 star (or worse) and the value that scores 5 stars (or better), with a straight line between; counts are per person per month. The overall weights are two more rows. Anyone with pre-sales access can read them on the page; holders of `pre.rating.manage` (sales manager, admin) can edit them there, and the ratings recalculate at once. No new permission. A measure the records say nothing about yet (a win rate when no deal has closed) is left out and the others carry its weight, so nobody is marked down for something that could not happen.

Default values are in migration 0075; they are a starting point to adjust, not a company policy.

## 3. Choices made (change on request)

| Question | Used |
|---|---|
| What is a "sales team"? | A team from Team Management (`core.team`), with its members who belonged to it during the period (join and leave dates respected). A person in two teams counts in both. The team lead is shown on the team row. |
| What is a "sales manager"? | The employee's reporting manager. A manager is rated on all their direct reports' records together. |
| Who is in view? | Anyone with leads, deals or tasks in the period, plus every active employee of the department with code SALES, even when idle. Team members with no records and outside that department are not listed. |
| Under negotiation | An open deal whose quotation is Submitted or Sent. |
| Conversion rate | Deals won out of all deals in view; win rate is won out of closed. The rating uses the win rate. |
| Per-month counts | Scaled by the length of the period, so a short range is noisy. |
| Visibility | A salesperson sees only their own card; the team view needs `pre.performance.view`. |

## 4. Verification

- Backend: `tests/test_sales_performance_rating.py` (9 tests: scoring, traffic light, missing data, person / team / manager grouping, filters, visibility, rule edit and permission, rule validation). With the existing pre-sales and alert suites, 163 tests pass.
- Live read-only check on TrishulDev: ratings computed for 6 people, 2 teams and 3 managers.
- Frontend: component tests for the page and the rating chip; tsc, eslint, prettier and the `erp-web` build.

## 5. Known limits

- The API client was regenerated for the three new endpoints only (`GET /pre/performance/sales-rating`, `GET /pre/performance/rules`, `PUT /pre/performance/rules/{ruleId}`). `scripts/export_openapi.py` currently crashes in this environment (`KeyError` on `FiscalYearQuery.companyId` from the accounting module, the same error that breaks `tests/test_api_conventions.py` at HEAD), so the three paths and their schemas were merged into `openapi.json` by hand. Re-run the exporter once that is fixed; it should produce the same result.
- Defaults assume a team of a few people; in a one-day range the per-month measures are scaled up and will look extreme.
- The `erp-web` production build fails on errors outside this feature (HR and mock files, `document.api.ts`): the committed `openapi.json` is behind the backend (designation grade and rank, salary approval status, payroll and bank-details endpoints). Regenerating the whole client was tried and reverted, because it also needs the duplicate `Overview` schema name resolved. Fix by running the exporter once it works and adjusting those files.
- Not committed.
