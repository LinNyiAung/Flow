# Admin redesign Step 2, Round B: deleting and data — design

**Date:** 2026-12-19. **Base:** main cef91c7 (Round A merged; Alembic head `d7f2a5b9c4e6`).
**Design source:** `docs/admin-redesign/` (HANDOFF.md lines 71, 79, 109-110, 125, 175-176, 189-196; screens
`DeletedPeople`, `PhoneDeletedPeople`, `DarkDeletedPeople`, `DialogDeleteUser`, `Users` (header link), `UserDetail`
(danger zone, Books card), `Currencies`, `ModCurrencies`, `PhoneCurrencies`, `DarkCurrencies`, `FamilyBooks`,
`ModFamilyBooks`, `PhoneFamilyBooks`, `DarkFamilyBooks`). There is no `ModDeletedPeople` screen.
**Code map:** read 2026-12-19; the facts a decision rests on are repeated below with their file.

---

## RULINGS NEEDED (owner decides before Tasks 1-3 and Task 6 are built)

Tasks 4-5 and 7-8 (currencies, family books) do not depend on these and can be built first.

### RULING NEEDED 1 — What "Recently deleted" may honestly do

Today every delete of a person is immediate and permanent (see "How deleting works today"). The panel says so
("Their books, entries and chats are deleted. This can't be undone." — `admin/src/UserDetail.jsx:537`,
`UserActions.jsx:243`), and an earlier owner ruling made admin "Delete account" permanent. The app tells a person who
deletes their own account: "Deleting your account will permanently remove all your data … This action cannot be
undone." (`localization_service.dart:642`, `:652`). The app's privacy text says "When you delete your account, we will
permanently delete your data within 30 days" (`:904`). The design wants the opposite: "Deleting keeps the account for 30
days with Restore" (HANDOFF line 79) and a Restore button on `DeletedPeople`.

A restore needs the data to still exist, so any Restore means **keeping data that is hard-deleted today**.

| Option | What it is | Cost |
|---|---|---|
| **A. Keep delete permanent; a read-only record** | Admin delete stays as today (optionally with a reason). "Recently deleted" lists the admin deletes of the last 30 days from the Activity log (email, who, when, reason) with no Restore. Self-deletes are not listed (nothing about them is kept). | Small (one task, no migration). The design's Restore is not built; a wrong delete stays unrecoverable. |
| **B. A 30-day hold for admin deletes only (recommended)** | Admin "Delete account" hides the account at once (signed out everywhere, refused at sign-in as if it didn't exist, gone from every admin list, count and job) and keeps all its data; a super admin can Restore it, or "Remove for good now"; an hourly job removes it for good after 30 days through today's delete path. A person deleting their own account in the app is **unchanged**: immediate and permanent, as the app tells them. | One migration (3 columns on `users`), about 12 read paths learn to skip held accounts, a purge job, three routes, new delete wording. The held person's email stays taken for up to 30 days (they can't re-register until it is removed; "Remove for good now" frees it). Their family keeps them as a member until removal. Two existing e2e suites change. Contradicts the earlier "admin delete is permanent" ruling, which the owner must withdraw. |
| C. A hold for every delete, self-delete too (the design as drawn) | B, plus the app's own delete keeps data 30 days. | Everything in B, and the app's delete screen ("permanently", "cannot be undone") would be untrue. Changing that text needs an app release, which this round must not need. Not buildable in this round. |
| D. Restore single entries, budgets, goals | — | Personal items leave no copy at all. Family items have a snapshot (`book_deletions`), but restoring needs moves, account legs and goal allocations re-made (the family-deletions spec's non-goal), and admins never add or edit anyone's entries (HANDOFF privacy rule). Not offered. |

**Recommendation: B.** It gives the design's safety net for the only kind of delete people don't ask for themselves
(an admin's), keeps what every person was told about their own delete, and matches the privacy text's 30 days. The
filter risk the family-deletions spec warned about is contained by hiding held accounts at the few places a person is
looked up (`sql/users.py`), so a forgotten filter fails closed (the account looks missing), not open.

**What it costs if wrong:** if B is built and the owner wanted A, an admin-deleted person's data lives up to 30 days
longer than the old wording promised (the new wording says so; no person was told otherwise), and three tasks of work
are spent; the hold can be switched to "remove at once" by calling the purge for every held account. If A is built and
the owner wanted B, one mistaken admin delete loses a person's whole history with no way back.

If the owner picks **A**, the plan's "If the owner picks Option A" section replaces Tasks 1-3 and changes Task 6.

### RULING NEEDED 2 — May admins change a family?

`FamilyBooks.dc.html` has write buttons: "Transfer ownership", and per invite "Resend", "Cancel", "Send again". In the
code only the family itself does these (`families/service.py`: the owner hands over; family admins invite and cancel),
each under the family lock with the owner's plan limits.

| Option | Cost |
|---|---|
| **a. Read-only Family books (recommended)** | Support can see a family's shape and tell the person what to do in the app; it can't fix it for them. An owner whose account is deleted already hands over automatically (`before_account_delete`). |
| b. Invites only (cancel / resend) | An admin acts as a family admin; invites count against the owner's plan limit, so each must go through `create_invite`/`cancel_invite` rules with an admin actor the service doesn't have today. One more task. |
| c. Invites and transfer of ownership | b, plus an admin can move who pays for and controls a family without the owner. Needs a consent rule (the owner asked by email?) the owner must define. |

**Recommendation: a.** **Cost if wrong:** a family stuck with an unreachable owner waits for the owner (or their
account deletion) instead of being fixed by support; adding b later is one task on these routes.

---

## Why

Round B of Step 2: the "data" pages. Recently deleted (with Restore, if ruled), the Currencies editor the currency
project left for later ("An admin screen to add or edit currencies … can come later and is small once the list is in
the database", `2026-12-14-currencies-design.md` non-goals), and Family books, the one People page that is server work
only (HANDOFF line 176).

The owner opted out of design questions ("choose what is proper and best for long term"). Every choice below marked
**Ruling** is mine, to be reported; the two items above are the owner's.

## Goals

1. (Ruling 1 = B) A super admin's delete can be undone for 30 days; nothing a person was told about their own delete
   changes.
2. Admins add currencies, edit their signs, names and words, switch them on or off and order them, without a developer.
3. Admins see every family book: owner, plan, members, invites, activity and how many items members deleted — never
   what the items were.

## Non-goals (this round)

- The gold price (HANDOFF line 125; see section 2).
- Admin writes on a family (Ruling Needed 2 = a).
- Restoring single entries, budgets, goals, moves (option D above), and any admin-side "recently deleted" for admin data
  (admins, feedback, announcements, versions, texts, bills, payments, notes, tags: the Activity log records those).
- Anything that needs a new app version.

## Anti-goals

- A held account showing up anywhere as if alive: a list, a count, a search, a job, a message, a sign-in.
- A held account's data changing because it is held (restore gives back what was there).
- Admins seeing a family's entry, goal, budget or move names or amounts (HANDOFF line 195, owner's privacy decision).
- A currency edit that changes how existing amounts round (decimals), or that lets one word mean two currencies.
- Panel copy that promises more than the server does.

## Roles (existing)

`super_admin` > `admin` > `moderator`; guards in `backend/admin_utils.py`. Every new write route is
`require_admin_or_super` unless said otherwise; every read route `require_moderator_or_above` unless said otherwise.
Every write is logged with `log_admin_action`, with `target_user_id` / `target_user_email` when a person is the target.
Moderators get person emails through `email_for` (masked).

## How deleting works today (read from the code)

| What | Who | What happens | Kept anywhere? |
|---|---|---|---|
| Account, admin | super admin, `DELETE /api/admin/users/{id}` (`admin_routes.py:1107`) | One transaction: `families_service.before_account_delete` (member → former; owner → hand over to the longest-standing admin, else account member; alone → family deleted with its book), then `users_db.delete_user`; every user table cascades. Logged `deleted_user`. | Only the log row (email, admin, time). |
| Account, self | the person, `DELETE /api/auth/delete-account` with password (`auth_routes.py:633`) | The same transaction. Not logged. | Nothing. |
| Whole family | owner, typed name (`families/service.py:226`) | `families` row deleted; its book and all its data cascade. | Nothing. |
| Family member | family admins (`remove_member`), leave | Account member → `former`; placeholder with tags → former, else deleted. | The member row. |
| Entry, move, goal, budget in a **family** book | members by their rights | Hard delete in a transaction that also writes `book_deletions` (title, amount, full snapshot). | `book_deletions`, shown to members in the app ("Deleted items"). |
| Entry, move, goal, budget in a **personal** book | the person | Hard delete. | Nothing. |
| Repeat | the person / family | No delete: "stop" (`repeat_routes.py:221`); stays listed. | The repeat. |
| Account (money) | the person | Archive / restore (`account_routes.py:65-70`); delete only when it has no entries. | Archived row. |
| Custom report | the person | Ready → hard delete; failed → contents cleared, row kept as a counted attempt. | Failed rows only. |
| Chat history, notifications, insights | the person | Hard delete. | Nothing. |
| Admin-side data | admins | Hard deletes, logged. | The log row. |

So the only deletes "Recently deleted" can honestly cover are account deletes, and only from now on, and only if the
owner accepts keeping the data (Ruling Needed 1).

## 1. Recently deleted (as recommended: Option B)

### The hold

- New `users` columns: `deleted_at timestamptz NULL`, `deleted_by text NULL` (the admin id; no foreign key, as
  `suspended_by`), `deleted_reason text NULL` (≤ 200 characters). A partial index on `deleted_at` where it is set.
  `HOLD_DAYS = 30`; an account is **removed for good** at `deleted_at + 30 days` (within the hour).
- Admin "Delete account" (`DELETE /api/admin/users/{id}`, still super admin only) becomes: in one transaction, lock the
  user row, re-read it, set the three columns, end every session (`password_version + 1`) and forget their devices
  (`sign_out_everywhere`). Body (optional) `{reason}`. Answer `{deleted: true, removed_on}`. Logged `deleted_user` with
  "Hidden for 30 days; removed for good on <date>" and the reason. **Ruling:** the reason goes in the JSON body, never
  the URL (it may name another email).
- Nothing else is touched: books, entries, plan periods, notes, tags, family membership all stay.

### Hidden means hidden (fails closed)

**Ruling:** held accounts are hidden at the lookup helpers, so new code is safe by default:

- `users_db.get_user`, `get_user_by_email`, `get_user_with_book_by_email` skip held rows unless
  `include_deleted=True`, which only the hold module passes. Effects: the app's token stops working (401 "User not
  found", the app signs out as for a deleted account today); sign-in answers exactly like an unknown email; reset-code
  requests answer like an unknown email and send nothing; registering the email answers "Email already registered"
  (the unique index); every admin route on the person answers 404; bulk actions report `not_found`.
- Every "all people" query skips them: `count_users`, `user_ids`, `list_fields` (broadcast audiences, Overview and
  Users counts), `_admin_conditions` (Users list, count, CSV), `upgrade_requests.list_with_users` and `count_pending`
  (their pending request disappears and comes back on restore), the plan jobs' rows (`plan_periods._job_rows`: no
  expiry run or reminder while held; `effective_plan` still honours the end date), and the local jobs' person subjects
  and **personal** book subjects (no reminders, insights, rollovers or repeats on their own book while held).
- **Kept on purpose:** AI usage rows (money that was spent; opening the person gives 404), sign-up trends (history),
  family books (the family is not deleted: its jobs run, its members still see the held person as before), the Activity
  log, feedback rows.
- The repeat job back-fills missed copies for 31 days (`recurring_transaction_service.CATCHUP_WINDOW_DAYS`), so a
  restore within the hold gets their repeating entries at the next run.

### Recently deleted routes (super admin only; prefix `/api/admin/deleted-users`)

**Ruling:** a prefix of its own, so `GET /api/admin/users/deleted` can't be taken by `GET /api/admin/users/{user_id}`.

- `GET` → `{items: [{id, name, email, plan, deleted_at, removed_on, days_left, deleted_by: {id, name, email} | null,
  reason}]}`, newest deletion first. `plan` is their plan **now** (**Ruling:** the design's "Was on" would need a
  snapshot column; the plan keeps running during the hold, so the column says "Plan").
- `POST /{id}/restore` → `{restored: true}`: clears the three columns under the row lock. 404 `not_found` (no such
  row), 409 `not_deleted`. Logged `user_restored`. They sign in again themselves (sessions were ended).
- `POST /{id}/remove` body `{confirm_email}` → `{removed: true}`: removes for good now, through the same path as the job.
  409 `confirm_mismatch` (case and spaces ignored), 409 `not_deleted`. Logged `user_removed_for_good`. **Ruling:** POST
  with a body rather than DELETE with one.

### Removal for good

An hourly job (minute 50, default zone) removes every account held for 30 days or more: per account, one transaction
that locks the row, re-checks it is still held and due, runs `before_account_delete` and `delete_user`, then announces
a new family owner as today. Logged `user_removed_for_good` with `admin_id` NULL and **Ruling:** `admin_email`
`"system"`. One failure is logged and the rest continue.

### Panel

- Users page header: "Recently deleted" (super admins only), opening the page in the Users area (breadcrumb "Users ›
  Recently deleted"; not in the sidebar, as in the design).
- Page per `DeletedPeople`: title "Recently deleted"; subtitle "People an admin deleted in the last 30 days. Restore
  brings back their account and books as they are." Card "Deleted in the last 30 days" / "Hidden from the app and from
  Users. Removed for good when the days run out." Columns Person, Plan, Removed for good in (gold when ≤ 7 days),
  Deleted by, Reason, Restore; a "Remove for good now" item per row (typed email). Note: "Restoring signs nothing back
  in by itself; they sign in again as usual." A second note: "People who delete their own account in the app are
  removed at once and are not listed here."
- Delete pop-up per `DialogDeleteUser`, worded to what the server does: "Delete <name>?" / "They are signed out on
  every phone and hidden right away. For 30 days you can restore their account from Users › Recently deleted; after
  that their books, entries and goals are removed for good. Their family keeps them as a member until then." Reason
  (optional, ≤ 200), "Type their email to confirm", Cancel / "Delete account". The design's "and devices" is left out
  (devices are forgotten at once, not kept).
- Danger zone: "Hidden for 30 days, then removed for good. You can restore it from Recently deleted until then."
- Moderators and admins: no link, no page (403).

## 2. Currencies editor

Facts: `currencies` table (code PK, symbol, name, name_my, decimals 0-4, position, active, aliases text[]; "rows are
never deleted"); the server keeps it in memory and reloads every 60 s (`currency_list.start_refresh_loop(60)`); the app
reads `GET /api/currencies` at start **and on every resume** (`frontend/lib/main.dart:124`, `:199`); a code the app
doesn't know shows as its code. Registration gives every new person `default_currency "usd"` (`auth_routes.py:217`).

- Routes (prefix `/api/admin/currencies`): `GET` (read; every currency with its aliases and `signup_default`), `POST`
  (write; add), `PATCH /{code}` (write; symbol, name, name_my, aliases, active), `PUT /order` (write; `{codes}` in the
  new order, exactly every code). After each write the server reloads its own list at once.
- Rules (all **Rulings**):
  - code: three letters, stored lowercase, permanent; taken → 409 `currency_exists`.
  - decimals: chosen when adding (0-4), **never changed** afterwards (a change would re-round every amount already kept
    in it, an anti-goal of the currency project).
  - aliases ("Words voice entry understands"): lowercased, trimmed, 1-20 characters each, at most 20, duplicates dropped,
    the currency's own code dropped. A word that is another currency's code or alias → 409 `alias_taken` naming that
    currency (one word must not mean two currencies to the readers).
  - symbol 1-5 characters; name 1-40; Myanmar name up to 40 (empty clears it).
  - switching off: refused for the last switched-on currency (409 `last_active`) and for the sign-up currency (409
    `signup_currency`; `currency_list.SIGNUP_CURRENCY = "usd"` replaces the literal in `auth_routes.py`). Switched off
    means retired, exactly as the currency project defined it.
  - every write runs in one transaction that first locks every currency row, then re-reads, so two admins adding the
    same word can't both succeed.
- Logs: `currency_created`, `currency_updated` (field: old → new), `currency_switched_off` / `currency_switched_on`,
  `currencies_reordered`. No person is the target.
- Panel page "Currencies" in the App group after Plans, per `Currencies` / `ModCurrencies`: table Order, Code, Sign,
  Name (and Myanmar), Decimals, Words, On, Edit; "Add currency"; reorder with up/down arrows like Categories (**Ruling:**
  the design says "Drag to reorder"; arrows are the panel's keyboard-friendly pattern). Note, corrected to the truth:
  "Switching a currency off keeps everything already in it working; people just can't pick it for anything new. The
  server uses a change within a minute; phones get it the next time the app is opened." The add pop-up says decimals
  can't be changed later, and that Numbers & times has no amounts for a new currency until they are set.
- **Gold price: not built (Ruling).** The design's own note says it needs an app update and that the accounts design
  left gold out; nothing would read a stored price. It is a placeholder by the panel's rules. It comes with a gold
  accounts project.

## 3. Family books

Read-only for every role (Ruling Needed 2 = a). Routes, prefix `/api/admin/family-books`:

- `GET /stats` → `{families, members, placeholders, average_size, read_only, deleted_30d}` (members = active account
  members; average = (members + placeholders) / families, one decimal; read_only = families whose owner isn't on an
  effective Plus or Pro, or have no active owner; deleted_30d = `book_deletions` rows of the last 30 days, all families).
- `GET ?plan=&search=&skip=&limit=` → `{items: [{id, name, created_at, owner: {user_id, name, email, held} | null,
  plan, read_only, over_limit, members, placeholders, entries, last_entry_at}]}`. `plan` filter is the owner's effective
  plan (no active owner = free). `search` matches the family name or the owner's name, never an email (**Ruling**: no
  probing for moderators). `entries` counts entries that are not move legs; `last_entry_at` is the newest entry's
  `created_at`. Sorted newest activity first. Owner email through `email_for`.
- `GET /{family_id}` → `{family: {id, name, created_at, currency, plan, read_only, over_limit}, limits: {max_members,
  max_placeholders}, members: [{id, display_name, kind, role, status, joined_at, left_at, user_id}], deletions: {days:
  30, total, by_type: {entry, move, goal, budget}, by_member: [{member_id, display_name, count}]}, invites: [{id, email,
  status, created_at, expires_at, invited_by, linked_to}], ai_cost_month}`; 404 `family_not_found`.
  - **Counts only** for deletions: never `title`, `amount`, `currency` or `snapshot` of `book_deletions`; no entry,
    goal, budget or move name or amount from any table (HANDOFF line 195, the owner's decision). **Ruling:** counts by
    kind and by the member who deleted ("Ko Ko Maung: 3"), which answers "who deleted my entry?" without the item; the
    card adds "Each item is listed for the family in the app under Family › Deleted items."
  - invites: newest 20; email via `email_for`; a pending invite past its expiry is shown as expired (computed; a read
    route doesn't write). **Ruling:** an accepted invite shows "Accepted" with no date (the table records none).
  - `ai_cost_month`: the family book's own AI spend this UTC month (USD), shown inline instead of the design's "AI cost"
    button (**Ruling**).
  - `over_limit`: active account members above the owner's plan's `max_members`, or placeholders above
    `max_placeholders`.
- User detail gains `family: {id, name, role, members, placeholders} | null` (their active membership) so the person's
  page can show "<family> · Owner · 4 members, 1 placeholder" with "Open in Family books" (design `UserDetail` Books
  card).
- Panel page "Family books" in the People group after Upgrade requests, per `FamilyBooks` / `ModFamilyBooks`: four
  stat cards (Family books, Average size, Read-only — subtitle corrected to "Owner isn't on Plus or Pro", Items deleted
  "By members, last 30 days"), plan pills All / Pro / Plus / Free, search, table (Family book, Owner, Plan, Members as
  "4 + 1 placeholder" / "2 · read-only", Entries, Last entry, Open), "Load more". Detail: name, "Started <date> ·
  <currency name>", plan badge, members with role lines, "Open owner" (opens the person; a held owner shows "Deleted"
  instead), AI cost this month, the deletions counts card, the invites card (no buttons). No write controls for anyone.

## Tests

- Server: a new e2e suite `e2e/test_admin_data.py` (added to `SUITES` and `PRINT_ONLY` in
  `e2e/run_backend_suite.py`) with sections `hold`, `restore`, `purge`, `currency`, `families`, `clean`, covering every
  route for each role, the 409s, the hidden-everywhere inventory, restore giving back identical row counts, purge vs
  restore, alias collisions, and that no family response contains a test entry's or goal's name or amount.
  `test_family.py` and `plans_upgrade_request_checks.py` change where they expect an admin delete to remove rows at once.
- Admin: vitest for the new pure helpers; lint and build clean; main bundle under 500 kB (the three pages are lazy).
- Controller checks every screen in the browser (light, dark, phone, moderator) on the local stub.

## Deploy

Server + admin. One migration (`users` hold columns) only with Option B. No app change. One push; the auto-deploy runs
the migration before the restart.

## Left to the builder

Exact component split in `admin/src`, copy within the design's words and the rulings above, index details, query
shapes (scalar subqueries vs joins) as long as the list stays one query per page plus fixed extras.
