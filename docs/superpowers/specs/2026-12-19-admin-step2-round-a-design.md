# Admin redesign Step 2, Round A: a person — design

**Date:** 2026-12-19. **Base:** main 77b7219 (Step 1 merged and pushed).
**Design source:** `docs/admin-redesign/` (HANDOFF.md, screens `Users`, `UserDetail`, `ModUsers`, `ModUserDetail`,
`PhoneUsers`, `PhoneUserDetail`, `DarkUsers`, `DarkUserDetail`, `DialogTrialDays`, `DialogExport`, `DialogSendMessage`).
**Code map:** written 2026-12-19 by an explorer; key facts are repeated below where a decision rests on them.

## Why

The owner wants the whole admin panel from Claude Design ready before launch ("I can't wait until I have users"). Step 1
gave the new look. Step 2 adds what needs server work, in five rounds; Round A is everything about one person: hiding
emails from moderators, a sign-in card, more trial days, "Fix it" tools, private notes, tags, ticking several people for
one action, and downloading the list as CSV.

The owner opted out of design questions ("choose what is proper and best for long term"). Every choice below marked
**Ruling** is mine, to be reported to the owner.

## Goals

1. Moderators never receive a person's full email from the server.
2. An admin can see and fix a person's sign-in trouble, trial, stuck AI work and plan on their phones without database
   access.
3. Admins can label people (tags), keep private notes about them, act on many at once and export the list.

## Non-goals (this round)

- Recently deleted / 30-day restore, currencies editor, Family books (Round B).
- Saved groups, assign/Mine, Undo history (Round E). Tags are not broadcast audiences yet.
- Merging tags with the maintenance "testers" list (App control, Round E).
- Anything that needs a new app version.

## Anti-goals

- Admins never read, add, edit or delete anyone's entries, budgets, goals or accounts (HANDOFF privacy rule).
- No action that spends AI money or touches many people without the admin seeing exactly what will happen first.
- Nothing a moderator can use to learn a full email (including search probing).

## Roles (existing)

`super_admin` > `admin` > `moderator`. Guards in `backend/admin_utils.py`: `require_super_admin`,
`require_admin_or_super` (write), `require_moderator_or_above` (read). Frontend: `canWrite(role)`, `isSuperAdmin(role)`.
Every new write route is `require_admin_or_super`; every new read route `require_moderator_or_above` unless said
otherwise. Every write is logged through `admin_utils.log_admin_action` (or the file's local `_log`).

## 1. Moderator email masking

- **Ruling:** mask format `<first two characters of the local part>•••@<domain>` (one character when the local part has
  1–2 characters), exactly as in `ModUsers.dc.html` (`ma•••@gmail.com`). A shared helper `mask_email(email) -> str` and
  `email_for(role, email) -> str` (full for admin/super, masked for moderator) live in `backend/admin_utils.py`.
- Applied on the server to every moderator-readable response that carries a **person's** email: users list, user
  detail, upgrade requests (`email`), feedback (`user_email`), AI usage per user (`user_email`, and the family-book label
  `"Family book · owner {email}"`), and any new Round A response (notes, tags, bulk results). Admin emails (who did
  what) are not masked. Super-admin-only routes (Activity log, Money, change email) are unchanged.
- **Search:** for moderators, the users search matches names, and an email only when the search text equals the whole
  email (case-insensitive). Admins and super admins keep substring email search. **Ruling:** this lets a moderator find
  the person who wrote in with their address without being able to probe emails letter by letter.
- The admin UI hides "copy email" for moderators and shows the masked text as given.

## 2. Sign-in card (user detail)

- New nullable column `users.last_sign_in_at timestamptz`, written on every successful app sign-in (email+password, and
  any other app sign-in path the implementer finds, e.g. Google). Token refreshes don't count.
- User detail gains `sign_in`: `{ is_verified, verified_at, last_sign_in_at, reset_locked_until }` where
  `reset_locked_until` is `password_resets.locked_until` when it is in the future, else null.
- `POST /api/admin/users/{id}/unlock-reset-codes` (write): clears `locked_until`, `attempts`, `attempts_since` on the
  person's `password_resets` row, and forgets the in-memory request limiter (`_otp_request_limiter`, 1/min 5/hr per
  email) for their email. Logged `user_reset_codes_unlocked`. 409 `{code:"not_locked"}` when nothing is locked.
- Card shows: email verified (yes + date / no), last sign-in (or "Not since this was recorded"), and a red "Reset codes
  locked until 3:42 PM" row with **Unlock** when locked.

## 3. Give more trial days

- `POST /api/admin/users/{id}/trial-days` body `{days: int 1..90}` (write). Only when the person's open plan period is a
  trial that hasn't ended; otherwise 409 `{code:"no_trial"}`. Moves that trial's `ends_at` later by `days`; it stays a
  trial (`source='trial'`), records **no payment**, keeps plan history intact. Sends the existing silent FCM
  `{"type":"subscription_updated"}`. Logged `user_trial_extended` with old and new end.
- **Ruling:** the "trial ends soon" reminder logic must still behave: if the reminder was already sent for the old end,
  the implementer makes sure the person can be reminded again for the new end (check how reminders are de-duplicated).
- UI: "Give more trial days" button on the plan card only for people on a trial; pop-up per `DialogTrialDays`.

## 4. "Fix it" tools (user detail card)

Three buttons, write roles only, each logged:

1. **Release a stuck report.** **Ruling:** the admin does not re-run AI work for the person (that spends AI money
   without the person asking). Instead: any of the person's `custom_insights` rows with `status='pending'` older than
   5 minutes are marked failed with their quota given back through the existing `_finish`/`_give_back` path (same
   result as the 20-minute sweeper, just sooner); the person can ask again in the app.
   `POST /api/admin/users/{id}/fix/release-stuck-report`. 409 `{code:"nothing_stuck"}`. Logged
   `user_stuck_report_released`.
2. **Write this week's insight again.** `POST /api/admin/users/{id}/fix/regenerate-insight`: for the person's personal
   book, replaces this week's weekly insight using the same generator the app route uses (`_generate_insight` /
   `generate_weekly_insight`), in the background; returns 202. **Ruling:** allowed once per person per 24 hours (409
   `{code:"too_soon", retry_at}`), because each run costs AI money. Logged `user_insight_regenerated`.
3. **Refresh plan on their phones.** `POST /api/admin/users/{id}/fix/refresh-plan`: sends the silent
   `{"type":"subscription_updated"}` message to all their devices; returns `{devices: n}`. Logged
   `user_plan_refresh_sent`. The UI says this only reaches phones with the app open (the app handles it in the
   foreground only).

User detail gains `fix`: `{ stuck_report_since: datetime|null, weekly_insight_at: datetime|null,
insight_regenerate_after: datetime|null }` so buttons show their state.

## 5. Private notes

- Table `admin_user_notes`: id, user_id (FK users ON DELETE CASCADE), admin_id (FK admins ON DELETE SET NULL),
  admin_email (text, snapshot), body (text, 1–2000 characters after trimming), created_at, edited_at.
- Routes: `GET /users/{id}/notes` (read; newest first), `POST /users/{id}/notes` (write), `PATCH /notes/{note_id}`
  (author only), `DELETE /notes/{note_id}` (author, or any super admin).
- **Ruling:** all admin roles may read notes (moderators help people too); only write roles add. Logs record that a
  note was added/edited/deleted, never its text.
- UI: Notes card on the user detail page, per `UserDetail.dc.html`.

## 6. Tags

- Table `admin_tags`: id, name (1–24 characters, unique case-insensitively), tone (`jade|gold|blue|red|grey`),
  created_at. Table `user_tags`: user_id (FK users CASCADE), tag_id (FK admin_tags CASCADE), added_by_admin_id (FK admins
  SET NULL), added_at; primary key (user_id, tag_id).
- The migration seeds **Tester** (blue), **VIP** (gold), **Shop owner** (jade), matching the design.
- Routes: `GET /api/admin/tags` (read, with a count of people per tag), `POST/PATCH/DELETE /api/admin/tags/{id}`
  (write), `PUT /api/admin/users/{id}/tags` body `{tag_ids: [...]}` (write; replaces the person's tags). Logged.
- Users list rows gain `tags: [{id, name, tone}]`; the list accepts `tag=<id>` as a filter. User detail gains `tags`.
- **Ruling:** tags are created from the tag picker on a person ("Create tag …"), and renamed, recoloured or deleted in
  a small Tags section on the Settings page (write roles). Deleting a tag removes it from everyone after a
  confirmation that says how many people have it.

## 7. Ticking several people (bulk actions)

- `POST /api/admin/users/bulk` (write) body `{user_ids: [1..100 ids], action, ...}`:
  - `message` `{title, body}`: same as the single Send message.
  - `give_plan` `{plan: "plus"|"pro", until: date}`: same path as the single plan change, with amount received 0
    (**Ruling:** a bulk plan is a gift; amounts are recorded per person on the single page).
  - `extend_plan` `{months: 1..12}`: only for people on a paid (non-trial) plan; others come back failed with a reason.
  - `add_tag` / `remove_tag` `{tag_id}`.
- Each person goes through the same function as the single action (same checks, same per-person log entry). The
  response is `{done: [ids], failed: [{id, reason}]}`; one failure does not stop the rest.
- **Ruling:** only the ticked rows on screen can be acted on (max 100); there is no "all people matching this filter"
  — mass actions stay deliberate. The bulk bar shows the count, the action pop-up repeats it ("Send to 12 people").
- Checkboxes are shown to write roles only.

## 8. Download CSV

- `GET /api/admin/users/export.csv` (write roles: **Ruling**, because it contains full emails) with the list's filters
  (search, plan, status, tag, sort). Up to 10,000 rows. Columns: Name, Email, Plan, Plan ends, Trial ends, Language,
  Currency, Joined, Last active, Transactions, Tags, Suspended. Dates in Yangon time (`YYYY-MM-DD HH:MM`).
- UTF-8 with BOM (Excel shows Myanmar text). Cells starting with `= + - @` (or tab/CR) get a leading `'` to stop
  spreadsheet formulas. File name `toe-pwar-users-YYYY-MM-DD.csv`. Logged `users_exported` with filters and row count.
- UI: "Download CSV" on the Users page opens `DialogExport` (shows what filters apply and how many rows, then
  downloads).

## Tests

- Server: a new e2e suite `e2e/test_admin_people.py` against the local stub (added to `SUITES` in
  `e2e/run_backend_suite.py`), covering every route above for each role (moderator gets 403 on writes and masked
  emails everywhere), the 409 cases, CSV escaping and BOM, bulk partial failure, trial extension without a payment row,
  and the search rule. Existing suites must stay green.
- Admin: vitest for pure helpers added (e.g. bulk-bar text, tag tone mapping); lint and build clean.
- Controller checks every screen in the browser (light, dark, phone, moderator) on the local stub.

## Deploy

Server + admin. Migrations: `users.last_sign_in_at`, notes, tags (+seed). No app change. Push order: one push; the
auto-deploy runs migrations before the restart.

## Left to the builder

Exact component split in `admin/src`, copy wording within the design's words, index choices, how the background insight
run is scheduled (reuse what exists).
