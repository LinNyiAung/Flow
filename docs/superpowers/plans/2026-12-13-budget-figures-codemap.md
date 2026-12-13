# Budget figures worked out on read - code map

Spec: `docs/superpowers/specs/2026-12-13-budget-figures-design.md`. All paths are under `backend/` unless noted. Line numbers are
as of branch `budget-figures` (HEAD b8ffa32). Initial-schema migrations are not listed.

## 1. Reads of the stored derived columns / keys

### 1a. Data layer (where the stored values enter and leave documents)
| Where | What it does today |
|---|---|
| `sql/docs.py:111` | `_BUDGET_MONEY = (total_budget, total_spent, remaining_budget)`: `budget_row` rounds these to money on write. |
| `sql/docs.py:114-133` `budget_doc` | `row_to_doc(row)` copies EVERY `budgets` column into the doc (so `total_spent`, `remaining_budget`, `percentage_used`, `status`, `is_active` appear only because they are columns). Each line dict gets `spent_amount`, `percentage_used`, `is_exceeded` from the allocation row (lines 127-129). |
| `sql/docs.py:136-146` `budget_row` | Doc -> row; line 144-145 special-cases `percentage_used` (Decimal, 2 places). |
| `sql/docs.py:149-164` `allocation_rows` | Writes `spent_amount`, `percentage_used`, `is_exceeded` from the line dict (defaults 0/0/False) (lines 160-162). Used by `insert_budget`, `update_budget`, and `e2e/pgcompat.py`. |
| `sql/budgets.py:28-39` `_select_allocations` | `columns = list(a.c)`: selects every allocation column, derived ones included. |
| `sql/budgets.py:48-55` `_docs` | Attaches allocations to budget rows with ONE query for all rows; the single place all reads funnel through (design hook). |
| `sql/budgets.py:63-155` | `get_budget`, `list_budgets`, `budgets_overlapping`, `rollover_candidates`, `ending_soon_candidates` all `select(b)` + `_list`. `now_active_candidates` (158-164) is the only query that FILTERS on a derived column: `b.c.status.in_(RUNNING_OR_UPCOMING)` at line 162 (`RUNNING_OR_UPCOMING` defined line 18). |
| `sql/budgets.py:96-102` `created_since` | Docstring only: says every recompute moves `updated_at` (becomes stale). |

### 1b. API layer
| Where | What |
|---|---|
| `budget_routes.py:50,56` | `_CATEGORY_NUMBER_FIELDS = (allocated_amount, spent_amount, percentage_used)`, run through `finite_or`. |
| `budget_routes.py:73-78` `_budget_response` | Reads `b["total_spent"]`, `["remaining_budget"]`, `["percentage_used"]`, `["status"]`, `["is_active"]` (strict `[]` access: KeyError if the doc lacks them). |
| `budget_routes.py:100-117` `_summarize` | Calls `derive_budget_state(b, tz, now)["status"]`, which itself reads stored `total_spent` and line `is_exceeded`; sums `b["total_spent"]` (107) for current budgets. Used by `/summary` (335) and `/summary/all-currencies` (354, 362). |
| `budget_routes.py:310` | `get_budgets` `active_only` filters on `b.get("is_active")` after `refresh_budget_state_if_stale`. |
| `budget_routes.py:476` | Update route reads stored `budget["total_spent"]` to write `remaining_budget`. |
| `budget_routes.py:450-465` | Update route copies old lines' stored `spent_amount`/`percentage_used`/`is_exceeded` (see section 4). |

### 1c. Service layer (`budget_service.py`)
| Line | What |
|---|---|
| 780-791 `calculate_budget_status` | Reads `budget["total_spent"]` (781) and each line `is_exceeded` (788) unless `total_spent=` override passed. |
| 827-830 `refresh_budget_state_if_stale` | Reads stored `total_spent`/`remaining_budget`/`percentage_used` finiteness, `status`, `is_active` to decide staleness. |
| 857 `is_budget_running` | `budget.get("status") in RUNNING_BUDGET_STATUSES` (stored status). |
| 932-936 | `update_budget_spent_amounts` reads stored `percentage_used` (budget and lines) as the "old" values for alert crossing. |
| 1050 | Reads stored `budget.get("status") == "upcoming"` to decide the now-active notice. |
| 1153, 1159 | `budget_rollovers_for_book` reads stored `status != completed or is_active`, then `status != completed`. |
| 1226 | `auto_create_next_budget` returns None unless `budget["status"] == completed` (stored). |
| 1437 | `_ai_category_budgets`: `category_spending[label] = cat_budget.get("spent_amount", 0)` (parent line spend, fed to the AI prompt). |
| 1463-1473 | Rollover AI prompt reads `parent_budget["total_spent"]` and `["percentage_used"]`. (See surprises: confirm these are the parent's.) |
| 1559 | `bound = max(allocated_amount, spent_amount)` of each parent line (clamps AI amounts). |
| 1594 | `_generate_adjusted_budgets` reads parent line `spent_amount` for utilization. |
| 422-469 (`total_spent`, `monthly_average`, `total_expenses`) | UNRELATED: spending-analysis dicts built from transactions, not budgets. |

### 1d. AI / insights / notifications
| Where | What |
|---|---|
| `ai_chatbot.py:280` `_budget_line` | `budget.get("total_spent")`; percentage recomputed locally. |
| `ai_chatbot.py:678-704` | Overview doc per running budget: `total_spent`, `remaining_budget`, `percentage_used`; per line `spent_amount`, `percentage_used`, `is_exceeded`. |
| `ai_chatbot.py:906-945` | Per-budget detail doc: `total_spent`, `remaining_budget`, `percentage_used`, line `spent_amount`, `percentage_used`, `is_exceeded`. |
| `ai_chatbot.py:1547` | Summary sums `budget['total_spent']` (budgets come from `get_user_budgets`, line 358-371). |
| `ai_chatbot.py:535` | UNRELATED: family breakdown `breakdown['total_spent']`. |
| `insights_service.py:722-730` (weekly/custom, `goals_budgets_context`) | `percentage_used`, `total_spent`, line `spent_amount`, `percentage_used`. Budgets come from `report_budgets` (662) = `budgets_overlapping`: includes FINISHED budgets. |
| `insights_service.py:1483-1491` (monthly) | Same keys, same source. |
| `custom_insights_service.py:283,406` | `goals_budgets_context(goals, _latest_budgets(budgets))`, budgets = `budgets_overlapping`; no direct key reads. |
| `insights_service.py:275` | `get_running_budgets(book_id)` only for `len(...) > 0` (needs status). |
| `notification_service.py:830,833` | `budget_now_active_for_book` reads stored `budget.get("status")` (`upcoming`, then `active`/`exceeded`). |
| `notification_service.py:786-788` | Docstring says status is not used for ending-soon; code (792-813) uses only dates. No stored-derived read. |

### 1e. Same-named but unrelated keys (do not touch)
- `families/breakdown.py:13,75,94`, `families/spending.py:150`: `total_spent` and member `status` (family breakdown).
- `insights_service.py:703`, goals `status`; `admin_routes.py:1539` feedback `status`; `app_version_*` and `sql/app_versions.py` `is_active`; `sql/tables.py:779,786` app_versions `is_active`.
- `budget_models.py:121,171` summaries' `total_spent` are API fields built by `_summarize` (they stay).
- `families/`, `admin_routes.py`, `local_jobs.py`: no budget-figure reads. Admin only calls `budgets_db.count_budgets` (744, 1097).

### 1f. e2e reads of stored columns (see section 9 for context)
`e2e/test_budget_categories.py:92-93,310,321` (SELECT `spent_amount`, `percentage_used`, `is_exceeded` from `budget_allocations`), `e2e/test_category_ids.py:108-133,823,996` (SELECT `spent_amount`), `e2e/plans_entry_checks.py:386` (polls `db.budgets` `total_spent`), `e2e/test_calendar_dates.py:1316-1319` (reads stored `status` after recompute), `e2e/test_round3.py:55` (`db.budgets.find_one(...)["status"]`), API-level reads of `total_spent`/`status` in `test_api.py`, `test_family.py`, `test_category_ids.py`.

## 2. Writes of the derived columns

| Where | What |
|---|---|
| `budget_service.py:1005-1014` | THE recount write: `update_budget(... category_budgets (lines with spent/pct/exceeded), total_budget, total_spent, remaining_budget, percentage_used, status, is_active, updated_at)` with optimistic lock `expected_updated_at`. |
| `budget_service.py:842` | `refresh_budget_state_if_stale` fallback: `update_budget(id, derived)` writes `status`/`is_active` alone. |
| `budget_service.py:979-981` | In-memory line writes of `spent_amount`, `percentage_used`, `is_exceeded` before the save. |
| `budget_routes.py:233-244` | `create_budget` doc: lines with spent/pct/exceeded zeroed, `total_spent 0`, `remaining_budget = total_budget`, `percentage_used 0`, `status`, `is_active`. |
| `budget_routes.py:459-465, 476-478` | `update_budget`: copies old line figures onto new lines; writes `remaining_budget = new_total - stored total_spent`. |
| `budget_service.py:1291` | `auto_create_next_budget` zeroes copied line spend (`spent_amount`, `percentage_used`, `is_exceeded`). |
| `budget_service.py:1321-1326` | Auto-created budget doc: `total_spent 0`, `remaining_budget`, `percentage_used 0`, `status`, `is_active`. |
| `budget_service.py:693-695, 727-729, 1585` | `CategoryBudget(... spent_amount=0, percentage_used=0, is_exceeded=False)` constructions (AI-suggestion lines and `_fresh_line`): these are API/model defaults, not stored writes by themselves, but they travel into `allocation_rows`. |
| `sql/budgets.py:168-176` `insert_budget`, `179-199` `update_budget` | Pass docs through `budget_row`/`allocation_rows`; `update_budget` with `category_budgets` DELETEs then re-INSERTs all allocation rows (so allocation row identity is (budget_id, position)). |
| `sql/docs.py:144-145,160-162` | Row coercion of the derived columns. |
| `sql/tables.py:314-318, 349-351` | Column definitions (section 11). |
| `e2e/pgcompat.py:368-371` | Test shim INSERT into `budget_allocations` incl. the three derived columns. |

## 3. Callers and triggers

| Function (def) | Callers | Trigger |
|---|---|---|
| `update_budget_spent_amounts` (`budget_service.py:893`; params `book_id, budget_id, budget_doc=None, trigger_auto_create=True, tz=None`) | `budget_routes.py:258` (create), `:493` (update, no tz), `:572` (POST refresh); `budget_service.py:833` (via refresh_if_stale), `:882` (get_running_budgets recompute), `:1155` (rollover job, `trigger_auto_create=False`), `:1188` (update_relevant), `:1199` (in_range), `:1343` (new auto-created budget, tz given), `:1625` (update_all_book_budgets). e2e: `plans_custom_insight_checks.py:1270`, `test_calendar_dates.py:1316`, monkeypatched `test_budget_categories.py:288-303`. | Budget create/update/refresh route; entry writes; GETs; chatbot; daily rollover. |
| `refresh_budget_state_if_stale` (`:813`; `budget, tz=None`) | `budget_routes.py:307` (GET list, every budget), `:398` (GET one), `budget_service.py:885` (get_running_budgets, `recompute=False`), `notification_service.py:832` (now-active job). | Every budget GET, insights pre-check, the 09:00 `budget_now_active` job. |
| `update_relevant_budgets` (`:1181`; `book_id, transaction_date, transaction_currency`: budgets overlapping that one day in that currency) | `transaction_routes.py:806` (create), `:1127` (edit, called for BOTH old and new (date, currency) pair), `:1171` (delete); `accounts/service.py:210` (set-balance correction entry); `moves.py:128` via `_refresh` (called at 201 own-account move, 240 undo move; legs of own moves AND family payments; these legs are `move_id` rows, never spending). All via `background_tasks.add_task`. | Entry create/edit/delete, set-balance, moves. |
| `update_budgets_in_range` (`:1191`; `book_id, start, end, currency`) | `recurring_transaction_service.py:388` inside `_refresh_book_after_recurring` (379), called at `:412` from the recurring job. | `recurring_transactions` daily job, 06:00 book clock (per currency, min..max of created dates). |
| `update_all_book_budgets` (`:1619`; `book_id`: every budget of the book, all currencies, past ones included) | `transaction_routes.py:1474` (batch entries endpoint; background task). | Batch create. |
| `get_running_budgets` (`:860`; `book_id, currency=None, recompute=False`) | `ai_chatbot.py:366` (`recompute=True`, every chat via `get_user_budgets`), `insights_service.py:275` (default; only a "has running budget" check before an insight). | Chat turn; insight scheduling. |
| `check_budget_notifications` (`notification_service.py:757`; `book_id, budget_id, old_percentage, new_percentage, budget_name, category_name=None`) | Only `budget_service.py:1025` (each line whose pct changed) and `:1036` (total, `category_name=None`), inside `update_budget_spent_amounts` after a successful optimistic write. | Whatever calls a recount. |
| `notify_budget_now_active_once` (`:839`; `budget`) | `budget_service.py:1054` (recount saw upcoming -> active and `not started_notified`), `notification_service.py:834` (job). Dedupe: `claim_flag(started_notified)` then an `exists` check for `budget_now_active`/`budget_started`. | Recount of an upcoming budget (any GET/entry write after midnight) or the 09:00 job. |
| Also: `auto_create_next_budget` (`:1219`) | `budget_service.py:1067` (background task from the recount when COMPLETED and `auto_create_enabled`, if `trigger_auto_create`), `:1162` (rollover job). | Any recount of a finished auto-create budget; 00:30 job. |
| Also: `notify_budget_started` (`notification_service.py:866`) | `budget_routes.py:261` (create of a running budget). | Create route. |

Not callers: `families/` and `admin_routes.py` never recompute budgets. Family payments (`moves.py:256-335`) refresh budgets only through `_refresh` for their legs; the wallet-side spending entry goes through the normal create/edit/delete routes.

## 4. Create and update routes (`budget_routes.py`)

**Create** (`POST /api/budgets`, 186-286): `_category_lines` (88-97) turns request lines into stored dicts with ids/names (`pick_category`, `line_fields`). Dates: `end_date` None -> `BudgetAnalyzer.calculate_period_dates`. `tz = book_zone(book.id)`; `is_active`/initial status from `is_budget_active` / `calculate_budget_status(total_spent=0.0)`. Lines get spent/pct/exceeded zeroed (233-235). `total_budget` is the request's own value (238). Row inserted with `started_notified = is_active` (251), then `update_budget_spent_amounts(...)` (258) fills real figures and runs alerts, then `notify_budget_started` if running (261), then `mark_ai_data_stale`, then re-reads the doc.

**Update** (`PUT /api/budgets/{id}`, 411-513): `BudgetUpdate` (`budget_models.py:80-90`) only has `name`, `category_budgets`, `total_budget`, `description`, `auto_create_enabled`, `auto_create_with_ai`. There is NO date, period or currency field: they cannot change after creation ("currency cannot be changed after creation", line 90).
- Lines: when `category_budgets` is sent, `previous = {allocation_key(c): c}` from the stored lines (450-454). Each new line (matched by `category_id`) copies the old line's `spent_amount`, `percentage_used`, `is_exceeded`; a new line gets 0 (456-466). The whole list replaces the allocation rows (`update_budget` deletes all rows for the budget and re-inserts with positions, `sql/budgets.py:194-198`). The "preserve" exists only so the next recount compares new vs real old pct and does not re-alert on a rename.
- `total_budget`: if request omits it but sends lines, `calculate_total_budget_excluding_subcategories(lines)` (469-470; `budget_service.py:1202`: all main lines + sub lines whose main has no line). If sent, stored as-is (472-473). Then `remaining_budget = new_total - stored total_spent` (475-478); `percentage_used` deliberately not rewritten.
- Then `update_budget(...)` (490), `update_budget_spent_amounts` (493), `mark_ai_data_stale`, re-read.
- Changing allocation / total today: the recount compares fresh pct vs stored pct. A lowered limit that crosses fires once; raising/keeping does not re-fire; there is no reset (a rise then drop later fires again).
- `GET` list (289-319) calls `refresh_budget_state_if_stale` per budget (307); `GET one` (383-408) at 398; `DELETE` (516) just deletes (allocations cascade, parent's `rolled_over_to` SET NULL); `POST /{id}/refresh` (556-583) calls `update_budget_spent_amounts` and returns `{"message": "Budget refreshed successfully"}` (NOT the budget). The Flutter app calls it from `budget_detail_screen.dart:45-47` via `api_service.dart:2636`, checks only status 200.

## 5. Daily local jobs touching budgets (`local_jobs.py`)

| Id | Time (subject clock) | Subject | Function |
|---|---|---|---|
| `budget_rollovers` (line 91) | 00:30 fixed | book (personal person's / family owner's clock) | `bs.budget_rollovers_for_book` (`budget_service.py:1111`) |
| `recurring_transactions` (92) | 06:00 fixed | book | `rts.recurring_for_book` -> `update_budgets_in_range` (rts:412) |
| `budget_ending_reminders` (86) | `reminders_time` (09:00) | person | `ns.budget_ending_reminders_for_person` (`notification_service.py:780`) |
| `budget_now_active` (90) | `reminders_time` (09:00) | book | `ns.budget_now_active_for_book` (`:818`) |
`DAILY_JOBS` = all except insights (101); jobs run in local-time order so rollover precedes the announcement (136-137). Tests: `test_tunables.py:749-752` asserts these times/ids.

Bodies, focused on stored status/is_active:
- `budget_rollovers_for_book(book_id, today, tz)` (1111-1178): `rollover_candidates(book, today)` (auto-create, `end_date < today`, `rolled_over_to IS NULL`, ordered). Per candidate: `_find_child_budget`; if child exists -> `_mark_rolled_over`. Else for each: if stored `status != completed or is_active` (1153) it runs `update_budget_spent_amounts(..., trigger_auto_create=False)` and re-reads (1158) to make the stored status real; then `status != completed or not auto_create_enabled` -> skip (1159); else `auto_create_next_budget(budget)` (1162), which itself early-returns unless stored `status == completed` (1226). Dependency: stored status, which the recount used to fix. By dates alone a candidate (end_date < today) is always completed.
- `auto_create_next_budget` (1219-1363): reads parent `status`, `period`, `currency`, `category_budgets` (incl. `spent_amount` via AI paths, 1437/1559/1594), builds the next window, dedupe via `find_existing_next`, claims `auto_create_claimed_at`, builds child doc with `total_spent 0`, `remaining_budget`, `percentage_used 0`, `status`, `is_active`, `started_notified = is_active` (1312-1336), `insert_budget`, `_mark_rolled_over`, then `update_budget_spent_amounts(new)` (1343) (existing entries in the new period; may fire alerts), `notify_budget_auto_created`.
- `budget_now_active_for_book(book_id, today, tz)` (818-836): `lookback_start = today - BUDGET_NOW_ACTIVE_LOOKBACK_DAYS (2, line 24)`; `now_active_candidates(...)`; if stored `status == upcoming` it calls `refresh_budget_state_if_stale` (which recounts and may itself send the notice); then if stored `status in (active, exceeded)` calls `notify_budget_now_active_once`. Depends on stored status twice (and on the `status IN RUNNING_OR_UPCOMING` SQL filter).
- `now_active_candidates(book_id, lookback_start, today)` (`sql/budgets.py:158-164`): `book_id`, `status IN ('upcoming','active','exceeded')`, `started_notified = false`, `lookback_start <= start_date <= today`, `end_date >= today`, ordered. The status filter is redundant with the dates, except for a stale `completed` that dates say is running.
- `budget_ending_reminders_for_person(person_id, today, tz)` (780-815): books = `_books_of_person`; `ending_soon_candidates(books, today, today-1, today+days+1)` (`sql/budgets.py:145-155`: `start_date <= today`, end in window, NO status filter); then dates on the person's own calendar, `is_budget_ending_soon`, `notifications_db.exists(..., budget_id)` dedupe. Reads no stored derived column (only `name`, `currency`, `end_date`).

## 6. Status logic and the book zone

- `calculate_budget_status(budget, current_date, tz, total_budget=None, total_spent=None)` (`budget_service.py:751-791`): `today = local_today(tz, current_date)`; `today < start` -> UPCOMING; `today > end` -> COMPLETED; then `round(total_spent,2) > round(total_budget,2)` -> EXCEEDED; then any line with `is_exceeded` (stored key) -> EXCEEDED; else ACTIVE. `total_budget`/`total_spent` default to the doc's `total_budget`/stored `total_spent`.
- `is_budget_active(budget, current_date, tz)` (794-800): `start <= local_today(tz) <= end` (dates only).
- `derive_budget_state(budget, tz, current_date=None)` (803-810): `{"status", "is_active"}` from the two above, using stored `total_spent` and line `is_exceeded`. Callers: `budget_routes.py:103`, `budget_service.py:823`.
- `RUNNING_BUDGET_STATUSES = (active, exceeded)` (851); `is_budget_running(budget, tz, current_date)` (854-857): stored `status in RUNNING...` AND `is_budget_active`. Only used at 888.
- `RUNNING_OR_UPCOMING = ("upcoming","active","exceeded")` (`sql/budgets.py:18`).
- Zone: `user_zones.book_zone(book_id)` (`user_zones.py:61-69`): personal book -> the person's saved zone (`person_zone`); family book -> `families_db.owner_timezone(family_id)`; missing book -> default zone. Family budgets therefore use the OWNER's clock in: `get_budgets`/`get_budget`/summaries (`budget_routes.py:306,335,352`), `create_budget` (216), recount (`:911`, `:1185`, `:1197`, `:1621`), `auto_create_next_budget` (1239), `get_running_budgets` (874), the two book jobs (the `tz` arg), `refresh_budget_state_if_stale` default (822). The ending-soon reminder deliberately uses each person's own `today` and ignores the stored status (so a member behind the owner still gets "ends today").
- Today's date helper: `tz_utils.local_today(tz, now=None)` (`tz_utils.py:100`).

## 7. Current spend computation

`update_budget_spent_amounts` (`budget_service.py:938-1001`):
1. `transactions_db.category_totals(book_id, type_="outflow", currency=budget.currency, date_from/date_to=_window(start,end))` (941-944). `_window` (745-748) = `day_bounds(start, end)` = NAIVE wall-clock `[start 00:00:00, end 23:59:59.999999]` (`tz_utils.py:187`); entry dates are wall-clock timestamps.
2. `sql/transactions.py:299-316` `category_totals`: `SELECT currency, type, category_id, _main.id AS main_category_id, names..., SUM(amount) AS total, COUNT(*)` from `transactions JOIN sub(category) JOIN main(parent)` (`_FROM`, line 22; every entry's category is a sub, its main is the parent). Filtered by `book_id`, `type`, `currency`, date range, plus `.where(NOT_TRANSFER)` (line 43: `t.c.move_id.is_(None)`). Grouped by `(currency, type, category_id, main...)`. Total converted by `_f` to float.
3. Matching loop (946-968): `keys = {allocation_key(cat)}` = the lines' `category_id`s. For each group: skip non-finite totals (956); `matched = {k for k in (main_category_id, category_id) if k in keys}` (962). Each matched key (a main-only line keyed by the main's id catches every sub; a sub line keyed by the sub's id catches only that sub; both can match, e.g. Food main line AND Food>Groceries sub line each get the amount) adds the amount to `category_spent_map[key]`. `total_spent_accum += amount` ONCE if `matched` is non-empty (so an entry matching two lines counts once in total).
4. Per line (971-981): `spent = round(map[key], 2)`; `percentage_used = round(spent / allocated * 100, 2)` if `allocated > 0` else 0; `is_exceeded = spent > allocated` (note: with `allocated == 0` and any spend, `is_exceeded` is true but pct 0).
5. Total (988-993): `total_budget = budget.total_budget` or (legacy None) `calculate_total_budget_excluding_subcategories`; `total_spent = round(accum, 2)`; `remaining = total_budget - total_spent`; `percentage_used = round(total_spent / total_budget * 100, 2)` if `total_budget > 0` else 0.
6. Status from the FRESH totals via `calculate_budget_status(budget, now_utc, tz, total_budget=, total_spent=)` (998-1001): reads the lines' just-updated `is_exceeded`.
Currency scope: only the budget's currency; "inflow" and moves excluded. No account filter. A family bill (including one "paid from a member's account": that is a separate leg with `move_id`) counts only as the wallet entry.
Other spenders of `category_totals` are unaffected (insights, etc.).

## 8. API shapes (must not change)

`budget_models.py`:
- `CategoryBudget` (29-42): `main_category: str`, `sub_category: Optional[str]`, `allocated_amount: float`, `spent_amount: float=0`, `percentage_used: float=0`, `is_exceeded: bool=False`, `category_id`, `main_category_id`, `main_category_my`, `sub_category_my` (all Optional str). `CategoryBudgetIn(CategoryBudget)` (44-61): client input; `main_category` Optional, `allocated_amount: NonNegativeAmount`; still accepts the derived keys (ignored).
- `BudgetResponse` (92-112): `id, book_id, name, period, start_date, end_date, category_budgets: List[CategoryBudget], total_budget, total_spent, remaining_budget, percentage_used, status (BudgetStatus enum), description, is_active, created_at, updated_at, auto_create_enabled=False, auto_create_with_ai=False, parent_budget_id=None, currency`.
- `BudgetSummary` (114-123): `total_budgets, active_budgets, completed_budgets, exceeded_budgets, upcoming_budgets, total_allocated, total_spent, overall_remaining, currency`. `CurrencyBudgetSummary` (163-172) same without per-currency count of nothing extra; `MultiCurrencyBudgetSummary` (174-180): counts + `currency_summaries`.
- `BudgetCreate` (63-78), `BudgetUpdate` (80-90), `AIBudgetRequest` (125-144), `AIBudgetSuggestion` (146-160: lines are `CategoryBudget`, so spent keys appear zeroed).
Flutter `frontend/lib/models/budget.dart`:
- `CategoryBudget.fromJson` (41-52): `category_id`, `main_category_id`, `main_category`, `sub_category`, `main_category_my`, `sub_category_my`, `allocated_amount`, `spent_amount`, `percentage_used`, `is_exceeded` (non-null: `json['spent_amount'].toDouble()`, `json['is_exceeded']`); `toJson` (71-79) sends `spent_amount`, `percentage_used`, `is_exceeded` back.
- `Budget.fromJson` (171-194): `id, book_id, name, period, start_date, end_date, category_budgets, total_budget, total_spent, remaining_budget, percentage_used, status (enum by name; throws on unknown), description, is_active, created_at, updated_at, auto_create_enabled, auto_create_with_ai, parent_budget_id, currency`. Hard `.toDouble()` and `firstWhere` on `status`, so every key must be present and non-null.
- `BudgetSummary.fromJson` (265-275), `CurrencyBudgetSummary.fromJson` (356-366), `MultiCurrencyBudgetSummary.fromJson` (404-411), `AIBudgetSuggestion.fromJson` (312-327): same keys as the models. Conclusion: the API shape must stay exactly as is.

## 9. e2e that exercise budgets (run by `e2e/run_backend_suite.py:17-20`; most are numbered suites)

Stored columns asserted or written directly:
- `test_budget_categories.py`: `section_migration` (107, reads `_stored_lines` 88 and `_allocs` 97 incl. `spent_amount`/`percentage_used`/`is_exceeded`; raw `INSERT INTO budgets ... status` 128 and `budget_allocations` 131), `section_api` (190) incl. `_put_keeps_each_lines_spent` (266: `UPDATE budget_allocations SET spent_amount, percentage_used, is_exceeded` at 279; monkeypatches `br.update_budget_spent_amounts` at 288-303; asserts the PUT keeps those stored values, 310-312; this check is about the preserve rule and disappears/changes), `section_parity` (325: total_spent 70 via API at 370; "sub alert text" at 389-396 calls `POST /refresh` then expects one `budget_exceeded` notification with an exact message), `_ai_answer_split` (407), `_rollover_context_labels` (447, passes parent docs with `spent_amount`/`total_spent` 455-461), `_rollover_keeps_sub` (507, parent lines with spent 513-516, `UPDATE budgets SET ... status = 'completed'` 538).
- `test_category_ids.py`: reads `spent_amount` of `budget_allocations` (108-133), raw INSERT with `spent_amount` (185-190, 931), API figures (888-903), `UPDATE budgets ... status = 'completed'` (1059).
- `test_calendar_dates.py`: raw `INSERT INTO budgets (... status)` (182, 232, 334 expects a CHECK violation, so tests dates only); `_finished_budget` docs with derived keys (998-1003, 1307-1310); `UPDATE budgets SET status='active', is_active=true` (1239); `budget_service.update_budget_spent_amounts` then reads stored `status` (1316-1319) in a section that checks the stored status follows the book owner's zone (Pacific/Kiritimati). Rollover job ticks (1107-1296, `_runs(ticks, "budget_rollovers")`).
- `plans_entry_checks.py:360-392` (T6 auto-create paid-only: probe-budget trick waits until the server's `update_all_book_budgets` bumped the probe's stored `total_spent >= 20`; docs inserted via `db.budgets.insert_one` with stored status/derived keys); `plans_custom_insight_checks.py:1244-1285` (raw budget INSERT with `status`, `recompute()` returns True if `update_budget_spent_amounts` moved `updated_at`: asserts a recompute does not make a report stale; 605 builds a budget doc with `percentage_used`/`total_spent` for context text).
- `test_user_admin.py:679-690, 775-835` (budget docs with derived keys; rollover + `ns.budget_now_active_for_book` in a family: member gets one `budget_now_active`); `test_backend_r4.py:33-42, 71-73` (rollover job; asserts a client-sent `spent_amount: 999` on a PUT is ignored); `test_jobs.py:63,146-153` (`budget_now_active` job, docs with derived keys); `test_regressions3.py:40-50`, `test_regressions_all.py:107-138` (now-active dedupe, docs with `status: "active"`); `test_tunables.py:617-619, 749-752`; `test_books.py:152,232,238,837,965-982` (raw INSERTs with `user_id`, a legacy shape; `test_books` is in `PRINT_ONLY`-style suites, see line 74 of the runner, not assertions), `test_ai_correctness.py:182-185, 393-406` (budget fixtures with derived keys for prompts), `test_ai_providers.py:4056,4115` (prompt-parsing, derived keys as input), `stubenv.py:274-277` (default budget fixture), `seed_rich.py:107`.
- Threshold alerts: `test_family.py:2400-2449` (family budget: started, Dad's 84% spend, `wait_for` one `budget_threshold` each for Mum (en) and Dad (my), push checks, preference off then a second threshold for Transportation, `budget_now_active` job at 2449), `test_round3.py:36-52` (renaming an over-budget budget "re-sends alerts" is recorded as a finding with `rec(...)`; then `db.budgets.update_one({...end_date})` and the `budget_ending_reminders` job + `["status"]` read at 55), `test_budget_categories.py:389-396`.
- Figure-after-write checks through the API (recount happens in the background, tests `sleep(1.5)`): `test_api.py:384-441` ("70 counted", create next-month budget then move a tx into it, "bug" markers for expected-wrong behaviours: "tx moved into next month NOT counted by next month's budget", "status stays 'exceeded' after deleting the overspend", summary total exclusion; these `bug()`/`rec()` lines record today's failures and flip meaning once figures are always fresh), `test_api.py:996`, `test_family.py:840,1244-1314,1439,1799-1807,1930` (family spending/budget figures; 1439 compares breakdown `total` with a budget's `total_spent`).
- `e2e/pgcompat.py:359-410`: Mongo-style test shim; `_insert_allocations` writes the three allocation columns, `_insert_budget` builds rows from docs via `sql.docs.budget_row`/`allocation_rows` (so every `db.budgets.insert_one` with derived keys passes through it), `:464` re-inserts allocations on update.
- Raw INSERTs that include `status` (NOT NULL, no default today): `test_budget_categories.py:128`, `test_calendar_dates.py:182,232,334`, `plans_custom_insight_checks.py:1244`, `test_books.py:152,232,837`, `test_category_ids.py:185`. They will all fail once `status` is dropped.
- No existing e2e covers: concurrent alert sends, `budget_alerts`, migration seed/round-trip.

## 10. Alembic

- Directory `backend/alembic/versions/`. Latest revision: `20261211_f2b8d4a6c1e3_accounts.py`, `revision = 'f2b8d4a6c1e3'`, `down_revision = 'e7c1a9d3b5f8'` (the only head). The new migration's `down_revision` = `'f2b8d4a6c1e3'`. File naming: `YYYYMMDD_<12hex>_<slug>.py`.
- Accounts migration pattern: docstring explaining data, revision header lines 18-20, typed `revision/down_revision/branch_labels/depends_on` (30-33); helper `_balances(conn, sql)` (52) returning `{(book_id, currency): Decimal}` from a raw SQL SELECT; "before" snapshot taken after the schema steps but before the data move (158-160); data steps; "after" snapshot from the new structure (189-192); `changed = {k: (before, after) ...}` and `raise RuntimeError(f"accounts: ... changed: {changed}")` if non-empty (193-196). Downgrade is the exact reverse (199-238). Uses `op.get_bind()`, `sa.text(...)`, `op.f(...)` names, `op.bulk_insert` with `sa.table(...)`; frozen constants rather than importing app code.
- Same style in `20261206_c3d9e1b7a5f2_category_ids.py:152,255-262` (compares `spent_amount` per line before/after; this earlier migration reads `budget_allocations.spent_amount`, which exists at its point in history, but its downgrade path through this one matters when re-adding the columns).
- Naming convention (`sql/tables.py:20-23`) gives `ck_<table>_<name>`, `fk_...`, so constraint names to drop are `ck_budgets_status`, `ck_budgets_totals_finite`, `ck_budget_allocations_amounts_finite` (see 11). Latest budget-table migration touching these: `20261115_d846defddc6e_books.py` (renamed index to `ix_budgets_book_window`).

## 11. Constraints and indexes on `budgets` / `budget_allocations` (`sql/tables.py`)

- Columns to drop: `budgets.total_spent` 314, `remaining_budget` 315, `percentage_used` 316 (Numeric(9,2)), `status` 317 (NOT NULL, no default), `is_active` 318; `budget_allocations.spent_amount` 349, `percentage_used` 350, `is_exceeded` 351.
- `CheckConstraint("status IN ('upcoming','active','completed','exceeded')", name="status")` line 329 (`ck_budgets_status`) mentions a derived column: drop with it.
- `CheckConstraint("total_spent < 1e16 AND remaining_budget > -1e16 AND remaining_budget < 1e16 AND percentage_used < 1e7", name="totals_finite")` lines 334-335 (`ck_budgets_totals_finite`): drop with the columns.
- `budget_allocations` `CheckConstraint("allocated_amount >= 0 AND allocated_amount < 1e16 AND spent_amount < 1e16 AND percentage_used < 1e7", name="amounts_finite")` 352 (`ck_budget_allocations_amounts_finite`): mixes the kept `allocated_amount` with derived columns; Postgres drops a check constraint automatically when a column it references is dropped (it does for single-table checks), but the `allocated_amount >= 0 AND < 1e16` guard would be lost, so it must be re-created (e.g. `allocated_amount >= 0 AND allocated_amount < 1e16`) in the new migration and in `tables.py`. (`budgets.total_non_negative_finite` 332 stays.)
- Indexes: `ix_budgets_book_window` (book_id, currency, start_date, end_date) 341, `ix_budgets_rollover_candidates` (end_date WHERE auto_create_enabled) 340, `ix_budgets_parent` 339, `uq_budgets_rollover_child` 337 (book_id, parent_budget_id, start_date; partial). None mention a derived column; all are date/book based and still serve `budgets_overlapping`/`rollover_candidates`/`find_child`. No index on `status` or `is_active`. `ix_budget_allocations_category_id` via `index=True` on `category_id` (347).
- `budget_allocations` PK is (budget_id, position). A `budget_alerts` table keyed (budget_id, line, level) needs `line` = `category_id` (a main's or a sub's id, unique per budget? see surprises).

## Surprises

1. **Update route cannot change dates, period or currency.** `BudgetUpdate` has no such fields (`budget_models.py:80-90`), so the design's "changing the budget's dates, period or currency deletes all its rows" never occurs via the API; nothing mutates those columns after creation (only e2e raw SQL). The reset rules that matter are allocation/total changes, line removal.
2. **The `status` column is NOT NULL with no default, and ~12 e2e places raw-INSERT it** (list in section 9) plus `e2e/pgcompat.py` and all `db.budgets.insert_one(...)` fixtures that carry derived keys. Every one of them breaks when the column goes; `pgcompat._insert_allocations` hard-codes the three allocation columns. This is the bulk of the test churn, and `docs.allocation_rows`/`budget_row` are shared by app and shim.
3. **`budget_doc` gets derived keys "for free" from `row_to_doc(row)`.** After the drop, the new read layer must add them explicitly, and ordering matters: figures (lines first) must be attached BEFORE `calculate_budget_status`, which reads line `is_exceeded` and total `total_spent`. `is_exceeded` (`spent > allocated`) is not the same as pct >= 100 (equal spend is 100% but not exceeded; allocated 0 with spend is exceeded with pct 0), so alerts (pct based) and status (spent based) disagree at the edges.
4. **Past budgets change meaning.** Reports (`report_budgets`, `budgets_overlapping`) and the AI read FINISHED budgets. Today their stored figures were frozen at the last recount; computed on read they will include backdated entries, and a deploy-time comparison will show many "stale" diffs for old budgets (the migration check must be log-only, as the design says). Also `update_budget_spent_amounts` currently recounts every budget overlapping a date, so old stored figures are only as fresh as the last entry in range.
5. **`updated_at` stops tracking spending.** The recount bumps `updated_at` (also the optimistic-lock token) on every recount; `BudgetResponse.updated_at` and `created_since`'s docstring (`sql/budgets.py:96-102`) and e2e `plans_custom_insight_checks.py:1265-1274` (`recompute()` expects the stamp to move) assume it. With no recount it simply won't move on spend; the shape is the same but that e2e check becomes meaningless.
6. **Alert line key.** `budget_alerts.line` = a line's `category_id`, but a budget can hold both a main line and one of its subs (distinct ids), and the allocation PK is (budget_id, position), not category; `allocation_key` is documented "ids never repeat" within a budget but nothing in the schema enforces it (`_ai_category_budgets` 1557 mentions "a repeated parent line"). Duplicate `category_id` lines would collide on the alert PK.
7. **Today's alert fires on any figure change across the threshold, including backdated entries into finished budgets**, and also on `old_pct` after a rename; and the 80% notice only fires when crossing 80 -> <100. Moving to "running only" plus once-only also changes e2e `test_round3.py:36-52` ("renaming re-sends alerts" is a recorded finding) and the sub-line alert test (`test_budget_categories.py:389-396`, which relies on `POST /refresh` triggering the alert; the design keeps refresh running the check, so the route must call the new check, not just return the figures; also it currently returns `{"message": ...}`, not the budget).
8. **Family payments do not call a budget refresh directly.** Callers of the recount are the five entry paths plus moves, set-balance, recurring and batch; `moves._refresh` runs for every move leg (own-account moves and family-payment legs) although legs are never spending (`NOT_TRANSFER`). Only the wallet entry (normal create/edit/delete) matters for budgets, so the "alert check after family payments" in the design is covered by the entry routes if the check is wired to them, but `moves.py` and `accounts/service.py:210` (correction entries; these are spending-type entries with no `move_id`) need a decision: keep (harmless no-op for legs) or drop.
9. **Started/auto-create today are also triggered by reads.** The recount at `budget_service.py:1048-1070` fires "now active" and background `auto_create_next_budget` on any GET/chat/entry after the boundary. Moving to the daily job only means e2e tests that rely on GET-triggered state (`test_calendar_dates.py:1316`, `plans_entry_checks.py:360-392` waiting on the server's background recount to bump a probe budget's `total_spent`) need new triggers; the T6 probe trick in `plans_entry_checks.py` exists because of the background recount and must be rewritten.
10. **`auto_create_next_budget` guards on `budget["status"] == completed` (1226) and `budget_rollovers_for_book` checks stored status/`is_active` (1153, 1159).** After the change those docs carry derived status via the read layer, so they work, but `rollover_candidates` docs must be built with the zone of the book being rolled over (the job's `tz`), not each doc's own zone lookup, or a family member's clock could differ. The read layer's "zone per distinct book per call" needs a `tz` override for the rollover job's arg to stay consistent.
11. **`ai_chatbot.get_running_budgets(recompute=True)` has one real caller** and `recompute` is also a parameter of `refresh_budget_state_if_stale`'s sibling path; removing it is easy. `ai_chatbot.py:1539-1551` and `insights_service.py:722-731,1483-1491` read figures with strict `[]` access, so the read layer must always set them (no `.get` fallback).
12. **Check-constraint cleanup is not free.** `ck_budget_allocations_amounts_finite` bundles the kept `allocated_amount` bounds with the dropped columns; dropping the columns removes the whole constraint implicitly, so the migration must re-add an allocated-only check (and `tables.py` must match, or the autogenerate drift test, if any, fails). Downgrade must also re-add `ck_budgets_status` and `ck_budgets_totals_finite` and refill `status` (NOT NULL) before re-adding the constraint.
13. **Single query per read vs. window bounds.** Windows are NAIVE wall-clock bounds `[start 00:00, end 23:59:59.999999]` compared to naive `transactions.date` (`sql/transactions.py` `_wall`) and are per budget AND per budget currency; the aggregate must join `budget_allocations` to `transactions` on category match (main-only line = any sub with that parent, sub line = exact) per budget window, then separately compute the "total counts each entry once if it matches any line" (a DISTINCT/EXISTS per transaction per budget, not a sum of line sums). That second figure cannot be derived from the per-line sums when a main line and its own sub line coexist (the entry would be double counted).
