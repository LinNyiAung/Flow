# Money tab and Overview trends Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Record money at each plan grant (optional "Amount received", else the listed price), estimate older grants
once, keep bills and a dollar-to-kyat rate, show it all on a super-admin Money tab, and add sign-up and active-user
trends to Overview.

**Architecture:**
- **Server:** three new tables (`payments`, `bills`, `exchange_rates`) in one Alembic migration, which also writes the
  one-time estimate rows.
  - Pure pricing rules live in `backend/money_pricing.py`.
  - The payment row is written inside `admin_routes.apply_plan`, in one transaction with the plan change.
  - The Money routes are a new router; the trends route joins the existing stats routes.
- **Admin panel:**
  - the amount box goes into the two existing grant UIs;
  - one shared bar component (`Bars.jsx`) serves Overview and the new Money tab.

**Tech Stack:** FastAPI, SQLAlchemy Core (asyncpg), Alembic, PostgreSQL; React 19 + Vite + Tailwind admin panel; e2e
scripts against the local stub.

**Spec:** `docs/superpowers/specs/2026-11-30-money-and-trends-design.md` (binding; read it before your task).

## Global Constraints

- **Time zone:** all day and month grouping is in Asia/Yangon (`tz_utils.DEFAULT_APP_TIMEZONE`). Months travel in the
  API as `"YYYY-MM"` and are stored as a `DATE` on the 1st.
- **Money units:**
  - kyat is a whole number (`Integer`, column names end `_mmk`);
  - dollars are `Numeric(12, 6)` for AI cost and `Numeric(12, 2)` for bills;
  - the rate is `Numeric(12, 4)` kyat per dollar.
- **Months from days:** `months = floor(days / 30 + 0.5)`, where days is the time added as a float. 30 days → 1,
  365 → 12, 45 → 2, 14 → 0.
- **Listed price:**
  - months ≥ 12 and a yearly price set: `yearly × (months // 12) + monthly × (months % 12)`;
  - otherwise `monthly × months`;
  - a plan with no monthly price counts 0.
- **Payment sources:** `entered`, `list_price`, `estimated`. A typed 0 is source `entered` and shows as "free".
- **Amount box:** `amount_received_mmk`, optional integer, 0 to 100,000,000.
- **Roles:**
  - every `/api/admin/money/*` route is `require_super_admin`, except `GET /api/admin/money/preview`, which is
    `require_admin_or_super`;
  - `GET /api/admin/stats/trends` is `require_moderator_or_above`;
  - the Money tab is shown only to super admins.
- **Log action names:** `payment_edited` (details "<email>: <old> -> <new> Ks"), `payment_removed`,
  `estimates_repriced`, `bill_added`, `bill_changed`, `bill_ended`, `bill_removed`, `exchange_rate_set`. The plan
  change's existing `updated_user_subscription` line gains a suffix: ` (3 months, 45,000 Ks, list price)`, or
  `typed` / `free` in place of `list price`.
- **No new dependency** in the admin panel. No phone app change.
- **Commands:**
  - `$PY` = `C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad\venv\Scripts\python.exe`.
  - Restart the Postgres 18 test cluster and the stub on current code:
    `& "C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad\restart_stub.ps1"`.
    Add `-Fresh` to drop and recreate the DB, migrate to head and clear the outbox; it prints "server up".
  - Migrate by hand: `$env:DATABASE_URL='postgresql://flow@127.0.0.1:54329/flow_e2e'; Set-Location C:\projects\Flow\backend; & $PY -m alembic upgrade head`
    (and `downgrade -1` to check the down step).
  - Run one test file: `$env:E2E_FAKE_AI='1'; $env:PYTHONIOENCODING='utf-8'; Set-Location C:\projects\Flow\e2e; & $PY -u test_money.py <sections>`.
    It passes when it exits 0 with no `[BUG]` lines.
  - Admin panel: `Set-Location C:\projects\Flow\admin; npm run lint; npm run build`. The lint baseline is 0 problems;
    `admin/src` must contain no `window.confirm(` or `alert(`.
- **Commits:**
  - before each commit run `git checkout -- frontend/linux frontend/macos frontend/windows`; if that is denied,
    confirm that `git status` shows no frontend changes;
  - write the message with the Write tool to a file and commit with `git commit -F`;
  - end the message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Never read `.env` files. Never dispatch subagents.

## Review Focus

1. **Two saves of the same user's plan at once** (a double click, or two admins): the time added is counted once, so
   there's one payment, not two. Task 1 test: `apply_plan` run twice concurrently in-process.
2. **A renewal on a running plan:** Plus until 1 Jan, saved until 1 Apr → 3 months from 1 Jan, not from today.
   Task 1 test.
3. **A payment just after midnight in Yangon:** 2026-10-31 18:00 UTC is 1 Nov 00:30 in Yangon, so it counts in
   November. Task 3 test.
4. **A deleted user's payments:** they stay and still count (user_id NULL, email kept). Task 3 test.
5. **A typed amount on a downgrade** records a row with 0 months; the same downgrade with an empty box records
   nothing. Task 1 test.

---

### Task 1: Payment rows at each grant

**Files:**
- Create: `backend/money_pricing.py`
- Create: `backend/sql/money.py`
- Create: `backend/alembic/versions/20261130_f1c3d5e7a9b2_money.py`
- Create: `e2e/test_money.py` (sections `grants`, `clean`)
- Modify: `backend/sql/tables.py`, `backend/admin_routes.py` (`apply_plan`, `update_user_subscription`),
  `backend/admin_models.py` (`UpdateUserSubscriptionRequest`), `backend/plans_admin_routes.py` (`GrantBody`,
  `grant_upgrade_request`), `e2e/run_backend_suite.py` (register `test_money`)

**Interfaces:**
- Produces (`money_pricing.py`, pure):
  - `months_from_days(days: float) -> int`;
  - `list_price_mmk(plan: str, months: int, prices: Mapping[str, Mapping[str, Optional[int]]]) -> int`, where
    prices are `{plan: {"monthly": int|None, "yearly": int|None}}`;
  - `PaymentQuote` dataclass `{records: bool, months: int, amount_mmk: int, source: str|None,
    list_price_mmk: int|None, reason: str|None}`;
  - `quote_payment(before: dict, plan: str, expires_at: Optional[datetime], typed: Optional[int], now: datetime,
    prices) -> PaymentQuote`. `before` is the user row before the change. `reason` is one of `free`, `ended`,
    `lower_plan`, `no_end_date`, `no_time_added` when `records` is False.
- Produces (`sql/money.py`):
  - `async load_prices() -> dict` (from `plan_settings`);
  - `async insert_payment(row: dict) -> dict`.
  - The tables `payments`, `bills`, `exchange_rates` in `tables.py`:
    - payments: id Text PK, user_id FK SET NULL, user_email Text, plan, months SmallInteger, amount_mmk Integer,
      source, list_price_mmk Integer NULL, paid_at TS, admin_id Text NULL, created_at, updated_at;
    - bills: id, name, amount Numeric(12,2), currency, every, from_month Date, to_month Date NULL, created_at;
    - exchange_rates: id, mmk_per_usd Numeric(12,4), from_month Date UNIQUE, set_by Text, created_at.
    - CHECKs for the enums and ranges; an index on `payments.paid_at`.
- Produces: `apply_plan(admin, user, plan, expires_at, amount_received_mmk: Optional[int] = None) -> dict`. The
  result gains a `"payment"` key (the inserted row or None).

- [ ] **Step 1: Write the failing tests** in `e2e/test_money.py`, section `grants`. Use the structure of
  `e2e/test_admin_accounts.py`: `check()`, `_backend_async`, throwaway users and admins with the prefix `mn-`, a
  `clean` section last. Set Plus 15,000/month, 150,000/year and Pro 25,000/month (no yearly) in the test, restoring
  the old values in `finally`.
  - `months_from_days`: 30→1, 365→12, 45→2, 14→0.
  - `list_price_mmk`: plus 3 → 45000; plus 12 → 150000; plus 14 → 180000; pro 12 → 300000; a plan with no price → 0.
  - Free user, `PUT /api/admin/users/{id}/subscription` to plus, now+30 days, no amount → one row: months 1, 15000,
    `list_price`, list_price_mmk 15000.
  - Same with `amount_received_mmk: 12000` → 12000, `entered`; with 0 → 0, `entered`.
  - Renewal (Review Focus 2): plus ending in 20 days, saved to that end + 90 days → months 3, 45000.
  - Unchanged re-save → no new row.
  - Downgrade (Review Focus 5): Pro running → saved Plus, empty → no row; typed 5000 → a row with months 0, 5000.
  - Plan to Free → no row. An end date in the past → no row. No end date with an empty box → no row; typed → a row.
  - A trial user (`claim_free_trial`) given Plus now+30 → months 1 (base is now, not the trial end).
  - Grant route: `POST /api/admin/upgrade-requests/{id}/grant` with no body for a billing `year` request → months 12,
    150000. With `{"amount_received_mmk": 100000}` → 100000 `entered`.
  - `amount_received_mmk` -1 or 100000001 → 422 on both routes.
  - The log line for the plan change ends with ` (1 months, 15,000 Ks, list price)`. Match on the "Ks, list price)"
    tail and the amount, not on the wording of months.
  - Concurrency (Review Focus 1), in-process: two `apply_plan` calls for the same free user to plus now+30 at once →
    exactly one payment row.
  - A moderator's PUT → 403 (unchanged behaviour, still no row).

- [ ] **Step 2: Run them; they fail** (`test_money.py grants`: import or 404 errors).

- [ ] **Step 3: Implement.**
  - The tables and the migration `f1c3d5e7a9b2` (revises `e7b2c5a9d3f1`), creating only the three tables for now;
    Task 2 adds the estimate to this same file.
  - `money_pricing` and `sql/money.py`.
  - The base rule: if `before` holds a running paid plan (effective, not a trial) of rank ≥ the new plan's, the base
    is its end date; if that plan has no end date, nothing is added (`no_time_added`). Otherwise the base is now.
  - `lower_plan`: the new rank is below a running non-trial paid plan's rank.
  - `apply_plan`:
    - take one `now`;
    - inside `transaction()`: `users_db.lock_user`, re-read the user, compute `unchanged` and the quote from that
      fresh row, `set_plan`, then `insert_payment` when the quote records (a typed amount records whenever the plan
      changed and the plan isn't Free or already ended);
    - after commit, the rest exactly as today.
  - The log suffix.
  - Add `amount_received_mmk: Optional[int] = Field(None, ge=0, le=100_000_000)` to `UpdateUserSubscriptionRequest`
    and to `GrantBody`, and pass it through.
  - Both responses gain `"payment": {months, amount_mmk, source} | null` (the PUT's JSON, and the grant's request row).

- [ ] **Step 4: Run** `restart_stub.ps1 -Fresh`, then `test_money.py grants clean`, `test_admin_accounts.py`,
  `test_user_admin.py`, `test_plans.py`, `test_sweep.py` → all pass. Check the migration's down and up.

- [ ] **Step 5: Commit** `feat(backend): record a payment with each plan grant`.

### Task 2: One-time estimate of older grants

**Files:**
- Modify: `backend/alembic/versions/20261130_f1c3d5e7a9b2_money.py`
- Test: `e2e/test_money.py` (section `estimate`)

**Interfaces:**
- Consumes: `money_pricing.months_from_days` and `list_price_mmk` rules. The migration must NOT import backend modules
  (migrations outlive code), so it carries its own copy of these two functions with a comment pointing to
  `money_pricing.py`.
- Produces, a pure function in the migration file:
  `build_estimates(events: list[dict], grants: list[dict], users: dict[str, dict], prices: dict, now: datetime) ->
  list[dict]`.
  - events: `{user_id, user_email, plan, at}` from `updated_user_subscription` lines naming plus or pro;
  - grants: `{user_id, until, at}` parsed from `upgrade_request_granted` details "<plan> until YYYY-MM-DD";
  - users: `{id: {subscription_type, subscription_expires_at}}` for the users that still exist;
  - it returns payment rows (source `estimated`, admin_id from the log line, paid_at = event time).
- `upgrade()` reads the three inputs with `op.get_bind()` and inserts the rows. It skips the whole step when any row
  with source `estimated` already exists.

- [ ] **Step 1: Write the failing tests** (section `estimate`). Load the migration module by path with `importlib`
  and call `build_estimates` on hand-made inputs, with now = 2026-12-01 and the prices from Task 1.
  - A grant line within 60 s of the event → its until-date gives the length (`plus until` +90 days → 3 months).
  - The user's last event, user existing with the same plan → length to their current end.
  - An earlier event → length to the next event (60 days apart → 2 months).
  - A same-plan event 10 days after the previous one is merged (no row); 40 days after → its own row.
  - A deleted user (not in users) → 1 month; an existing user whose plan now has no end date → 1 month.
  - A length that rounds to 0 is skipped.
  - Amounts use the listed price rule; a plan with no price → 0.
  - Then one integration check: after `restart_stub.ps1 -Fresh` the migration ran on an empty log, and the
    `payments` table has no `estimated` rows.

- [ ] **Step 2: Run; fail.** **Step 3: Implement.** **Step 4: Run** `test_money.py estimate grants clean`, then
  alembic downgrade -1 / upgrade head → pass.

- [ ] **Step 5: Commit** `feat(backend): estimate payments for grants made before tracking`.

### Task 3: Money API (summary, payments, bills, rates)

**Files:**
- Create: `backend/money_routes.py` (router prefix `/api/admin/money`, registered in `backend/main.py`)
- Modify: `backend/sql/money.py`
- Test: `e2e/test_money.py` (section `money`)

**Interfaces:**
- Consumes: Task 1's tables, `quote_payment` and `list_price_mmk`.
- Produces routes (JSON field names fixed; Tasks 5 and 6 use them):
  - `GET /preview?user_id=&plan=&expires_at=` → the `PaymentQuote` fields. Works out what an empty box would record
    for that user now. 404 for an unknown user.
  - `GET /summary` → `{rate: {mmk_per_usd, from_month}|null, this_month, last_month, all_time, months: [12 items,
    oldest first]}`. Each period is `{month?: "YYYY-MM", money_in_mmk, estimated_mmk, ai_cost_usd, bills_mmk,
    bills_usd, costs_mmk|null, profit_mmk|null}`.
    - `bills_mmk` / `bills_usd` are the kyat and dollar bills unconverted.
    - `costs_mmk` = AI plus all bills converted with each month's rate; it and `profit_mmk` are null when no rate
      exists.
    - `estimated_mmk` = the sum of rows still `estimated`.
    - All time runs from the earliest month that has a payment, AI usage or bill, up to this month.
  - `GET /payments?skip=0&limit=50` → `{items: [{id, user_id, user_email, plan, months, amount_mmk, source,
    list_price_mmk, paid_at}], total}`, newest first.
  - `PUT /payments/{id}` `{amount_mmk}` → the row; source becomes `entered`.
  - `DELETE /payments/{id}` → 204.
  - `POST /payments/reprice-estimates` → `{updated}`.
  - `GET /bills` → `[{id, name, amount, currency, every, from_month, to_month}]`, current first.
  - `POST /bills` `{name (1-60), amount (>0, <1e9), currency usd|mmk, every month|year, from_month}` → the row.
  - `POST /bills/{id}/change` `{amount, currency, every}`: ends the old bill last month and starts a new one this
    month. When the bill started this month, it is updated in place instead. Returns the new row.
  - `POST /bills/{id}/stop` `{to_month}`; `DELETE /bills/{id}`.
  - `GET /rates` → `[{id, mmk_per_usd, from_month}]`; `POST /rates` `{mmk_per_usd (>0, <1e6), from_month}` (the same
    month replaces).
  - 404 for unknown ids; every write logs its action name; every route except `preview` is super admin only.
- Rules:
  - a month's rate is the one with the latest `from_month` ≤ that month, else the earliest rate;
  - a yearly bill counts amount / 12 in each month from `from_month` to `to_month` (or this month);
  - AI cost is `ai_usage.estimated_cost_usd` grouped by Yangon month;
  - kyat results are rounded to whole kyat.

- [ ] **Step 1: Write the failing tests** (section `money`). Each test clears payments, bills and rates first, and
  stubs no AI.
  - Roles: a moderator and an admin get 403 on `/summary`, `/payments`, `/bills`, `/rates`. An admin gets 200 on
    `/preview`.
  - Preview for a free user, plus, now+90 days → `{records: true, months: 3, amount_mmk: 45000, source:
    "list_price"}`. For a downgrade → `records false, reason "lower_plan"`.
  - Yangon month (Review Focus 3): a payment with paid_at 2026-10-31T18:00Z (1 Nov 00:30 in Yangon) is counted in
    "2026-11" and not in "2026-10" in `months`.
  - Deleted user (Review Focus 4): a grant, then delete the user → the row stays with `user_id` null and its
    `user_email`, still counted in money in.
  - Bills and rate: a Render bill of $7 a month from 2 months ago, a domain of $12 a year, a kyat bill of 20,000 a
    month; a rate of 4,000 from 2 months ago.
    - This month: bills_usd 8.00, bills_mmk 20000, costs_mmk = (8 × 4000) + 20000 + AI.
    - Change Render to $9 "from this month" → last month keeps 7, this month 9; the list shows two Render rows.
    - Stop the domain at last month → this month bills_usd 9.
    - A second rate of 4,500 from this month → last month still uses 4,000.
  - No rate at all → `costs_mmk` and `profit_mmk` null in every period; money in is still filled.
  - Edit a `list_price` row to 10000 → `entered`, amount 10000, and the log "…: 15000 -> 10000 Ks". Delete → 204, gone.
  - Reprice: an `estimated` row of 0 Ks with plus 3 months, after prices were set → 45000; an edited row is untouched;
    `{updated: 1}`.
  - Validation: a bill name of 61 characters, amount 0, currency "eur", a rate of 0 → 422.

- [ ] **Step 2: Run; fail.** **Step 3: Implement.** **Step 4: Run** `test_money.py`, all sections, and `test_sweep.py`
  → pass.

- [ ] **Step 5: Commit** `feat(backend): Money API for super admins (summary, payments, bills, rate)`.

### Task 4: Trends API

**Files:**
- Create: `backend/sql/trends.py`
- Modify: `backend/admin_routes.py` (new route next to `/stats/system`)
- Test: `e2e/test_money.py` (section `trends`)

**Interfaces:**
- Produces: `GET /api/admin/stats/trends?days=30|90` (any other value → 422) → `{days, signups: [{date:
  "YYYY-MM-DD", count}], active: [{date, count}], signups_total, signups_prev_total, active_total,
  active_prev_total}`.
  - The lists are oldest first, have exactly `days` entries ending today in Yangon, and are zero-filled.
  - `active_total` counts distinct people across the period.
  - The `prev` totals cover the same length just before.
- Active = a transaction created in a personal book (the same join as `transactions_db.active_user_ids`), or a
  `chat_messages` row with role `user` (its session's user), on that Yangon day.

- [ ] **Step 1: Write the failing tests** (section `trends`).
  - A user created now → today's signups +1.
  - That user adds a transaction → today's active +1.
  - A second user's chat message with timestamp 2 days ago → that day's active count +1. Insert it directly into
    `chat_sessions` / `chat_messages`; no AI call.
  - The same person active on two days → `active_total` counts them once.
  - `days=7` → 422. A moderator → 200; no token → 401.
  - Compare counts before and after, so existing data doesn't break the test.

- [ ] **Step 2: Run; fail.** **Step 3: Implement**; check the query plans and add an index only if a scan of
  `transactions` or `chat_messages` by time needs one, in the Task 1 migration. **Step 4: Run** `test_money.py`, all
  sections → pass.

- [ ] **Step 5: Commit** `feat(backend): daily sign-up and active-user trends`.

### Task 5: "Amount received" box in the admin panel

**Files:**
- Modify: `admin/src/UserDetail.jsx` (the plan editor's save), `admin/src/UpgradeRequests.jsx` (the grant dialog),
  `admin/src/api.js`

**Interfaces:**
- Consumes: Task 3 `GET /api/admin/money/preview`, and the new `amount_received_mmk` field on `PUT
  /users/{id}/subscription` and `POST /upgrade-requests/{id}/grant`.
- Produces in `api.js`: `getPaymentPreview(token, {user_id, plan, expires_at})`, plus an amount argument on the
  existing `grantUpgradeRequest` and on the subscription update.

- [ ] **Step 1: Implement.**
  - In both places, a field labelled "Amount received (Ks)", whole numbers only, optional.
  - The hint under it comes from the preview, refreshed when the plan or the end date changes:
    - `records` and the box empty: "Empty = list price: 45,000 Ks (3 months)";
    - `records` false: "Nothing will be recorded (<reason text>). Type an amount if money came in."
    - Reason texts:
      - free: "plan set to Free";
      - ended: "the end date has passed";
      - lower_plan: "a lower plan";
      - no_end_date: "no end date";
      - no_time_added: "no time added".
  - The field check shows once touched: "Whole kyat, 0 to 100,000,000." A typed 0 shows "Recorded as free."
  - The success notice adds ", 45,000 Ks recorded" (or ", recorded as free") when the response's `payment` isn't
    null.
  - A preview that fails hides the hint and never blocks saving.

- [ ] **Step 2: Check** lint 0, build OK, grep clean.

- [ ] **Step 3: Commit** `feat(admin): Amount received when giving a plan`.

### Task 6: Overview trends and the shared bar chart

**Files:**
- Create: `admin/src/Bars.jsx`, `admin/src/Trends.jsx`
- Modify: `admin/src/App.jsx` (render `<Trends>` in the Overview tab, below the counters), `admin/src/api.js`

**Interfaces:**
- Produces: `Bars({ items: [{label, value, tone?}], format?: (n)=>string, height?: number, ariaLabel })`.
  - It draws one bar per item with a hover/focus title "label: formatted value", and stays readable at 390px wide.
  - Negative values draw below a zero line (Task 7 uses it for profit).
  - Use plain divs and Tailwind; no SVG library.
- Produces: `getTrends(token, days)` in `api.js`.

- [ ] **Step 1: Implement.**
  - `Trends` has a 30 / 90 day switch and two blocks, "Sign-ups per day" and "Active users per day".
  - Each block shows the bars, the period total and the change against the previous period. The change reads "+18%
    vs previous 30 days", or "new" when the previous period was 0.
  - Under the blocks, a note: "Counts are of current accounts; deleted accounts drop out."
  - Loading and error states follow the Overview's existing ones.

- [ ] **Step 2: Check** lint 0, build OK, grep clean. **Step 3: Commit** `feat(admin): sign-up and active-user trends
  on Overview`.

### Task 7: Money tab

**Files:**
- Create: `admin/src/Money.jsx` (it may split into `MoneyBills.jsx` / `MoneyPayments.jsx` if it passes ~350 lines)
- Modify: `admin/src/App.jsx` (a tab `{ id: 'money', icon: Wallet, label: 'Money' }` in the super-admin-only group;
  render only when `isSuper`), `admin/src/api.js`

**Interfaces:**
- Consumes: Task 3's routes, `Bars`, and `useConfirm` / `useNotify` from `ui.jsx`.

- [ ] **Step 1: Implement.**
  - **Cards:** "This month (so far)", "Last month", "All time". Each shows money in, "of which estimated" when it
    isn't 0, AI cost, bills and profit (green when ≥ 0, red when below). With no rate, profit shows "Set a rate to see
    profit", and dollar amounts show in $.
  - **Chart:** the last 12 months of money in and costs side by side per month, and profit as a third row of bars.
  - **Payments:** a list of 50 with "Load more". Each row has the date, person (the email, or "deleted account"), the
    plan, the months, the amount and a badge (Typed / List price / Estimated / Free).
    - Edit amount: an inline field with confirm, notice "Saved."
    - Remove: a danger confirm "Remove this payment? Money in goes down by X Ks."
    - "Re-price estimates" sits above the list, only when estimated rows exist. Its confirm explains that estimates
      that were never edited take today's prices.
  - **Bills:**
    - add (name, amount, $ or Ks, monthly or yearly, from month; default this month);
    - per bill: "Change price" (says "from this month; earlier months keep the old price"), "Stop" (picks the last
      month) and Remove (a danger confirm: "Earlier months change too. Use Stop if you stopped paying.").
  - **Rate:** the current rate, and "Set new rate" (kyat per $1, from month).
  - Form checks show once touched. Every write is followed by a notice and a reload of the summary.

- [ ] **Step 2: Check** lint 0, build OK, grep clean. **Step 3: Commit** `feat(admin): Money tab for super admins`.
