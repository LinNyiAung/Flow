# Plan history — design

Date: 2026-12-15. Branch `plan-history`, based on the `currencies` tip (fc1580f) so it does not wait on that merge.
Schema-review item: "no plan/subscription history + wide users table".

## Why

A person's plan is stored as nine loose columns on `users` (`subscription_type`, `subscription_expires_at`,
`premium_ended_at`, `trial_ends_at`, `has_claimed_free_trial`, `trial_reminder_3d_at`, `trial_reminder_last_at`,
`plan_reminder_3d_for`, `plan_reminder_last_for`). Every change overwrites them, so:

- Nobody can answer "what plan was this person on last March, who gave it to them, and why did it end?" The admin log
  has free text for some admin changes only; trial claims and automatic expiries leave nothing.
- The reminder columns are workarounds for the missing history (`plan_reminder_*_for` stores an end *date* so that a
  renewal re-arms the reminder).
- `premium_ended_at` is written and never read.
- `users` mixes identity, settings, plan state and reminder bookkeeping (36 columns).

The owner asked for the proper long-term structure ("choose what is proper and best for long term"), pre-production
(no real users yet), and opted out of design questions. Every "how" choice below is my call.

## Goals

1. One table, `plan_periods`, is the only record of paid plans: one row per stretch of time a person is on Plus or Pro
   (trial included). Free is "no current period". History falls out of it; nothing is stored twice.
2. Each period says how it started (trial / admin / upgrade request), who granted it, which payment and request it came
   from, when it ended, why (expired / replaced / ended by an admin) and who ended it.
3. The nine plan columns leave `users` (36 -> 27 columns).
4. Every API keeps its current fields and meanings, so the app needs no change and the admin needs only an addition.
5. Admin user detail shows the person's plan history.
6. The one-time trial and "one current plan" rules are enforced by the database, not only by code.

## Non-goals

- No change to plan definitions, prices, quotas, feature gates, the trial length, reminder timing, payments, upgrade
  requests or their screens.
- No payment provider, no self-service renewal.
- No app screen for plan history (the API is admin-only for now).
- The password-reset and e-mail-verification columns (12) stay on `users`. Moving them is security-sensitive code with
  its own risks and no history need; it can be its own small project later if wanted. `usage_reset_at` also stays: it
  is about usage, not the plan, and is reset independently of plan changes.

## Anti-goals (failure even if it "works")

- Any person's effective plan, expiry, trial status or reminders change because of the move (the 1100+ plan checks
  must pass unchanged in meaning).
- Two sources of truth (history table plus kept copies on `users`) that can drift.
- A reminder sent twice, or not sent, because of the new structure; an expiry notification sent twice.
- A second trial possible for anyone who already had one (including people migrated from the old columns).

## Approaches considered

1. **History log beside the columns** — keep the nine columns, add an append-only `plan_changes` log written by each
   writer. Cheapest (no reader changes, no test fixture changes), but two sources of truth that drift the first time a
   writer forgets the log, and `users` stays wide. Rejected: fails the anti-goal and half the finding.
2. **1:1 `user_plans` table plus a log** — moves the columns off `users` but keeps current state and history apart;
   same drift risk, more joins. Rejected.
3. **Plan periods as the single source (chosen)** — current state is "the latest period"; history is all periods. No
   duplication, reminders become per-period facts (no "_for date" trick), the one-trial and one-current rules become
   unique indexes. Costs: every reader of the plan columns goes through one join, and the e2e fixtures that set plans
   with raw SQL must use a helper. Accepted: those costs are one-off and mechanical; the suite is large enough to prove
   nothing moved.

## Design

### Table `plan_periods`

| column | type | notes |
|---|---|---|
| id | Text PK | same id style as other tables |
| user_id | Text FK users CASCADE, indexed | a deleted person's plan history goes with them (payments keep their own copy) |
| plan | Text NOT NULL | CHECK in ('plus','pro') |
| source | Text NOT NULL | CHECK in ('trial','admin','request','migrated') |
| starts_at | TS NOT NULL | |
| ends_at | TS NULL | planned end; NULL = lifetime |
| ended_at | TS NULL | when the period actually closed; NULL = still the current period |
| end_reason | Text NULL | CHECK in ('expired','replaced','ended_by_admin'); CHECK (ended_at IS NULL) = (end_reason IS NULL) |
| granted_by | Text NULL | admin id (no FK, like `handled_by`); NULL for a trial or migrated row |
| ended_by | Text NULL | admin id for 'replaced' / 'ended_by_admin'; NULL for 'expired' |
| upgrade_request_id | Text FK upgrade_requests SET NULL | set when granted from a request |
| payment_id | Text FK payments SET NULL | set when the change recorded a payment |
| reminder_soon_at | TS NULL | the "ends soon" reminder went out (replaces trial_reminder_3d_at / plan_reminder_3d_for) |
| reminder_last_at | TS NULL | the "last day" reminder went out (replaces trial_reminder_last_at / plan_reminder_last_for) |
| created_at | TS NOT NULL default now() | |

Indexes: unique (user_id) WHERE ended_at IS NULL — at most one current period; unique (user_id) WHERE source = 'trial'
— one trial per person, ever; (user_id, ended_at DESC) for "latest period". CHECK ends_at IS NULL OR ends_at >=
starts_at; CHECK ended_at IS NULL OR ended_at >= starts_at.

### The person's plan, derived

"Latest period" = the open period if there is one (at most one, and every writer closes the old one before opening a
new one, so it is always the newest); otherwise the closed period with the greatest (ended_at, starts_at, id). No tie
can turn a current plan into Free. From it:

- `subscription_type` = its plan if it is still open (`ended_at IS NULL`), else 'free'; 'free' when there is none.
- `subscription_expires_at` = its `ends_at` (open, or closed as 'expired' / 'replaced'); NULL when the latest period
  was closed as 'ended_by_admin' (today "Downgrade to Free" stores NULL) or there is none. Today the column keeps the
  old expiry after the job's downgrade (the app and admin show "ended on"), so an expired period keeps it.
- `trial_ends_at` = its `ends_at` when it is open and `source = 'trial'`, else NULL (today `set_plan` clears it and an
  expiry leaves it, but nothing reads it after the plan has ended: `is_trial` needs it in the future).
- `has_claimed_free_trial` = the person has any `source = 'trial'` period.

These four keep their names in every user document the Python code reads — `get_user`, `get_user_by_email`, the
per-request lookup, `update_user_returning` (which builds `/me`-style responses), the admin lists and details, and any
other function returning a user row — so `effective_plan`, `is_trial` and every caller keep working unchanged. A Postgres view (`user_plan_now`:
one row per user with those four values and the latest period's id and reminder columns) gives the SQL filters
(`active_plan`, `active_paid`, `effectively_free`, `not_on_trial`) and the admin/broadcast/family/job queries one
place to join. Builder's call whether the view or a LATERAL subquery is the implementation, as long as there is one
definition.

### Writers

| event | today | new |
|---|---|---|
| sign-up | sets free, no trial | no period |
| claim free trial | conditional update on `has_claimed_free_trial` | insert period (plus, source 'trial', starts now, ends now + trial_days); the one-trial unique index makes a second claim (or a race) fail cleanly -> today's "already claimed" answer. Also fails if a current period exists: today's rule (claim only from free) is kept as the code check it is now |
| admin sets a paid plan / grant from request | `set_plan` overwrites | in one transaction: close the current period (ended_at now, 'replaced', ended_by admin), insert the new one (source 'admin' or 'request', granted_by, payment_id, upgrade_request_id). A save `apply_plan` already calls *unchanged* (same effective plan, not a trial, same end — admin_routes.py:816) writes no period. When the new period has the same `ends_at` as the replaced one and the replaced one was not a trial, its reminder stamps are copied over (today the paid-plan reminders are tied to the end date, so Plus->Pro with the same end sends no second reminder) |
| admin sets a paid plan whose end is not in the future | stored; job downgrades and notifies | rejected with 400 (the admin UI already blocks it) |
| admin sets free ("Downgrade to Free") | `set_plan('free')` | close the current period ('ended_by_admin', ended_by). No-op if none. An end date sent with Free is ignored (derived expiry is NULL) |
| expiry job | `downgrade_if_unchanged` | close the period if it is still current with the same id and ends_at ('expired', ended_at = its ends_at); an admin change in between wins as today |
| trial / plan reminders | claim columns on users | claim `reminder_soon_at` / `reminder_last_at` on the current period, conditional on them being NULL. A renewal is a new period, so reminders re-arm by construction |

One closing rule for every writer: a current period whose `ends_at` has already passed (expired, but the hourly job
has not closed it yet) is closed as 'expired' at its own `ends_at`, whoever closes it; only a period still running is
closed as 'replaced' / 'ended_by_admin' at now. The expiry notification stays the job's alone (as today, a person
whose lapsed plan is replaced by an admin before the job runs gets no "expired" notice). The claim-trial endpoint keeps
its two checks (already claimed; an active paid plan) and, like today, works from a lapsed paid plan: it closes that
period first.

`premium_ended_at` is dropped (the closed period's `ended_at` replaces it).

### Admin

- New `GET /api/admin/users/{id}/plan-history`: the person's periods, newest first, with the admin names/e-mails for
  `granted_by` / `ended_by` resolved where the admin still exists.
- `UserDetail.jsx` gets a "Plan history" section under the plan editor: one line per period — plan, from–to (or
  "lifetime"), how it started (Trial / Set by admin / Upgrade request / Before history), how it ended (Expired /
  Replaced / Ended by admin / Current), by whom. English only like the rest of the admin.
- Existing admin log entries stay as they are.

### Migration

One revision after `f9b3d5a7c1e4`:

- Create `plan_periods`, its indexes and the view.
- Backfill, per user (all made-up dates are clamped so starts_at <= ends_at and ended_at >= starts_at):
  - paid `subscription_type`: one open period — plan, source 'trial' if `trial_ends_at` is set else 'migrated',
    starts_at = `created_at` (the real start is unknown), ends_at = `subscription_expires_at`; reminder columns
    copied (`trial_reminder_*` for a trial; `plan_reminder_*_for` only when it equals the current expiry).
  - free with a non-null `subscription_expires_at` (a lapsed plan the job already downgraded): one closed period,
    ended 'expired' at the expiry, source 'trial' if `trial_ends_at` is set (the job leaves it) else 'migrated' with
    plan 'plus' (the old plan is unknowable; pre-production, so acceptable — ruling), so the kept expiry still shows.
  - `has_claimed_free_trial` true and still no 'trial' row: one closed trial period with starts_at = ends_at =
    ended_at = the user's `created_at`, 'expired'. It can never be "latest" ahead of an open period (rule above), and
    it keeps the one-trial rule for that person.
- Drop the nine columns and `ix_users_premium`.
- Downgrade rebuilds the nine columns from the latest period (and `has_claimed_free_trial` from any trial row), then
  drops the table and view. Up-down-up must be clean (the e2e migration checks do this).

Deploy: migrate and restart in one step (the old server code reads dropped columns). Admin after the server. The app
does not change.

### Tests

- New e2e suite `test_plan_history.py`: every writer row above produces the right period; derived fields match today's
  meanings in each state (free, trial, paid, lifetime, expired-not-yet-closed, expired-closed, ended by admin);
  one-trial and one-current indexes; reminders once per period and re-armed by a renewal; the admin endpoint and
  access rules (admin only, any admin role that can view users); migration backfill + up-down-up.
- Existing suites keep what they check. Fixtures that write plan fields — raw `UPDATE users SET ...` (about 47) and the
  Mongo-style adapter in `e2e/pgcompat.py` (about 19 calls) — switch to one shared e2e helper (e.g.
  `set_plan_sql(user_id, plan, expires_at, trial=False)`) that writes periods. Assertions that read the dropped columns
  back read the derived values instead (a helper returning the same four fields), with the same expected values;
  checks on reminder columns read the period's stamps. Migration checks that assume the old columns at head (e.g.
  `plans_subscription_checks.py:114-129`, the `premium_ended_at` check) are rewritten to run at the revision below
  plan history, keeping what they prove. Any changed expectation is a ruling, listed in the ledger.
- The full backend suite must match the baseline; app tests and analyze unchanged (no app change).

## Left to the builder

The view vs LATERAL choice; id generation (follow `upgrade_requests`); exact admin wording within the lines above;
how the shared test helper is named and where it lives (`e2e/` helpers module).
