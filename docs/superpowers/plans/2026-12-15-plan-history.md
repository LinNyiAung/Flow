# Plan History Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One table, `plan_periods`, becomes the only record of a person's Plus/Pro plans (trial included). The nine plan columns leave `users`, every API answers exactly as before, and the admin user window gains a "Plan history" section.

**Architecture:**
- **One definition.** A Postgres view, `user_plan_now` (one row per user, a `LEFT JOIN LATERAL` to the latest period), computes the four old field names. Every user document, SQL filter, family/upgrade-request query and job reads it. The view is chosen over per-query LATERALs so the rule exists once, in SQL, inside the migration.
- **Expand, cut over, contract.**
  - Tasks 1-3 add the table, the store module and the e2e fixture helper. The server still reads and writes the old columns, so the suite stays green.
  - Task 4 moves every server reader and writer to periods in one step.
  - Task 5 drops the columns by completing the same migration file.
- **Admin last.** Task 6 adds `GET /api/admin/users/{id}/plan-history` and the UI section.

**Tech Stack:** FastAPI, SQLAlchemy Core on asyncpg, Alembic, PostgreSQL 18; React admin (Vite). The e2e checks are print-only Python scripts in `e2e/`, run against the local stub server.

**Spec:** `docs/superpowers/specs/2026-12-15-plan-history-design.md` (binding).
**Code map:** `docs/superpowers/plans/2026-12-15-plan-history-codemap.md` lists every file:line that reads or writes the nine columns, and the task that changes it.

## Global Constraints

- **No app change.** Nothing under `frontend/` changes. Flutter is not run.
- **API shapes unchanged.** Every response keeps its fields and meanings:
  - `UserResponse`: `subscription_type`, `subscription_expires_at`, `has_claimed_free_trial`.
  - `/api/auth/subscription-status`: `subscription_type`, `plan`, `is_paid`, `is_trial`, `expires_at`, `is_expired`.
  - `GET /api/plan`: `expires_at`, `is_trial`, `trial_ends_at`.
  - Admin list/detail: `subscription_type`, `effective_plan`, `subscription_expires_at`, `trial_ends_at`.
  - Upgrade-request rows: `current_plan`, `is_trial`, `trial_ends_at`, `grant_until`.
  - Push data: `{"type": "subscription_updated", "subscription_type": ...}`.

  The only behaviour change is the new 400 below.
- **Table `plan_periods`.** Exactly as in the spec table:
  - `id` text PK, made with `str(uuid.uuid4())` as `upgrade_requests` does. The migration backfill uses `gen_random_uuid()::text`.
  - `user_id` → users CASCADE.
  - `plan` CHECK `('plus','pro')`.
  - `source` CHECK `('trial','admin','request','migrated')`.
  - `starts_at` NOT NULL; `ends_at` NULL means lifetime; `ended_at` NULL means current.
  - `end_reason` CHECK `('expired','replaced','ended_by_admin')`, plus CHECK `(ended_at IS NULL) = (end_reason IS NULL)`.
  - `granted_by`, `ended_by`: text, no FK.
  - `upgrade_request_id` → upgrade_requests SET NULL; `payment_id` → payments SET NULL.
  - `reminder_soon_at`, `reminder_last_at`; `created_at` NOT NULL default now().
  - CHECKs: `ends_at IS NULL OR ends_at >= starts_at`, `ended_at IS NULL OR ended_at >= starts_at`.
  - Indexes:
    - `uq_plan_periods_open_user` (user_id) WHERE ended_at IS NULL;
    - `uq_plan_periods_trial_user` (user_id) WHERE source = 'trial';
    - `ix_plan_periods_user_ended` (user_id, ended_at DESC);
    - `ix_plan_periods_upgrade_request_id` and `ix_plan_periods_payment_id` (the SET NULL FKs' indexes, house style).
  - Constraint names follow the metadata convention (`ck_plan_periods_<name>`, `fk_plan_periods_<col>_<table>`, `pk_plan_periods`).
- **Derived fields.** Spec "The person's plan, derived", verbatim:
  - The latest period is the open one, else the closed one with the greatest `(ended_at, starts_at, id)`.
  - `subscription_type` is its plan while it is open, else `'free'`.
  - `subscription_expires_at` is its `ends_at`, except NULL when it closed `'ended_by_admin'` or there is no period.
  - `trial_ends_at` is its `ends_at` when it is open and `source = 'trial'`, else NULL.
  - `has_claimed_free_trial`: any `source = 'trial'` row.
- **Closing rule.** Spec, for every writer:
  - A current period whose `ends_at <= now` closes as `'expired'` at its own `ends_at`, with `ended_by` NULL.
  - Otherwise it closes at `now` with the writer's reason and admin.
  - Only the expiry job sends the expiry notice.
- **New refusal.** An admin who sets Plus/Pro with an end date `<= now` gets `400` with detail `"The end date must be in the future"`. This is the same text as the grant route's 422. Free ignores any end date sent.
- **Migration.**
  - One revision, `backend/alembic/versions/20261215_c3e7a1f5b9d2_plan_history.py`, `revision = 'c3e7a1f5b9d2'`, `down_revision = 'f9b3d5a7c1e4'`.
  - Task 1 writes it without the column drop. Task 5 completes it.
  - Frozen SQL only; never import app code.
- **Commands and environment.**
  - Use PowerShell or the Read/Grep/Glob tools, never Git Bash. Never read or print `.env*` files.
  - Tests run only against the local stub `127.0.0.1:8765` and local Postgres `127.0.0.1:54329`, db `flow_e2e`.
  - Run from `C:\projects\Flow\e2e` with `E2E_FAKE_AI=1` and `PYTHONIOENCODING=utf-8` set. Use `S = C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad` and run suites as `& $S\venv\Scripts\python.exe -u <suite>.py`.
  - Restart the stub after backend edits with `& $S\restart_stub.ps1` (`-Fresh` drops and re-migrates `flow_e2e`).
  - The full suite is `run_backend_suite.py`, about 90 min. Run tests in the foreground.
- **Git.**
  - Never stage `.claude/` or `docs/category-list-proposal.md`.
  - Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Nothing is pushed.
- **Changed expectations.** Any e2e expectation that changes is a ruling. List it in the task report for the controller's ledger, with file:line, the old and new expectation, and why.

## Review Focus

1. **Two "claim free trial" taps at once.** Exactly one 200, one 400 "already claimed", and one trial period. Test: Task 4.
2. **The expiry job races an admin change.** The job read period A, then the admin replaced A before the job's close. The close changes nothing, no "plan ended" notice goes out, and the admin's period stays current. Test: Task 2 (store) and Task 4 (`test_plan_expiry` race).
3. **An admin acts on a lapsed plan the job has not closed yet.**
   - On a change, the old period is closed `'expired'` at its own `ends_at`, not `'replaced'` at now. No expiry notice is sent, and a later job run does nothing.
   - On "Downgrade to Free", the derived expiry is that old end date, not NULL.

   Test: Task 4.
4. **A plan change keeps the end date after a reminder went out** (Plus → Pro, same end). No second "ends soon" reminder. A new end date inside the window re-arms it. Test: Task 4.
5. **Deleted things around a period.**
   - Deleting the admin who granted or ended a period: the history still lists it, with that admin's name and e-mail null.
   - Deleting a payment or upgrade request: the period stays, with the link null.
   - Deleting the person: their periods go.

   Test: Task 1 (FK behaviour) and Task 6 (endpoint).

---

### Task 1: `plan_periods`, the `user_plan_now` view and the migration (columns kept)

**Files:**
- Modify: `backend/sql/tables.py`.
  - Add `plan_periods` after `payments` (code map §1), with the Global Constraints shape.
  - Below it add `user_plan_now = sqlalchemy.table("user_plan_now", column(...))` with typed columns (`TS` for the timestamps, `Boolean` for `has_claimed_free_trial`). It is **not** in `metadata`, so `pgcompat.reset_postgres`'s TRUNCATE and Alembic skip it. Add a comment saying the migration creates it.
- Create: `backend/alembic/versions/20261215_c3e7a1f5b9d2_plan_history.py`.
  - **Upgrade:**
    - Create the table, its constraints and indexes, written out as `...a4e7c2d9b1f6_budget_alerts.py` does.
    - Create the view (SQL below).
    - Run the backfill (rules below). Print the count of periods made per kind, as `b5d8f1a3c7e2` does.
  - **Downgrade:** `DROP VIEW user_plan_now`, then drop the table.
- Create: `e2e/test_plan_history.py`.
  - Use the `check(ok, name, detail="")` style (`e2e/test_plans.py:35`). Reuse `test_plans`'s `alembic`, `connect`, `current_revision` and `column_names` via `import test_plans as t`, as `test_repeats.py` does.
  - Use one `asyncio.run(main())` for the whole suite.
  - Section "migration".
- Modify: `e2e/run_backend_suite.py`. Append `"test_plan_history"` to `SUITES`, after `"test_currencies"`.

**The view** is the one definition. Write it exactly:

```sql
CREATE VIEW user_plan_now AS
SELECT u.id AS user_id, p.id AS period_id, p.plan, p.source, p.starts_at, p.ends_at, p.ended_at, p.end_reason,
       p.reminder_soon_at, p.reminder_last_at,
       CASE WHEN p.id IS NOT NULL AND p.ended_at IS NULL THEN p.plan ELSE 'free' END AS subscription_type,
       CASE WHEN p.end_reason IS DISTINCT FROM 'ended_by_admin' THEN p.ends_at END AS subscription_expires_at,
       CASE WHEN p.ended_at IS NULL AND p.source = 'trial' THEN p.ends_at END AS trial_ends_at,
       EXISTS (SELECT 1 FROM plan_periods t WHERE t.user_id = u.id AND t.source = 'trial') AS has_claimed_free_trial
FROM users u
LEFT JOIN LATERAL (SELECT * FROM plan_periods x WHERE x.user_id = u.id
                   ORDER BY x.ended_at DESC NULLS FIRST, x.starts_at DESC, x.id DESC LIMIT 1) p ON true;
```

**Backfill.** Three `INSERT ... SELECT` statements, in this order. All made-up dates use `LEAST` so the CHECKs hold.
1. **Paid** (`subscription_type IN ('plus','pro')`): one open period.
   - `plan = subscription_type`; `source = 'trial'` when `trial_ends_at IS NOT NULL`, else `'migrated'`.
   - `starts_at = LEAST(created_at, COALESCE(subscription_expires_at, created_at))`; `ends_at = subscription_expires_at`.
   - Reminders:
     - For a trial: `reminder_soon_at = trial_reminder_3d_at` and `reminder_last_at = trial_reminder_last_at`.
     - Otherwise: `reminder_soon_at = now()` when `plan_reminder_3d_for = subscription_expires_at`, else NULL. The same for `_last`.
2. **Free with a non-null `subscription_expires_at`:** one closed period.
   - `plan = 'plus'`; `source` 'trial' / 'migrated` by `trial_ends_at` as above.
   - `starts_at = LEAST(created_at, subscription_expires_at)`; `ends_at = ended_at = subscription_expires_at`; `end_reason = 'expired'`.
   - The trial reminder stamps are copied for a trial row.
3. **`has_claimed_free_trial` true with no `'trial'` row yet:** one closed zero-length trial.
   - `plan 'plus'`; `starts_at = ends_at = ended_at = LEAST(created_at, <that user's earliest existing starts_at>)`; `end_reason 'expired'`.
   - It is the oldest row, so it is never "latest" ahead of a real period.

**Interfaces:**
- Produces:
  - `sql.tables.plan_periods` (Table).
  - `sql.tables.user_plan_now` (lightweight table). Its columns are `user_id, period_id, plan, source, starts_at, ends_at, ended_at, end_reason, reminder_soon_at, reminder_last_at, subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial`.
  - Revision `c3e7a1f5b9d2`.

- [ ] **Step 0: Baseline.** If the ledger has no full-suite count at `2b2eeb7`, run `& $S\restart_stub.ps1 -Fresh`, then `run_backend_suite.py`. Record PASS/INFO/BUG and the names of the BUG lines.
- [ ] **Step 1: Write the failing checks in `test_plan_history.py`**, section "migration". Leave the DB at head in a `finally`.
  - **Seed.** Downgrade to `f9b3d5a7c1e4` and insert users through old-column SQL. Use `E` = now+40d, `P` = now-10d, `R` = now-1h:
    - (a) free, no expiry;
    - (b) a running trial: plus, E, `trial_ends_at` E, claimed, `trial_reminder_3d_at` R;
    - (c) pro, E, `plan_reminder_3d_for` E, `plan_reminder_last_for` = E-30d;
    - (d) lifetime plus, claimed;
    - (e) plus, P (lapsed, not downgraded);
    - (f) free, P, `premium_ended_at` P (downgraded by the job);
    - (g) free, P, `trial_ends_at` P, claimed (an expired trial);
    - (h) free, no expiry, claimed;
    - (i) free, P with `created_at` = now (clamp case).
  - **Upgrade head, then:**
    - `user_plan_now` gives these `(subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial)`:
      - a `(free, None, None, False)`
      - b `(plus, E, E, True)`
      - c `(pro, E, None, False)`
      - d `(plus, None, None, True)`
      - e `(plus, P, None, False)`
      - f `(free, P, None, False)`
      - g `(free, P, None, True)`
      - h `(free, None, None, True)`
      - i `(free, P, None, False)`
    - Period rows:
      - b's is `source 'trial'` and has `reminder_soon_at == R`;
      - c's is `'migrated'`, with `reminder_soon_at` not null and `reminder_last_at` null;
      - d has exactly 2 rows (open migrated and a zero-length trial);
      - g has exactly 1 row (`trial`, `expired`);
      - i's `starts_at <= ends_at`.
    - No user has two open rows.
  - **Schema guards** (each `t.accepted(...)` probe is rolled back):
    - rejected:
      - a second open row for b;
      - a second trial row for d, g and h (the one-trial rule for migrated people);
      - `plan 'free'`;
      - `ended_at` set with `end_reason` NULL;
      - `ends_at < starts_at`;
    - accepted: a closed row for b alongside its open one.
  - **FK behaviour** (Review Focus 5). Insert a payment and an upgrade request for c, then a *closed* period row for c pointing at both. Deleting them leaves the row with `payment_id` and `upgrade_request_id` NULL. Deleting user (a) after giving it a period removes its rows. Do this last, after the up-down-up check below.
  - **Up-down-up.** Downgrade to `f9b3d5a7c1e4`: no `plan_periods` table, no view. Upgrade head: the same derived tuples as above for b–i.
- [ ] **Step 2: Run** `test_plan_history.py`. Expected: BUG lines (no table).
- [ ] **Step 3: Implement** the table, the view and the migration.
- [ ] **Step 4: Run** `alembic upgrade head`, restart the stub, run `test_plan_history.py` (expected: all PASS). Then run `test_plans.py`, `test_repeats.py` and `test_accounts.py`, which migrate down through this revision. Expected: 0 new BUG.
- [ ] **Step 5: Commit** `feat(server): plan_periods table and user_plan_now view, backfilled from the plan columns`.

### Task 2: The period store, `backend/sql/plan_periods.py`

**Files:**
- Create: `backend/sql/plan_periods.py`. Every function joins the caller's `transaction()` when inside one. Nothing calls it yet.
- Test: `e2e/test_plan_history.py`, section "store". It makes users with minimal SQL inserts and calls the functions directly; admins are inserted as `test_plan_expiry.py:136` does.

**Interfaces:**
- Consumes: Task 1 tables.
- Produces (all `async`; rows are plain dicts with `id`):
  - `current(user_id: str, *, lock: bool = False) -> Optional[Dict]`: the open period (`FOR UPDATE` when `lock`).
  - `history(user_id: str) -> List[Dict]`: every period, newest first, in the view's order. Each row adds `granted_by_name`, `granted_by_email`, `ended_by_name` and `ended_by_email` from two `LEFT JOIN admins`; they are None when the admin is gone.
  - `close_current(user_id: str, now: datetime, reason: str, admin_id: Optional[str]) -> Optional[Dict]`: applies the closing rule and returns the closed row, or None when there is no current period.
  - `open_period(user_id, plan, source, starts_at, ends_at, *, granted_by=None, upgrade_request_id=None, payment_id=None, reminder_soon_at=None, reminder_last_at=None) -> Dict`: one insert. An index violation raises `IntegrityError`.
  - `change_plan(user_id: str, plan: str, ends_at: Optional[datetime], now: datetime, admin_id: str, *, source: str = "admin", upgrade_request_id: Optional[str] = None, payment_id: Optional[str] = None) -> Optional[Dict]`:
    - It raises `ValueError` for a paid plan with `ends_at <= now`.
    - It calls `close_current(..., "replaced" if plan != "free" else "ended_by_admin", admin_id)`.
    - For Free it returns None.
    - Otherwise it opens the new period with `starts_at = now` and `granted_by = admin_id`. The closed row's reminder stamps are copied when it closed `'replaced'`, was not a trial, and had the same `ends_at`.
  - `claim_trial(user_id: str, now: datetime, ends_at: datetime) -> bool`. In its own `transaction()`, it locks the user row (`users_db.lock_user`), then:
    - returns False when a current period is still running, or a trial row exists;
    - closes a lapsed current period (closing rule);
    - inserts `('plus', 'trial', now, ends_at)`.

    An `IntegrityError` returns False.
  - `expire_if_unchanged(period_id: str, ends_at: datetime) -> bool`: sets `ended_at = ends_at` and `end_reason 'expired'` where the row is still open with that `ends_at`.
  - `due_to_expire(now: datetime) -> List[Dict]`: open rows with `ends_at <= now`, joined to users. Shape: `{"_id": user_id, "period_id", "plan", "source", "ends_at", "language", "timezone"}`.
  - `ending_soon(now: datetime, until: datetime, *, trial: bool) -> List[Dict]`: open rows with `now < ends_at <= until`, and `source = 'trial'` (or `<> 'trial'`). Same shape.
  - `claim_reminder(period_id: str, kind: str, now: datetime) -> bool`: `kind` is `"soon"` or `"last"`. It sets that stamp to `now` only while the row is open, `ends_at > now`, and the stamp is NULL.

- [ ] **Step 1: Write the failing checks**, section "store". `E` is a future end and `now` is the call's now.
  - `open_period` lifetime plus for U1, then `current(U1)["plan"] == "plus"`. A second `open_period` for U1 raises `IntegrityError`.
  - `close_current(U1, now, "replaced", A)` gives `ended_at == now`, `end_reason "replaced"`, `ended_by == A`.
  - U2 has a period ending now-1h. `close_current(U2, now, "ended_by_admin", A)` gives `end_reason "expired"`, `ended_at ==` its `ends_at`, `ended_by is None`.
  - **Stamp copying** (U3):
    - U3 is plus with end E; `claim_reminder(p, "soon", now)` is True.
    - `change_plan(U3, "pro", E, now, A)` gives the new row `reminder_soon_at ==` the old stamp, `source "admin"`, `granted_by == A`.
    - `change_plan(U3, "pro", E + 1d, now, A)` gives `reminder_soon_at is None`.
    - U4 is on a trial ending E with the soon stamp set. `change_plan(U4, "plus", E, now, A)` gives `reminder_soon_at is None`.
  - **Free.** `change_plan(U3, "free", None, now, A)` returns None; the last row is `ended_by_admin`; `current(U3) is None`. Calling it again changes no row. `change_plan(U3, "plus", now - 1s, now, A)` raises `ValueError`.
  - **`claim_trial`:**
    - U5 (no periods): True; the row is `('plus', 'trial')` with `ends_at == E`. A second call is False, with one trial row.
    - U6 (running pro): False, and no trial row.
    - U7 (open plus that ended 2h ago): True. The old row is `expired` at its `ends_at`, and the trial is open.
  - **Expiry, and Review Focus 2:**
    - `expire_if_unchanged(p, its ends_at)` is True, then False.
    - U8 has a lapsed period `p8`. `change_plan(U8, "plus", E, now, A)` runs first; then `expire_if_unchanged(p8, its ends_at)` is False and `current(U8)` is the new row.
  - **Job queries.** `due_to_expire(now)` holds U2-style lapsed open rows and not lifetime, running or closed ones. `ending_soon(now, now + 3d, trial=True)` lists only trials in the window; `trial=False` lists only non-trials.
  - **Reminder claims.** `claim_reminder` on a closed row is False. Four concurrent `claim_reminder(p, "last", now)` via `asyncio.gather` give exactly one True.
  - **`history(U3)`** order is newest first. `granted_by_email` is A's e-mail. After A is deleted, `granted_by_name` and `granted_by_email` are None and the rows are still there.
- [ ] **Step 2: Run** `test_plan_history.py`. Expected: "store" BUG lines (no module).
- [ ] **Step 3: Implement** `backend/sql/plan_periods.py`.
- [ ] **Step 4: Run** `test_plan_history.py`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat(server): plan period store (close rule, plan changes, trial claim, expiry, reminders)`.

### Task 3: One e2e plan fixture helper; every fixture uses it

**Files:**
- Create: `e2e/plan_fixture.py` (plain psycopg on `pgcompat.PG_DSN`, autocommit, one transaction per call).
- Modify: `e2e/pgcompat.py`. In `PgCollection._update` and `insert_one`/`insert_many` for `users`, any of the nine plan fields raises `NotImplementedError("users.<field>: write plans with plan_fixture")`. Reads are unchanged in this task.
- Modify: every fixture write listed in code map §3 "Fixture writes".
  - Raw `UPDATE users SET subscription_type ...` / `subscription_expires_at ...` / `trial_ends_at ...` / `plan_reminder_*`.
  - pgcompat `$set` of plan fields; split out the non-plan keys (`is_verified`, `language`) into their own `$set`.
  - `INSERT INTO users (..., subscription_type, ...)` at head (insert without plan columns, then call the helper).
  - Admin-API plan sets with an end date in the past (code map §3 "Past-end admin sets"). These must become `set_plan_sql`, because Task 4 refuses them.
  - Leave alone: migration sections running below `c3e7a1f5b9d2`, and `test_plans.py` `new_user`/`schema_checks` (Task 5 moves them).

**Interfaces:**
- Produces, in `e2e/plan_fixture.py`:
  - `set_plan_sql(user_id: str, plan: str, expires_at: Optional[datetime] = None, trial: bool = False) -> None`. It makes `plan` the person's current plan, ending `expires_at` (None = lifetime).
    - Raise `ValueError` for: an unknown plan; `trial` with `plan == "free"` or no `expires_at`; `plan == "free"` with a future `expires_at`.
    - Remember whether a trial row exists, then delete all the person's periods.
    - `trial`: insert an open `'trial'` row `(plan, starts_at = LEAST(now(), expires_at), ends_at = expires_at)`.
    - Otherwise:
      - if a trial row existed, insert a closed marker: plan plus, source trial, `starts_at = ends_at = ended_at = '2000-01-01T00:00:00Z'`, `end_reason 'ended_by_admin'`. It never ranks latest, and if it is alone the derived expiry is NULL.
      - a paid plan inserts an open `'admin'` row with `starts_at = LEAST(now(), expires_at)`;
      - Free with an `expires_at` inserts a closed `'admin'` plus row: `starts_at = ends_at = ended_at = expires_at`, `end_reason 'expired'`.
    - While `users.subscription_type` exists (check `information_schema` per call, as `pgcompat.has_accounts` does), also run `UPDATE users SET subscription_type = plan, subscription_expires_at = expires_at, trial_ends_at = (expires_at if trial else NULL), has_claimed_free_trial = has_claimed_free_trial OR trial`.
  - `move_plan_end_sql(user_id: str, ends_at: datetime) -> int`.
    - On the open period it sets `ends_at`, `starts_at = LEAST(starts_at, ends_at)`, and, when `source <> 'trial'`, clears both reminder stamps (the old date-keyed reminders re-armed on a new date; trial reminders did not).
    - While the columns exist, it also sets `subscription_expires_at = ends_at` and `trial_ends_at = CASE WHEN trial_ends_at IS NOT NULL THEN ends_at END`.
    - It returns the number of periods updated (0 is allowed).
  - `mark_trial_claimed_sql(user_id: str) -> None`. It inserts the closed trial marker unless a trial row exists (`ON CONFLICT DO NOTHING`), and while the columns exist sets `has_claimed_free_trial = true`.
  - `periods_of(user_id: str) -> List[dict]`: every row, in the view's order (newest first).

- [ ] **Step 1: Write the failing checks**, section "fixture" in `test_plan_history.py`:
  - `set_plan_sql(u, "plus", E)`, then `user_plan_now` gives `(plus, E, None, False)`.
  - `set_plan_sql(u, "plus", E, trial=True)` gives `(plus, E, E, True)`. `set_plan_sql(u, "free")` gives `(free, None, None, True)`.
  - `set_plan_sql(u, "pro", now - 1d)` gives `(pro, now-1d, None, ...)`.
  - `move_plan_end_sql(u, now - 1h)` returns 1, and `subscription_expires_at` is now-1h.
  - `set_plan_sql(u, "free", now + 1d)` raises `ValueError`.
  - `db.users.update_one({"_id": u}, {"$set": {"subscription_type": "plus"}})` raises `NotImplementedError`.
- [ ] **Step 2: Run.** Expected: BUG lines.
- [ ] **Step 3: Implement** the helper and the pgcompat guard. Switch every call site in code map §3, keeping each test's intent (same plan, end and trial flag).
  - `plans_subscription_checks.py:185`: the "trial marker on an expired admin plan" can no longer be built. Drop the poke and keep the assertion that `is_trial` is False (ruling).
  - `plans_quota_checks.py:369` "a Pro trial" becomes `set_plan_sql(uid, "pro", expires, trial=True)`.
- [ ] **Step 4: Restart the stub and run the full suite.** Expected: equal to the baseline (same BUG names). The server still reads the columns, which the helper keeps in step.
- [ ] **Step 5: Commit** `test(e2e): one plan fixture helper (plan_fixture) for every plan set-up`.

### Task 4: The server reads and writes plan periods

**Files** (code map §2 has every line):
- `backend/sql/users.py`:
  - **Documents.**
    - `PLAN_FIELDS = ("subscription_type", "subscription_expires_at", "trial_ends_at", "has_claimed_free_trial")`.
    - `get_user`, `get_user_by_email`, `get_user_with_book_by_email` and `admin_list` select `users` plus `user_plan_now.c[f]` for each field, `JOIN user_plan_now ON user_id = users.id` (the view has a row per user).
    - `update_user_returning` adds the four as correlated scalar subqueries on the view in `RETURNING`, labelled with the same names.
  - **Filters.**
    - `active_plan(plan, now)`: `EXISTS (view row for users.id with subscription_type = plan and (subscription_expires_at IS NULL OR > now))`.
    - `active_paid(now)`: the same with `IN PAID_PLANS`.
    - `effectively_free(now)`: `~active_paid(now)`.
    - `not_on_trial(now)`: `~EXISTS (view row with trial_ends_at > now)`.
  - **Remove** `claim_free_trial`, `set_plan`, `_REMINDER_COLUMNS`, `claim_trial_reminder`, `_PLAN_REMINDER_COLUMNS`, `claim_plan_reminder` and `downgrade_if_unchanged`.
- `backend/sql/families.py:43-53 owner_user` and `:95-102 owner`: take `subscription_type` and `subscription_expires_at` from the view, joined on the owner's user id. The return keys stay the same, including the `user_`-prefixed labels.
- `backend/sql/upgrade_requests.py:50-52 list_with_users`: the three plan columns come from the view.
- `backend/auth_routes.py`:
  - `:191-205` register stops writing `subscription_type`, `subscription_expires_at` and `has_claimed_free_trial`.
  - `:663` calls `periods_db.claim_trial(current_user["_id"], now, trial_expiry)`, with `now` read once. The checks at `:645-658` stay.
- `backend/admin_routes.py:794-887 apply_plan(admin, user, plan, expires_at, amount_received_mmk=None, upgrade_request_id: Optional[str] = None)`:
  - For Free, `expires_at = None`.
  - For a paid plan with `expires_at <= now`, raise `HTTPException(400, "The end date must be in the future")` before the transaction.
  - Inside the transaction, keep the lock, the re-read and `unchanged`.
  - When not unchanged, insert the payment first, then `periods_db.change_plan(user_id, plan, expires_at, now, admin["_id"], source="request" if upgrade_request_id else "admin", upgrade_request_id=..., payment_id=payment["id"] if payment else None)`.
  - Everything after the transaction is unchanged.
- `backend/plans_admin_routes.py:335`: the grant passes `upgrade_request_id=request_id`.
- `backend/subscription_service.py`:
  - `expire_paid_plans`: candidates come from `periods_db.due_to_expire(now)`; each is closed with `periods_db.expire_if_unchanged(c["period_id"], c["ends_at"])`; the plan name comes from `c["plan"]`. The notice and push rules are unchanged.
  - `send_trial_reminders`: `ending_soon(..., trial=True)`.
  - `send_plan_renewal_reminders`: `ending_soon(..., trial=False)`.
  - Both claim with `claim_reminder(c["period_id"], "last" if <= 1 day else "soon", now)`.
  - Update the module docstring.
- `e2e/pgcompat.py`. `users` reads (`find`, `count_documents`) select the users columns except the nine, plus the four derived fields from `user_plan_now` (join on `user_id`). Filters may use the four names; writes to them still raise.
- `e2e/plan_fixture.py`: add `plan_fields(user_id: str) -> Dict[str, Any]`, the four view values.
- e2e readers (code map §4): raw `SELECT <plan columns> FROM users` at head reads `plan_fields` or `periods_of` instead, with the same expected values.
  - Reads of `premium_ended_at` read the closed period's `ended_at` and `end_reason == 'expired'`.
  - Reads of `plan_reminder_*_for` / `trial_reminder_*_at` read `reminder_soon_at` / `reminder_last_at` (non-null where the old column held the end date).
  - `test_plan_expiry.py:76-97` monkeypatches `ss.periods_db.expire_if_unchanged`; its race extends with `move_plan_end_sql`.
- Expectation changes (rulings): admin-API past-end sets now get 400, and nothing is recorded, answered or notified:
  - `plans_upgrade_request_checks.py:618-619`;
  - `plans_upgrade_request_checks.py:753-754`;
  - `test_money.py:197-211`.
- Test: `test_plan_history.py` sections "writers", "derived" and "reminders".

**Interfaces:**
- Consumes: Task 2 `sql.plan_periods` (imported as `periods_db`), and Task 3 `plan_fixture`.
- Produces:
  - `sql.users.PLAN_FIELDS`;
  - `apply_plan(..., upgrade_request_id=None)`;
  - `plan_fixture.plan_fields(user_id) -> {subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial}`.

- [ ] **Step 1: Write the failing checks** (API through the stub; DB reads via `periods_of`). All new rows are "writers" checks unless marked.
  - **Writers:**
    - Register adds no period.
    - A claim adds one `('plus', 'trial')` row: `starts_at` within 5 s of now, `ends_at` = now + `tunables.get("trial_days")` days.
    - An admin PUT of plus with E and `amount_received_mmk` 5000:
      - closes the trial as `replaced` with `ended_by` = that admin;
      - opens `('plus', 'admin', ends E)` with `granted_by` = the admin and `payment_id` = the new payments row.
    - Re-saving the same plan and E leaves the period count unchanged.
    - PUT plus with now-1m gives 400 `"The end date must be in the future"` and no new row.
    - PUT free gives the last row `ended_by_admin`. PUT free again changes no row. PUT free with an end date gives derived expiry None.
    - A grant of a pending Pro request opens `('pro', 'request')` with `upgrade_request_id` = the request's id.
    - `expire_paid_plans(now)` on a lapsed row closes it `expired` at its `ends_at` and stores one `subscription_expired` notice. A second run closes nothing and sends no notice.
  - **"Derived"**, read through `GET /api/auth/me`, `/api/auth/subscription-status`, `GET /api/plan` and the admin detail. Each state gives `(subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial, effective plan)`:

    | State | Expected |
    |---|---|
    | New user | `(free, null, null, false, free)` |
    | Claimed trial | `(plus, T, T, true, plus)` |
    | Admin plus E | `(plus, E, null, false, plus)` |
    | Lifetime pro | `(pro, null, null, false, pro)` |
    | Admin plus, then `move_plan_end_sql` to now-1h | `(plus, now-1h, null, false, free)`, with `is_expired` true |
    | The same after the job | `(free, now-1h, null, false, free)` |
    | Admin plus, then PUT free | `(free, null, null, false, free)` |
    | Trial moved past its end, then the job | `(free, old end, null, true, free)` |

  - **Review Focus 1.** Two threads POST `claim-free-trial` at once for one user: the status codes are `{200, 400}`, and there is one trial row.
  - **Review Focus 3** (a lapsed plan the job has not closed):
    - An admin PUTs Pro E. The old row is `expired` at its own `ends_at` with `ended_by` None. No `subscription_expired` notice is sent, and a later job run closes nothing.
    - A second lapsed user gets PUT free. Their derived expiry equals the old end.
  - **Reminders:**
    - A trial ending in 2.5 days gets one `trial_ending_soon` across two runs, and `reminder_soon_at` is set.
    - A Plus plan ending in 2.5 days gets one `plan_ending_soon`.
    - Review Focus 4:
      - PUT Pro with the same end, then run: no new `plan_ending_soon`.
      - PUT Pro ending 2 days later (still in the window), then run: one more.
- [ ] **Step 2: Run.** Expected: BUG lines (the server still writes the columns).
- [ ] **Step 3: Implement** all the Files above.
- [ ] **Step 4: Verify.**
  - `& $S\restart_stub.ps1 -Fresh`: periods written by the old server are stale.
  - Run `test_plan_history.py`, `test_plans.py`, `test_plan_expiry.py`, `test_user_admin.py`, `test_money.py`, `test_family.py`, `test_broadcasts.py` and `test_api.py`.
  - Then run the full suite. Expected: baseline counts, plus the new checks, minus the ruled changes.
- [ ] **Step 5: Commit** `feat(server): plans are read from and written to plan_periods`.

### Task 5: Drop the nine columns

**Files:**
- First, with the Task 1-4 file still in place, run `alembic downgrade f9b3d5a7c1e4`. The old downgrade expects the columns to be there.
- Modify: `backend/alembic/versions/20261215_c3e7a1f5b9d2_plan_history.py`.
  - **Upgrade**, after the backfill: drop `ix_users_premium` and `ck_users_subscription_type`, then the nine columns.
  - **Downgrade**, before dropping the view:
    - Re-add the nine columns: `subscription_type` Text NOT NULL server_default `'free'`; `has_claimed_free_trial` Boolean NOT NULL server_default false; the rest nullable timestamptz.
    - Re-create `ck_users_subscription_type` `"subscription_type IN ('free','plus','pro')"` and `ix_users_premium`.
    - Fill with one `UPDATE users u SET ... FROM user_plan_now p WHERE p.user_id = u.id`:
      - `subscription_type`, `subscription_expires_at` and `has_claimed_free_trial` from p;
      - `trial_ends_at = CASE WHEN p.source = 'trial' AND p.end_reason IS DISTINCT FROM 'replaced' AND p.end_reason IS DISTINCT FROM 'ended_by_admin' THEN p.ends_at END`;
      - `premium_ended_at = CASE WHEN p.end_reason = 'expired' THEN p.ended_at END`;
      - `trial_reminder_3d_at` / `_last_at` = p's stamps when `p.source = 'trial'`;
      - `plan_reminder_3d_for` / `_last_for` = `p.ends_at` when `p.source <> 'trial'` and the stamp is set.
- Modify: `backend/sql/tables.py`. Remove the nine columns (`:54-65`), the CHECK (`:86`) and `ix_users_premium` (`:92`).
- Modify: `e2e/plan_fixture.py`. Remove the column mirroring.
- Modify the migration checks that need the old columns at head; run them at `f9b3d5a7c1e4`, keeping what they prove:
  - `test_plans.py:82-93 schema_checks` (users-column part) and `:198-243 migration_checks`. The column reads after "upgrade" upgrade to `f9b3d5a7c1e4`, then to head in `finally`.
  - `plans_subscription_checks.py:109-129` (trial and plan reminder columns).
- Test: extend `test_plan_history.py` "migration".

- [ ] **Step 1: Extend the checks** in "migration":
  - At head, none of the nine columns, `ck_users_subscription_type` or `ix_users_premium` exist.
  - The Task 1 seed after upgrade, then a downgrade:
    - for b–h, `subscription_type`, `subscription_expires_at` and `has_claimed_free_trial` equal the seed;
    - `trial_ends_at` equals the seed for b and g (others may hold a past date: no reader cares);
    - f's `premium_ended_at` is P;
    - b's `trial_reminder_3d_at` is R;
    - c's `plan_reminder_3d_for` is E;
    - c's `plan_reminder_last_for` is NULL (the old value was for another date and was not copied).
  - Upgrade again: the same derived tuples.
  - **Migrated people cannot claim a second trial.** Register a person through the API before the downgrade. Set their old columns to "plus lifetime, claimed", then upgrade. `POST /api/auth/claim-free-trial` gives 400.
- [ ] **Step 2: Run.** Expected: BUG (the columns still exist).
- [ ] **Step 3: Implement**, then `alembic upgrade head` and `& $S\restart_stub.ps1 -Fresh`.
- [ ] **Step 4: Run** `test_plan_history.py`, `test_plans.py`, `test_accounts.py`, `test_repeats.py` and `test_books.py` (all downgrade through this revision), then the full suite. Expected: the Task 4 counts.
- [ ] **Step 5: Commit** `feat(server): the nine plan columns leave users`.

### Task 6: Admin plan history

**Files:**
- Modify: `backend/admin_routes.py`. After `get_user_usage` (`:930`), add `@router.get("/users/{user_id}/plan-history")` with `current_admin = Depends(require_moderator_or_above)`. It returns 404 `"User not found"` when the user is missing. Otherwise it returns `{"items": [...]}` from `periods_db.history(user_id)`. Each item:
  - `id`, `plan`, `source`, `starts_at`, `ends_at`, `ended_at`, `end_reason`;
  - `current` (`ended_at is None`);
  - `granted_by` and `ended_by`: `{"id", "name", "email"}`, or null when the column is null. Name and e-mail are null when the admin is gone;
  - `upgrade_request_id`, `payment_id`.

  Datetimes are ISO strings.
- Modify: `admin/src/api.js`. Add `getUserPlanHistory = (token, userId) => apiRequest(`/api/admin/users/${enc(userId)}/plan-history`, { token })` next to `getUserUsage` (`:176`).
- Modify: `admin/src/UserDetail.jsx`. Add a `PlanHistoryPanel({ token, user })`, shaped like `UserUsagePanel` (loading spinner, error with Retry), rendered right after the Subscription block (before `<UserActions>`, `:334`).
  - Heading: "Plan history".
  - One line per item:
    - `planLabel(plan)`;
    - the dates: `starts_at` to `ended_at` for a closed period; for an open one, `starts_at` to `ends_at`, or "lifetime";
    - the start: `Trial` / `Set by admin` / `Upgrade request` / `Before history`;
    - the end: `Current` / `Expired` / `Replaced` / `Ended by admin`;
    - "by <name or e-mail>" when `granted_by` or `ended_by` is set. Use "a removed admin" when its name and e-mail are null.
  - With no items: "No paid plans yet."
  - English only; dates as `fmtDay`.
- Test: `test_plan_history.py`, section "admin".

**Interfaces:**
- Consumes: Task 2 `periods_db.history`, Task 4 `apply_plan`.
- Produces: `GET /api/admin/users/{id}/plan-history` and `api.getUserPlanHistory`.

- [ ] **Step 1: Write the failing checks.**
  - Set a user up through the API: claim, admin A sets Plus E, admin B sets Free. `GET .../plan-history` as a moderator, an admin and a super admin all give 200 with 2 items, newest first:
    - item 0: `current` false, `end_reason "ended_by_admin"`, `ended_by.email` = B's, `granted_by.email` = A's;
    - item 1: `source "trial"`, `end_reason "replaced"`, `granted_by` null.
  - No token gives 401. A user's app token gives 401 or 403. An unknown id gives 404.
  - **Review Focus 5.** Delete admin A through the super-admin API. The list still has 2 items, and `granted_by` is `{"id": A, "name": null, "email": null}`.
- [ ] **Step 2: Run.** Expected: BUG (404 route).
- [ ] **Step 3: Implement** the route and the UI.
- [ ] **Step 4: Verify.**
  - Run `test_plan_history.py` (all PASS) and `test_user_admin.py` (0 new BUG).
  - `npm run build` in `admin`: success.
  - Open the admin dev server in the browser preview against the stub, and open the user from Step 1. "Plan history" shows the two lines, with "Current" absent and "by a removed admin". Attach a screenshot to the report.
- [ ] **Step 5: Commit** `feat(admin): plan history in the user window`.
