# Admin redesign Step 2, Round B: deleting and data — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A super admin's delete is held for 30 days with Restore (if the owner rules Option B), admins edit the currency list, and every role can read Family books with deleted items as counts only.

**Architecture:** Server first (Tasks 1-5), each task one e2e section in a new suite `e2e/test_admin_data.py`, then the admin panel (Tasks 6-8) on the Step 1 kit, each new page lazy-loaded. The hold is three `users` columns hidden at the lookup helpers in `sql/users.py` (fails closed), a service module `account_hold.py`, a router with its own prefix `/api/admin/deleted-users`, and an hourly purge job. Currencies get an admin router over the existing table and in-memory list. Family books get a read-only router and one sql module. One Alembic revision (Task 1), chained from `d7f2a5b9c4e6`.

**Tech Stack:** FastAPI + SQLAlchemy Core (asyncpg) on Postgres, Alembic; React 19 + Vite + Tailwind admin panel with Vitest; e2e suites in `e2e/` against the local stub.

**Spec:** `docs/superpowers/specs/2026-12-19-admin-step2-round-b-design.md` (binding). Design screens: `docs/admin-redesign/screens/` (`DeletedPeople`, `PhoneDeletedPeople`, `DarkDeletedPeople`, `DialogDeleteUser`, `Users`, `UserDetail`, `Currencies`, `ModCurrencies`, `PhoneCurrencies`, `DarkCurrencies`, `FamilyBooks`, `ModFamilyBooks`, `PhoneFamilyBooks`, `DarkFamilyBooks`), explained in `docs/admin-redesign/HANDOFF.md`.

**Order and the owner's rulings:** Tasks 1-3 and 6 wait for RULING NEEDED 1 (spec, top). Tasks 4, 5, 7, 8 don't: build them first (4, 5, then 7, 8) while the owner decides. If the owner picks Option A, use "If the owner picks Option A" at the end instead of Tasks 1-3 and change Task 6 as it says. Task 5 and 8 are written for RULING NEEDED 2 = a (read-only); if the owner picks b or c, that is a later task, not a change here.

## Global Constraints

- Work only in the worktree `C:\projects\Flow-wt\admin-step2-b` (branch `admin-step2-b`). Shell: PowerShell only (Git Bash crashes). Never open or print `.env*` or any secret file.
- Roles: "Every new write route is `require_admin_or_super` unless said otherwise; every read route `require_moderator_or_above` unless said otherwise." Recently deleted routes and the admin delete are `require_super_admin`. Every new route states its guard in its signature; a test calls it as each role.
- Every write is logged through `admin_utils.log_admin_action` (or the file's local `_log`) "with `target_user_id` / `target_user_email` when a person is the target". The purge logs `admin_id` NULL and `admin_email` `"system"`.
- Moderators: person emails only through `admin_utils.email_for(role, email)` (owner and invite emails on Family books); no email search for them anywhere new ("`search` matches the family name or the owner's name, never an email").
- Hold: "`deleted_at timestamptz NULL`, `deleted_by text NULL` (the admin id; no foreign key, as `suspended_by`), `deleted_reason text NULL` (≤ 200 characters)"; `HOLD_DAYS = 30`; "removed for good at `deleted_at + 30 days` (within the hour)". "A person deleting their own account in the app is **unchanged**: immediate and permanent." Held accounts are hidden at `get_user`, `get_user_by_email`, `get_user_with_book_by_email` "unless `include_deleted=True`, which only the hold module passes".
- Currencies: "code: three letters, stored lowercase, permanent"; "decimals: chosen when adding (0-4), **never changed** afterwards"; aliases "lowercased, trimmed, 1-20 characters each, at most 20, duplicates dropped, the currency's own code dropped"; another currency's code or alias → 409 `alias_taken`; switching off refused for the last switched-on currency (409 `last_active`) and for the sign-up currency (409 `signup_currency`); "every write runs in one transaction that first locks every currency row, then re-reads"; "After each write the server reloads its own list at once." Gold price: not built.
- Family books: read-only for every role. "**Counts only** for deletions: never `title`, `amount`, `currency` or `snapshot` of `book_deletions`; no entry, goal, budget or move name or amount from any table."
- Admin actions never bypass a person's plan or AI cost limits: nothing in this round grants a plan, uses an allowance or calls the AI. No real AI calls in tests (`E2E_FAKE_AI=1`). Locks: the hold, restore, remove and purge take `users_db.lock_user` inside `transaction()` and re-read under it, as plan changes do.
- No file output is added this round; if the builder adds any text download, it goes through `users_csv.safe_cell` (formula injection).
- Admin UI: only the Step 1 kit (`admin/src/kit`) and its colour tokens — no new colours, no raw hex, no `dark:` classes; every screen works in light, dark and phone (< 768 px, no sideways page scroll); write controls hidden when `canWrite(role)` is false (moderators get none); Recently deleted only when `isSuperAdmin(role)`. Every pop-up with a text field uses `useDiscardClose`. Copy states only what the server does (the spec's corrected sentences, not the design's where they differ). No placeholder for data the server doesn't have. New pages are `lazy()` in `App.jsx`; the main chunk printed by `npm run build` stays under 500 kB. Every new 409 `code` has a sentence in `admin/src/refusals.js`; every new log action has a name in `admin/src/activityShared.js`.
- Source files stay UTF-8. Edit only with the Edit/Write tools; never rewrite source with PowerShell `Get-Content`/`Set-Content`. Before each commit search the changed files for `â€`, `Â`, `Ã` (mojibake) and fix any hit.
- Migrations: one chained revision (Task 1, `revision = 'e8a3b6c1d5f7'`, `down_revision = 'd7f2a5b9c4e6'`); frozen `op` calls / SQL only (never import app code); `tables.py` mirrors it exactly; style of `backend/alembic/versions/20261219_d7f2a5b9c4e6_admin_tags.py`; downgrade drops exactly what upgrade made.
- Git: commit messages end with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; write the message to a file with the Write tool and `git commit -F <file>`. Never stage `.claude/`, `docs/category-list-proposal.md`, `progress.md`, `admin/dist/` or `frontend/{linux,macos,windows}` generated files. Nothing is pushed.

## Commands

- `$S = 'C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad'`; `$PY = "$S\venv\Scripts\python.exe"`; `$WT = 'C:\projects\Flow-wt\admin-step2-b'`.
- Stub: `127.0.0.1:8765`, Postgres `127.0.0.1:54329`, database `flow_e2e`. **The controller gives you a worktree-pointing restart script at dispatch; it is called `$RESTART` here** (the Round A copy points at `admin-step2-a`). Restart after any backend or `e2e/stubenv.py` change: `& $RESTART`; after adding or editing a revision file: `& $RESTART -Fresh` (drops the DB and migrates to head).
- Downgrade check for the new revision: `$env:DATABASE_URL = 'postgresql://flow@127.0.0.1:54329/flow_e2e'; Set-Location $WT\backend; & $PY -m alembic downgrade -1; & $PY -m alembic upgrade head`, then `& $RESTART`.
- One section of the new suite: `Set-Location $WT\e2e; $env:E2E_FAKE_AI = '1'; $env:PYTHONIOENCODING = 'utf-8'; & $PY -u test_admin_data.py <section> [section ...]` — pass = exit 0 and no `[BUG]` line. Existing suites the same way (`test_user_admin.py`, `test_admin_people.py`, `test_family.py`, `test_family_deletions.py`, `test_currencies.py`, `test_plans.py`, `test_broadcasts.py`, `test_jobs2.py`).
- Admin: `Set-Location $WT\admin; npm run lint; npx vitest run; npm run build`.

## Review Focus

1. **A held account is nowhere and nothing of it is gone.** Before the hold, count the person's rows in `transactions`, `budgets`, `goals`, `accounts`, `repeats`, `plan_periods`, `admin_user_notes`, `user_tags`, `family_members`; hold; check every listed place hides them (Users list for admin and the moderator's whole-email search, count, CSV, bulk, Overview stats, upgrade requests and pending count, broadcast audience count, local-job subjects, plan job rows, app sign-in, token, reset request, register); restore; the counts are identical and every place shows them again (Task 1 and 2 tests).
2. **Purge and restore at the same moment** on an account held 31 days: either it is removed (restore answers 404) or it is restored (the purge skips it under the lock); never a restored account with its data deleted, never a 500 (Task 3 test).
3. **Two super admins press Restore at once**: one 200, one 409 `not_deleted`, one `user_restored` log row (Task 2 test).
4. **One word for two currencies**: adding `"KS"` (upper case, spaces) to a new currency is 409 `alias_taken` naming `mmk`; a Myanmar word already on mmk is refused the same way; two adds of the same new word at the same moment give one 201 and one 409 (Task 4 test).
5. **No family secret leaks**: a family entry described `ad-secret-<hex>` for 12345 and a goal named `ad-goal-<hex>`, both deleted; no response of the Family books routes, for any role, contains either text or `12345` (Task 5 test).

## Rulings on gaps between the spec and the code (to report to the owner)

1. `GET /api/admin/users/deleted` would be caught by `GET /api/admin/users/{user_id}`: Recently deleted lives under `/api/admin/deleted-users`.
2. "Remove for good now" is `POST /api/admin/deleted-users/{id}/remove` with `{confirm_email}`: a DELETE with a body is avoided, and the reason / email never go in a URL.
3. Holding is enforced by hiding held rows in `get_user` / `get_user_by_email` / `get_user_with_book_by_email` (opt-in `include_deleted`), so every existing route answers as for a missing person; only `account_hold.py` opts in.
4. `count_users`, `user_ids`, `list_fields`, `_admin_conditions`, `upgrade_requests.list_with_users` / `count_pending`, `plan_periods._job_rows`, `local_job_runs.person_subjects` and the personal part of `book_subjects` skip held accounts. Kept on purpose: AI usage rows, sign-up trends, family books and their jobs, the Activity log, feedback.
5. A held owner stays the family's owner until removal; the family keeps working on their plan; the handover happens at removal, exactly as a delete today.
6. Plan periods keep their dates during the hold; expiry and reminders don't run for held people; after a restore the next hourly run closes an expired period (`effective_plan` already treats it as ended).
7. The purge runs hourly at minute 50 (default zone) and logs `admin_email "system"`.
8. "Was on" in the design becomes "Plan" (their plan now): no snapshot column.
9. The delete reason is optional, ≤ 200 characters, in the JSON body; the delete pop-up gains a Reason field.
10. `currency_list.SIGNUP_CURRENCY = "usd"` replaces the two `"usd"` literals in `auth_routes.py` (lines ~161 and ~217) so the editor can protect it.
11. Currency decimals can't be edited; the code can't be edited; neither field is accepted by `PATCH` (422).
12. The design's "Changes reach the app within a minute" is not true (the app reads the list at start and on resume): the note says when it really arrives.
13. Currency order uses up/down arrows like Categories, not drag.
14. Gold price is not built (nothing reads it; the design says it needs an app update).
15. Family books read routes never call `expire_due` (a read doesn't write): an overdue pending invite is shown as expired.
16. An accepted invite shows "Accepted" without a date (none is stored).
17. The Read-only stat's subtitle is "Owner isn't on Plus or Pro" (the design's "More members than the plan allows" is a different thing, shown as an "Over the plan's limit" badge).
18. Deleted items are counted by kind and by the member who deleted; the AI cost is this month's figure inline (no "AI cost" navigation).
19. `/api/admin/family-books/stats` is declared before `/{family_id}` in the same router.
20. User detail gains `family` so the person's page can link to Family books.
21. New 404 codes are `family_not_found` and `currency_not_found` (the panel's `not_found` text says "Person not found.").
22. `test_family.py` (`admin_delete`) and `plans_upgrade_request_checks.py` (line ~642) expect an admin delete to remove rows at once: they call the hold and then "remove for good now".

---

### Task 1: Held accounts are hidden everywhere (migration and lookups)

**Files:**
- Create: `backend/alembic/versions/20261219_e8a3b6c1d5f7_account_hold.py` (`revision = 'e8a3b6c1d5f7'`, `down_revision = 'd7f2a5b9c4e6'`): add `users.deleted_at timestamptz NULL`, `users.deleted_by text NULL`, `users.deleted_reason text NULL`; CHECK `ck_users_deleted_reason_len` `char_length(deleted_reason) <= 200`; CHECK `ck_users_deleted_fields` `deleted_at IS NOT NULL OR (deleted_by IS NULL AND deleted_reason IS NULL)`; index `ix_users_deleted_at` on `deleted_at` WHERE `deleted_at IS NOT NULL`. Downgrade drops the index, both checks and the three columns.
- Create: `e2e/test_admin_data.py`.
- Modify: `backend/sql/tables.py` (users: the three columns after `suspended_by`, the two `CheckConstraint`s with names `deleted_reason_len` / `deleted_fields`, the partial `Index`), `backend/sql/users.py`, `backend/sql/upgrade_requests.py` (`list_with_users` ~46, `count_pending` ~60), `backend/sql/plan_periods.py` (`_job_rows` ~136), `backend/sql/local_job_runs.py` (`person_subjects` ~64, `book_subjects` ~72, personal part only), `e2e/run_backend_suite.py` (add `test_admin_data` to `SUITES` and `PRINT_ONLY`).

**Interfaces:**
- Produces: `users_db.not_deleted() -> ColumnElement` (`users.c.deleted_at.is_(None)`).
- Produces: `users_db.get_user(user_id, *, include_deleted: bool = False)`, `get_user_by_email(email, *, include_deleted: bool = False)`; `get_user_with_book_by_email` always hides held rows. `count_users`, `user_ids`, `list_fields` and `_admin_conditions` always add `not_deleted()`.
- Produces (tests): `e2e/test_admin_data.py` with `PREFIX = "ad-"`, `BASE = "http://127.0.0.1:8765"`, helpers copied from `e2e/test_admin_people.py` (`check`, `_backend_async`, `_admin(c, role)`, `_person(c, made, label, verified=True)`, `_cleanup`, `_detail`, `_add_device`, `_logs`), plus `_hold_sql(uid, days_ago=0, admin_id=None, reason=None)` (sets the three columns by SQL) and `_counts(uid) -> dict` (the Review Focus 1 row counts); `SECTIONS` dict and `main()` as there; sections added per task: `hold`, `restore`, `purge`, `currency`, `families`, `clean` (last).

- [ ] **Step 1: Write the failing tests** (section `hold`), with `_hold_sql` (Task 2 builds the route):
  - A person with a device, a transaction, a pending upgrade request (`POST /api/plan/upgrade-request`), a paid plan ending in 2 days (`set_plan_sql(uid, "plus", in_days(2))`), a note and a tag (Round A routes). `_counts` before.
  - `_hold_sql`: the person's token → 401; `POST /api/auth/login` with the right password → the same status and body as for an unknown email; `POST /api/auth/register` with the email → 400 "Email already registered"; `POST /api/auth/forgot-password/request-otp` → the same answer as for an unknown email and no new outbox email to them.
  - Admin `GET /api/admin/users?search=<email piece>` and moderator whole-email search → not listed; `GET /api/admin/users/count` (same filters) one less; `GET /api/admin/users/export.csv` has no row for them; `GET /api/admin/users/{id}` → 404 for every role; `POST /api/admin/users/bulk` message → `failed` `not_found`; `GET /api/admin/stats/users` `total_users` one less; `GET /api/admin/upgrade-requests` (pending) without them and `GET /api/admin/stats/system` `pending_upgrade_requests` one less; `GET /api/admin/broadcast-stats` reachable-people count one less (the broadcast audience reads the same `count_users` / `list_fields`).
  - In-process (`_backend_async`): `local_job_runs.person_subjects()` and `book_subjects()` lack the person and their personal book; `plan_periods.ending_soon(now, now+3 days, trial=False)` and `due_to_expire(now+3 days)` lack them.
  - Family: the person owns a family (Plus, `POST /api/family`) with a second account member; held: `family_members` unchanged, the family book still in `book_subjects()`.
  - Clearing the three columns by SQL: everything above shows them again and `_counts` equals the before value.
  - Migration: `ck_users_deleted_fields` refuses `deleted_by` without `deleted_at` (SQL error), and a 201-character reason.
- [ ] **Step 2: Run** `& $PY -u test_admin_data.py hold` — expect `[BUG]` lines (the column doesn't exist yet: the SQL fails).
- [ ] **Step 3: Implement** the revision, `tables.py`, and the `sql` changes above (every listed query gains `not_deleted()`; `get_user*` gain the keyword). Register the suite in `run_backend_suite.py`. Search the backend for any other `select(...)` over `users` that lists people (`Grep "users\.c\.|_WITH_PLAN"` in `backend/`) and either add `not_deleted()` or add it to the spec's "kept on purpose" list in the commit message.
- [ ] **Step 4: Run** `& $RESTART -Fresh`; the downgrade check; `hold` PASS; `test_user_admin.py`, `test_admin_people.py`, `test_broadcasts.py`, `test_jobs2.py` still green.
- [ ] **Step 5: Commit** `feat(admin): held (deleted) accounts are hidden from the app, the panel and the jobs`.

### Task 2: Admin delete holds the account; Recently deleted, Restore and Remove now

**Files:**
- Create: `backend/account_hold.py`, `backend/deleted_users_routes.py`.
- Modify: `backend/sql/users.py`, `backend/admin_routes.py` (`delete_user` ~1107), `backend/main.py` (import and `include_router`), `e2e/test_admin_data.py`.

**Interfaces:**
- Produces `sql/users.py`: `hold(user_id, admin_id, reason, now) -> bool` (one UPDATE `WHERE deleted_at IS NULL`); `release(user_id) -> bool` (`WHERE deleted_at IS NOT NULL`, clears the three); `held_list(limit=500) -> List[dict]` (held rows with the plan fields and `admins.name`/`admins.email` of `deleted_by`, outer-joined, newest `deleted_at` first); `due_for_removal(cutoff) -> List[str]` (ids with `deleted_at <= cutoff`).
- Produces `account_hold.py`: `HOLD_DAYS = 30`; `removal_at(deleted_at) -> datetime`; `days_left(deleted_at, now) -> int` (whole days up to removal, rounded up, never below 0); `async hold_account(admin, user_id, reason, now=None) -> datetime` (inside `transaction()`: `lock_user`; `get_user(include_deleted=True)`; 404 when missing; 409 `{code: "already_deleted"}` when held; `hold`; `users_db.sign_out_everywhere`; returns the removal time); `async restore(user_id) -> dict` (lock, re-read, 404 `not_found` / 409 `not_deleted`, `release`, returns the user); `async remove_for_good(user_id, *, due_before: Optional[datetime] = None) -> Optional[dict]` (lock, re-read with `include_deleted`; returns None — nothing done — when the row is gone, not held, or held after `due_before`; else `families_service.before_account_delete` + `delete_user` in the same transaction, then `announce_new_owner` after commit; returns the removed user's `{id, email, deleted_at}`).
- Changes `DELETE /api/admin/users/{user_id}` (still `require_super_admin`): optional body `DeleteUserBody(reason: Optional[str])` (extra=forbid; stripped; empty → None; > 200 → 422) via `Body(None)`; calls `hold_account`; → `{"deleted": true, "removed_on": iso}`; logs `user_held` with `target_user_email`, details `"Hidden for 30 days; removed for good on YYYY-MM-DD"` + `"; reason: <reason>"`.
- Produces routes (`APIRouter(prefix="/api/admin/deleted-users")`, every route `Depends(require_super_admin)`):
  - `GET ""` → `{"items": [{id, name, email, plan, deleted_at, removed_on, days_left, deleted_by: {id, name, email} | null, reason}]}` (`plan` = `effective_plan` now).
  - `POST "/{user_id}/restore"` → `{"restored": true}`; 404 `{code: "not_found"}`; 409 `{code: "not_deleted"}`; logs `user_restored` (target email; details `"held since YYYY-MM-DD"`).
  - `POST "/{user_id}/remove"` body `RemoveBody(confirm_email: str)` → `{"removed": true}`; 409 `{code: "confirm_mismatch"}` unless it equals their email ignoring case and spaces; 409 `not_deleted`; 404; logs `user_removed_for_good` (target email; details `"removed now, <n> days early"`).

- [ ] **Step 1: Write the failing tests** (section `restore`):
  - Moderator and admin `DELETE /api/admin/users/{id}` → 403; super with `{"reason": "  Spam sign-ups  "}` → 200, `removed_on` = now + 30 days (±60 s); row present with `deleted_at`, `deleted_by` = the super admin, `deleted_reason` `"Spam sign-ups"`; `password_version` one higher; no `user_devices`; their token → 401; `_counts` unchanged; one `user_held` log with `target_user_email` and "removed for good on". Without a body → 200, reason null. A 201-character reason → 422. A second `DELETE` → 404.
  - `GET /api/admin/deleted-users`: moderator/admin → 403; super → the item with `days_left == 30`, `deleted_by.name`, the reason, `plan == "plus"` for a Plus person; a held-29-days row (`_hold_sql(days_ago=29)`) has `days_left == 1`; an admin deleted afterwards (SQL) → `deleted_by` null.
  - Restore: moderator/admin → 403; super → 200; detail readable again; listed in Users; not in the deleted list; `POST /api/auth/login` works and gives a working token; `_counts` unchanged; one `user_restored` log. Again → 409 `not_deleted`; unknown id → 404. Review Focus 3: two restores of a freshly held person in two threads → status codes sorted `[200, 409]`, one log row.
  - Remove now: a wrong `confirm_email` → 409 `confirm_mismatch`, row still held; the email upper-cased with spaces → 200, the `users` row and its personal book gone, one `user_removed_for_good` log; a person not held → 409 `not_deleted`. A held family owner with an admin member → after remove the admin member is the owner and got a `family_owner` notification (as `test_family.py` checks for a delete today).
- [ ] **Step 2: Run** `restore` — expect failures.
- [ ] **Step 3: Implement** the sql functions, `account_hold.py`, the changed delete route, the router, its registration in `main.py`.
- [ ] **Step 4: Run** `& $RESTART`; `hold restore` PASS; `test_user_admin.py` still green.
- [ ] **Step 5: Commit** `feat(admin): deleting a person holds the account for 30 days with restore and remove now`.

### Task 3: Removal for good after 30 days, and the suites that expected an instant delete

**Files:**
- Modify: `backend/account_hold.py`, `backend/scheduler.py`, `e2e/test_admin_data.py`, `e2e/test_family.py` (`admin_delete` ~3145), `e2e/plans_upgrade_request_checks.py` (~642).

**Interfaces:**
- Produces: `account_hold.purge_due(now: Optional[datetime] = None) -> int` — for each id of `due_for_removal(now - HOLD_DAYS)`: `remove_for_good(id, due_before=now - HOLD_DAYS)`; when it removed someone, `log_admin_action(None, "system", "user_removed_for_good", id, email, "30 days after it was deleted")`; an exception for one id is logged (`logger.exception`) and the next continues; returns how many were removed.
- Produces: scheduler job `purge_held_accounts` (`CronTrigger(timezone=app_tz, minute=50)`, `misfire_grace_time=3600`, `coalesce=True`, name "Remove accounts held for 30 days").
- Changes the e2e helpers: `test_family.py` `admin_delete(u)` = the `DELETE` then `POST /api/admin/deleted-users/{id}/remove` with the email (the checks after it are unchanged: the family steps now run at removal); `plans_upgrade_request_checks.py` checks the request is hidden after the `DELETE` and gone after remove.

- [ ] **Step 1: Write the failing tests** (section `purge`), calling `purge_due` in-process with `_backend_async`:
  - Held 31 days → removed (row, personal book, its transactions gone), one log row with `admin_email == "system"` and `admin_id` NULL; held 29 days → untouched; not held → untouched; the return value counts only the removed.
  - A held owner alone in a Plus family → the family and its book gone; a held member of another family → that member row `former`, `user_id` NULL.
  - `remove_for_good(id, due_before=<before its deleted_at>)` → None and nothing removed (the re-check under the lock).
  - Review Focus 2: an account held 31 days; in two threads, `purge_due()` and `POST .../restore` → either (restore 200 and the row present, not held, with `_counts` unchanged) or (restore 404 and the row gone); never a 500, never a present row missing its transactions.
  - `scheduler.start_scheduler` registers `purge_held_accounts` (read the jobs of the returned scheduler, then `shutdown(wait=False)`).
- [ ] **Step 2: Run** `purge` — expect failures.
- [ ] **Step 3: Implement** `purge_due`, the job, and the two e2e helper changes.
- [ ] **Step 4: Run** `& $RESTART`; `test_admin_data.py hold restore purge` PASS; `test_family.py` (its account-deletion section) and `test_plans.py` still green. Then the full `run_backend_suite.py` once, in the background (about 2h20m); wait for its notification; no new problems.
- [ ] **Step 5: Commit** `feat(admin): held accounts are removed for good after 30 days`.

### Task 4: Currencies editor routes

**Files:**
- Create: `backend/currency_admin_routes.py`.
- Modify: `backend/sql/currencies.py`, `backend/currency_list.py` (`SIGNUP_CURRENCY = "usd"`), `backend/auth_routes.py` (~161 and ~217 use it), `backend/main.py`, `e2e/test_admin_data.py`.

**Interfaces:**
- Produces `sql/currencies.py`: `lock_all() -> List[dict]` (`SELECT … FOR UPDATE` of every row, position order; inside `transaction()`); `insert(row: dict) -> None`; `update(code, fields: dict) -> Optional[dict]` (RETURNING); `set_order(codes: Sequence[str]) -> None` (positions 1..n).
- Produces `currency_admin_routes.py` (pure helpers first, for tests): `clean_aliases(words: List[str], own_code: str) -> List[str]` (lowercase, strip, drop empties, the own code and duplicates, keep order; a word over 20 characters or more than 20 words → `ValueError`); `alias_owner(word, rows, except_code) -> Optional[str]` (the code of another row whose code or aliases contain it); `switch_off_refusal(code, rows) -> Optional[str]` (`"signup_currency"` for `SIGNUP_CURRENCY`, `"last_active"` when no other row is active, else None).
- Produces routes (prefix `/api/admin/currencies`):
  - `GET ""` (read) → `{"items": [{code, symbol, name, name_my, decimals, position, active, aliases, signup_default}]}`.
  - `POST ""` (write) `CurrencyCreate(code, symbol, name, name_my: Optional, decimals: int 0..4, aliases: List[str] = [], active: bool = True)` extra=forbid; code stripped, lowercased, `^[a-z]{3}$` else 422; symbol 1-5, name 1-40, name_my ≤ 40 (empty → None) → 201 item (position = last + 1); 409 `{code: "currency_exists"}`; 409 `{code: "alias_taken", alias, currency}`.
  - `PATCH "/{code}"` (write) `CurrencyUpdate(symbol?, name?, name_my?, aliases?, active?)` extra=forbid (so `code`/`decimals` → 422), at least one field → item; 404 `{code: "currency_not_found"}`; 409 `alias_taken`, `last_active`, `signup_currency`.
  - `PUT "/order"` (write) `{codes: List[str]}` → the GET shape; 422 `{code: "bad_order"}` unless it is exactly every code once.
  - Each write: `async with transaction(): rows = await lock_all(); …checks on rows…; write`; then `await currency_list.load()`; then the log: `currency_created` (`"XTA: Test dollar, $, 2 decimals"`), `currency_updated` (`"XTA: symbol $ -> T$; aliases a, b -> a"`, only when something changed), `currency_switched_off` / `currency_switched_on` (`"XTA"`), `currencies_reordered` (`"MMK, USD, THB -> …"`, only when changed). No target user.

- [ ] **Step 1: Write the failing tests** (section `currency`; test codes `xta`, `xtb`, removed in `finally` with the rows that use them, positions and `active` of the seeds restored and `currency_list.load()` re-run through any admin write):
  - In-process: `clean_aliases([" Ks ", "ks", "", "XTA", "Toe"], "xta") == ["ks", "toe"]`; 21 words / a 21-character word → `ValueError`; `alias_owner("ks", rows, "xta") == "mmk"`; `switch_off_refusal("usd", rows) == "signup_currency"`; with only `xta` active, `switch_off_refusal("xta", rows) == "last_active"`.
  - Moderator: `GET` 200 with `aliases`; `POST`/`PATCH`/`PUT` → 403.
  - Admin `POST {"code": " XTA ", "symbol": "T$", "name": "Test dollar", "decimals": 2, "aliases": ["tdollar"]}` → 201, code `xta`, last position; public `GET /api/currencies` lists it at once; a person `PUT /api/auth/currency {"default_currency": "xta"}` → 200; again → 409 `currency_exists`; codes `"xt"`, `"x1a"`, `""` and decimals 5 → 422; aliases `["KS"]` → 409 `alias_taken` with `currency == "mmk"`; a Myanmar alias of mmk → 409 the same; `["usd"]` → 409.
  - `PATCH xta {"decimals": 0}` and `{"code": "xtb"}` → 422; `{"symbol": "TT", "aliases": ["tdollar", "tdl"]}` → 200, log details name both changes; `{"active": false}` → 200, the person's `PUT /api/auth/currency` to it → 422 `currency_not_available`, `GET /api/currencies` shows `active: false`; `{"active": false}` on `usd` → 409 `signup_currency`; unknown code → 404 `currency_not_found`.
  - `PUT /order` missing a code or with one twice → 422 `bad_order`; a full new order → 200, positions 1..n, one log; the same order again → 200, no new log.
  - Review Focus 4: in two threads at once, `POST` of `xtb` with aliases `["samew"]` and `PATCH xta {"aliases": ["samew"]}` → exactly one succeeds, the other is 409 `alias_taken`; afterwards exactly one currency holds `samew`.
- [ ] **Step 2: Run** `currency` — expect 404s.
- [ ] **Step 3: Implement** the sql functions, `SIGNUP_CURRENCY`, the router and its registration.
- [ ] **Step 4: Run** `& $RESTART`; `currency` PASS; `test_currencies.py` still green.
- [ ] **Step 5: Commit** `feat(admin): currency editor routes`.

### Task 5: Family books routes (read-only) and the family on a person's page

**Files:**
- Create: `backend/sql/family_admin.py`, `backend/family_admin_routes.py`.
- Modify: `backend/admin_models.py`, `backend/admin_routes.py` (`build_user_detail`), `backend/main.py`, `e2e/test_admin_data.py`.

**Interfaces:**
- Produces `sql/family_admin.py` (selects only: ids, names, roles, statuses, dates, counts; never `transactions.description`/`amount`, goal/budget names, or `book_deletions.title`/`amount`/`currency`/`snapshot`):
  - `list_page(plan: Optional[str], search: Optional[str], skip, limit, now) -> List[dict]` — one query: family, its book id, owner member + user (`id`, `name`, `email`, `deleted_at`) outer-joined, owner plan fields, active account and placeholder counts, entries (`transactions` of the family book with `move_id IS NULL`) and the newest entry's `created_at` as scalar subqueries; `plan` filter by the owner's effective plan via `users_db.active_plan` / `effectively_free` (no active owner = free); `search`: `strpos(lower(families.name), needle) > 0 OR strpos(lower(users.name), needle) > 0`; order `last_entry_at DESC NULLS LAST, families.created_at DESC, families.id`.
  - `stats(now) -> dict`; `detail(family_id) -> Optional[dict]` (family, owner, members via `families_db.list_members`); `deletion_counts(book_id, since) -> {"total", "by_type", "by_member"}` (GROUP BY `item_type` and BY `deleted_by_member_id` joined to `family_members.display_name`); `invites(family_id, limit=20) -> List[dict]` (newest first, with the inviter's and linked member's display names); `ai_cost_since(book_id, since) -> float`.
- Produces routes (`APIRouter(prefix="/api/admin/family-books")`, every route `Depends(require_moderator_or_above)`, `/stats` declared first):
  - `GET "/stats"` → `{families, members, placeholders, average_size, read_only, deleted_30d}`.
  - `GET ""` (`plan: Optional[Literal["free","plus","pro"]]`, `search: Optional[str] <= 100`, `skip >= 0`, `limit 1..100 = 50`) → `{"items": [{id, name, created_at, owner: {user_id, name, email, held} | null, plan, read_only, over_limit, members, placeholders, entries, last_entry_at}]}`; `owner.email` = `email_for(role, email)`; `held` = `deleted_at is not None`; `read_only` / `over_limit` from `plans.store.family_limits(plan)` as `families/service.py` reads them.
  - `GET "/{family_id}"` → the spec's detail shape; `family.currency` = `families_service.family_currency`; invite `status` = `"expired"` when `pending` and `expires_at <= now`; invite `email` through `email_for`; `ai_cost_month` since the start of this UTC month, rounded to 4 places; 404 `{code: "family_not_found"}`.
- Produces `admin_models.FamilyRef(id: str, name: str, role: str, members: int, placeholders: int)`; `UserDetailResponse.family: Optional[FamilyRef] = None` (from `families_db.active_membership` + counts).

- [ ] **Step 1: Write the failing tests** (section `families`), building families through the app routes as `e2e/test_family.py` does (`POST /api/family`, `POST /api/family/placeholders`, `POST /api/family/invites`, accept via `/api/family/invites/{id}/accept`, family-book writes with header `X-Book: family`):
  - Family A: owner on Plus (`set_plan_sql`), one admin member, one placeholder, a pending invite to `ad-out-<hex>@example.com`, an invite whose `expires_at` is set in the past by SQL, an accepted invite. A family entry `ad-secret-<hex>` 12345 and a goal `ad-goal-<hex>` created and deleted by the admin member (2 `book_deletions` rows). Family B: owner on Free (read-only), no entries.
  - `GET` list (admin, `search=<A's name>`) → one row: owner name and full email, `plan "plus"`, `read_only` false, `members 2`, `placeholders 1`, `entries` 0 (the entry was deleted; add one kept entry → 1), `last_entry_at` set; moderator → owner email masked. `plan=free&search=<prefix>` → B only, `read_only` true. Search by the owner's name finds A; by the owner's email finds nothing (both roles).
  - `GET /stats` before and after making A and B: `families` +2, `deleted_30d` +2, `read_only` +1.
  - `GET /{A}`: members with roles and kinds; `deletions == {days: 30, total: 2, by_type: {entry: 1, move: 0, goal: 1, budget: 0}, by_member: [{display_name: <admin member>, count: 2, …}]}`; invites: the pending one `pending`, the past one `expired` (and the `family_invites` row still `pending`: nothing written), the accepted one `accepted`; moderator → invite emails masked; `ai_cost_month` equals the sum of an `ai_usage` row inserted for A's book this month. Unknown id → 404 `family_not_found`.
  - Review Focus 5: for admin and moderator, the text of the list, stats and detail responses contains neither `ad-secret-`, `ad-goal-` nor `12345`.
  - Over the limit: insert active account member rows for extra test people until active accounts exceed Plus `max_members` (read from `GET /api/admin/plans` or the store) → `over_limit` true in list and detail.
  - Held owner (`_hold_sql` on A's owner): the list row has `owner.held == true`, the family still listed.
  - `GET /api/admin/users/{A owner}` → `family == {id, name, role: "owner", members: 2, placeholders: 1}`; a person in no family → `family` null.
  - Every route as an unauthenticated caller → 401; no write method exists (`POST /api/admin/family-books` → 405).
- [ ] **Step 2: Run** `families` — expect 404s.
- [ ] **Step 3: Implement** the sql module, the router (registered in `main.py`), `FamilyRef` and the detail field.
- [ ] **Step 4: Run** `& $RESTART`; `families` PASS; `test_family.py`, `test_family_deletions.py` and `test_user_admin.py` still green.
- [ ] **Step 5: Commit** `feat(admin): family books routes with deleted items as counts only`.

### Task 6: Admin panel — deleting, Recently deleted and Restore

**Files:**
- Create: `admin/src/RecentlyDeleted.jsx`, `admin/src/deletedShared.js`, `admin/src/deletedShared.test.js`.
- Modify: `admin/src/api.js`, `admin/src/UserActions.jsx` (the delete pop-up ~240), `admin/src/UserDetail.jsx` (danger zone ~536), `admin/src/UsersList.jsx` (header), `admin/src/App.jsx` (users sub-view), `admin/src/refusals.js`, `admin/src/activityShared.js`.
- Design: `DeletedPeople.dc.html`, `PhoneDeletedPeople`, `DarkDeletedPeople`, `DialogDeleteUser.dc.html`, `Users.dc.html` (header link), `UserDetail.dc.html` (danger zone).

**Interfaces:**
- Produces `api.js`: `deleteUser(token, id, reason)` (body `{reason}` when given; `UserActions.jsx` uses it instead of its local one), `getDeletedUsers(token)`, `restoreUser(token, id)`, `removeUserNow(token, id, confirmEmail)`.
- Produces `deletedShared.js` (pure): `daysLeftText(n) -> '1 day' | 'N days' | 'Today'`; `daysTone(n) -> 'gold' | 'ink'` (gold at 7 or fewer); `deletedByText(item) -> name || email || 'a removed admin'`; `removalLine(iso) -> 'Removed for good on 18 Jan'` (Yangon date via `yangonTime.js`).
- `refusals.js` gains: `already_deleted: 'They were already deleted.'`, `not_deleted: 'They are not in Recently deleted any more.'`, `confirm_mismatch: 'That is not their email.'`.
- `activityShared.js` gains: `user_restored: 'User restored'`, `user_removed_for_good: 'User removed for good'` (and a new `user_held` is `'User deleted (held 30 days)'`; `deleted_user` keeps `'User deleted'` for the old permanent deletes).
- UI rules (spec section 1, "Panel"):
  - Delete pop-up: the spec's text; "Reason (optional)" `TextArea` max 200 with counter; "Type their email to confirm"; `useDiscardClose(reason or typed email non-empty, …)`; confirm sends the reason; the toast says "<email> deleted. You can restore them for 30 days.".
  - Danger zone text: "Hidden for 30 days, then removed for good. You can restore it from Recently deleted until then."
  - `UsersList` header: "Recently deleted" secondary button (icon `RotateCcw` or `Trash2`) only when `isSuperAdmin(role)` (pass `isSuper` from `App.jsx`).
  - `App.jsx`: `usersView` state (`'list' | 'deleted'`), set by the button, reset by `handleNavClick`; when `'deleted'` the users tab renders `lazy(() => import('./RecentlyDeleted'))` in `Suspense`, with the breadcrumb "Users › Recently deleted" going back to the list (and reloading it after a restore).
  - `RecentlyDeleted`: `PageHeader` eyebrow "People", title "Recently deleted", the spec's subtitle; `Card` "Deleted in the last 30 days" / "Hidden from the app and from Users. Removed for good when the days run out."; `DataTable` (desktop) / cards (phone): Person (initials, name, email), Plan badge, Removed for good in (`daysLeftText`, `daysTone`), Deleted by, Reason (or nothing when none), actions: "Restore" (confirm "Restore <name>? Their account and books come back as they are now. They sign in again themselves.") and an `ActionMenu` item "Remove for good now" (pop-up: "Remove <name> for good?" / "Their account, books, entries and goals are deleted now. This can't be undone." / "Type their email to confirm", `useDiscardClose`); `EmptyState` "Nobody was deleted in the last 30 days."; loading `Skeleton`, `ErrorState` with retry. Notes: "Restoring signs nothing back in by itself; they sign in again as usual." and "People who delete their own account in the app are removed at once and are not listed here." Errors through `actionErrorMessage`.

- [ ] **Step 1: Write `deletedShared.test.js`**: `daysLeftText(0) === 'Today'`, `(1) === '1 day'`, `(29) === '29 days'`; `daysTone(7) === 'gold'`, `(8) === 'ink'`; `deletedByText({deleted_by: null}) === 'a removed admin'`, `({deleted_by: {name: 'Su Myat', email: 'x'}}) === 'Su Myat'`, `({deleted_by: {name: '', email: 'su@x.com'}}) === 'su@x.com'`; `removalLine('2027-01-18T05:00:00Z') === 'Removed for good on 18 Jan'`. Run `npx vitest run` — fails (no module).
- [ ] **Step 2: Write `deletedShared.js`**; tests pass.
- [ ] **Step 3: Build** the api functions, the pop-up and danger-zone changes, the header button, the `App.jsx` sub-view, `RecentlyDeleted.jsx`, the refusal and activity names.
- [ ] **Step 4: Check** `npm run lint`, `npx vitest run`, `npm run build` pass (main chunk < 500 kB; `RecentlyDeleted` is its own chunk); the mojibake search is clean.
- [ ] **Step 5: Commit** `feat(admin): Recently deleted with restore, and the delete pop-up says what really happens`.

### Task 7: Admin panel — Currencies page

**Files:**
- Create: `admin/src/Currencies.jsx`, `admin/src/CurrencyDialog.jsx`, `admin/src/currenciesShared.js`, `admin/src/currenciesShared.test.js`.
- Modify: `admin/src/api.js`, `admin/src/nav.js`, `admin/src/nav.test.js`, `admin/src/App.jsx`, `admin/src/refusals.js`, `admin/src/activityShared.js`.
- Design: `Currencies.dc.html`, `ModCurrencies`, `PhoneCurrencies`, `DarkCurrencies`.

**Interfaces:**
- Produces `api.js`: `getAdminCurrencies(token)`, `addCurrency(token, body)`, `updateCurrency(token, code, body)`, `reorderCurrencies(token, codes)`.
- Produces `currenciesShared.js` (pure): `parseAliases(text) -> string[]` (split on commas and new lines, trim, lowercase, drop empties and duplicates); `aliasesText(list) -> 'a, b'`; `checkCurrency(draft, { isNew }) -> { field: message }` (code three letters when new; symbol 1-5; name 1-40; Myanmar ≤ 40; decimals 0-4 when new; ≤ 20 words of ≤ 20 characters); `moveCode(codes, code, delta) -> string[]` (unchanged at the ends); `currencyChanges(before, draft) -> object` (only the changed fields, for `PATCH`).
- `nav.js`: `{ id: 'currencies', label: 'Currencies', icon: Coins }` in the App group after Plans; `nav.test.js` `TAB_IDS` and the label list updated.
- `App.jsx`: `const Currencies = lazy(() => import('./Currencies'))`, rendered for `activeTab === 'currencies'` in `Suspense`.
- `refusals.js` gains: `currency_exists: 'A currency with that code already exists.'`, `alias_taken: 'Another currency already uses that word.'` (the pop-up names the word and currency from `detail.alias` / `detail.currency`), `last_active: 'At least one currency must stay on.'`, `signup_currency: 'New accounts start in this currency, so it stays on.'`, `currency_not_found: 'That currency no longer exists.'`.
- `activityShared.js` gains: `currency_created: 'Currency added'`, `currency_updated: 'Currency changed'`, `currency_switched_off: 'Currency switched off'`, `currency_switched_on: 'Currency switched on'`, `currencies_reordered: 'Currencies reordered'`.
- UI rules: `PageHeader` eyebrow "App", title "Currencies", "The currencies people can use, their signs and names, and the words voice entry and Ko Toe Pwar understand for each."; card "Currencies" / "In this order in every currency picker." (write roles: " Use the arrows to reorder."); "Add currency" (write roles). Table: Order (arrows, write roles), Code (upper case), Sign, Name with the Myanmar name under it, Decimals, Words (grey chips), On (`Switch` for write roles, a Badge "On"/"Off" for moderators), Edit (write roles). Phone: one card per currency. The spec's note under the card. `CurrencyDialog` (add and edit; `useDiscardClose`): Code and Decimals only when adding, with the hint "Decimals can't be changed later: amounts already kept in it would change."; Sign, Name, Myanmar name, "Words voice entry understands" (`TextArea`, one per line or comma-separated, shown as chips); adding also notes "Numbers & times has no amounts for a new currency until you set them." Switching off asks first ("Switch off <name>? Everything already in it keeps working; people can't pick it for anything new."). No gold price card. Errors through `actionErrorMessage`.

- [ ] **Step 1: Write `currenciesShared.test.js`**: `parseAliases(' Ks, kyat\nKS ,, ') ` equals `['ks', 'kyat']`; `aliasesText(['a','b']) === 'a, b'`; `checkCurrency({code: 'x1', symbol: '', name: 'n', decimals: 5, aliases: []}, {isNew: true})` has `code`, `symbol`, `decimals`; an edit draft without code/decimals has no such keys; 21 words → `aliases`; `moveCode(['mmk','usd','thb'], 'usd', -1)` equals `['usd','mmk','thb']`, `('mmk', -1)` unchanged; `currencyChanges({symbol:'$', name:'A', name_my:null, aliases:['a'], active:true}, {symbol:'$', name:'B', name_my:'', aliases:['a'], active:true})` equals `{name: 'B'}`. Update `nav.test.js`. Run — fails.
- [ ] **Step 2: Implement** the helpers and the nav item; tests pass.
- [ ] **Step 3: Build** the api functions, `Currencies.jsx`, `CurrencyDialog.jsx`, the lazy route, the refusal and activity names.
- [ ] **Step 4: Check** `npm run lint`, `npx vitest run`, `npm run build` pass (main chunk < 500 kB); the mojibake search is clean.
- [ ] **Step 5: Commit** `feat(admin): Currencies page`.

### Task 8: Admin panel — Family books page and the family on a person's page

**Files:**
- Create: `admin/src/FamilyBooks.jsx`, `admin/src/FamilyBookDetail.jsx`, `admin/src/familyBooksShared.js`, `admin/src/familyBooksShared.test.js`.
- Modify: `admin/src/api.js`, `admin/src/nav.js`, `admin/src/nav.test.js`, `admin/src/App.jsx`, `admin/src/UserDetail.jsx`, `admin/src/refusals.js`.
- Design: `FamilyBooks.dc.html`, `ModFamilyBooks`, `PhoneFamilyBooks`, `DarkFamilyBooks`, `UserDetail.dc.html` (Books card line "Open in Family books").

**Interfaces:**
- Produces `api.js`: `getFamilyBookStats(token)`, `getFamilyBooks(token, params)`, `getFamilyBook(token, id)`.
- Produces `familyBooksShared.js` (pure): `membersText(row) -> '4 + 1 placeholder' | '5' | '2 · read-only' | '3 + 2 placeholders · read-only'`; `roleLine(member) -> 'Owner · their plan covers the family' | 'Admin · invites and manages members' | 'Member' | 'Placeholder · no account' | 'Left <date>'` (former); `deletionsText(d) -> '7 in the last 30 days: 5 entries, 1 goal, 1 budget' | 'Nothing deleted in the last 30 days'` (kinds with 0 left out, singular/plural); `inviteStatusText(inv) -> 'Waiting · expires 28 Dec' | 'Expired 10 Dec' | 'Accepted' | 'Declined' | 'Cancelled'`; `averageText(n) -> '2.8'`.
- `nav.js`: `{ id: 'family-books', label: 'Family books', icon: UsersRound }` in the People group after Upgrade requests; `nav.test.js` updated.
- `App.jsx`: `const FamilyBooks = lazy(() => import('./FamilyBooks'))` for `activeTab === 'family-books'`, kept mounted (hidden) while a person opened from it is shown, like AI usage (`openUserById(id, 'family-books')` and a `UserDetail` with `backLabel="Family books"`); `openFamily(familyId)` switches to the tab with that family open (used by `UserDetail`'s new `onOpenFamily` prop).
- `refusals.js` gains `family_not_found: 'That family book no longer exists.'`.
- UI rules (spec section 3, "Panel"); read-only for every role (no buttons but navigation):
  - Header eyebrow "People", title "Family books", "Shared books, who’s in them and on which plan. Help with ownership, members, read-only books and “who deleted this?” questions." Four `StatCard`s: "Family books" (count, "<members> members in all"), "Average size" ("Members per book"), "Read-only" ("Owner isn't on Plus or Pro"), "Items deleted" ("By members, last 30 days").
  - Plan `Segmented` All / Pro / Plus / Free and a search box ("Family or owner name"); table (desktop) / cards (phone): Family book, Owner (name; email under it as given), Plan badge, Members (`membersText`, an "Over the plan's limit" gold badge when `over_limit`), Entries, Last entry (Yangon date, or nothing), Open. "Load more" when a page is full. `EmptyState`, `Skeleton`, `ErrorState`.
  - `FamilyBookDetail` (replaces the list with a back link "Family books"): name, "Started <date> · <currency name>", plan badge; Members card with initials, name, `roleLine`, role badge; "Open owner" (`openUserById`; when `owner.held`, a grey "Deleted" badge instead); "AI cost this month: $0.0123"; card "Recently deleted in this book" / "Helps answer “who deleted my entry?”" with `deletionsText`, a "By who" list ("Ko Ko Maung · 3"), and "Each item is listed for the family in the app under Family › Deleted items."; card "Invites" / "<family name>" with Sent to (email as given; "as <linked name>" when linked), Status (`inviteStatusText`), Invited by — no buttons.
  - `UserDetail`: when `user.family`, a line "<name> · <Role> · <membersText>" with "Open in Family books" (`onOpenFamily`), shown to every role.

- [ ] **Step 1: Write `familyBooksShared.test.js`**: `membersText({members: 4, placeholders: 1, read_only: false}) === '4 + 1 placeholder'`, `({members: 2, placeholders: 0, read_only: true}) === '2 · read-only'`, `({members: 3, placeholders: 2, read_only: true}) === '3 + 2 placeholders · read-only'`; `roleLine({kind: 'placeholder', status: 'active'}) === 'Placeholder · no account'`, owner and admin lines as above; `deletionsText({total: 7, by_type: {entry: 5, move: 0, goal: 1, budget: 1}})` equals the example, `({total: 0, by_type: {}})` → the "Nothing" text, `({total: 1, by_type: {goal: 1}})` → `'1 in the last 30 days: 1 goal'`; `inviteStatusText({status: 'expired', expires_at: '2026-12-10T03:00:00Z'}) === 'Expired 10 Dec'`, `({status: 'accepted'}) === 'Accepted'`; `averageText(2.8333) === '2.8'`. Update `nav.test.js`. Run — fails.
- [ ] **Step 2: Implement** the helpers and the nav item; tests pass.
- [ ] **Step 3: Build** the api functions, `FamilyBooks.jsx`, `FamilyBookDetail.jsx`, the `App.jsx` wiring, the `UserDetail` line.
- [ ] **Step 4: Check** `npm run lint`, `npx vitest run`, `npm run build` pass (main chunk < 500 kB); the mojibake search is clean. The controller then checks every screen of Tasks 6-8 on the local stub (light, dark, 390 px phone, moderator; Recently deleted as a super admin).
- [ ] **Step 5: Commit** `feat(admin): Family books page, read-only, with deleted items as counts`.

---

## If the owner picks Option A (delete stays permanent)

Replace Tasks 1-3 with Task 1A, and in Task 6 drop Restore, "Remove for good now", the hold wording and the `not_deleted` / `already_deleted` / `confirm_mismatch` refusals. No migration this round.

### Task 1A: A reason on the delete, and a read-only Recently deleted list

**Files:** Modify `backend/admin_routes.py` (`delete_user`), `backend/main.py`; Create `backend/deleted_users_routes.py`; `e2e/test_admin_data.py` (section `deleted_log` instead of `hold`, `restore`, `purge`).

**Interfaces:**
- `DELETE /api/admin/users/{id}` (super) takes the optional `DeleteUserBody(reason)` (as Task 2) and stays a permanent delete; its log details become `"Deleted user and all associated data"` + `"; reason: <reason>"`.
- `GET /api/admin/deleted-users` (super) → `{"items": [{email, deleted_at, deleted_by: {id, email, name | null}, reason}]}` from `admin_action_logs` rows with `action = 'deleted_user'` in the last 30 days, newest first (`reason` parsed back from the details after `"; reason: "`); no restore routes.

- [ ] **Step 1: Write the failing tests** (section `deleted_log`): moderator/admin → 403; a super delete with a reason → the person is gone at once (as today) and listed with the reason; a delete 31 days ago (log row timestamp set by SQL) is not listed; a self-delete is not listed.
- [ ] **Step 2: Run** — expect failures. **Step 3: Implement.** **Step 4: Run** `& $RESTART`; `deleted_log` PASS; `test_user_admin.py`, `test_family.py` green.
- [ ] **Step 5: Commit** `feat(admin): a reason on deletes and a read-only Recently deleted list`.

Task 6 then builds `RecentlyDeleted` as a read-only list (Person = email, Deleted, Deleted by, Reason) with the subtitle "Accounts an admin deleted in the last 30 days. Deleting is permanent: nothing here can be brought back.", keeps the delete pop-up's "This can't be undone." wording, and adds only the Reason field.
