# Admin Accounts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A super admin can change another admin's role, and any admin can reset a forgotten password with an
emailed code (from the sign-in page, or sent by a super admin), without anyone ever seeing a password.

**Architecture:** Five reset columns on `admins` and a new `backend/admin_reset.py` that mirrors the users' reset
flow (code by email, rate limit in memory, wrong-code lock on the row). Two public admin routes for "Forgot
password?", one super-admin route to send a code, one to change a role with the last-super-admin rule enforced in
the same SQL statement. The panel gets a role select and "Send reset code" on the Admins tab, and a two-screen
"Forgot password?" on the sign-in page.

**Tech Stack:** FastAPI + SQLAlchemy Core (asyncpg) on Postgres 16, Alembic; React + Vite admin panel; e2e tests
against the local stub.

**Spec:** `docs/superpowers/specs/2026-11-29-admin-accounts-design.md` (binding).

## Global Constraints

- No route, log line, response or email ever contains a password or a reset code, except the reset email itself
  (which contains the code).
- Roles: `super_admin`, `admin`, `moderator`. Role changes and "Send reset code" are super admin only
  (`require_super_admin`, others get 403). There is always at least one super admin. A super admin can't change their
  own role (400 `{"detail": {"code": "own_role", "message": "You can't change your own role."}}`).
- Admin passwords: at least 8 characters, and the two entries must match (as `admin_change_password` today).
- Reset code: 6 digits, valid 10 minutes, stored hashed (as users'). 5 wrong codes lock resets for that admin for 30
  minutes. Sending is limited per address to 1 a minute and 5 an hour (in memory, like users').
- The "Forgot password?" answers never reveal whether an address is an admin: the request always answers
  `{"message": "If that email belongs to an admin, a code is on its way."}`; a failed reset always answers 400
  `{"detail": "The code is wrong or has expired."}` (the password checks above are the only other 400s).
- A completed reset uses `admins_db.change_password` (it bumps `password_version`, so every existing sign-in of that
  admin ends) and clears the reset fields.
- Log action names: `admin_role_changed` (details "admin -> moderator", target email in details as
  "<email>: admin -> moderator"), `admin_reset_code_sent` (by a super admin; details the target email),
  `admin_password_reset` (logged as the admin who reset; details "via emailed code").
- The reset email: English; subject "Your admin panel reset code"; heading "Admin panel password reset"; intro "Use
  this code to set a new password for the admin panel. It expires in 10 minutes."; footer "You get this email because
  someone asked to reset this admin's password on the sign-in page or a super admin sent it. If that wasn't you or
  expected, ignore it; your password stays the same."; same card layout as `email_service.build_reset_email`, with
  the code in the same box.
- Commands: `$PY` = `C:\Users\LINNYI~1\AppData\Local\Temp\claude\C--projects-Flow\88f449c7-2e35-4a07-890d-5a91aa9c3948\scratchpad\venv_final\Scripts\python.exe`;
  `$S` = `C:\Users\LINNYI~1\AppData\Local\Temp\claude\C--projects-Flow\88f449c7-2e35-4a07-890d-5a91aa9c3948\scratchpad`.
  Postgres (127.0.0.1:54329) if down: `Start-Process -FilePath "$S\pg_dl\srv\pgsql\bin\pg_ctl.exe" -ArgumentList "-D `"$S\pg_data`" -l `"$S\pg\postgres.log`" -o `"-p 54329 -h 127.0.0.1`" start" -WindowStyle Hidden`.
  Migrate: `DATABASE_URL=postgresql://flow@127.0.0.1:54329/flow_e2e`, then `Set-Location C:\projects\Flow\backend; & $PY -m alembic upgrade head`.
  Restart the stub on current code (it also resets its data): `& "$S\pg\run_suite.ps1" -NoSuite`.
  One test file: `$env:E2E_FAKE_AI='1'; $env:PYTHONIOENCODING='utf-8'; Set-Location C:\projects\Flow\e2e; & $PY -u test_admin_accounts.py <sections>` (exit 0 and no `[BUG]` = pass).
  Admin: `Set-Location C:\projects\Flow\admin; npm run lint; npm run build` (lint baseline 0 problems).
- Commits: before each commit `git checkout -- frontend/linux frontend/macos frontend/windows` (if denied, confirm
  `git status` shows no frontend changes); message written with the Write tool to a file, `git commit -F`; end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never read `.env` files.

## Review Focus

1. **An admin and a user sharing one email address**: an admin reset never touches the user's row or code, and a
   user's "Forgot password" never touches the admin (Task 1 test).
2. **An email typed with different case or spaces** ("  Boss@Example.com ") on "Forgot password?": treated as the
   same admin (Task 1 test).
3. **A code requested twice**: only the newest code works (Task 1 test).
4. **Two super admins demoting each other at the same time**: one succeeds, the other gets 409, and a super admin
   remains (Task 2 test, run the two updates concurrently in-process).
5. **A super admin opening the Admins tab on a phone**: the role select and buttons wrap, nothing overflows (Task 3,
   checked in the controller's browser check).

---

### Task 1: Admin password reset (backend)

**Files:**
- Create: `backend/admin_reset.py`, `backend/alembic/versions/20261129_<12hex>_admin_reset.py`, `e2e/test_admin_accounts.py`
- Modify: `backend/sql/tables.py` (admins: `password_reset_otp` Text, `password_reset_otp_expiry` TS,
  `password_reset_attempts` Integer, `password_reset_attempts_since` TS, `password_reset_locked_until` TS, all
  nullable), `backend/sql/admins.py`, `backend/admin_routes.py`, `backend/email_service.py`,
  `e2e/run_backend_suite.py` (register `test_admin_accounts` in SUITES and PRINT_ONLY)

**Interfaces:**
- Consumes: `auth_routes._SlidingWindowRateLimiter` (its `check`/`check_detail`) and `auth_routes.ResetCodeResult`
  (reuse, don't copy); `admins_db.change_password(admin_id, password_hash)`.
- Produces:
  - `admin_reset.issue_admin_reset_code(admin: dict, background_tasks: BackgroundTasks) -> ResetCodeResult`
    (reasons `sent`, `recent`, `hourly_limit`, `locked`; its own limiter instance).
  - `admin_reset.reset_admin_password(email: str, code: str, new_password: str) -> Optional[dict]`: returns the
    updated admin, or None for a wrong/expired/locked code; counts the attempt atomically and locks at 5.
  - `email_service.send_admin_reset_email(receiver_email: str, code: str) -> None`.
  - Routes in `admin_routes.py` (public, no token): `POST /api/admin/forgot-password/request` body `{"email"}` →
    200 the generic message; `POST /api/admin/forgot-password/reset` body `{"email", "code", "new_password",
    "confirm_password"}` → 200 `{"message": "Password changed. Sign in with your new password."}` or the 400s of
    Global Constraints.
  - Super admin: `POST /api/admin/admins/{admin_id}/reset-code` → 200 `{"sent": true}`; 409
    `{"detail": {"code": "reset_code_not_sent", "reason", "retry_at", "message"}}` (the users' messages); 404 unknown;
    400 for one's own id (`{"detail": {"code": "own_account", "message": "Change your own password in Settings."}}`).
  - The two public routes are added to `e2e/test_sweep.py`'s PUBLIC list.

- [ ] **Step 1: Write the failing tests** (section `reset`, throwaway admins inserted like `e2e/test_user_admin.py`'s
  `_admin`, codes read from outbox.jsonl `smtp` lines like its `_latest_otp`):
  - request for an admin → the generic message and one email to it whose subject is "Your admin panel reset code";
    request for an unknown address → the same message and no email; "  " + upper-cased email → treated as the admin;
  - reset with the code and "newpass123" twice → 200; the old token on `/api/admin/me` → 401; sign-in with the new
    password → 200; a log row `admin_password_reset`; the reset fields are null afterwards;
  - wrong code → 400 "The code is wrong or has expired."; 5 wrong codes → the 6th with the right code also 400 and
    `password_reset_locked_until` is ~30 min ahead; a code older than 10 minutes (set the expiry back in the DB) → 400;
  - two requests a minute apart (move the limiter clock in-process) → only the second code works;
  - "short" or mismatched passwords → 400 with the admin messages, the code is not consumed;
  - an admin and a user with the same email: the admin's reset leaves the user's password and
    `password_reset_otp` unchanged, and the user's own request-otp leaves the admin's fields unchanged;
  - super admin `reset-code` for another admin → `{"sent": true}`, the email, a log `admin_reset_code_sent`; at once
    again → 409 reason `recent`; for own id → 400 `own_account`; an admin or moderator caller → 403; unknown id → 404;
  - no response body, log row or the reset route's answers contain the code or a password.
- [ ] **Step 2: Run to fail; Step 3: Implement; migrate the e2e DB; restart the stub; Step 4: run to pass**
  (`test_admin_accounts.py reset`, `test_sweep.py`, `test_api.py`, `test_user_admin.py logs`); alembic downgrade -1
  and upgrade head both succeed.
- [ ] **Step 5: Commit** — `feat(backend): admins reset a forgotten password with an emailed code`.

### Task 2: Change an admin's role (backend)

**Files:**
- Modify: `backend/sql/admins.py`, `backend/admin_routes.py`, `backend/admin_models.py`, `e2e/test_admin_accounts.py`
  (section `roles`)

**Interfaces:**
- Produces:
  - `admins_db.set_role(admin_id: str, role: str) -> Literal["changed", "unchanged", "last_super", "missing"]`: one
    conditional UPDATE that refuses to move the last super admin out of `super_admin`.
  - `PUT /api/admin/admins/{admin_id}/role` (super admin) body `{"role": "super_admin" | "admin" | "moderator"}`
    (extra fields forbidden) → 200 the `AdminResponse`; 400 `own_role` for one's own id; 404 unknown; 409
    `{"detail": {"code": "last_super_admin", "message": "There must be at least one super admin."}}`; same role → 200,
    no log; a change logs `admin_role_changed`.
  - `DELETE /api/admin/admins/{admin_id}` also refuses (409 `last_super_admin`) when it would remove the last super
    admin (unreachable through the API today because self-delete is refused, kept as a guard).

- [ ] **Step 1: Write the failing tests** (section `roles`): super admin A changes admin B to moderator → 200, B's
  next request sees the moderator rules (e.g. B's PUT to a writable admin route → 403), a log line "B@…: admin ->
  moderator"; same role again → 200 and no new log line; A changes own role → 400 `own_role`; an admin or moderator
  caller → 403; unknown id → 404; `{"role": "owner"}` → 422; last-super rule: with super admins A and C, two
  in-process `set_role` calls demoting each other at once → exactly one `"changed"`, the other `"last_super"`, and one
  super admin remains; `role` for a deleted admin → 404.
- [ ] **Step 2: Run to fail; Step 3: Implement; restart the stub; Step 4: run to pass** (`roles reset clean`,
  `test_sweep.py`).
- [ ] **Step 5: Commit** — `feat(backend): super admins change an admin's role`.

### Task 3: Panel: role select and "Send reset code" on the Admins tab

**Files:**
- Modify: `admin/src/Admins.jsx`, `admin/src/api.js`

**Interfaces:**
- Consumes: Tasks 1-2 routes; `useConfirm` / `useNotify` from `admin/src/ui.jsx` (with `errorText`).
- api.js helpers: `changeAdminRole(token, adminId, role)`, `sendAdminResetCode(token, adminId)`.
- Each row except the signed-in admin's own: a role select (Super admin / Admin / Moderator). Choosing a value opens
  a warning confirm "Change <email>'s role?" with "<old> → <new>. It applies at once." (danger tone when the new role
  is lower). On 409 the message shows as an error notice and the select returns to the stored role.
- Each other row: "Send reset code" → confirm "Send a password reset code to <email>? They get a code by email to set
  a new password; their current password keeps working until they do." → success notice "Reset code sent to <email>."
  or the 409 reason as an error notice ("Not sent: …", like UserActions).
- The own row shows the role as text and "Current user", as now.

- [ ] **Step 1: Implement; Step 2:** lint 0 problems, build passes, the pop-up grep over admin/src finds nothing;
  **Step 3: Commit** — `feat(admin): change roles and send reset codes from the Admins tab`.

### Task 4: Panel: "Forgot password?" on the sign-in page

**Files:**
- Create: `admin/src/ForgotPassword.jsx`
- Modify: the sign-in page component (`LoginPage` in `admin/src/App.jsx`), `admin/src/api.js`

**Interfaces:**
- Consumes: Task 1 public routes.
- api.js helpers: `requestAdminReset(email)`, `resetAdminPassword({email, code, new_password, confirm_password})`
  (no token).
- The sign-in form gets a "Forgot password?" link under the password field. It switches the card to screen 1:
  email field and "Send code" → screen 2 shows the generic message, a 6-digit code field, new password, confirm
  password, "Set new password", and "Send a new code" (back to screen 1 with the email filled). Form checks follow
  the panel's rule (shown once touched; at least 8 characters; must match; 6 digits) with the button disabled until
  valid. On success the card returns to sign-in with the notice "Password changed. Sign in with your new password."
  and the email filled in; on a 400 the message shows under the form and the code field is cleared.
- "Back to sign in" on both screens.

- [ ] **Step 1: Implement; Step 2:** lint 0 problems, build passes, the pop-up grep finds nothing; **Step 3: Commit**
  — `feat(admin): forgot password on the sign-in page`.

After Task 4 the controller checks in a browser against the local stub with throwaway admins: a role change and its
confirm, the last-super-admin refusal shown, "Send reset code" and its 409 reason, and "Forgot password?" end to end
(reading the code from the stub's outbox), at desktop and phone width; then the full backend suite.
