# Budget figures worked out on read — design

Date: 2026-12-13. Schema review item 1 ("budgets store derived totals"). Owner approved the approach (A) and the alert
rule ("once only, reset when a limit changes") in conversation.

## Why

A budget today stores what can be derived from the entries:
- `budgets.total_spent`, `remaining_budget`, `percentage_used`, `status`, `is_active`;
- `budget_allocations.spent_amount`, `percentage_used`, `is_exceeded`.

`budget_service.update_budget_spent_amounts` recounts and re-saves them after every entry change. It is called from
about ten write paths: entry create, edit and delete, batch, recurring repeats, moves, set-balance, the budget routes,
the chatbot and the daily job. Any path that forgets the call, or a race lost after three optimistic retries, leaves a
wrong figure that nothing ever corrects. Balances (the accounts project) and goals already work their figures out from
the rows. Budgets are the odd one out.

The owner wants the schema "structured for long term" before production. There are no real users yet.

## Goals

- **No stored derived figures.** Spent, remaining, percentage, exceeded and status are worked out from `transactions`
  whenever a budget is read, by every reader: the budget API, summaries, the Home preview, Ko Toe Pwar, insights,
  notifications and the daily jobs.
- **Same API shape.** `BudgetResponse` and the summaries keep every field, with the same names and meanings, so the
  Flutter app and the admin panel need no change.
- **Alerts don't need old figures.** "80% used" and "over budget" fire at most once per budget per line, and once for
  the whole budget, and never twice, even under concurrent writes.
- **One spending rule.** A budget counts the same spending as everything else: outflow entries in the budget's
  currency and dates, matching its lines, never rows with `move_id` set (the accounts rule `NOT_TRANSFER`).

## Non-goals

- No change to budget features, screens, AI suggestions, auto-create or rollover behaviour, beyond what the alert rule
  below changes.
- No change to how a budget's lines are stored (category ids, positions) or to `total_budget` / `allocated_amount`,
  which are the person's own figures.
- Other schema-review items (recurring rules table, currencies, plan history, notifications.goal_name, family deletion
  history) are separate projects.

## Anti-goals

- A figure on any screen or in any notification that differs from what the entries say.
- An alert sent twice for the same crossing, or a flood of alerts on the first run after deploy.
- Slower budget screens that a person would notice. A book has tens of budgets, not thousands.

## Approaches considered

- **A. Work the figures out on read, plus an "alerts sent" record (chosen).** One query sums spending per budget line
  over the budget's window. Status comes from dates and those sums. A small table remembers which alerts were sent.
  It is the same pattern as balances and goals, nothing can drift, and the logic stays in tested Python/SQL.
- **B. Keep the stored figures, recount more reliably.** Cheaper now, but drift remains possible, and drift is the
  problem being fixed. Rejected.
- **C. A database view (or materialized view).** A materialized view needs refreshing, which brings back drift. A plain
  view is A with the logic in SQL DDL, which is harder to change and test through Alembic. Rejected.

## Decisions

### Reading

- The figures are attached where budget documents are built: `sql/budgets._docs`, used by every read function. One
  extra aggregate query covers all budgets being read: spend per (budget, line) over each budget's own window and
  currency. Every caller of `get_budget`, `list_budgets`, `budgets_overlapping`, `rollover_candidates`,
  `ending_soon_candidates` and the rest therefore gets the same figures.
- **Line matching is unchanged.** A main-only line counts every sub of its main. A sub line counts only its sub. A
  budget's total spent counts each entry once, if it matches any line. Today's code is in
  `update_budget_spent_amounts`, lines ~947-968.
- **Rounding is unchanged.** Amounts to 2 places, percentages to 2 places. `percentage_used = spent / allocated * 100`
  (0 when allocated is 0). `is_exceeded = spent > allocated`. Remaining is `total_budget - total_spent`.
- **Status and `is_active`** are derived on read with the existing `calculate_budget_status` and `is_budget_active`, on
  the book's clock (`user_zones.book_zone`), as today. The data layer returns figures; the service derives status where
  it needs the zone. Queries that filter on the stored `status` column (for example `now_active_candidates`) filter on
  dates instead and leave the rest to the caller.
- `total_budget` stays stored: it is the person's figure. The legacy fallback to the sum of lines stays.
- **Same figures as today, exactly.** The aggregate reproduces `update_budget_spent_amounts` on top of
  `transactions_db.category_totals`. That already leaves out rows with `move_id` (`NOT_TRANSFER`), and counts a family
  bill, including one paid from a member's account, as spending on the wallet like any other entry. No figure may
  shift on deploy. The migration checks this: before dropping the columns it compares every stored figure with the
  computed one and reports the differences. Differences are expected only where a stored figure was already stale; it
  logs them, and does not fail on them.
- **Every document carries its status (builder check Q4, my call).** The read layer attaches `status` and `is_active`
  to every budget document it returns, as well as the figures. It looks up each distinct book's zone once per read
  call (a family budget uses the family book's clock, as today). Callers keep reading `budget["status"]` /
  `budget["is_active"]` unchanged.

### Removing the stored figures

- One Alembic migration drops `budgets.total_spent`, `remaining_budget`, `percentage_used`, `status` and `is_active`,
  and `budget_allocations.spent_amount`, `percentage_used` and `is_exceeded`, together with their check constraints
  and the `ix_budgets_book_window` index if it no longer serves a query.
- `update_budget_spent_amounts`, `refresh_budget_state_if_stale`, `update_relevant_budgets`, `update_budgets_in_range`
  and `update_all_book_budgets` stop writing figures. Each call site turns into an alert check (below), or is removed
  where it only existed to recount.
- `POST /api/budgets/{id}/refresh` stays, because the app may call it. It returns the budget as read (and runs the
  alert check).
- Downgrade re-adds the columns and fills them from the computed figures. It is for development, as with earlier
  migrations.

### Alerts: once only, reset when a limit changes

- **New table `budget_alerts`:** `budget_id` (FK, cascade), `line` (a line's `category_id`, or the empty string for
  the whole budget), `level` (`80` or `100`), `sent_at`. The primary key is (budget_id, line, level).
- **A check** works out a budget's figures and, for each line and the whole budget whose percentage has reached a
  level:
  1. it inserts the row with `ON CONFLICT DO NOTHING`;
  2. only if the insert wrote a row, it sends the existing `budget_threshold` (80) or `budget_exceeded` (100)
     notification, with today's texts.
  So concurrent checks cannot double-send.
- **Today's thresholds stay.** The 80 notice is sent when the percentage is ≥ 80 and < 100; the 100 notice at ≥ 100
  (today's `check_budget_notifications`).
- **Reaching 100 records both levels (builder check Q3, my call).** At ≥ 100 the check writes both the 80 and the 100
  rows, and sends only the "over budget" notice. A stray "80% used" can then never arrive after "over budget". The
  migration seed does the same.
- **Running budgets only (builder check Q1, my call; owner to confirm).** Alerts are checked only for budgets running
  on the book's today. A backdated entry that pushes a finished budget over sends no alert: there is nothing left to
  act on, and the budget screen still shows the figure. An upcoming budget has no spending window yet. Today an alert
  can fire for a finished budget; this is a small behaviour change.
- **Once only.** If spending drops back below a level and crosses it again, nothing is sent again.
- **Reset.**
  - Changing a line's `allocated_amount` deletes that line's rows.
  - Changing `total_budget` deletes the whole-budget rows.
  - Removing a line deletes its rows.
  - Changing the budget's dates, period or currency deletes all its rows, because the budget is now measuring a
    different window (builder check Q2, my call).
  - Lines are matched old to new by `category_id`. A line whose category changes is a removed line plus a new one.
  - Editing, deleting or adding entries never deletes rows.
- **When the check runs:**
  - after every entry write that can change a budget's spending: create, edit, delete, batch, recurring repeats,
    corrections, and family payments (a family bill is spending), for the budgets whose window and currency the change
    touches, in a background task as today;
  - after a budget is created or edited;
  - in the daily per-book job, for every running budget, as a safety net. A missed check makes an alert late, never
    wrong.
- **The first run after deploy must not flood.** The migration seeds `budget_alerts` with a row for every level a
  budget's stored percentages had already reached (lines and total) before dropping the columns. Alerts already sent
  therefore count as sent.

### Started and next-period actions

- "Budget now active" (deduped by `started_notified`) and auto-create of the next period (claimed with
  `auto_create_claimed_at`, done with `rolled_over_to`) keep their existing flags. These are real facts, not derived
  figures.
- Today they are triggered partly from the recount (`update_budget_spent_amounts` when it sees upcoming→active or
  completed). **They move to the daily per-book job only** (builder check Q6, my call). That job already handles
  rollovers (`budget_rollovers_for_book`) and now-active candidates (`now_active_candidates`, which filters on dates
  instead of the stored status). The alert check after entry writes has no started or auto-create hook.
- The effect:
  - the "budget started" notice arrives with the 09:00 reminders on the book's clock (the `budget_now_active` local
    job, `reminders_time`), not on the first screen view after midnight;
  - the next period's budget is created by the 00:30 rollover job (`budget_rollovers`).
  My call; owner to confirm.
- The daily safety-net alert check runs inside an existing per-book daily job (for example next to `budget_now_active`
  at `reminders_time`). The builder picks which one.

### AI, insights, family

- Ko Toe Pwar's budget context (`ai_chatbot.py`, `get_running_budgets(recompute=True)`), insights and the family
  breakdown read the derived figures through the same functions. `recompute` disappears, since figures are always
  fresh.
- Prompt text that quotes spent and remaining uses the derived figures, unchanged in wording.

## Constraints

- PostgreSQL via SQLAlchemy Core. Every schema change goes through Alembic. The e2e suite (`e2e/`, run by
  `e2e/run_backend_suite.py` against the stub) must stay green. Existing budget e2e checks are updated only where they
  asserted stored columns.
- A budget's status is on the book's clock (a family's owner), as today.
- Money columns use the existing `MONEY` type. Amounts are compared after rounding to 2 places, as today.
- Use local throwaway databases only. Nothing is pushed: the owner pushes. Deploy runs two migrations with the server: `a4e7c2d9b1f6`
  (alerts), then `b5d8f1a3c7e2` (drop). Restart the server straight after `alembic upgrade`, because an old server
  process fails budget queries once the columns are gone. Read the difference list the drop migration prints in the
  deploy log.

## Left to the builder

- The exact SQL for the per-line aggregate: one query with a join of allocations to transactions, or a `VALUES` list
  of windows. It must cost one query per read call, not one per budget.
- Where the alert check function lives (for example `budget_alerts.py`) and how the write paths call it. Today's call
  sites are the inventory.
- Whether any stored-status index or query becomes dead and can go.
- e2e coverage. At least:
  - figures equal the entries after create, edit and delete with no recount call;
  - a move never counts;
  - alerts fire once under two concurrent writes;
  - no re-alert after a drop and re-cross;
  - re-alert after a limit change;
  - the migration seeds alerts and drops the columns, and downgrade then upgrade round-trips;
  - the API response is unchanged in shape.
