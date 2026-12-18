# Admin redesign Step 2, Round A: a person — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Moderators never get a full email; admins see and fix a person's sign-in, trial, stuck AI work and plan refresh, keep private notes, tag people, act on several ticked people at once and download the list as CSV.

**Architecture:** Server first (Tasks 1-7), each task one e2e section in a new suite `e2e/test_admin_people.py`, then the admin panel (Tasks 8-9) on the Step 1 kit. Masking is one helper in `admin_utils.py` applied where responses are built. New routes live in `user_admin_routes.py` (single-person actions), two small new routers (notes, tags), and a new `users_bulk_routes.py` (bulk, count, CSV) that is registered **before** `admin_router` so `GET /api/admin/users/export.csv` is not taken by `GET /api/admin/users/{user_id}`. Three chained Alembic revisions (sign-in time, notes, tags).

**Tech Stack:** FastAPI + SQLAlchemy Core (asyncpg) on Postgres, Alembic; React 19 + Vite + Tailwind admin panel with Vitest; e2e suites in `e2e/` against the local stub.

**Spec:** `docs/superpowers/specs/2026-12-19-admin-step2-round-a-design.md` (binding). Design screens: `docs/admin-redesign/screens/` (`Users`, `UserDetail`, `ModUsers`, `ModUserDetail`, `PhoneUsers`, `PhoneUserDetail`, `DarkUsers`, `DarkUserDetail`, `DialogTrialDays`, `DialogExport`, `DialogSendMessage`), explained in `docs/admin-redesign/HANDOFF.md`.

## Global Constraints

- Work only in the worktree `C:\projects\Flow-wt\admin-step2-a` (branch `admin-step2-a`). Shell: PowerShell only (Git Bash crashes). Never open or print `.env*` or any secret file.
- Roles: `super_admin` > `admin` > `moderator`. "Every new write route is `require_admin_or_super`; every new read route `require_moderator_or_above` unless said otherwise. Every write is logged through `admin_utils.log_admin_action` (or the file's local `_log`)."
- Mask: "`<first two characters of the local part>•••@<domain>` (one character when the local part has 1–2 characters)", e.g. `ma•••@gmail.com`. The dots are three U+2022. Admin emails (who did what) are never masked.
- Search: "for moderators, the users search matches names, and an email only when the search text equals the whole email (case-insensitive). Admins and super admins keep substring email search."
- `reset_locked_until` "is `password_resets.locked_until` when it is in the future, else null".
- Trial days: body `{days: int 1..90}`; 409 `{code:"no_trial"}` unless the open period is a trial that hasn't ended; "records **no payment**, keeps plan history intact"; logged `user_trial_extended` with old and new end.
- Fix it: stuck = `custom_insights.status='pending'` "older than 5 minutes"; 409 `{code:"nothing_stuck"}`; logged `user_stuck_report_released`. Regenerate: returns 202; "once per person per 24 hours (409 `{code:"too_soon", retry_at}`)"; logged `user_insight_regenerated`. Refresh: silent `{"type":"subscription_updated"}`; returns `{devices: n}`; logged `user_plan_refresh_sent`.
- Notes: "body (text, 1–2000 characters after trimming)"; PATCH author only; DELETE author or any super admin; all roles read, write roles add; "Logs record that a note was added/edited/deleted, never its text."
- Tags: "name (1–24 characters, unique case-insensitively), tone (`jade|gold|blue|red|grey`)"; seed **Tester** (blue), **VIP** (gold), **Shop owner** (jade).
- Bulk: `{user_ids: [1..100 ids], action, ...}`; actions `message`, `give_plan` `{plan: "plus"|"pro", until: date}` with "amount received 0", `extend_plan` `{months: 1..12}` "only for people on a paid (non-trial) plan", `add_tag` / `remove_tag` `{tag_id}`; response `{done: [ids], failed: [{id, reason}]}`; "one failure does not stop the rest"; "only the ticked rows on screen can be acted on (max 100)".
- CSV: write roles; "Up to 10,000 rows. Columns: Name, Email, Plan, Plan ends, Trial ends, Language, Currency, Joined, Last active, Transactions, Tags, Suspended. Dates in Yangon time (`YYYY-MM-DD HH:MM`)." "UTF-8 with BOM". "Cells starting with `= + - @` (or tab/CR) get a leading `'`". "File name `toe-pwar-users-YYYY-MM-DD.csv`. Logged `users_exported` with filters and row count."
- Anti-goals: "Admins never read, add, edit or delete anyone's entries, budgets, goals or accounts." No AI spend or mass action without the admin seeing what will happen first. "Nothing a moderator can use to learn a full email (including search probing)." No app change.
- Admin UI: only the Step 1 kit (`admin/src/kit`) and its colour tokens — no new colours, no raw hex, no `dark:` classes; every screen works in light, dark and phone (< 768 px, no sideways page scroll); write controls hidden when `canWrite(role)` is false.
- Source files stay UTF-8. Edit only with the Edit/Write tools; never rewrite source with PowerShell `Get-Content`/`Set-Content`. Before each commit search the changed files for `â€`, `Â`, `Ã` (mojibake) and fix any hit.
- Migrations: one chained revision per task that needs one; frozen SQL / `op` calls only (never import app code); `tables.py` mirrors them exactly; style of `backend/alembic/versions/20261214_f9b3d5a7c1e4_notification_label.py`; file name `YYYYMMDD_<rev>_<slug>.py`.
- Git: commit messages end with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; write the message to a file with the Write tool and `git commit -F <file>`. Never stage `.claude/`, `docs/category-list-proposal.md`, `progress.md`, `admin/dist/` or `frontend/{linux,macos,windows}` generated files. Nothing is pushed.

## Commands

- `$S = 'C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad'`; `$PY = "$S\venv\Scripts\python.exe"`; `$WT = 'C:\projects\Flow-wt\admin-step2-a'`.
- Stub: `127.0.0.1:8765`, Postgres `127.0.0.1:54329`, database `flow_e2e`. The controller's `restart_stub.ps1` points at `C:\projects\Flow` (main), not this worktree: **the controller gives you a worktree-pointing copy at dispatch; it is called `$RESTART` here.** Restart after any backend or `e2e/stubenv.py` change: `& $RESTART`; after adding or editing a revision file: `& $RESTART -Fresh` (drops the DB and migrates to head).
- Downgrade check for a new revision: `$env:DATABASE_URL = 'postgresql://flow@127.0.0.1:54329/flow_e2e'; Set-Location $WT\backend; & $PY -m alembic downgrade -1; & $PY -m alembic upgrade head`, then `& $RESTART`.
- One section of the new suite: `Set-Location $WT\e2e; $env:E2E_FAKE_AI = '1'; $env:PYTHONIOENCODING = 'utf-8'; & $PY -u test_admin_people.py <section> [section ...]` — pass = exit 0 and no `[BUG]` line. Existing suites the same way (`test_user_admin.py actions list grant`, `test_auth_codes.py`, `test_plan_history.py`, `test_app_control.py`).
- Admin: `Set-Location $WT\admin; npm run lint; npx vitest run; npm run build`.

## Review Focus

1. **Moderator exact-email search with odd case and spaces** (`"  Ma.Ung+x@Gmail.COM "` for a stored mixed-case address): found, shown masked as `Ma•••@Gmail.COM`; a search of the same address minus one character finds nobody (Task 1 test).
2. **Two admins press "Write this week's insight again" at the same moment**: exactly one 202 and one 409 `too_soon`, one insight written, one log entry (Task 4 test).
3. **A trial already past its end that the expiry job hasn't closed yet** (`ends_at < now`, `ended_at` null): 409 `no_trial`, nothing changes; two extensions in a row add up (Task 3 test).
4. **A bulk list with the same id twice, an unknown id and a suspended person**: each id handled once, `not_found` / `user_suspended` in `failed`, the rest done, no 500 (Task 7 test).
5. **CSV cells with commas, quotes, line breaks, Myanmar text and formula starts** (`=1+1`, `+95…`, `-x`, `@x`, tab, CR): one row per person, quoted correctly, formula cells prefixed with `'`, BOM present, Myanmar intact (Task 7 test).

## Rulings on gaps between the spec and the code (to report to the owner)

1. `GET /api/admin/users/export.csv` (and the new `/users/count`) would be caught by `GET /api/admin/users/{user_id}`: they live in a new router registered before `admin_router`.
2. The export pop-up must show a row count and the list has none: new `GET /api/admin/users/count` (write roles).
3. The only app sign-in path is `POST /api/auth/login`; it alone writes `last_sign_in_at`.
4. `_otp_request_limiter` cannot forget a key: a `forget` method is added.
5. Trial reminders are de-duplicated by `plan_periods.reminder_soon_at` / `reminder_last_at`: extending a trial clears both.
6. The 24-hour regenerate limit is read from the Activity log under the user row lock; the generator is called through `insights_service` (`main._generate_insight` would be a circular import); no allowance is used, the AI cost is the person's; refused while suspended or while reports are paused.
7. App control's maintenance testers list (moderator-readable, not in the spec's list) is masked too.
8. Bulk message uses the single route's fields `{title, message, notification_type}`; `extend_plan` is a gift (0) like `give_plan`; `until` means the end of that day in Yangon; a lifetime plan can't be extended.
9. The trial pop-up's "Reason" is an optional `reason` written to the log; its "They get a notice" line is not built (the spec sends only the silent refresh).
10. Seeded tags have fixed ids (`tester`, `vip`, `shop-owner`); the e2e table reset keeps `admin_tags`.
11. The export pop-up lists the spec's columns (no phone numbers, which don't exist).

---

### Task 1: Email masking and the moderator search rule

**Files:**
- Modify: `backend/admin_utils.py`, `backend/admin_routes.py` (`get_all_users` ~682, `get_user_detail` ~722, `build_user_detail` ~738, `get_users_ai_usage` ~1335, `get_all_feedback` ~1569), `backend/sql/users.py` (`admin_list` ~123), `backend/sql/ai_usage.py` (`_labels` ~110, `per_user_stats` ~141), `backend/plans_admin_routes.py` (`_request_row` ~205, `list_upgrade_requests` ~245), `backend/user_admin_routes.py` (`update_user_profile` caller of `build_user_detail`), `backend/app_control_routes.py` (`get_app_control` ~71), `e2e/run_backend_suite.py` (add `test_admin_people` to `SUITES` and `PRINT_ONLY`).
- Create: `e2e/test_admin_people.py`.

**Interfaces:**
- Produces: `admin_utils.MASK = "•••"`; `admin_utils.mask_email(email: Optional[str]) -> Optional[str]`; `admin_utils.email_for(role: str, email: Optional[str]) -> Optional[str]` (full for `admin`/`super_admin`, masked for any other role).
- Produces: `users_db.admin_list(search, subscription_type, skip, limit, now=None, sort="newest", status=None, *, exact_email: bool = False)`. Its WHERE clauses move into `users_db._admin_conditions(search, subscription_type, status, now, exact_email) -> list`. (Task 6 adds a `tag` keyword to both; Task 7's count reuses `_admin_conditions`.)
- Produces: `build_user_detail(user: dict, *, role: str) -> UserDetailResponse` (required keyword; email via `email_for`). `_request_row(row: dict, role: str = "super_admin")`. `ai_usage_db.per_user_stats(start, end, sort_by, skip, limit, *, email_view: Callable[[str], str] = lambda e: e)`, applied to every e-mail `_labels` emits, the family label included (`"Family book · owner " + email_view(owner_email)`).
- Produces (tests): `e2e/test_admin_people.py` with `PREFIX = "ap-"`, `BASE = "http://127.0.0.1:8765"`, and helpers copied from `e2e/test_user_admin.py`: `check`, `_backend_async`, `_admin(c, role) -> (headers, admin_id)`, `_person(c, made, label, verified=True) -> {id, email, h}`, `_cleanup`, `_detail`, `_add_device`, `_pushes_to`, `_logs`; `SECTIONS` dict and `main()` as there; sections added per task: `mask`, `signin`, `trial`, `fix`, `notes`, `tags`, `bulk`, `csv`, `clean` (last).

- [ ] **Step 1: Write the failing tests** (section `mask`):
  - In-process: `mask_email("maung@gmail.com") == "ma•••@gmail.com"`; `"ab@x.com" -> "a•••@x.com"`; `"a@x.com" -> "a•••@x.com"`; `"Ma.Ung+x@Gmail.COM" -> "Ma•••@Gmail.COM"`; `"no-at-sign" -> "•••"`; `"" -> ""`; `None -> None`. `email_for("moderator", e) == mask_email(e)`, `email_for("admin", e) == e`, `email_for("super_admin", e) == e`, `email_for("weird", e) == mask_email(e)`.
  - A person whose name differs from the email's random part (`_person` label as name; the `uuid` hex is only in the email). Moderator `GET /api/admin/users?search=<name>`: the row's `email == mask_email(email)`; admin: full email.
  - Moderator search by the hex part only → `[]`; admin → `[person]`. Moderator search by the whole email upper-cased with two spaces each side → `[person]` (masked). Moderator search by the email minus its last character → `[]`. Review Focus 1: store the address `ap-Ma.Ung+<hex>@Gmail.COM` via SQL and repeat.
  - Moderator `GET /api/admin/users/{id}` → `email` masked; admin → full.
  - Upgrade request (make one with the app route, as `e2e/plans_upgrade_request_checks.py` does): moderator `GET /api/admin/upgrade-requests` row `email` masked; admin full.
  - Feedback (the person posts via the app's feedback route, as `test_user_admin.section_logs` does): moderator `GET /api/admin/feedback` row `user_email` masked.
  - AI usage: insert an `ai_usage` row for the person this month (as `test_user_admin._fill` does) → moderator `GET /api/admin/ai-usage/users` row `user_email` masked; and for a family book the person owns (create the family via the app route as `e2e/test_family.py` does; insert an `ai_usage` row with that `book_id`, `user_id` NULL) → `user_email == "Family book · owner " + mask_email(email)`; admin sees the full address in both.
  - App control: admin reads `GET /api/admin/app-control`, `PUT`s it back with `maintenance.testers = [person email]`; moderator `GET` → testers masked; admin → full; restore the original settings in `finally`.
- [ ] **Step 2: Run** `& $PY -u test_admin_people.py mask` — expect `[BUG]` lines / ImportError for `mask_email`.
- [ ] **Step 3: Implement** the helpers and apply them in every place listed in Files; moderator search: `exact_email=True` gives `strpos(lower(name), needle) > 0 OR lower(email) = needle` (needle = stripped, lower-cased search). `get_app_control` maps `settings["maintenance"]["testers"]` through `email_for` (a copy; never the stored snapshot). Register the suite in `run_backend_suite.py`.
- [ ] **Step 4: Run** `& $RESTART`, then `test_admin_people.py mask` (all PASS) and `test_user_admin.py actions list grant`, `test_app_control.py` (still green).
- [ ] **Step 5: Commit** `feat(admin): moderators get masked emails and exact-email search only`.

### Task 2: Sign-in card (last sign-in, lockout, unlock)

**Files:**
- Create: `backend/alembic/versions/20261219_b5d9e3f7a2c4_last_sign_in.py` (`revision = 'b5d9e3f7a2c4'`, `down_revision = 'a8c4e2f6d1b9'`): add `users.last_sign_in_at timestamptz NULL`; downgrade drops it.
- Modify: `backend/sql/tables.py` (users: `Column("last_sign_in_at", TS)` after `verified_via`), `backend/auth_routes.py` (`_SlidingWindowRateLimiter` ~78, `login` ~340), `backend/sql/auth_codes.py`, `backend/admin_models.py`, `backend/admin_routes.py` (`build_user_detail`), `backend/user_admin_routes.py`, `e2e/test_admin_people.py`.

**Interfaces:**
- Produces: `_SlidingWindowRateLimiter.forget(key: str) -> None`; `auth_routes.forget_reset_requests(email: str) -> None` (forgets `_normalize_email(email)` in `_otp_request_limiter`).
- Produces: `auth_codes_db.unlock_resets(user_id: str, now: datetime) -> bool` — one UPDATE of the person's `password_resets` row setting `locked_until=NULL, attempts=0, attempts_since=NULL` WHERE `locked_until > now`; True when a row changed.
- Produces: `admin_models.SignInInfo(is_verified: bool, verified_at: Optional[datetime], last_sign_in_at: Optional[datetime], reset_locked_until: Optional[datetime])`; `UserDetailResponse.sign_in: Optional[SignInInfo] = None`.
- Produces: `POST /api/admin/users/{user_id}/unlock-reset-codes` (write) → `{"unlocked": true}`; 409 `{code: "not_locked", message}`; logs `user_reset_codes_unlocked`.
- Ruling: the only app sign-in path is `POST /api/auth/login` (no Google sign-in exists). It sets `last_sign_in_at = now` only after the password, suspension and verified checks pass. Register, verify-email and `renew-session` don't touch it.

- [ ] **Step 1: Write the failing tests** (section `signin`):
  - After `_person` (which logs in): `users.last_sign_in_at` within 60 s of now. A wrong-password login and an unverified person's login (403) leave it unchanged / NULL. `POST /api/auth/renew-session` leaves it unchanged.
  - Detail (moderator and admin): `sign_in == {is_verified: True, verified_at: <as stored>, last_sign_in_at: <set>, reset_locked_until: None}`.
  - Admin sends a reset code (`POST /users/{id}/reset-code` → 200), then SQL sets `locked_until = now()+30 min, attempts = 5, attempts_since = now()`: detail `reset_locked_until` equals it; with `locked_until = now()-1 min` it is `None`.
  - Moderator `POST unlock-reset-codes` → 403. Admin → 200 `{"unlocked": true}`; row has `locked_until`, `attempts_since` NULL and `attempts` 0; one `user_reset_codes_unlocked` log row. Immediately `POST reset-code` again → 200 (the limiter was forgotten; without it this was 409 `recent`).
  - Second unlock → 409 `not_locked`; a lock in the past → 409 `not_locked`; no `password_resets` row → 409 `not_locked`; unknown user → 404.
- [ ] **Step 2: Run** `signin` — expect failures.
- [ ] **Step 3: Implement**: the revision; `tables.py`; `forget`/`forget_reset_requests`; `unlock_resets`; login write via `users_db.update_user(user["_id"], last_sign_in_at=now)`; `build_user_detail` reads `auth_codes_db.get_reset("user", id)` for `reset_locked_until`; the route in `user_admin_routes.py` (404 via `_person`, 409 via `_conflict`, then `forget_reset_requests(user["email"])`, then `_log`).
- [ ] **Step 4: Run** `& $RESTART -Fresh`; the downgrade check; `signin` PASS; `test_auth_codes.py` and `test_user_admin.py guard recovery` still green.
- [ ] **Step 5: Commit** `feat(admin): sign-in card data and unlocking reset codes`.

### Task 3: Give more trial days

**Files:**
- Modify: `backend/sql/plan_periods.py`, `backend/admin_routes.py` (extract the push block of `apply_plan` ~866-890), `backend/user_admin_routes.py`, `e2e/test_admin_people.py`.

**Interfaces:**
- Produces: `periods_db.extend_trial(user_id: str, days: int, now: datetime) -> Optional[Tuple[datetime, datetime]]` — inside `transaction()`: `users_db.lock_user`, `current(user_id, lock=True)`; None unless that period has `source == 'trial'` and `ends_at > now`; else UPDATE that row `ends_at = ends_at + days`, `reminder_soon_at = NULL`, `reminder_last_at = NULL`; returns `(old_end, new_end)`. Clearing both stamps is how the trial reminders (`subscription_service.send_trial_reminders`, de-duplicated by `claim_reminder` on those columns) can go out again for the new end.
- Produces: `admin_routes.push_plan_refresh(user_id: str, plan: str) -> int` — the silent `{"type": "subscription_updated", "subscription_type": plan}` to `devices_db.active_tokens`, deletes unregistered tokens, never raises, returns the success count. `apply_plan` uses it (`fcm_refresh_sent = count > 0`).
- Produces: `POST /api/admin/users/{user_id}/trial-days` (write), body `TrialDaysBody(days: int 1..90, reason: Optional[str] <= 200 chars, stripped)` (extra=forbid) → `{"trial_ends_at": iso, "previous_ends_at": iso, "devices": n}`; 409 `{code: "no_trial"}`; log `user_trial_extended`, details `"<old ISO> -> <new ISO> (+N days)"` plus `"; <reason>"` when given.
- Ruling: `reason` is optional (the design's "Reason (for the Activity log)" field). The design's "They get a notice in the app" is not built: the spec sends only the silent refresh.

- [ ] **Step 1: Write the failing tests** (section `trial`):
  - `set_plan_sql(uid, "plus", in_days(5), trial=True)`, a device token, `reminder_soon_at = now()` on the period. Admin `POST {days: 14}` → 200; new end = old + 14 days (±1 s); same period id, `source = 'trial'`, `ended_at` NULL; both reminder stamps NULL; `payments` count for the person unchanged (0); `plan_periods` count unchanged; detail `trial_ends_at` = new end, `effective_plan == "plus"`; one `fcm_send` to the token with `type == "subscription_updated"`; log details contain both ISO dates.
  - Review Focus 3: a second `POST {days: 7}` → end = old + 21 days. A trial with `ends_at = in_days(-1)` and still open → 409 `no_trial`, row unchanged.
  - 409 `no_trial` for a free person and for `set_plan_sql(uid, "plus", in_days(30))` (admin plan). 422 for `days` 0, 91, `"x"`, missing, and `reason` of 201 characters. Moderator → 403. Unknown user → 404.
- [ ] **Step 2: Run** `trial` — expect failures.
- [ ] **Step 3: Implement** `extend_trial`, `push_plan_refresh` (refactor `apply_plan` to call it), the route.
- [ ] **Step 4: Run** `& $RESTART`; `trial` PASS; `test_plan_history.py` and `test_user_admin.py grant` still green.
- [ ] **Step 5: Commit** `feat(admin): give a person on a trial more days`.

### Task 4: "Fix it" tools

**Files:**
- Modify: `backend/sql/custom_insights.py`, `backend/custom_insights_service.py` (~464), `backend/sql/admins.py`, `backend/admin_models.py`, `backend/admin_routes.py` (`build_user_detail`), `backend/user_admin_routes.py`, `e2e/test_admin_people.py`.

**Interfaces:**
- Produces: `ci.pending_in(book_ids: Sequence[str]) -> List[dict]` (pending rows of those books, oldest first) and `ci.fail_pending(report_ids: Sequence[str], now: datetime) -> List[dict]` (UPDATE … SET status='failed', completed_at=now WHERE id IN ids AND status='pending' RETURNING *).
- Produces: `custom_insights_service.person_pending(user_id: str) -> List[dict]` — pending rows of the person's personal book, plus pending rows of their active family's book whose `_family_asker(row) == user_id` (membership via `families_db.active_membership`, book via `books_db.family_book_id`). `release_stuck_for(user_id: str, now: datetime) -> int` — the rows of `person_pending` created before `now - RELEASE_AFTER` (`RELEASE_AFTER = timedelta(minutes=5)`) go through `fail_pending` and `_give_back` in one `transaction()`, then `_notify` each, exactly as `fail_stuck_reports` does; returns the count.
- Produces: `admins_db.last_action_at(action: str, target_user_id: str) -> Optional[datetime]`.
- Produces: `admin_models.FixInfo(stuck_report_since: Optional[datetime], weekly_insight_at: Optional[datetime], insight_regenerate_after: Optional[datetime])`; `UserDetailResponse.fix: Optional[FixInfo] = None` — `stuck_report_since` = `created_at` of the oldest `person_pending` row (any age; the UI enables the button at 5 minutes); `weekly_insight_at` = `generated_at` of `insights_db.latest(personal_book, "weekly", real_only=True)`; `insight_regenerate_after` = last `user_insight_regenerated` log + 24 h when still in the future, else None.
- Produces routes (write), in `user_admin_routes.py`:
  - `POST /{user_id}/fix/release-stuck-report` → `{"released": n}`; 409 `{code: "nothing_stuck"}`; log details `"<n> report(s)"`.
  - `POST /{user_id}/fix/regenerate-insight` → **202** `{"queued": true, "retry_at": iso}`; 409 `{code: "too_soon", retry_at}`; 409 `{code: "user_suspended"}`; 409 `{code: "reports_paused"}` while `app_control.is_paused("reports")`. The 24 h check and the log write happen inside one `transaction()` holding `users_db.lock_user`, so a second request waits and then sees the first log row. The run is a `BackgroundTasks` task calling `insights_service.generate_weekly_insight(book_id, tz=await book_zone(book_id))` (not `main._generate_insight`: importing `main` would be circular), errors logged, never raised. No allowance is reserved; the AI cost is recorded as usual (the person's spend).
  - `POST /{user_id}/fix/refresh-plan` → `{"devices": push_plan_refresh(user_id, effective_plan(user))}`; log details `"<n> devices"`.
- Ruling: Release never re-runs AI work. "The person's rows" = their personal book's plus their family-book reports they asked for.

- [ ] **Step 1: Write the failing tests** (section `fix`). Make `custom_insights` rows and their counter use the way `e2e/plans_custom_insight_checks.py` does:
  - Pending report 10 min old holding one counted use: admin `release-stuck-report` → 200 `{"released": 1}`; row `failed` with `completed_at`; the counter back by one; a "not created" notification for the person; one log row. Again → 409 `nothing_stuck`.
  - Pending report 2 min old → 409 `nothing_stuck`, still pending; detail `fix.stuck_report_since` equals its `created_at`.
  - A family-book report 10 min old whose `counter_keys` 4th item is the person → released; another member's → stays pending.
  - Person with a transaction in last complete week (personal book): `regenerate-insight` → 202; within 30 s a new `insights` row (weekly, `is_placeholder` false) for the book; the person's `usage_counters` for `insight_weekly` unchanged; detail `fix.weekly_insight_at` = its `generated_at`, `fix.insight_regenerate_after` ≈ log time + 24 h. Again → 409 `too_soon` with that `retry_at`.
  - Review Focus 2: a fresh person, two `regenerate-insight` requests at once (two threads) → status codes sorted `[202, 409]`, one log row.
  - Suspended person → 409 `user_suspended`.
  - `refresh-plan` with two device tokens → `{"devices": 2}` and an `fcm_send` with `type == "subscription_updated"` to each; with none → `{"devices": 0}`; one log row each.
  - Moderator → 403 on all three; unknown user → 404.
- [ ] **Step 2: Run** `fix` — expect failures.
- [ ] **Step 3: Implement** the sql, service, admins and route pieces; `build_user_detail` fills `fix`.
- [ ] **Step 4: Run** `& $RESTART`; `fix` PASS; `test_jobs2.py` (sweeper) still green.
- [ ] **Step 5: Commit** `feat(admin): Fix it tools for stuck reports, the weekly insight and plan refresh`.

### Task 5: Private notes

**Files:**
- Create: `backend/alembic/versions/20261219_c6e1f4a8b3d5_admin_user_notes.py` (`revision = 'c6e1f4a8b3d5'`, `down_revision = 'b5d9e3f7a2c4'`), `backend/sql/admin_notes.py`, `backend/admin_notes_routes.py`.
- Modify: `backend/sql/tables.py`, `backend/main.py` (import and `include_router`), `e2e/test_admin_people.py`.

**Interfaces:**
- Table `admin_user_notes`: `id` Text PK; `user_id` Text FK users ON DELETE CASCADE NOT NULL; `admin_id` Text FK admins ON DELETE SET NULL; `admin_email` Text NOT NULL; `body` Text NOT NULL with CHECK `char_length(body) BETWEEN 1 AND 2000` (name `body_len`); `created_at` TS NOT NULL default now(); `edited_at` TS. Index `ix_admin_user_notes_user_id_created_at` on (user_id, created_at DESC); index on admin_id.
- Produces `sql/admin_notes.py`: `list_for(user_id, limit=200) -> List[dict]` (newest first, outer-joined `admins.name AS admin_name`); `insert(note: dict) -> dict`; `get(note_id) -> Optional[dict]`; `update_body(note_id, body, now) -> Optional[dict]`; `delete(note_id) -> bool`.
- Produces routes (router prefix `/api/admin`, tag `admin`): `GET /users/{user_id}/notes` (read) → `{"items": [Note]}`; `POST /users/{user_id}/notes` (write) → 201 Note; `PATCH /notes/{note_id}` (write, author only, else 403 `{code: "not_author"}`) → Note; `DELETE /notes/{note_id}` (write; author, or any super admin, else 403 `not_author`) → `{"deleted": true}`. Note = `{id, user_id, admin_id, admin_name, admin_email, body, created_at, edited_at, mine}` (`mine`: `admin_id == current admin`). Body model `NoteBody(body: str)` extra=forbid, stripped, 1–2000 → else 422. Logs `user_note_added` / `user_note_edited` / `user_note_deleted` with target user, details `"note <id>"` only.

- [ ] **Step 1: Write the failing tests** (section `notes`): POST `"  hello  "` → 201, body `"hello"`, `admin_email` = the admin's, `mine` true, `edited_at` null; body `""`, `"   "`, 2001 chars → 422; exactly 2000 → 201; Myanmar body `"မှတ်စု ၁"` reads back equal; two notes list newest first; moderator GET → 200 with `mine` false, POST → 403; author PATCH → 200, new body, `edited_at` set; another admin PATCH → 403 `not_author`, DELETE → 403; a super admin (not author) DELETE → 200; unknown note → 404 for PATCH and DELETE; unknown user → 404 for GET and POST; log rows exist and no log `details` contains the note text; deleting the admin (SQL) keeps the note with `admin_id` null, `admin_name` null, `admin_email` kept; deleting the person removes their notes.
- [ ] **Step 2: Run** `notes` — expect 404s.
- [ ] **Step 3: Implement** revision, table, sql module, router; register it in `main.py`.
- [ ] **Step 4: Run** `& $RESTART -Fresh`; downgrade check; `notes` PASS.
- [ ] **Step 5: Commit** `feat(admin): private notes on a person`.

### Task 6: Tags

**Files:**
- Create: `backend/alembic/versions/20261219_d7f2a5b9c4e6_admin_tags.py` (`revision = 'd7f2a5b9c4e6'`, `down_revision = 'c6e1f4a8b3d5'`), `backend/sql/admin_tags.py`, `backend/admin_tags_routes.py`.
- Modify: `backend/sql/tables.py`, `backend/sql/users.py` (`admin_list` and `_admin_conditions` gain `tag: Optional[str] = None`: EXISTS a `user_tags` row with that tag), `backend/admin_models.py`, `backend/admin_routes.py` (`get_all_users`, `build_user_detail`), `backend/main.py`, `e2e/pgcompat.py` (`reset_postgres` keeps `admin_tags`, like `plan_limits`), `e2e/test_admin_people.py`.

**Interfaces:**
- Tables: `admin_tags` — `id` Text PK, `name` Text NOT NULL, `tone` Text NOT NULL, `created_at` TS NOT NULL default now(); CHECK `char_length(name) BETWEEN 1 AND 24` (`name_len`), CHECK `tone IN ('jade','gold','blue','red','grey')` (`tone`); unique index `uq_admin_tags_lower_name` on `lower(name)`. `user_tags` — `user_id` FK users CASCADE, `tag_id` FK admin_tags CASCADE, `added_by_admin_id` Text FK admins SET NULL, `added_at` TS NOT NULL default now(); PK (user_id, tag_id); index on `tag_id`. Seed rows: `('tester','Tester','blue')`, `('vip','VIP','gold')`, `('shop-owner','Shop owner','jade')` (Ruling: fixed ids; new tags get a uuid).
- Produces `sql/admin_tags.py`: `list_with_counts() -> List[dict]` (by lower(name)); `get(tag_id)`; `get_many(ids) -> List[dict]`; `create(name, tone) -> dict` (IntegrityError on a taken name); `update(tag_id, name=None, tone=None) -> Optional[dict]`; `delete(tag_id) -> Optional[int]` (people it was on; None when missing); `tags_for_users(user_ids) -> Dict[str, List[dict]]` (each `{id, name, tone}`, by lower(name)); `set_for_user(user_id, tag_ids, admin_id) -> Tuple[List[str], List[str]]` (added, removed ids); `add(user_id, tag_id, admin_id) -> bool`; `remove(user_id, tag_id) -> bool` (True when changed).
- Produces `admin_models.TagRef(id: str, name: str, tone: str)`; `UserListResponse.tags: List[TagRef] = []`; `UserDetailResponse.tags: List[TagRef] = []`. The list adds **one** `tags_for_users` query per page (the statement count stays the same for any page size).
- Produces routes (prefix `/api/admin`): `GET /tags` (read) → `{"items": [{id, name, tone, count, created_at}]}`; `POST /tags` (write) `TagBody(name: str stripped 1..24, tone: Literal[...])` → 201 tag, 409 `{code: "tag_exists"}`; `PATCH /tags/{tag_id}` (write, `TagPatch` both optional, at least one) → tag, 409 `tag_exists`, 404; `DELETE /tags/{tag_id}` (write) → `{"removed_from": n}`; `PUT /users/{user_id}/tags` (write) `{tag_ids: List[str] <= 50}` → `{"tags": [TagRef]}`, unknown id → 404 `{code: "tag_not_found"}` with nothing changed, duplicates ignored. Logs: `tag_created` / `tag_updated` / `tag_deleted` (`"<name>, on <n> people"`), `user_tags_changed` (`"added: A, B; removed: C"`, only when something changed).
- Produces helpers for Task 7: `admin_tags_routes.add_user_tag(admin: dict, user: dict, tag: dict) -> bool` and `remove_user_tag(admin, user, tag) -> bool`, each logging `user_tag_added` / `user_tag_removed` when it changed something.
- `GET /api/admin/users?tag=<id>`: only people with that tag; an unknown id gives `[]`.

- [ ] **Step 1: Write the failing tests** (section `tags`): after `-Fresh` the three seeds are listed with their tones; POST `{"name": " Beta ", "tone": "red"}` → 201 name `"Beta"`; `"beta"` → 409 `tag_exists`; `""`, 25 chars, tone `"pink"` → 422; moderator GET 200, POST/PATCH/DELETE/PUT → 403; PATCH rename to `"vip"` → 409; recolour → 200; PUT `[beta, vip, vip]` → tags `[Beta, VIP]`; PUT `[vip, "nope"]` → 404 `tag_not_found` and the person still has `[Beta, VIP]`; PUT `[]` clears; list rows carry `tags`, `?tag=<beta>&search=<prefix>` returns only the tagged person, `?tag=nope` → `[]`; detail `tags`; GET `/tags` count for Beta = 1; DELETE Beta → `{"removed_from": 1}` and the person no longer has it; logs present.
- [ ] **Step 2: Run** `tags` — expect failures.
- [ ] **Step 3: Implement** revision (create tables, seed, downgrade drops both), tables, sql module, router, list/detail fields, `reset_postgres` keep-list.
- [ ] **Step 4: Run** `& $RESTART -Fresh`; downgrade check; `tags` PASS; `test_user_admin.py list` (fixed statement count) still green.
- [ ] **Step 5: Commit** `feat(admin): tags on people, a tag filter and tag management routes`.

### Task 7: Bulk actions, count and CSV download

**Files:**
- Create: `backend/users_bulk_routes.py`, `backend/users_csv.py`.
- Modify: `backend/user_admin_routes.py` (extract the body of `message_user` ~164), `backend/sql/users.py` (`admin_count`), `backend/main.py` (register `users_bulk_router` **before** `admin_router`), `e2e/test_admin_people.py`.

**Interfaces:**
- Consumes: `admin_routes.apply_plan(admin, user, plan, expires_at, amount_received_mmk)`; `admin_tags_routes.add_user_tag` / `remove_user_tag`; `users_db._admin_conditions`.
- Produces: `user_admin_routes.send_person_message(admin: dict, user: dict, title: str, message: str, notification_type: str) -> int` (raises the existing 409 `user_suspended`; stores, pushes, logs `user_message_sent`; `message_user` calls it).
- Produces: `users_db.admin_count(search, subscription_type, status, tag, now) -> int` (`_admin_conditions` with `exact_email=False`: these routes are write roles only).
- Produces `users_csv.py` (pure): `COLUMNS = ["Name", "Email", "Plan", "Plan ends", "Trial ends", "Language", "Currency", "Joined", "Last active", "Transactions", "Tags", "Suspended"]`; `MAX_EXPORT_ROWS = 10_000`; `safe_cell(value: str) -> str` (prefix `'` when it starts with `=`, `+`, `-`, `@`, tab or CR); `yangon_time(dt: Optional[datetime]) -> str` (`YYYY-MM-DD HH:MM` in Asia/Yangon, `""` for None); `users_csv(rows: List[dict], tags_by_user: Dict[str, List[dict]], now: datetime) -> bytes` (`csv` module, `\r\n`, encoded `utf-8-sig`); `export_filename(now) -> "toe-pwar-users-YYYY-MM-DD.csv"` (Yangon date). Cells: Plan = `Free`/`Plus`/`Pro` of the effective plan; Plan ends = paid non-trial end (`"No end date"` for lifetime, blank otherwise); Trial ends = trial end while on a trial; Language `English`/`Myanmar`; Currency upper-case; Tags names joined `"; "`; Suspended `Yes`/`No`.
- Produces routes (router prefix `/api/admin/users`, all **write roles**):
  - `GET /count` (same filters as the list: `search`, `subscription_type`, `status`, `tag`) → `{"count": n}`. Ruling: the export pop-up must show how many rows; the list has no total.
  - `GET /export.csv` (filters + `sort`) → `Response(media_type="text/csv; charset=utf-8")`, `Content-Disposition: attachment; filename="<export_filename>"`; at most `MAX_EXPORT_ROWS` rows via `admin_list(..., skip=0, limit=MAX_EXPORT_ROWS)` (substring search: write roles only); log `users_exported`, details `"<n> rows; search=…, plan=…, status=…, tag=<name>, sort=…"`.
  - `POST /bulk` body `BulkBody` (extra=forbid): `user_ids: List[str]` 1..100, `action: Literal["message","give_plan","extend_plan","add_tag","remove_tag"]`, and per action `title`/`message`/`notification_type` (same limits as `MessageBody`), `plan: Literal["plus","pro"]` + `until: date` (after today in Yangon), `months: int 1..12`, `tag_id: str`; a missing field for the action → 422; an unknown `tag_id` → 404 `tag_not_found` before anyone is touched. Ids are de-duplicated in order. Each person: not found → `failed` `{id, reason: "not_found", message}`; an `HTTPException` with a dict detail → `{id, reason: detail["code"], message: detail["message"]}`; other exceptions are logged and become `reason: "error"`. Response `{"done": [...], "failed": [...]}`.
  - `give_plan`: `apply_plan(admin, user, plan, <until 23:59:59 Asia/Yangon>, amount_received_mmk=0)`.
  - `extend_plan`: `_extend(admin, user, months)` — effective plan paid and not a trial, else `not_paid`; no end date → `lifetime`; new end = current end + `months` calendar months (day clamped to the month's length); `apply_plan(..., amount_received_mmk=0)`.
- Rulings: the bulk message body uses the single route's names `{title, message, notification_type}` (the spec's `{title, body}`); `extend_plan` is a gift like `give_plan` (amount 0); `add_tag` on someone who already has it is `done` with no log row.

- [ ] **Step 1: Write the failing tests** (sections `bulk` and `csv`):
  - `bulk`: 0 ids and 101 ids → 422; unknown action → 422; `message` without `title` → 422; `give_plan` with `until` = today → 422; moderator → 403. Review Focus 4: `message` to `[a, b, a, s(suspended), "nope"]` → `done == [a, b]`, `failed` has `s` with `user_suspended` and `nope` with `not_found`; one notification and one `user_message_sent` log each for a and b. `give_plan` plus for 30 days to `[a, b]` → both effective plus, a `payments` row each with `amount_mmk == 0`. `extend_plan` 2 months: a paid person ending E → E + 2 months; a trial person and a free person → `not_paid`; a lifetime person → `lifetime`. `add_tag` VIP to `[a, b]` → both tagged, `user_tag_added` logs; again → `done`, no new log rows; `remove_tag` → gone; `tag_id: "nope"` → 404 and nobody changed.
  - `csv`: in-process `safe_cell` for `=1+1`, `+95 9`, `-x`, `@x`, `"\tx"`, `"\rx"` → each prefixed `'`; `"a-b"`, `"Ko Ko"` unchanged. HTTP as admin with `search=<prefix>`: status 200, `content-type` starts `text/csv`, disposition filename `toe-pwar-users-<Yangon today>.csv`, body starts with `b"\xef\xbb\xbf"`, header row == `COLUMNS`. Review Focus 5: people named `=1+1`, `Ko, "Ko"` + a line break, and `မောင်မောင်` → the parsed rows (`csv.reader` on the decoded text) give `'=1+1`, the comma/quote/line-break name intact in one cell, the Myanmar name intact. Joined equals `created_at` in Yangon `YYYY-MM-DD HH:MM`; Tags `"Tester; VIP"`; Suspended `Yes` for a suspended person; `tag=` and `status=` filters narrow the rows; `GET /count` with the same filters equals the row count; moderator → 403 on both; one `users_exported` log row with the count; `MAX_EXPORT_ROWS == 10000`.
- [ ] **Step 2: Run** `bulk csv` — expect failures (the CSV GET returns 404 "User not found" until the router is registered before `admin_router`).
- [ ] **Step 3: Implement** `send_person_message`, `admin_count`, `users_csv.py`, the router and its registration.
- [ ] **Step 4: Run** `& $RESTART`; `test_admin_people.py` (all sections) PASS; `test_user_admin.py actions` still green. Then the full `run_backend_suite.py` once, in the background (about 2h20m); wait for its notification; no new problems.
- [ ] **Step 5: Commit** `feat(admin): bulk actions on ticked people and a CSV download`.

### Task 8: Admin panel — the person's page

**Files:**
- Create: `admin/src/people.js`, `admin/src/people.test.js`, `admin/src/UserSignInCard.jsx`, `admin/src/UserFixCard.jsx`, `admin/src/UserNotesCard.jsx`, `admin/src/TagPicker.jsx`, `admin/src/TrialDaysDialog.jsx`.
- Modify: `admin/src/api.js`, `admin/src/UserDetail.jsx`.
- Design: `UserDetail.dc.html`, `DarkUserDetail`, `PhoneUserDetail`, `ModUserDetail`, `DialogTrialDays.dc.html`.

**Interfaces:**
- Produces `api.js`: `unlockResetCodes(token, id)`, `giveTrialDays(token, id, days, reason)`, `releaseStuckReport(token, id)`, `regenerateInsight(token, id)`, `refreshPlan(token, id)`, `getNotes(token, id)`, `addNote(token, id, body)`, `editNote(token, noteId, body)`, `deleteNote(token, noteId)`, `getTags(token)`, `createTag(token, {name, tone})`, `updateTag(token, id, body)`, `deleteTag(token, id)`, `setUserTags(token, id, tagIds)` — each on the routes of Tasks 2-6.
- Produces `people.js` (pure, used by Tasks 8-9): `TAG_TONES = ['jade','gold','blue','red','grey']`; `tagTone(tone) -> tone` (unknown → `'grey'`); `peopleCount(n) -> '1 person' | 'N people'` (thousands separated); `trialEndAfter(iso, days) -> Date`; `minutesSince(iso, now = Date.now()) -> number`; `canReleaseStuck(fix, now = Date.now()) -> boolean` (oldest pending ≥ 5 minutes); `canRegenerate(fix, now = Date.now()) -> boolean` (no `insight_regenerate_after`, or it has passed).
- UI rules (copy from the design's words):
  - Header: tag chips (`Badge tone={tagTone(t.tone)}`) and, for write roles, "+ Add tag" opening `TagPicker` (search box, tick list of tags, "Create tag “<text>”" when no tag has that name case-insensitively — new tags are `grey`; saving calls `setUserTags`). Write roles get a copy-email `IconButton` next to the email; moderators don't (they see the masked text as given).
  - `UserSignInCard` "Sign-in" / "Their email, reset codes and sessions": "Email verified" + date or "Email not verified"; when `reset_locked_until`: a red row "Reset codes locked until <time>" with "Unlock now" (write roles); "Last sign-in" `<when> · <n> devices signed in` or "Not since this was recorded". Shown to every role.
  - `UserFixCard` "Fix it" / "For support requests. Each one is written to the Activity log." — write roles only. Rows: "Custom report stuck" ("Running for N minutes" / "Nothing stuck") with "Release it" (enabled by `canReleaseStuck`); "This week's insight" ("Written <when>" / "Not written yet") with "Write it again" behind a confirm that says it uses AI once and can run once a day, disabled with "Again after <time>" while `insight_regenerate_after` is ahead; "Plan limits in the app" ("Refresh what their phones show for their plan. Only phones with the app open get it.") with "Refresh phones", whose toast says how many devices.
  - `UserNotesCard` "Notes" / "Only admins see these": every role reads; write roles get "New note" (`TextArea`, max 2000, counter) + "Add note"; each note: initials, `admin_name || admin_email`, date, "edited" mark, body (`whitespace-pre-wrap break-words`); Edit/Delete on `mine`, Delete on others for super admins (confirm first).
  - Plan card: for write roles while `trial_ends_at` is in the future, "Give more trial days" opens `TrialDaysDialog` (`DialogTrialDays`: "Give <name> more trial days", "Their Plus trial ends <date>. Extra days keep it a trial, so no payment is recorded.", 7 / 14 / 30 days or a number 1-90, "New end date: <date>", optional "Reason (for the Activity log)", Cancel / "Add N days").
  - Every action reloads the person (`onRefresh`) and toasts; 409 messages show the server's text.

- [ ] **Step 1: Write `people.test.js`**: `tagTone('gold') === 'gold'`, `tagTone('pink') === 'grey'`, `tagTone(undefined) === 'grey'`; `peopleCount(1) === '1 person'`, `peopleCount(12480) === '12,480 people'`; `trialEndAfter('2026-12-20T10:00:00Z', 14).toISOString() === '2027-01-03T10:00:00.000Z'`; `canReleaseStuck({stuck_report_since: <4 min ago>}, now) === false`, `<6 min ago>` → true, `null` → false; `canRegenerate({insight_regenerate_after: <future>}) === false`, `null` → true. Run `npx vitest run` — fails (no module).
- [ ] **Step 2: Write `people.js`**; tests pass.
- [ ] **Step 3: Build** the api functions and the five components; wire them into `UserDetail.jsx` following the design's card order (Sign-in, Fix it and Notes in the right-hand column on wide screens; one column on phones).
- [ ] **Step 4: Check** `npm run lint`, `npx vitest run`, `npm run build` pass; the mojibake search is clean.
- [ ] **Step 5: Commit** `feat(admin): sign-in, Fix it, notes, tags and trial days on a person's page`.

### Task 9: Admin panel — Users list, bulk bar, CSV and Settings tags

**Files:**
- Create: `admin/src/BulkBar.jsx` (bar + the three bulk pop-ups), `admin/src/ExportDialog.jsx`, `admin/src/TagsSettings.jsx`.
- Modify: `admin/src/people.js`, `admin/src/people.test.js`, `admin/src/api.js`, `admin/src/UsersList.jsx`, `admin/src/App.jsx` (filters gain `tag`; the loader and `loadMoreUsers` pass it; `handleResetUsers` clears it), `admin/src/ProfileSettings.jsx` (renders `TagsSettings` when `canWrite(admin.role)`), `admin/src/UpgradeRequests.jsx` (the `mailto:` link only for write roles; moderators see the masked text).
- Design: `Users.dc.html`, `DarkUsers`, `PhoneUsers`, `ModUsers`, `DialogExport.dc.html`, `DialogSendMessage.dc.html`.

**Interfaces:**
- Consumes: Task 8's `people.js`, `getTags`, `updateTag`, `deleteTag`.
- Produces `api.js`: `bulkUsers(token, body)`, `countUsers(token, params)`, `downloadUsersCsv(token, params) -> Promise<{ blob, filename }>` — a direct `fetch` with the Bearer header reading `res.blob()` (not `apiRequest`, whose `res.text()` drops the BOM), 401 handled like `apiRequest`, filename from `Content-Disposition` (exposed by CORS already) else the fallback.
- Produces `people.js`: `selectedText(n) -> 'N selected'`; `bulkResultText({ done, failed }) -> string` (`"Done for 12 people."`, `"Done for 10 people. 2 not changed."`, `"Nothing changed."`); `filenameFromDisposition(header, fallback) -> string`; `exportFilterLines(filters, tagsById) -> string[]` (e.g. `['Search: "ko"', 'Plan: Plus', 'Suspended only', 'Tag: VIP']`; `[]` → shown as "No filters: everyone").
- UI rules:
  - Rows show tag chips after the name (table and phone cards). A "Tag" `FilterSelect` ("Any tag" + every tag) sits with the other filters for every role and applies at once like the plan pills.
  - Write roles only: a checkbox column (header box ticks or clears the loaded page; indeterminate when some), checkboxes on phone cards, the "Download CSV" header button, and the bulk bar. Selection lives in `UsersList`, is kept across "Load more", and clears when the filters or search are applied; at most 100 (the 101st tick shows a notice and is refused).
  - `BulkBar` (sticky at the bottom of the card on phones): `selectedText(n)`, Message, Give or extend plan, Tag, Clear. Pop-ups name the count: Message (`DialogSendMessage` look: Kind System message / Announcement, Title ≤ 100, Message ≤ 500, "Send to N people"); Plan (Give: Plus / Pro + end date, "Give Plus to N people"; Extend: 1-12 months, "Extend for N people", note "People on a trial or Free are skipped."); Tag (Add / Remove + tag, "Add “VIP” to N people"). Result: toast `bulkResultText`; when something failed the pop-up stays open listing each failed person (name from the loaded rows, else the id) with the server message; done people are unticked; the list reloads.
  - `ExportDialog` (`DialogExport` look): "Download users as CSV", the `exportFilterLines`, "<peopleCount(count)> match your filters" from `countUsers` (more than 10,000: "The first 10,000 are downloaded."), the spec's columns as a plain list, "Their entries are never included.", "The download is written in the Activity log with your name.", Cancel / Download (busy while downloading; saves through an object URL and revokes it).
  - `TagsSettings` card "Tags" / "Labels for people. Only admins see them.": each tag as a chip, "<peopleCount(count)>", name `TextField` (max 24) + tone `SelectField` (the five tones) + Save, Delete with a confirm "Delete “<name>”? It is removed from <peopleCount(count)>." New tags are made from a person's tag picker (spec ruling), so there is no add form here.
  - Moderator: list shows masked emails and tag chips, no checkboxes, no bulk bar, no Download CSV; Settings has no Tags card.

- [ ] **Step 1: Add tests** to `people.test.js`: `selectedText(3) === '3 selected'`; `bulkResultText({done:[1,2], failed:[]}) === 'Done for 2 people.'`, `({done:[1], failed:[{}, {}]})` → `'Done for 1 person. 2 not changed.'`, `({done:[], failed:[{}]})` → `'Nothing changed.'`; `filenameFromDisposition('attachment; filename="toe-pwar-users-2026-12-19.csv"', 'x.csv') === 'toe-pwar-users-2026-12-19.csv'`, `(null, 'x.csv') === 'x.csv'`; `exportFilterLines({search:'ko', subscription_type:'plus', status:'suspended', tag:'vip'}, {vip:{name:'VIP'}})` equals the four lines above; empty filters → `[]`. Run — fails.
- [ ] **Step 2: Implement** the helpers; tests pass.
- [ ] **Step 3: Build** the api functions, `UsersList` changes, `BulkBar`, `ExportDialog`, `TagsSettings`, the `App.jsx` filter, the `ProfileSettings` and `UpgradeRequests` changes.
- [ ] **Step 4: Check** `npm run lint`, `npx vitest run`, `npm run build` pass; the mojibake search is clean. The controller then checks every screen on the local stub (light, dark, 390 px phone, moderator).
- [ ] **Step 5: Commit** `feat(admin): tags, ticking several people, bulk actions and CSV download on the Users page`.
