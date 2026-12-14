# Plan history - code map

Spec: `docs/superpowers/specs/2026-12-15-plan-history-design.md`. Plan: `docs/superpowers/plans/2026-12-15-plan-history.md`.
Paths are repo-relative. Line numbers are as of `2b2eeb7` on branch `plan-history`.

The nine columns ("the nine"): `subscription_type`, `subscription_expires_at`, `premium_ended_at`, `trial_ends_at`,
`has_claimed_free_trial`, `trial_reminder_3d_at`, `trial_reminder_last_at`, `plan_reminder_3d_for`, `plan_reminder_last_for`.

- Alembic head: `f9b3d5a7c1e4` (`backend/alembic/versions/20261214_f9b3d5a7c1e4_notification_label.py`).
- The new revision is `c3e7a1f5b9d2` (`20261215_c3e7a1f5b9d2_plan_history.py`).
- Tool note: use the Grep tool or PowerShell. Git Bash crashes on this machine.

## 1. Database

| Where | What | Task |
|---|---|---|
| `backend/sql/tables.py:54-65` | the nine columns on `users` (36 columns in all; 27 after) | 5 removes |
| `backend/sql/tables.py:86` | `CheckConstraint("subscription_type IN ('free','plus','pro')", name="subscription_type")` → DB name `ck_users_subscription_type` | 5 removes |
| `backend/sql/tables.py:92` | `Index("ix_users_premium", subscription_type, subscription_expires_at)` | 5 removes |
| `backend/sql/tables.py:699-718` | `upgrade_requests` (id text uuid4, `handled_by` admin id without FK: the model for `granted_by` / `ended_by`) | read only |
| `backend/sql/tables.py:838-857` | `payments` (user FK SET NULL, `admin_id` without FK) | read only |
| `backend/sql/tables.py:20-26` | the naming convention (`ck_%(table)s_%(name)s`, `fk_%(table)s_%(col)s_%(ref)s`, `pk_%(table)s`, `ix_...`) | 1 follows |
| `backend/sql/tables.py:33-34` `_user_fk()` | adds `index=True`, so `ix_plan_periods_user_id` would duplicate `(user_id, ended_at DESC)`. Write the FK column by hand. | 1 |
| `e2e/pgcompat.py:537-544` `reset_postgres` | TRUNCATEs every `metadata` table. The view must stay out of `metadata` (a `sqlalchemy.table()`). | 1 |

These migrations created the columns. Their chains stay valid, because the new downgrade restores the columns before
older downgrades run:

- `20261016_799d29a14d00_initial_schema.py:80-83,103,108`: `subscription_type`, `subscription_expires_at`, `premium_ended_at`, `has_claimed_free_trial`, the check and `ix_users_premium`.
- `20261102_c4e8b1a05d37_plans_and_quotas.py:55-59`: `trial_ends_at`, and the check becomes `('free','plus','pro')`.
- `20261102_e1b6d3a8f245_trial_reminders.py:22-23`: the two trial reminder columns.
- `20261107_a9c4f1e7b352_plan_renewal_reminders.py:23-24`: the two plan reminder columns.
- Two migrations read the columns mid-chain; leave them alone: `20261115_d846defddc6e_books.py:213` and `20261130_f1c3d5e7a9b2_money.py:93,150-152`.

Patterns to copy:

- **New table with written-out constraints:** `20261213_a4e7c2d9b1f6_budget_alerts.py`.
- **Frozen-SQL data move that prints counts, with a downgrade that re-adds and refills columns:** `20261213_b5d8f1a3c7e2_budget_figures_drop.py`.
- **Drop or re-create a check:** `op.drop_constraint(op.f('ck_users_subscription_type'), 'users', type_='check')` and `op.create_check_constraint(...)` (`c4e8b1a05d37:55-58`).

## 2. Backend readers and writers

| File:line | Today | Task 4 change |
|---|---|---|
| `backend/sql/users.py:26-47` | `_not_expired`, `active_plan`, `active_paid`, `effectively_free`, `not_on_trial` on the columns | `EXISTS` on `user_plan_now` (the plan's Task 4) |
| `backend/sql/users.py:59-60` `get_user`, `:63-68` `get_user_by_email` | `select(users)` | users + the four view fields (join) |
| `backend/sql/users.py:71-80` `get_user_with_book_by_email` | the per-request lookup (`utils.py:109` `get_current_user`) | the same join, plus `books` |
| `backend/sql/users.py:97-103` `list_fields` | used by `subscription_service` with plan columns, and by `broadcast_service.py:48` with `[]` | unchanged; Task 4 stops passing plan names to it |
| `backend/sql/users.py:109-151` `admin_list` | `select(users, ...)` with the plan filter at `:146-147` | the same join |
| `backend/sql/users.py:169-172` `update_user_returning` | `RETURNING *users.c` | adds the four as correlated scalar subqueries. Callers: `auth_routes.py:284` (language), `:525` (currency), `users.py:211` (`consume_reset_attempt`), `:254` (`change_password`) |
| `backend/sql/users.py:258-262` `claim_free_trial` | conditional on `has_claimed_free_trial` | removed; becomes `periods_db.claim_trial` |
| `backend/sql/users.py:265-267` `set_plan` | overwrites, clears `trial_ends_at` | removed; becomes `periods_db.change_plan` |
| `backend/sql/users.py:270-303` | `_REMINDER_COLUMNS`, `claim_trial_reminder`, `_PLAN_REMINDER_COLUMNS`, `claim_plan_reminder` | removed; becomes `periods_db.claim_reminder` |
| `backend/sql/users.py:306-310` `downgrade_if_unchanged` | writes `premium_ended_at` | removed; becomes `periods_db.expire_if_unchanged` |
| `backend/sql/families.py:42-53` `owner_user` | owner's `subscription_type` and `subscription_expires_at` (+ `usage_reset_at`, language, currency, timezone) | the two plan fields from the view |
| `backend/sql/families.py:95-102` `owner` | `users.c.subscription_type.label("user_subscription_type")`, `..._expires_at` | the same labels, from the view. Reader: `families/service.py:92-95` |
| `backend/sql/upgrade_requests.py:50-52` `list_with_users` | the three plan columns | from the view. Reader: `plans_admin_routes.py:206-237 _request_row` |
| `backend/sql/books.py:77-85` `book_profile` | `get_user` / `families.owner_user` | none (follows). Reader: `insights_service.py:117-118` |
| `backend/auth_routes.py:136-149` `build_user_response` | reads the doc | none |
| `backend/auth_routes.py:191-205` register | writes `subscription_type`, `subscription_expires_at`, `has_claimed_free_trial` | drop the three keys (after Task 5, `_values` would raise `KeyError`) |
| `backend/auth_routes.py:612-634` `/subscription-status` | reads the doc | none |
| `backend/auth_routes.py:637-670` `claim-free-trial` | checks at `:645-658`; atomic `users_db.claim_free_trial` at `:663` | `:663` becomes `periods_db.claim_trial(uid, now, trial_expiry)` |
| `backend/admin_routes.py:95-110` | dashboard counts through `subscription_service` filters | none (the filters change) |
| `backend/admin_routes.py:681-718`, `:721-783` | list and detail from docs; `trial_ends_at` only `if is_trial(user)` | none |
| `backend/admin_routes.py:794-887` `apply_plan` | `set_plan` at `:821`, then `insert_payment` at `:822-826`; `unchanged` at `:816-817` | the 400 rule; Free ignores the end; payment first; `periods_db.change_plan(...)`; new kwarg `upgrade_request_id` |
| `backend/admin_routes.py:906-927` PUT `/users/{id}/subscription` | calls `apply_plan` | none |
| `backend/admin_routes.py:930` | `get_user_usage`; the new route goes after it (Task 6) | Task 6 |
| `backend/plans_admin_routes.py:193-203` `grant_until`; `:300-357` grant | `apply_plan` at `:335`; reads the fresh doc at `:352-356` | pass `upgrade_request_id=request_id` |
| `backend/subscription_service.py:70-129` `expire_paid_plans` | candidates from `list_fields` on the columns (`:79-83`); `downgrade_if_unchanged` (`:96`) | `periods_db.due_to_expire` and `expire_if_unchanged` |
| `backend/subscription_service.py:132-173` `send_trial_reminders` | the window on `trial_ends_at` (`:143-149`); `claim_trial_reminder` (`:155`) | `ending_soon(trial=True)` and `claim_reminder` |
| `backend/subscription_service.py:176-218` `send_plan_renewal_reminders` | the window on `subscription_expires_at` + `not_on_trial` (`:187-194`); `claim_plan_reminder` (`:200`) | `ending_soon(trial=False)` and `claim_reminder` |
| `backend/subscription_service.py:1-10,75` | docstrings name the columns and `premium_ended_at` | reword |
| `backend/broadcast_service.py:27-40` | filters via `subscription_service` | none |
| `backend/plans/access.py:29-48` | `effective_plan` and `is_trial` on doc keys | none |
| `backend/plans/quota.py:108,301-303`, `backend/money_pricing.py:74`, `backend/plans_routes.py:98`, `backend/main.py:659-660`, `backend/insights_service.py:118` | read doc keys (`main.py` builds a dict) | none |
| `backend/admin_models.py:66-68,108-111,126-127`, `backend/models.py:69-73,104-105` | response models | none (shapes unchanged) |

There are no other `select(users)` whole-row readers. `sql/db.py:4` is a docstring.

## 3. e2e fixture writes (Task 3 → `plan_fixture`)

### Raw SQL writes at head

| File:line | Write |
|---|---|
| `test_accounts.py:322-323` | plus +30d |
| `test_accounts.py:673` | free |
| `test_ai_correctness.py:75-76` | `%s` +30d |
| `test_app_control.py:264-265` | `%s` +30d |
| `test_app_control.py:697` | move end -1d |
| `test_books.py:527-528` | `plan, expires` |
| `test_books.py:676-677` | `plan, expires` |
| `test_books.py:1007` | free |
| `test_books.py:1013` | plus `%s` |
| `test_budget_categories.py:178-179` | |
| `test_budget_figures.py:67-68` | by e-mail |
| `test_calendar_dates.py:505-506` | |
| `test_calendar_dates.py:1346-1347` | move end and clear `plan_reminder_*`; becomes `move_plan_end_sql`, which clears the stamps |
| `test_category_editor.py:102-103` | |
| `test_category_ids.py:454-455` | |
| `test_currencies.py:304-305` | |
| `test_devices.py:178-179` | |
| `test_family.py:257` | |
| `test_family.py:559` | move -1m |
| `test_family.py:596` | |
| `test_family.py:980` | |
| `test_family.py:988` | |
| `test_family.py:1007` | move -1d |
| `test_family.py:1049` | move +30d |
| `test_family.py:1685` | move -1d |
| `test_family.py:2083` | |
| `test_family.py:2246` | |
| `test_family.py:2250` | |
| `test_family.py:2787` | free, type only |
| `test_family.py:2794` | plus, type only, keeps the old end; check what the end was |
| `test_goal_history.py:363-364` | |
| `test_goal_history.py:733` | move -1d |
| `test_goal_history.py:746` | move +30d |
| `test_money.py:74` | `_set(uid, plan, ends, trial)` |
| `test_money.py:404` | `INSERT INTO users (..., subscription_type, subscription_expires_at)`; insert without them, then the helper |
| `test_repeats.py:462-463` | `_person` |
| `test_repeats.py:1147` | free |
| `test_repeats.py:1161` | plus |
| `test_texts.py:248-249` | free |
| `test_tunables.py:497` | |
| `test_tunables.py:567` | trial with ends |
| `test_tunables.py:569` | non-trial with ends |
| `test_user_admin.py:295-296` | |
| `test_user_admin.py:660-661` | |
| `test_user_admin.py:721-722` | trial +2d; `set_plan_sql(..., trial=True)` |
| `test_user_admin.py:857-860` | `_set_plan(uid, plan, days, trial)` |
| `live_ai_check.py:114-115` | manual script, by e-mail |

### pgcompat `$set` with plan fields

Task 3 makes pgcompat raise for these. Split the non-plan keys into their own `$set`.

| File:line | Write |
|---|---|
| `plans_quota_checks.py:369` | `trial_ends_at` on a Pro plan; becomes `set_plan_sql(uid, "pro", expires, trial=True)` |
| `plans_subscription_checks.py:89` | `trial_user` moves the trial; becomes `move_plan_end_sql` |
| `plans_subscription_checks.py:185` | trial marker on an expired admin plan: an impossible state now. Drop the poke, keep the assertion (ruling). |
| `plans_upgrade_request_checks.py:396-397` | plus -1d |
| `plans_upgrade_request_checks.py:402-403` | trial + claimed |
| `plans_upgrade_request_checks.py:423` | `trial_ends_at` in the past on `exp_uid`; becomes `set_plan_sql(exp_uid, "plus", now-3d, trial=True)` |
| `plans_upgrade_request_checks.py:648-649` | plus -1d |
| `plans_upgrade_request_checks.py:757-758` | trial |
| `seed_rich.py:42` | paid +200d and claimed; becomes `set_plan_sql` + `mark_trial_claimed_sql` |
| `test_ai_providers.py:3244-3245`, `:3509-3510`, `:3901-3902`, `:4238-4239`, `:4674-4675` | `is_verified` + plus +30d |
| `test_api.py:259` | plus lifetime |
| `test_api.py:264` | free |
| `test_api.py:268` | plus -1d |
| `test_app_download.py:65` | |
| `test_backend_r4.py:23` | an `upd` dict |
| `test_jobs2.py:51`, `:59` | async `U.update_one`; call the helper directly |
| `test_load.py:28` | |
| `test_plan_expiry.py:43-44` | `user()` |
| `test_plan_expiry.py:82` | the race extension; becomes `move_plan_end_sql` (Task 4 also changes the monkeypatch target) |
| `test_plan_expiry.py:147` | move -5m |
| `test_plans.py:255` | `behaviour_checks.user()` |
| `test_regressions_all.py:135` | |
| `test_sweep.py:80` | an `upd` dict |

In-memory dicts, with no DB involved, stay as they are: `test_ai_providers.py:3863-3864,4049,4459`,
`plans_quota_checks.py:94-103`, `test_money.py:230,326`.

### Past-end admin sets

These are admin API sets with an end date `<= now`. Task 4 makes them 400, so Task 3 moves them to `set_plan_sql`.

| File:line | Set |
|---|---|
| `plans_entry_checks.py:441` | |
| `plans_quota_checks.py:241` | |
| `plans_quota_checks.py:376` | |
| `plans_subscription_checks.py:180` | |
| `plans_subscription_checks.py:208` | assert the helper ran instead of the 200 |
| `plans_subscription_checks.py:238` | |
| `plans_subscription_checks.py:239` | |
| `plans_subscription_checks.py:241` | |
| `plans_subscription_checks.py:375` | via `paid_user` with `timedelta(hours=-1)` |
| `plans_subscription_checks.py:462` | |
| `plans_subscription_checks.py:509` | |
| `plans_subscription_checks.py:545` | |

Not moved; these stay as API calls and their expectations change in Task 4 (rulings):

- `plans_upgrade_request_checks.py:618-619` ("an ended plan does not answer a request"): now a 400, and the request stays pending.
- `plans_upgrade_request_checks.py:753-754` (no `plan_activated` for an ended plan): now a 400, and nothing is sent.
- `test_money.py:197-211` (a past end records no payment): now a 400, and no payment is recorded.

A full-suite run after Task 3 shows any multi-line set the grep missed. Search `set_plan(` / `"subscription_expires_at"` bodies with a negative `timedelta`.

## 4. e2e reads of the columns at head (Task 4 → `plan_fields` / `periods_of` / the pgcompat overlay)

| File:line | Read | Becomes |
|---|---|---|
| `plans_subscription_checks.py:80-82` `row()` | raw `SELECT <cols> FROM users`; used at `:152`, `:192`, `:194`, `:216`, `:325`, `:398` (plan fields) | `plan_fields` |
| `plans_subscription_checks.py:243` | `premium_ended_at` | period `ended_at` / `end_reason` |
| `plans_subscription_checks.py:338-340`, `:357`, `:382-383`, `:400` | `plan_reminder_*_for` | period stamps |
| `plans_subscription_checks.py:478`, `:489` | `usage_reset_at` | unchanged |
| `plans_subscription_checks.py:567-568` | the "truth" count SQL on the columns | `user_plan_now` |
| `plans_upgrade_request_checks.py:477`, `:691` | raw reads | `plan_fields` |
| `test_money.py:149`, `:227` | raw reads | `plan_fields` |
| `test_tunables.py:544` | `trial_ends_at` | `plan_fields` |
| `test_user_admin.py:875-878` `_end_of` | | `plan_fields` |
| `test_user_admin.py:970` | `trial_ends_at` | `plan_fields` |
| `test_plan_expiry.py:99`, `:107` | `premium_ended_at` | the closed period |
| `test_plan_expiry.py:76-97` | monkeypatches `ss.users_db.downgrade_if_unchanged` | `ss.periods_db.expire_if_unchanged` |
| `test_plan_expiry.py:20-28`, `:65-66`, `:104-110`, `:140-141` | Mongo-style filters and reads on `subscription_type` / `_expires_at` | work through the pgcompat overlay (no edit) |
| `test_api.py:263`, `dbtweak.py:30`, `test_jobs2.py:47-49` | `find_one(...)` docs | the overlay (no edit) |

API-level reads of the fields (`plans_*_checks`, `test_user_admin`, `test_api:248-253`) need no change.

## 5. Migration checks that assume the columns at head (Task 5)

| File:line | Today | Change |
|---|---|---|
| `test_plans.py:77-79` `new_user` | INSERT with `subscription_type` | keep; used only below the revision after the change |
| `test_plans.py:82-93` `schema_checks` | users CHECK accepts free/plus/pro and rejects premium; `trial_ends_at` exists | run the users-column probes at `f9b3d5a7c1e4` (downgrade, probe, upgrade head) |
| `test_plans.py:198-243` `migration_checks` | upgrades head, then reads the columns (`:213-224`, `:228-231`) | upgrade to `f9b3d5a7c1e4` for those reads; head in `finally` |
| `plans_subscription_checks.py:109-129` | reminder columns at head, then a down/up to `d6b2e8f4a1c7` | check the columns at `f9b3d5a7c1e4`; the downgrade part is unchanged |
| `plans_subscription_checks.py:131-146` | `ai_usage` checks at head | unchanged |
| `test_books.py:332`, and others under their own `REV_BEFORE` (codemap of currencies §1 lists them) | read the columns below the revision | unchanged; they need the Task 5 downgrade to restore the columns |

## 6. Admin UI (Task 6)

- `admin/src/api.js:176-180`: `getUserUsage` / `resetUserUsage`. Add `getUserPlanHistory` beside them; `enc` and `apiRequest` are already there.
- `admin/src/UserDetail.jsx`:
  - `:49-155` `UserUsagePanel` is the pattern (load / error / Retry).
  - `:260-332` is the Subscription block; the new panel goes after it, before `<UserActions>` at `:334`.
  - The imports at `:7-9` include `planLabel` from `./planLabels`.
  - A `fmtDay` helper is used at `:207`.
- Other admin screens read only the API's unchanged fields: `UserActions.jsx`, `Dashboard`, the upgrade-requests screen. No change.

## 7. e2e harness facts

- **Running suites.**
  - `run_backend_suite.py:18-22` holds `SUITES`. The last entry is `"test_currencies"`; add `"test_plan_history"` after it.
  - Each suite runs as a subprocess and its `[PASS]`/`[BUG]` lines are counted.
- **Migration helpers:** `test_plans.py:40-74` (`connect`, `alembic`, `current_revision`, `table_names`, `column_names`, `accepted`). Import them as `import test_plans as t` (pattern: `test_repeats.py`, `plans_subscription_checks.py:43-58`).
- **Calling backend async code from a suite:** import `stubenv` first, then the module, all inside one `asyncio.run` (`test_plan_expiry.py:9-16,91-97`).
- **Admins in a suite:** `test_plan_expiry.py:134-138` (insert + login); `test_plans.make_admins` / `admin_login` (used by `plans_subscription_checks.py:55-58`).
- **The pgcompat `users` collection:** `PgCollection.find` builds `SELECT * FROM users` (`pgcompat.py:326-336`); writes go through `_update` (`:418-455`). `has_accounts` (`:108-114`) is the per-call schema probe pattern for `plan_fixture`.

## Surprises

1. **Past-end admin sets are part of the fixtures today.** The admin API accepts a past end date, and about 12 fixture calls rely on it (§3). The spec's new 400 makes them fixture work, and three checks become rulings.
2. **Some old fixture states cannot exist any more.**
   - A Pro "trial" (`plans_quota_checks.py:369`) is still possible: the plan CHECK allows a pro trial row.
   - A future trial marker on an expired admin plan (`plans_subscription_checks.py:185`) is not.
3. **Admin "Downgrade to Free" after the job already closed the plan is now a no-op.** The spec says so. Today it rewrites `subscription_expires_at` to NULL; with periods the old end stays visible. If a check sees this, it is a ruling.
4. **Unknowable backfill values.** The backfill cannot know reminder send times; Task 1 uses `now()` for a plan reminder whose `_for` date matches the current expiry. `premium_ended_at` is rebuilt only from the latest `'expired'` period (it is never read).
5. **Fixture histories are synthetic.** `plan_fixture.set_plan_sql` rewrites a person's periods on every call. A claimed trial is kept as a closed marker dated 2000-01-01 UTC. Tests that need real history use the API.
