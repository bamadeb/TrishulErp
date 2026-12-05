# Trishul ERP — Pre-Sales Phase 8 Report: Performance, Rating and Dashboard

Status: built and tested locally on `Development`. Nothing is committed, pushed or deployed.
Database change applied to **TrishulDev** only (migration `20261208_0073`, applied with `backend/scripts/apply_presales_performance.py`; do not use `alembic upgrade head`, the version table is stale).

## 1. Choices made for the questions left open

You did not answer the six open questions before saying "start phase 8", so these defaults were used. Each is editable afterwards.

| Question | Default used |
|---|---|
| Rating criteria | Eight criteria for leads and for deals: customer interest, requirement clarity, business value, purchase timeline, budget, decision-maker, follow-up progress, probability. Equal weight (12.5 each). |
| Task lists | Your two lists seeded as 15 task types in two categories (Lead generation, Opportunity development). Add, rename or switch off from *Rating criteria* in the menu. |
| Manager override | Allowed, needs a reason. The calculated rating is kept beside it; one click returns to it. |
| "Progressed" deal | Moved to a later stage of the sales SOP in the period. |
| Region filter | Works through the branch's region. The regions list is empty today, so the filter shows nothing until regions are set on branches. |
| Rating scale | 1 to 5 stars. |

## 2. What was built

**Tasks.** A sales activity can now be a *Task*: it has a task type (and so a category), a priority (Low, Normal, High), an optional title and a computed status (Pending, In Progress, Completed, Overdue). Internal tasks need no customer. Every change is written to a history (planned, changed, started, completed). The activities page shows the task, category, priority and status, and has an Overdue view.

**Ratings.** Three ratings, each with history:
- *Lead rating* and *deal rating*: weighted criteria. For each criterion a manual assessment wins over the score the system works out from the records. A criterion with no data is left out instead of counted as zero. A manager may override the stars with a reason. History is written only when the stars in force change.
- *Activity rating*: one per salesperson per month, from completion, on-time, verified visits, follow-up discipline and outcomes. A month with fewer than three tasks is not rated, so one finished task cannot give a 1-star month.
- Ratings refresh when a lead, deal or activity changes, and every night at 19:00 UTC (the job runner's `--once` also runs it). *Recalculate every rating now* is on the criteria page.

**Dashboard** (*Performance* in the menu). Per salesperson and for the team:
- Input: tasks created, done, pending, overdue, by category, calls, meetings, follow-ups.
- Output: leads, qualified, deals, deals moved on, lost, quotations, orders won, estimated and actual value.
- Quality: activity rating, average lead and deal rating, lead-to-deal and deal-to-order rates, tasks per deal, weakest stage.
- Insights: best lead quality, best deal quality, needs improvement, effort without results.
- Rating analysis: leads and deals by stars, which tasks and activities lead to qualified leads and deals, and a plain answer to "do better-rated deals win more?".
- Filters: dates, branch, region, salesperson, lead source, activity type, task type, lead rating, deal rating, stage, won/lost/pending.
- Drill-down to the tasks, leads, deals, quotations and orders behind the numbers, each linked to its record.
- People without team access see only their own figures, whatever the filter says.

**Screens.** Performance dashboard; rating card on lead and deal pages (criteria table, assess, manager override, history); stars column in the lead and deal lists; *Rating criteria and task types* admin page; the plan-activity dialog gained task type, title and priority.

**Permissions.** `pre.rating.manage` (sales manager, admin) and `pre.performance.view` (sales manager, admin, management). Any pre-sales user may open the dashboard and sees their own data.

## 3. Verification

- Backend: new `test_presales_rating.py` (15) and `test_presales_performance.py` (13), plus the existing pre-sales and alert suites, pass.
- Live check on TrishulDev inside rolled-back transactions: task types, lead and deal rating, override and history, performance rating, dashboard, rating analysis, every drill-down kind, region filter, nightly refresh. Row counts returned to zero afterwards.
- Frontend: component tests for the performance page and the rating card; prettier, eslint, tsc and the `erp-web` production build (see the end of this file for the final results).

## 4. Known limits

- The regions list is empty, so the region filter has nothing to choose from yet.
- The shared alert module's recipient wording ("Assigned engineer") is reused for the sales owner; its recipient types were not changed.
- Task types seeded from your lists can be edited but not deleted, only switched off, so history stays readable.
- Not done: Phase 7 (mobile photo upload, offline sync). Only the web part of the module is in this repository.
- Pre-existing and unrelated: `tests/test_api.py::test_me_returns_the_angular_auth_contract` and the collection error in `tests/test_api_conventions.py` fail at HEAD too.

## 5. Not committed

Phases 1 to 8 are uncommitted in the working tree, together with earlier edits of yours to `quotation_pdf.py`, `quotation_schemas.py` and `trip-history.*`. Say when you want a commit.
