# Budget Figures Worked Out on Read — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Budgets stop storing spent/remaining/percentage/exceeded/status. They are worked out from `transactions` on every read, and alerts are sent once per (budget, line, level).

**Architecture:**
- **Reads.** The budget read layer (`sql/budgets._docs`) attaches figures from one aggregate query, plus a status derived on the book's clock, to every budget document.
- **Alerts.** A new `budget_alerts` table plus `budget_alerts.py` send each 80% / over-budget notice at most once, using a claimed insert.
- **Callers.** Every caller of the old recount (`update_budget_spent_amounts` and friends) becomes an alert check or goes away.
- **Started / next period.** The "started" notice and next-period creation run only from the daily jobs.
- **Migrations.** Two: the first adds and seeds `budget_alerts` while the old columns still exist; the second drops the columns.

**Tech Stack:** FastAPI, SQLAlchemy Core, Alembic, PostgreSQL 18. The e2e suite is plain Python scripts in `e2e/`, run against the stub server.

**Spec:** `docs/superpowers/specs/2026-12-13-budget-figures-design.md`
**Code map:** `docs/superpowers/plans/2026-12-13-budget-figures-codemap.md`. It is the inventory of every read, write and caller with file:line. Every task reads the sections it names.

## Global Constraints

- **API shape is unchanged.** `BudgetResponse`, `CategoryBudget`, `BudgetSummary`, `CurrencyBudgetSummary` and `MultiCurrencyBudgetSummary` keep every field, name and meaning (code map §8). The Flutter app and the admin panel are not changed. Every budget document a reader gets carries `total_spent`, `remaining_budget`, `percentage_used`, `status` and `is_active`, and on each line `spent_amount`, `percentage_used` and `is_exceeded`. Readers use strict `[]` access, so these keys must always be present.
- **Same figures as today.**
  - The window is the naive wall-clock range `[start 00:00:00, end 23:59:59.999999]`.
  - Count `type='outflow'` rows in the budget's currency with `move_id IS NULL`.
  - A main-only line (keyed by the main's id) counts every sub of that main. A sub line counts only its own sub.
  - The total counts each entry once if it matches any line. When a main line and its own sub line coexist, an entry is not counted twice.
  - Round amounts to 2 places. `percentage_used = round(spent / allocated * 100, 2)`, or 0 when allocated ≤ 0. `is_exceeded = spent > allocated`. `remaining = total_budget - total_spent`. The total `percentage_used = round(total_spent / total_budget * 100, 2)`, or 0 when total_budget ≤ 0.
- **Status (`calculate_budget_status`).** today < start → `upcoming`; today > end → `completed`; else `exceeded` if round(total_spent,2) > round(total_budget,2) or any line `is_exceeded`; else `active`. `is_active` means `start ≤ today ≤ end`. "today" is `local_today(tz)` on the book's clock: a personal book uses the person's zone, a family book uses the owner's zone (`user_zones.book_zone`).
- **Alerts.**
  - Key `(budget_id, line, level)`, where `line` is the line's `category_id` or `''` for the whole budget, and `level` is 80 or 100.
  - At ≥ 80 and < 100, record 80 and send `budget_threshold`. At ≥ 100, record both 80 and 100 and send only `budget_exceeded`. Each notice is sent only when its row was newly inserted.
  - Only budgets running on the book's today are checked.
  - A changed `allocated_amount` clears that line's rows. A changed `total_budget` clears the `''` rows. A removed line clears its rows. Entry edits never clear rows.
  - Notice texts and keys are today's (`check_budget_notifications`, `notification_service.py:757-777`).
- **Dates, period and currency can't be edited** (`BudgetUpdate` has no such fields). The spec's reset on such edits is therefore not built.
- **"Started" and next-period work run only from the daily jobs:** `budget_now_active` at `reminders_time` (09:00) and `budget_rollovers` at 00:30. The daily alert safety net runs inside `budget_now_active_for_book`.
- **Commands and environment:**
  - Use local throwaway databases and the e2e stub only. Never read `.env*` files.
  - Backend checks run from `C:\projects\Flow\e2e` with `E2E_FAKE_AI=1` and `PYTHONIOENCODING=utf-8`, using the scratchpad venv Python (S = `C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad`, with `restart_stub.ps1 [-Fresh]`). PG18 runs at 127.0.0.1:54329, db `flow_e2e`, stub on :8765. Restart the stub after backend edits.
  - The full suite is `e2e/run_backend_suite.py` (over an hour). Baseline: 6009 PASS, 21 INFO; known flakes T6-E1 and the calendar_dates tick race.
  - The stub's 15-minute local-job tick can race tests. Hold jobs where a check reads alerts (see `_hold_jobs` in `e2e/test_accounts.py`).
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Nothing is pushed.

## Review Focus

1. **A budget with both a Food line and a Food › Groceries line.** A K30 grocery entry adds 30 to each line, but only 30 to the total. Test: Task 1.
2. **A family budget when a member's clock is behind the owner's.** Status follows the owner's day. Test: Task 1.
3. **Two entries saved at the same moment that push a line past 80%.** Exactly one `budget_threshold` notice. Test: Task 2.
4. **A K0 line with spending.** Shown as exceeded at 0%, the budget's status is `exceeded`, and no percentage alert is sent. Test: Tasks 1 and 2.
5. **Deploy on a database where a budget is already at 85% and was alerted.** No new 80% notice after the migration and the first entry. Test: Task 2.

---

### Task 1: Figures and status on read

**Files:**
- Create: `backend/budget_status.py`, which holds the pure status functions moved from `budget_service.py`: `calculate_budget_status`, `is_budget_active`, `derive_budget_state` and `RUNNING_BUDGET_STATUSES`. `budget_service` re-imports them, so existing imports keep working.
- Modify: `backend/sql/budgets.py`, in `_docs`, `_select_allocations` and every read function.
- Test: create `e2e/test_budget_figures.py` and register it in `e2e/run_backend_suite.py`.

**Interfaces:**
- **Produces:** every read in `sql/budgets.py` (`get_budget`, `list_budgets`, `budgets_overlapping`, `rollover_candidates`, `ending_soon_candidates`, `now_active_candidates`) takes a keyword argument `tz: Optional[tzinfo] = None` and returns documents carrying the figures and `status`/`is_active` (Global Constraints).
  - With `tz=None`, each distinct `book_id` in the result is resolved once per call through `user_zones.book_zone`. Import it inside the function if that is needed to avoid an import cycle.
  - With a `tz`, that zone is used for all rows. The rollover and now-active jobs pass theirs.
- **Produces:** `async def spend_by_budget(budgets: Sequence[dict]) -> Dict[str, Tuple[Dict[str, float], float]]` in `sql/budgets.py`, mapping budget id to (per-line spent by `category_id`, total spent). It must cost one query for any number of budgets. The SQL is the builder's choice, but the total must count each transaction once per budget (use `EXISTS` or `DISTINCT` on the transaction id).
- The stored columns still exist in this task. Computed values overwrite them in the documents, and nothing writes them any more from the read path.

- [ ] **Step 1: Write the failing checks in `e2e/test_budget_figures.py`, section `section_read_figures`.** Create a budget through the API with lines Food (main), Food › Groceries (sub) and Transport (main), `total_budget` 200. Insert outflow entries directly with SQL, so that no recount runs. Then call `GET /api/budgets/{id}` and assert:
  - Groceries 30 plus Restaurants 20 gives Food `spent_amount == 50` and Groceries `30`. The total `total_spent == 50`, not 80. That is Review Focus 1.
  - An inflow, an entry in another currency, an entry one second after `end 23:59:59.999999`, and a move leg (a POST /api/moves between two own accounts in the same category window) change nothing.
  - `remaining_budget == 150`, `percentage_used == 25.0`, and line percentages are rounded to 2 places.
  - A K0 line with K5 spend: line `is_exceeded is True`, `percentage_used == 0`, budget `status == "exceeded"`. That is Review Focus 4.
  - After deleting an entry through SQL, the next GET shows the lower figure.
  - `GET /api/budgets/summary` `total_spent` matches.
  - Family book whose owner's zone is `Pacific/Kiritimati` and whose member is in `Pacific/Pago_Pago`, with a budget ending on the owner's yesterday: the member's GET shows `status == "completed"` and `is_active is False`. That is Review Focus 2; reuse the zone helpers from `test_calendar_dates.py`.
- [ ] **Step 2: Run** `python test_budget_figures.py` from `e2e`. Expected: BUG lines, because the stored figures are stale when entries are inserted by SQL.
- [ ] **Step 3: Implement `budget_status.py` and the read layer.** In `_docs`, attach line figures first, then the totals, then status. Status uses `calculate_budget_status` and the line `is_exceeded` values.
- [ ] **Step 4: Run** the new file, then `test_budget_categories.py`, `test_category_ids.py`, `test_api.py`, `test_family.py`, `test_calendar_dates.py`. Expected: the new checks PASS. Any newly failing check is one that expected a stale stored figure; record each in the report and fix the check only if it asserted staleness.
- [ ] **Step 5: Commit** `feat(server): budgets work out spent, remaining and status when read`.

### Task 2: Alerts sent once (`budget_alerts`)

**Files:**
- Create:
  - `backend/budget_alerts.py`;
  - `backend/sql/budget_alerts.py`;
  - migration `backend/alembic/versions/20261213_<12hex>_budget_alerts.py`, with `down_revision = 'f2b8d4a6c1e3'`.
- Modify:
  - `backend/sql/tables.py`: table `budget_alerts`;
  - `backend/notification_service.py`: split the sending out of `check_budget_notifications`;
  - `backend/budget_routes.py`: the update route clears the reset rows.
- Test: `e2e/test_budget_figures.py`, section `section_alerts`.

**Interfaces:**
- **Table `budget_alerts`:**
  - `budget_id` Text, FK `budgets.id` with `ondelete CASCADE`;
  - `line` Text NOT NULL;
  - `level` SmallInteger, with CHECK `level IN (80,100)`;
  - `sent_at` TS NOT NULL default now();
  - PK `(budget_id, line, level)`.
- `sql/budget_alerts.py`:
  - `async def claim(budget_id: str, line: str, level: int) -> bool`: `INSERT ... ON CONFLICT DO NOTHING RETURNING`. True only when this call inserted the row.
  - `async def clear(budget_id: str, lines: Sequence[str]) -> None`.
- `notification_service.py`: `async def send_budget_alert(book_id: str, budget: dict, level: int, category_name: Optional[str]) -> None` sends `budget_threshold` for 80 and `budget_exceeded` for 100, with today's keys, texts, subject, `goal_name` and currency. `check_budget_notifications` is deleted once Task 3 removes its last caller; until then it stays.
- `budget_alerts.py`:
  - `async def check_book(book_id: str, currency: Optional[str] = None) -> int`: reads the book's budgets running today (through Task 1's read layer). For each line and for the whole budget it applies the alert rule (Global Constraints) and returns the number of notices sent. The line label is `allocation_label(line)`, as today.
  - `async def reset_for_edit(budget_id: str, old_lines: Sequence[dict], new_lines: Sequence[dict], old_total: float, new_total: float) -> None`: lines are matched by `category_id`. It clears changed-limit and removed lines, plus `''` when the total changed.
- **Migration:** creates the table, then seeds it from the stored figures, which still exist here.
  - For each line with stored `percentage_used ≥ 80`, insert `(budget, category_id, 80)`; at ≥ 100 also insert 100.
  - Do the same for the budget's stored `percentage_used` with `line ''`.
  - Duplicate `category_id` lines in one budget share one key: use `ON CONFLICT DO NOTHING`.
  - Downgrade drops the table.

- [ ] **Step 1: Write the failing checks (`section_alerts`).**
  - A running budget with a line of K100. After an entry of K85, `check_book` returns 1, and exactly one `budget_threshold` notice exists for that budget and line.
  - A second `check_book` sends 0.
  - Delete the entry, add K82, check: 0 sent (once only).
  - Add K20 (total 102): one `budget_exceeded`, and no new threshold notice.
  - A new line that jumps straight from 0 to 150: only `budget_exceeded`. After it drops to 85, a check sends nothing.
  - **Concurrency (Review Focus 3):** run `check_book` twice concurrently with `asyncio.gather` on a fresh budget at 85%. Exactly one notice.
  - **Reset:** PUT the line's `allocated_amount` from 100 to 200 at spend 85 (42.5%); add K80 (82.5%); check: a new threshold notice. Then PUT only the name: nothing is cleared. Then a PUT that removes the line: its rows are gone.
  - A finished budget at 90% and an upcoming budget: `check_book` sends nothing.
  - A K0 line with spend sends nothing (Review Focus 4).
  - **Migration seed (Review Focus 5):** downgrade to `f2b8d4a6c1e3`. Insert a budget whose stored line `percentage_used` is 85 and total 90, plus an `85%` notification. Upgrade. Assert rows `(line,80)` and `('',80)` exist. Add an entry, `check_book`: 0 sent. Then downgrade, upgrade and downgrade again to show the round trip.
  - Hold the stub's jobs during these checks.
- [ ] **Step 2: Run** the section. Expected: it FAILs, because the module and the table don't exist.
- [ ] **Step 3: Implement** the table, the migration, `sql/budget_alerts.py`, `budget_alerts.py`, `send_budget_alert`, and the `reset_for_edit` call in the update route (before it writes the new lines).
- [ ] **Step 4: Run** `section_alerts`, `section_read_figures`, `test_budget_categories.py` and `test_family.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): budget alerts are recorded and sent once`.

### Task 3: Retire the recount

**Files:**
- Modify (inventory in code map §2-§5):
  - `backend/budget_service.py`: delete `update_budget_spent_amounts`, `refresh_budget_state_if_stale`, `update_relevant_budgets`, `update_budgets_in_range`, `update_all_book_budgets`, the recount's started/auto-create triggers, `get_running_budgets(recompute=)`, and the stored-status reads in `budget_rollovers_for_book` and `auto_create_next_budget`;
  - `backend/budget_routes.py`: create, update, refresh and the list/get refresh calls;
  - `backend/transaction_routes.py`: create, edit, delete and batch;
  - `backend/recurring_transaction_service.py`;
  - `backend/accounts/service.py` (set-balance);
  - `backend/moves.py`: drop `_refresh`'s budget call, because move legs are never spending;
  - `backend/ai_chatbot.py`;
  - `backend/insights_service.py`;
  - `backend/notification_service.py`: `budget_now_active_for_book`;
  - `backend/sql/budgets.py`: `now_active_candidates` filters on dates only.
- Test: `e2e/test_budget_figures.py`, section `section_no_recount`. Update the e2e checks listed in code map §9 that depended on the recount.

**Interfaces:**
- **Consumes:** Task 1's read layer (with `tz=`) and Task 2's `budget_alerts.check_book` and `reset_for_edit`.
- **Each former recount caller now calls `budget_alerts.check_book(book_id, currency)`,** as a background task where the old call was one:
  - transaction create, edit (once, with the new currency, plus the old currency if it differs), delete and batch;
  - recurring repeats;
  - set-balance;
  - budget create and update.
- `POST /api/budgets/{id}/refresh` keeps its response `{"message": "Budget refreshed successfully"}` and runs `check_book` synchronously.
- `get_running_budgets(book_id, currency=None)` loses `recompute`.
- `budget_now_active_for_book` uses each document's derived status, read with the job's `tz`. It sends the notice for running budgets not yet announced, and finally calls `budget_alerts.check_book(book_id)`, which is the daily safety net.
- `budget_rollovers_for_book` reads candidates with the job's `tz`. By dates they are completed, so the stored-status recount step goes. `auto_create_next_budget` stops calling a recount on the new child.
- Started notices and auto-create are no longer triggered by reads or entry writes.

- [ ] **Step 1: Write the failing checks (`section_no_recount`).**
  - grep-style: `budget_service` has no attribute `update_budget_spent_amounts`, `update_relevant_budgets`, `update_budgets_in_range`, `update_all_book_budgets` or `refresh_budget_state_if_stale`.
  - Through the API, an entry create, edit or delete that crosses 80% produces exactly one `budget_threshold` notice within the existing `wait_for` timeout.
  - A recurring repeat that crosses 80% (run the `recurring_transactions` job for the book) produces one notice.
  - A move between own accounts produces no notice and changes no figure.
  - **Reading doesn't trigger:** an upcoming budget that starts today, read by GET after its start, sends no `budget_now_active` notice until `ns.budget_now_active_for_book` runs. Then exactly one is sent.
  - A finished auto-create budget is not rolled over by a GET; it is rolled over by `budget_rollovers_for_book`.
  - `POST /refresh` returns 200 and the message, and fires a pending alert.
- [ ] **Step 2: Run** the section. Expected: it FAILs.
- [ ] **Step 3: Implement.**
  - Rewrite the e2e checks that relied on the recount:
    - `plans_entry_checks.py:360-392`: wait on the API figure instead of the stored `total_spent`;
    - `plans_custom_insight_checks.py:1244-1285`: the `recompute()` stamp check goes, and a report must not go stale when an entry is added;
    - `test_calendar_dates.py:1316-1319`: read the derived status through the API or `budgets_db.get_budget`;
    - `test_budget_categories.py:266-312`: the "PUT keeps each line's stored spent" check becomes "PUT returns the line's computed spent";
    - `test_round3.py:36-52`: renaming an over-budget budget no longer re-sends alerts; flip the `rec` to a PASS check;
    - `test_api.py:384-441`: the `bug()` lines that recorded stale figures ("tx moved into next month NOT counted", "status stays 'exceeded'") become PASS checks of the fixed behaviour.
  - Delete `check_budget_notifications`.
- [ ] **Step 4: Run** `test_budget_figures.py`, `test_budget_categories.py`, `test_api.py`, `test_family.py`, `test_calendar_dates.py`, `test_round3.py`, `test_jobs.py`, `test_regressions_all.py`, `test_user_admin.py`, `test_backend_r4.py`, `test_ai_correctness.py` and `test_tunables.py`, plus the plans suites that include `plans_entry_checks` and `plans_custom_insight_checks`. Expected: PASS apart from the known flakes.
- [ ] **Step 5: Commit** `refactor(server): no budget recount; entry writes check alerts, jobs start and roll budgets`.

### Task 4: Drop the stored figures

**Files:**
- Create: migration `backend/alembic/versions/20261213_<12hex>_budget_figures_drop.py`, with `down_revision` = Task 2's revision.
- Modify:
  - `backend/sql/tables.py`: drop the columns, `ck_budgets_status` and `ck_budgets_totals_finite`. Re-create `ck_budget_allocations_amounts_finite` as `allocated_amount >= 0 AND allocated_amount < 1e16`.
  - `backend/sql/docs.py`: `_BUDGET_MONEY`, `budget_row` and `allocation_rows` neither write nor require the derived keys. `budget_row` must ignore them if a caller passes them.
  - `backend/sql/budgets.py`: `_select_allocations` selects only the kept columns.
  - `budget_routes.py` and `budget_service.py`: stop building the derived keys on create, update and auto-create docs.
  - `e2e/pgcompat.py:359-410` and every e2e raw INSERT of `status` (code map §9 list).
- Test: `e2e/test_budget_figures.py`, section `section_migration_drop`.

**Interfaces:**
- **Migration upgrade:**
  1. Compute every budget's figures with raw SQL that matches the Global Constraints rule.
  2. Compare them with the stored columns and `print` a list of differences (budget id, field, stored, computed). Do not fail on differences.
  3. Drop the columns and constraints, and re-create the allocated-only check.
- **Downgrade:** re-add the columns and fill them from the same computed figures. Status comes from the dates using `CURRENT_DATE` (dev-only, as the spec says). Then re-add `ck_budgets_status` and `ck_budgets_totals_finite`, and the three-column allocation check.

- [ ] **Step 1: Write the failing checks (`section_migration_drop`).** After upgrade, `information_schema.columns` has none of the eight columns. The budget API response has every `BudgetResponse` key with the same values as before the upgrade. Measure before with a budget whose stored figures are fresh. A budget whose stored `total_spent` was made stale on purpose appears in the migration's printed difference list. Downgrade, then upgrade, round-trips with the same API figures.
- [ ] **Step 2: Run** it. Expected: it FAILs, because the columns still exist.
- [ ] **Step 3: Implement** the migration and the table, docs and route changes. Port every e2e fixture that raw-INSERTs `status` or derived allocation columns, and the `pgcompat` shim.
- [ ] **Step 4: Run** the full suite on a fresh database (`restart_stub.ps1 -Fresh`, then `run_backend_suite.py`). Expected: PASS apart from the known flakes. Also run Flutter `C:\flutter\bin\flutter.bat test` from `frontend`. Expected: the app is untouched and all tests pass.
- [ ] **Step 5: Commit** `feat(server): drop stored budget figures`.

## Deviations from the spec (recorded)

- **Two migrations instead of one.** The alert seed must read the stored percentages before they are dropped, and splitting keeps Tasks 2 and 4 independently testable. Deploy runs both.
- **The reset on date, period or currency edits is not built,** because the API can't change them (`BudgetUpdate`).
- **Moves no longer trigger a budget check,** because legs are never spending.
- **The daily safety-net alert check runs inside `budget_now_active_for_book`.** This needs no new job id, so `test_tunables`' job list is unchanged.
