# Admin redesign Step 2, Round E: workflow and messaging — design

**Date:** 2026-12-21. **Base:** branch `admin-step2-e` at e33fb8d (Rounds A–D; B, C and D not merged or deployed).
Alembic head `a2e6c9f4d7b1`.
**Design source:** `docs/admin-redesign/` (HANDOFF.md lines 56-66, 81-96, 117-118, 137-139, 141-145, 151-187; screens
`UpgradeRequests`, `ModUpgradeRequests`, `Feedback`, `ModFeedback`, `DialogReplyFeedback`, `Broadcast`, `ModBroadcast`,
`DialogBroadcast`, `Groups`, `ModGroups`, `AppControl`, `Plans`, `ModPlans`, `DialogScheduleChange`, `DialogPlansReview`,
`Renewals`, `Toasts`, and their `Phone*` / `Dark*` versions).
**Code map:** read 2026-12-21; the facts a decision rests on are repeated below with their file.

---

## Why

Round E of Step 2 (owner's split, 2026-12-18): "workflow and messaging". Seven items: assign to someone with a Mine tab
(Upgrade requests, Feedback); a "Waiting on user" status (Feedback); "Renew as before"; saved groups used by Broadcast
and the Users filters; a test broadcast to yourself; change history with Undo (App control, Plans); scheduled plan
changes such as a Thingyan price. Every item is server plus panel work; the app is not touched.

The owner opted out of design questions. Every choice below is a **Ruling** of mine. Owner-only calls (privacy; money;
reversing an earlier owner decision; anything needing an app release) take the conservative option and are marked
**FLAG for owner**. All rulings are collected at the end in the form "what — why — cost if wrong".

## Goals

1. An admin can say "I'm on this" for an upgrade request or a feedback message, and each admin has a Mine tab.
2. Feedback can be parked as "Waiting on user", answered in the app (one-way), and handled several at a time.
3. A renewal is one confirmation: same plan, same length as the person's last payment, from the end of the current plan.
4. Admins save groups of people as rules ("Plus ending in 7 days") and use them in Broadcast and on the Users list.
5. An admin sends a broadcast to their own phone before sending it to everyone, and has 10 seconds to undo a send.
6. Every change to App control and Plans is listed with who made it, and can be undone by putting the old values back.
7. A plan change (a Thingyan price) can be set to start and end on Yangon dates and runs by itself.

## Non-goals (this round)

- Anything that needs a new app version (payment proof, payment methods, new limit rows, rating question, two-way
  support chat, the old price crossed out in the app). See "In or out".
- English and Myanmar broadcast text with Ko Toe Pwar's suggestion (R28).
- Features for testers only, and merging the Tester tag with the maintenance testers list (R29).
- Undo on other settings pages (Numbers & times, Ko Toe Pwar, Texts, AI providers, Alerts, Categories, Currencies). The
  history table is shared, so they can join later with no schema change.
- Undo of actions on people (plan changes, suspensions, messages): they already told the person (Step 1 spec, "No Undo in
  Step 1").
- Telling an assignee by email or Telegram that something was assigned to them.

## Anti-goals

- A frozen list of people kept in a saved group or a broadcast (stale, and personal data kept for no reason).
- An Undo that rewrites or deletes history, or that silently overwrites a change someone made after it.
- A save from a stale page that wipes out a newer change (someone else's, or a scheduled price that just started).
- A scheduled price that applies twice, applies after its end, or leaves a half-reverted plan that breaks the price
  rules.
- A payment recorded at a price the person was never shown, without the admin seeing it.
- A test message reaching anyone but the admin who sent it.
- Panel copy that promises more than the server does. A test that sends a real push, email or AI call.

## Roles (existing)

`super_admin` > `admin` > `moderator`; guards in `backend/admin_utils.py`. Moderators read, see masked emails
(`email_for`), and have no writes, downloads or kyat totals.

| Action | Moderator | Admin | Super admin |
|---|---|---|---|
| See assignees, Saved groups, change lists, schedules | yes (emails masked) | yes | yes |
| Assign / be assigned, Mine tab | no | yes | yes |
| Feedback status, bulk, reply | no | yes | yes |
| Renew as before | no | yes | yes |
| Create / edit / delete a saved group | no | yes | yes |
| Users list filtered by a group | yes | yes | yes |
| Broadcast to a group, test send, held send and its Undo | no | yes | yes |
| Undo a change (App control, Plans, announcements) | no | yes | yes |
| Schedule, cancel or end a plan change with no price in it | no | yes | yes |
| Schedule, cancel or end a plan change with a price in it | no | no | yes (R25, FLAG) |

## What exists today (read from the code)

| What | Where | Fact |
|---|---|---|
| Upgrade requests | `plans_admin_routes.py` (`requests_router`), `upgrade_requests` | `status` pending/done/dismissed, `billing` month/year, `handled_by`; one pending per person; `is_renewal` worked out on read (pending, not trial, same plan as now); `grant` closes first by conditional update, then `apply_plan`, reopens on failure. No assignee, no price kept. |
| Grant pricing | `admin_routes.apply_plan`, `money_pricing.quote_payment` | An empty amount records the **listed price at the moment of the grant** (`money_db.load_prices()`, read from the database), else the typed amount. `payments.list_price_mmk` snapshots it. |
| Feedback | `admin_routes.py` 1648-1728, `sql/feedback.py`, `feedback` | `status` pending/reviewed/resolved; `user_id` NOT NULL, CASCADE; status change admin+, delete super admin; stats total/pending/reviewed/resolved/average. No assignee, no reply. |
| Message a person | `user_admin_routes.send_person_message` | Stores a notice (`notifications`) and pushes to the person's devices; refuses a suspended person; title ≤ `MAX_TITLE`, body ≤ `MAX_MESSAGE`. The app already shows these in its inbox. |
| Broadcast | `admin_routes.broadcast_notification` (send now, synchronous), `broadcast_routes.py` (schedule, cancel, list), `broadcast_service.py` | `target` all/free/plus/pro/paid (Plus includes trials); audience = plan filter + not suspended; held accounts never included (`sql/users.list_fields`). Scheduled rows go out from the `due_broadcasts` job every minute (`claim_due`, SKIP LOCKED); missed after 6 h. Schedule needs ≥ 1 minute lead. |
| Users filters | `admin_routes.users_filters`, `sql/users._admin_conditions` | search, plan, status, tag; shared by the list, `/count`, `/export.csv`; held accounts never listed. |
| App control | `app_control.py`, `app_control_routes.py` | One JSON document in `app_settings` (switches, maintenance with testers); cached, reloaded every 60 s; `PUT` replaces the whole document. Announcements are rows with `starts_at` / `ends_at` (already schedulable). |
| Plans | `plans/store.py`, `sql/plans.py`, `plans_admin_routes.py` | `plan_limits`, `plan_settings` (cost cap, `price_monthly_mmk`, `price_yearly_mmk`, family limits), contact texts in `app_settings`. Cached, reloaded every 60 s. The app reads prices from `GET /api/plan` and the website from `GET /api/plan/public`; `PUT /api/admin/plans` replaces everything; `before` is read from **the cache**. |
| Activity log | `admin_action_logs` | `details` is a readable text ("pro.chat: counted 500/month -> counted 600/month", "paused: voice"). It does **not** hold before/after values (messages, testers, announcement fields aren't in it), so Undo can't be built from it. |
| Jobs | `scheduler.py`, `job_catalog.py` | APScheduler; each job in the catalogue with a plain name and Run now. |
| Transactions | `sql/db.transaction` | Nested blocks are savepoints; advisory locks are used for editors (`sql/money.set_rate`, categories, currencies). |

## In or out of Round E

| Item (HANDOFF) | Decision | Why |
|---|---|---|
| Assign to me / Assign to…, Mine tab (Upgrade requests, Feedback) | **In** (§1) | Owner's list |
| "Waiting on user" (Feedback) | **In** (§2) | Owner's list |
| Feedback bulk actions (assign, mark resolved, waiting on user) | **In** (§2) | Drawn with assignment; server only |
| Replies that reach the person in the app (`DialogReplyFeedback`) | **In, one-way** (§2, R5) | The app already shows admin notices; the two-way "answer comes back as a conversation" needs the Support chat app update — out |
| "Renew as before" (Upgrade requests, Renewals) | **In** (§3) | Owner's list; Round D R18 deferred it here |
| Saved groups page; group in Broadcast; group filter on Users | **In** (§4) | Owner's list |
| Send a test to me | **In** (§5) | Owner's list |
| 10-second Undo after Send now or Schedule | **In** (§5, R14) | Server and panel only; guards the costliest mistake (a message to everyone) |
| Change list with Undo: App control (switches, maintenance, announcements), Plans | **In** (§6) | Owner's list |
| Schedule a change for later (Plans) | **In** (§7) | Owner's list |
| The price a person was shown, kept on their request | **In** (§7, R26) | Needed for scheduled prices; server only |
| Scheduled announcements, cancel a scheduled broadcast, Renewal badge, grant with date and amount, Users tags and bulk | **Already built** | `announcements.starts_at/ends_at`; `POST /broadcasts/{id}/cancel`; `is_renewal`; `grant`; Round A |
| English and Myanmar broadcast text, Ko Toe Pwar suggests Myanmar | Out (R28) | One AI suggestion helper for Broadcast and Texts belongs in its own round |
| App control "features for testers only"; Tester tag joins the testers list | Out (R29) | Changes who can get in during maintenance and the switch model; needs its own design (Round A pointed it at Round E) |
| App control rating question | Out | Needs an app update |
| Payment proof, reused transaction number, amount from proof, discount code (Upgrade requests) | Out | Need an app update (and Discount codes, a later round) |
| Payment methods editor; Export my data and Split rows (Plans) | Out | Need an app update (`accepted_payments.dart` is fixed) |
| Feedback "Android · 2.8.1", Support inbox link | Out | Not recorded today; Support inbox needs an app update |
| Group rules on phone type and app version | Out | `user_devices` records neither (HANDOFF "Not recorded today") |
| "Renew as before" on the person page | Out | Not drawn; the route is per person, so it is one button later |
| Idle sign-out | Out (always) | Left out in `2026-11-29-admin-accounts-design.md` |
| "Who opened this page" | Out (always) | Left out in the same note |
| Gradual rollout (App versions) | Out (always) | Non-goal in `2026-11-25-app-control-design.md` |
| Myanmar / Needs review checklist (Texts) | Out (always) | Dropped in `2026-11-26-editable-texts-design.md` |

## 1. Assign to someone, Mine tab

### Server

- `upgrade_requests` and `feedback` gain `assigned_to text NULL REFERENCES admins(id) ON DELETE SET NULL` and
  `assigned_at timestamptz NULL`.
- `GET /api/admin/assignees` (admin and up) → `{items: [{id, name, role}]}`: admins and super admins, by name.
- `PUT /api/admin/upgrade-requests/{id}/assignee` and `PUT /api/admin/feedback/{id}/assignee` (admin and up), body
  `{admin_id: str | null}` (null = unassign) → the row as the list shows it. 422 `{code: "not_assignable"}` when the id
  isn't an admin or super admin; 404 when gone. Upgrade requests: only a pending request (409
  `request_already_handled`, R3). Logged `upgrade_request_assigned` / `feedback_assigned` ("to Su Myat" / "unassigned").
  Assigning the same admin again changes nothing and logs nothing.
- Lists: each row gains `assigned_to: {id, name} | null` (null also when that admin is gone). `GET
  /api/admin/upgrade-requests?status=pending&mine=true` and `GET /api/admin/feedback?assigned=me|none|<admin id>` filter
  by it. `GET /api/admin/upgrade-requests/counts` → `{pending, mine}` for the tabs.
- **Ruling R1:** assignment says who is on it; it is not a lock. Anyone who can write can still grant, dismiss or
  change status. Only admins and super admins are assignable (moderators can't act on either list).
- **Ruling R2:** an admin may assign to anyone assignable, take over someone else's item, or unassign; each is logged.
  A deleted admin's items become unassigned (the foreign key). When an admin is made a moderator, their assignments on
  pending requests and on feedback not yet resolved are cleared in the same transaction as the role change
  (`sql/admins.py` role change).
- **Ruling R3:** a handled request keeps its assignee as history and can't be reassigned.

### Panel (per `UpgradeRequests`, `Feedback`, their `Mod*` and `Phone*`)

- Upgrade requests: tabs "Pending · 4 | Mine · 1 | Done | Dismissed" (Mine only for admins and super admins; moderators
  see the other three). Each card shows the assignee's initials and name, or "Not assigned", and "Assign to me" while
  not assigned to you (a small menu on the assignee chip: "Assign to me", "Assign to…", "Unassign").
- Feedback: an "Assigned" column (initials and first name, "–" for none); chip "Mine" next to "All"; "Assign to…" in
  the row menu and the bulk bar (§2).

## 2. Feedback: Waiting on user, bulk, reply

### Server

- `feedback.status` allows `waiting` (CHECK changed). **Ruling R4:** "Waiting on user" means an admin asked the person
  something and is waiting for an answer; it is not "Waiting for review" (`pending`), so it is not in the pending count,
  the Overview attention tile or the sidebar badge. Nothing moves it back by itself (there is no two-way channel).
- `PUT /feedback/{id}/status` and the list's `status` filter accept `waiting`. `GET /feedback/stats` adds `waiting` and
  `mine` (the caller's assigned, not resolved).
- `POST /api/admin/feedback/bulk` (admin and up), body `{ids: [1..100], action: "assign" | "status", admin_id?,
  status?}` → `{done: [...], failed: [{id, reason, message}]}`; each one handled and logged on its own, as the Users bulk
  action does.
- **Reply** (**Ruling R5**): `POST /api/admin/feedback/{id}/reply` (admin and up), body `{message: 1..300 chars, then:
  "reviewed" | "waiting" | "resolved"}` (default `reviewed`) → `{devices, status}`.
  - Sent with the existing `send_person_message` path (stored notice + push), `notification_type` `system_broadcast`.
    Title from a new server text `feedback_reply_title` in the person's app language ("Reply to your feedback" /
    Myanmar; native check before release). The body is the admin's text as typed.
  - Refused: 404 when the feedback or the person is gone or held; 409 `user_suspended` (existing).
  - Kept in a new table `feedback_replies` (id, feedback_id CASCADE, admin_id, admin_email, message, sent_at, devices);
    the feedback list gains `reply_count` and `last_reply_at`. Logged `feedback_reply_sent` (the first 80 characters).
  - The status change happens after the send; a failure there is logged and the answer still says the reply went out
    (the person has it; a retry would send it twice).

### Panel (per `Feedback`, `DialogReplyFeedback`)

- Status pill and select: Pending ("Waiting for review" in the filter), Waiting on user, Reviewed, Resolved.
- Row checkboxes and the bulk bar for admins: "2 selected · Assign to… · Mark resolved · Waiting on user · Clear".
- "Reply" in the row menu opens the pop-up: the feedback, a 300-character box with a counter, "After sending: Reviewed /
  Waiting on user / Resolved", "Goes to their app inbox and phone." Moderators: no checkboxes, no Reply.
- Under the table: "Replies reach the person in the app's inbox and as a push. Their answer comes as new feedback or by
  Viber or email." (The design's "comes back to the Support inbox" is not built.)

## 3. Renew as before

### Server

**Ruling R6:** "as before" = the person's latest payment over 0 Ks with 1 to 36 months (`payments`, by `paid_at`): its
plan and its months. Offered only when the person is now on that plan as a paid plan (not a trial), or on Free or a
trial. The new end = that many Yangon calendar months (`users_bulk_routes._add_months`, moved to a shared module) after
the base: the current end when the same paid plan is running with an end date, otherwise now.

- Lists gain `renew_as_before: {plan, months, new_end, list_price_mmk, last_amount_mmk, last_paid_at} | null`:
  pending renewal requests (`is_renewal`) on Upgrade requests, and items of `GET /api/admin/growth/ending`. On the
  Growth list `list_price_mmk` and `last_amount_mmk` are `null` unless super admin (Round D R1); on Upgrade requests
  admins see them (they type amounts in the grant form today).
- `POST /api/admin/users/{id}/renew` (admin and up; **Ruling R8**: one route for both places), body `{months, amount_received_mmk: int | null, expected_end:
  datetime | null, upgrade_request_id?: str}` → `{plan, ends_at, payment}`.
  - Computes plan and new end as above under the person's row lock (`apply_plan`'s `guard`); 409 `{code: "changed"}`
    when the plan or its end is no longer what the panel showed (`expected_end`), 409 `not_offered` when "as before" no
    longer applies.
  - With `upgrade_request_id` (a pending request of the same person): the request is closed first and linked to the new
    period, and reopened if the plan change fails (the `grant` pattern).
  - `amount_received_mmk` null records the listed price for those months, as every grant does. Logged
    `updated_user_subscription` with "renew as before" in the details.
- **Ruling R7 (FLAG for owner: money):** the amount box starts **empty** (= today's listed price, the existing hint says
  how much); the last amount paid is shown beside it for reference and is never recorded by itself. A price change
  since the last payment therefore records today's price unless the admin types what was paid.

### Panel

- Upgrade requests (renewal cards): primary button "Renew as before: Plus, 6 months, 30,000 Ks" (kyat = today's listed
  price). Renewals "Ending in the next n days": a "Renew as before" button per row (kyat in the label for super admins
  only). Both open one confirmation pop-up: "Renew Nandar's Plus for 6 months?", "Ends 21 Jun 2027 (now 21 Dec 2026)",
  the Amount received field (existing component), "Last time: 27,000 Ks on 21 Jun 2026". The person is told as with any
  plan change. Hidden when `renew_as_before` is null, and for moderators.

## 4. Saved groups

**Ruling R9:** a group is a set of rules evaluated every time it is used (a broadcast going out, the Users list
loading, a count), never a stored list of people. People join and leave groups all the time (a plan ends, someone
renews, signs up, is suspended or deleted); a frozen list would message someone who no longer fits ("your Plus ends
soon" after they renewed) and would keep personal data with no purpose.

### Rules (**Ruling R11**)

A group is 1 to 10 rules, all of which must match; held accounts never match. Fields:

| field | op | value | Meaning |
|---|---|---|---|
| `plan` | `is`, `is_not` | `free`, `trial`, `plus`, `pro`, `paid` | Plan now. Unlike Broadcast's plan buttons (which count trials as Plus), `plus`/`pro`/`paid` here leave trials out. |
| `plan_ends` | `within_days` | 1-90 | A paid plan or trial with an end date in the next n days |
| `joined` | `within_days`, `more_than_days` | 1-3650 | `created_at` |
| `last_active` | `within_days`, `more_than_days`, `never` | 1-3650 | The Users list's "last active" (latest personal entry or chat), so a group matches what the list shows |
| `language` | `is` | `en`, `my` | App language |
| `currency` | `is` | an existing currency code | `default_currency` |
| `tag` | `has`, `has_not` | tag id | Round A tags; a deleted tag: `has` matches nobody, `has_not` everybody; the page says "Deleted tag" |
| `family` | `in_one`, `in_none` | — | An active account member of a family book |
| `hit_limit` | `this_period` | `any` or a feature | Used up a counted allowance of their plan in its current week or month (`usage_counters` against `plans.store` limits) |
| `entries` | `at_least`, `fewer_than` | 0-1,000,000 | Entries in their personal book |

Validated by one module (`saved_groups.py`: `validate(rules)`, `conditions(rules, now) -> [SQL]`); 422 with a readable
message. Phone type and app version are not offered (not recorded).

### Server

- Table `saved_groups` (§ Data model). At most 50 groups; names 1-60 characters, unique ignoring case.
- `GET /api/admin/groups` (moderator and up) → `{items: [{id, name, rules, count, last_used_at, created_by_name,
  updated_at, scheduled_broadcasts}]}`. **Ruling R12:** counts are live (each a count query), not hourly; the design's
  "Counts update every hour" becomes "Counts are worked out when the page opens".
- `POST /api/admin/groups`, `PUT /api/admin/groups/{id}`, `DELETE /api/admin/groups/{id}` (admin and up). Logged
  `group_created` / `group_updated` / `group_deleted` with the name and a readable rule text.
- `POST /api/admin/groups/preview` (admin and up), body `{rules}` → `{count, sample: [{id, name, email}]}` (20 newest;
  emails through `email_for`).
- `GET /api/admin/groups/{id}/count` (moderator and up) → `{count, with_push}` (not suspended), for Broadcast's "Reaches
  about".
- Users list: `users_filters` gains `group` (an id); the list, `/count`, `/export.csv` and the bulk tick-all inherit it;
  404 `{code: "group_not_found"}` for a deleted group. Combined with the other filters (all must match).
- Broadcast: `BroadcastNotificationRequest` gains `group_id` (instead of `target_users`). **Ruling R10:** a broadcast
  copies the group's name and rules into its own row when it is scheduled or sent (`target = 'group'`, `group_id`,
  `group_name`, `group_rules`); the people are found from those rules when it goes out. Editing or deleting the group
  later doesn't change what was scheduled (the editor says "1 scheduled broadcast uses this group; it keeps the rules
  it was scheduled with"). `last_used_at` is set when a broadcast with the group is scheduled or sent.
  `broadcast_service.audience_conditions` takes the row and adds the group's conditions; suspended people stay out.

### Panel (per `Groups`, `ModGroups`; sidebar Messaging → "Saved groups" after Broadcast)

- Page "Saved groups", eyebrow "Messaging", "Groups of people you message often. Use them in Broadcast instead of a
  whole plan, and in Users to filter the list." Table: Group, Who is in it (the rule text, e.g. "Plan is Plus · ends
  within 7 days"), People, Last used ("Never used"), Actions (Broadcast → opens Broadcast with it picked; Edit;
  Delete with a confirmation). Moderators: read only, note bar.
- "New group" / Edit: Name; rows of Field / Test / Value with "Add rule"; the live "23 people match" (preview, debounced);
  "Preview people" (the sample); "Save group".
- Broadcast: "Saved group: Or pick a saved group…" and "Manage groups"; picking one clears the plan choice and shows
  its count. Users: a "Group" select beside the tag filter.

## 5. Test send and 10-second Undo (Broadcast)

### Test send

**Ruling R13:** the test goes only to the app account whose email equals the signed-in admin's email (ignoring case),
never to another account.

- `POST /api/admin/broadcasts/test` (admin and up), body `{title, message, notification_type}` → `{devices}`. Stores
  the notice and pushes it exactly as a real one (inbox + phone), with no "Test" prefix (so it looks as people will see
  it). Not a broadcast row (not in History); logged `broadcast_test_sent` with the title.
- No such account (or held): 409 `{code: "no_app_account", message: "No app account uses your email (…). Sign up in the
  app with it to get test messages."}`. Suspended: 409 `user_suspended`. At most 20 tests an hour per admin (429
  `too_many_tests`, counted from the Activity log).
- Panel: "Send a test to me" beside the send button; after it, "Sent to your app inbox and 2 phones" or "Sent to your app
  inbox. No phone is signed in with your account, so no push went out."

### Held send (**Ruling R14**)

- `POST /api/admin/broadcasts/send` (admin and up), body as the send-now form (`target_users` or `group_id`) → 202 with
  the row and `undo_until`. Refuses an empty audience (400, as today). The row is `scheduled` with `send_at` = now + 10
  s. An in-process timer claims that row when due (a conditional update `scheduled → sending` on its id) and delivers it;
  if the server restarts first, the `due_broadcasts` job sends it at its next run (≤ 1 minute late).
- Undo = the existing `POST /broadcasts/{id}/cancel`. A schedule's Undo is the same cancel.
- The panel's Send now uses this route; the toast reads "Sending to 12,480 people in 10 s · Undo" (counts down), then
  the History reloads. Schedule: "Broadcast scheduled for everyone at 6:00 PM · Undo". The hint line stays: "You can
  undo for 10 seconds after it's scheduled or sent."
- `POST /api/admin/broadcast-notification` (synchronous send) stays unchanged for compatibility; the panel no longer
  calls it.

## 6. Change history with Undo (App control, Plans)

### The table (**Ruling R15**)

`settings_changes`: one row per save, with each changed field's before and after value. It starts empty at deploy:
the Activity log only has readable text, so older changes can't be undone; the lists say "Changes before 21 Dec 2026 are
in the Activity log."

- `area`: `plans`, `app_control`, `announcements` (more later, no schema change).
- `items` JSON: `[{key, before, after}]`. Keys: Plans `"<plan>.limits.<feature>"` (value `{mode, quota, period}`),
  `"<plan>.cost_cap_usd"`, `"<plan>.price_monthly_mmk"`, `"<plan>.price_yearly_mmk"`, `"<plan>.family_max_members"`,
  `"<plan>.family_max_placeholders"`, `"upgrade_contact.en|my"`, `"owner_contact.<field>"`; App control
  `"switches.<key>.paused|message_en|message_my"`, `"maintenance.on|message_en|message_my|back_by|testers"`;
  announcements `"announcement:<id>"` with the whole announcement as the value (`null` = didn't exist / deleted).
- `kind`: `edit`, `undo`, `schedule_start`, `schedule_end`; `undoes_id`, `schedule_id` when they apply; `summary` (the
  readable text, also the Activity log details); `admin_id`, `admin_email`, `created_at`.

### Writing (**Ruling R18**)

Every save of these areas runs in one transaction that takes an advisory lock for its area, reads the current values
**from the database** (not the 60-second cache), writes the new values and the change row. Two saves at once run one
after the other and each change's "before" is the other's "after". A save that changes nothing writes no row. The
existing Activity log lines (`plans_update`, `app_control_update`, `announcement_*`) stay.

**Ruling R17:** `PUT /api/admin/plans` and `PUT /api/admin/app-control` accept `base_change_id` (the newest change of
that area when the page loaded; `GET` returns it as `head_change_id`). When it is sent and a newer change exists, the
save is refused: 409 `{code: "changed_since", message: "Someone saved Plans since you opened it (Su Myat, 10:31). Reload
to see it, then make your change again."}`. Left out (an older panel) = no check. This also stops a stale page from
undoing a scheduled price that just started.

### Undo (**Ruling R16**)

- `POST /api/admin/plans/changes/{id}/undo`, `POST /api/admin/app-control/changes/{id}/undo` (admin and up; an
  announcement change goes through the App control route) → the new change row.
- Undo **puts the earlier values back as a new change** (`kind = undo`, `undoes_id`); nothing is deleted or rewritten.
- Allowed only while every field of that change still holds the value it set. Otherwise 409 `{code: "changed_since",
  fields: [{key, now, changed_by, changed_at}]}` and nothing changes (all or nothing; the panel names the fields: "Pro
  chat was changed again on 3 Dec by Su Myat. Change it by hand."). No time limit: the rule above is what keeps it safe.
- An undo can itself be undone (that puts the values back again). A change that was undone shows "Undone by Lin, 2 Dec".
- Announcements: undoing a create deletes it; undoing a delete creates it again with the same id and fields; undoing an
  edit puts the fields back.
- The restored values pass the same validation as a save (422 if they no longer can, e.g. a currency or a feature that
  was removed).
- The start of a running schedule can't be undone from the list (409 `use_end_now`): use "End now" on the schedule (§7).
- Logged `plans_change_undone` / `app_control_change_undone` / `announcement_change_undone` with the summary.

### Reading

`GET /api/admin/plans/changes?skip&limit` and `GET /api/admin/app-control/changes?skip&limit` (moderator and up; the
second lists `app_control` and `announcements` together) → `{items: [{id, area, kind, items, summary, admin_name,
admin_email, created_at, undoes_id, undone_by: {id, admin_name, created_at} | null, can_undo}], total, head_change_id}`.
`can_undo` = the rule above holds and the caller may write. **Ruling R19:** moderators see the lists; tester emails in
`maintenance.testers` values go through `email_for`.

### Panel (per `AppControl`, `Plans`, `ModPlans`, `Toasts`)

- Card "Changes" at the bottom of App control ("Who changed what here. Undo puts the old setting back.") and Plans
  ("Scheduled and past changes to Plans. Undo puts the old values back as a new change."): When, Who, Change (one line
  per field, "Pro · Chat 500 → 600 a month", "Custom reports switched off for everyone", "Announcement “Thingyan
  holiday…” created"), Undo (a confirmation, then a toast). Load more. Moderators: no Undo.
- After a save, the toast "Saved Plans · Undo" undoes that change.
- Plans keeps its bar: "2 unsaved changes: … · Review · Schedule… · Save now". Review opens `DialogPlansReview`.

## 7. Scheduled plan changes

### How it runs (**Ruling R20**)

A job applies a scheduled change at its start and puts the old values back at its end, writing through the same save
path as a person (§6). The stored plan values are always the ones in force, so the app, the website, the grant's list
price (`money_db.load_prices()`), the Money and Growth pages and the panel all read one truth, and each start and end is
a normal change in the history. (Working the price out by time on every read was rejected: every reader of prices and
limits would need the schedule, and the panel would show one value while the app showed another.)

- New job `plan_schedules`, "Start and end scheduled plan changes", every minute, Run now offered, alert after 3
  problem runs. Result `{started, ended, missed, failed}`; missed and failed are problems.
- A change reaches the app within about two minutes of the set time (the job's minute, then the other workers'
  60-second reload). The panel says "Starts within a couple of minutes of the time you pick."

### What can be scheduled (**Ruling R27**)

Per-plan fields: limits, AI cost caps, prices, family limits. Not the upgrade contact or the owner's contact details
(422 `not_schedulable`). The panel's "Schedule…" sends the whole edited form; the server keeps only the fields that
differ from what is stored now (422 `no_changes` when none).

### Dates (**Ruling R21**)

The start is a Yangon date and time (default 00:00); the optional end is a **last day**: the change runs through the end
of that Yangon day (it ends at 00:00 Yangon the next day). "From 1 Apr to 30 Apr" = 1 Apr 00:00 to 1 May 00:00 Yangon.
The start is at least a minute ahead and at most 366 days ahead; the last day is on or after the start's day.

### Rules

- **Before values** (**Ruling R22**) are captured when the change starts, not when it is scheduled: if Pro monthly was
  changed in between, the end puts back the value in force just before the start.
- **At the end**, each field still holding the scheduled value goes back to its before value; a field someone changed
  by hand during the window keeps the hand value (the end's change row lists it: "Pro monthly was changed by hand
  during the offer, so it was left at 8,000 Ks"). If putting back only some fields would break the price rules (a
  yearly price with no monthly), nothing is put back, the schedule is `failed` with the reason, and the panel shows
  "Didn't end by itself: … Change the prices by hand."
- **No overlap** (**Ruling R23**): two schedules that are `scheduled` or `running` may not change the same field in
  windows that overlap (no end = open to the future). 409 `{code: "schedule_overlap", with: name}`.
- **Late or missed** (**Ruling R24**): if the server was down at the start, the job starts it as soon as it runs again,
  if the end hasn't passed; if the end has passed, it is `missed` and nothing changes. A start that no longer passes
  validation against the values then is `failed` (nothing changes).
- **Hand edits during a running change** are allowed; the panel warns first: "Pro monthly is part of “Thingyan offer”
  (until 30 Apr). If you save, it won't go back by itself."
- **Cancel** a `scheduled` one (nothing changes). **End now** a `running` one (the end step runs at once). Undoing its
  start change from the list is refused (R16).
- **Who** (**Ruling R25, FLAG for owner: money**): a schedule with any price field is created, cancelled and ended by
  super admins only (an unattended future price change is the owner's call); a schedule without prices by admins and
  super admins. Direct price edits keep today's guard (admin and up).

### In-flight requests and payments (**Ruling R26, FLAG for owner: money**)

- `upgrade_requests` gains `quoted_price_mmk`: the listed price for the request's plan and billing at the moment the
  request was sent or last updated (`POST /api/plan/upgrade-request`, from `plans.store`; null when no billing). No app
  change.
- The grant form and Renew as before show it when it differs from today's price: "They asked at 7,500 Ks a month (the
  price in the app then). Use 7,500 Ks". The button fills the Amount received box; nothing records the quoted price by
  itself, so an empty box still records today's listed price (as every grant does today).
- Payments already recorded keep their `list_price_mmk`; plan history, renewals and the Money figures are unchanged.
- The app shows only the price in force; showing the old price crossed out needs an app update (out).

### Server

- Table `plan_schedules` (§ Data model). Status `scheduled` → `running` (has an end) or `done` (no end) → `ended`; or
  `cancelled`, `missed`, `failed`.
- `GET /api/admin/plans/schedules` (moderator and up) → `{items}`: scheduled and running, plus those that finished in
  the last 90 days.
- `POST /api/admin/plans/schedules` body `{name: 1..60, starts_at, last_day: date | null, plans: {...PlansBody.plans}}`
  → the schedule. Validates the result against the values stored now (422 with the store's message).
- `POST /api/admin/plans/schedules/{id}/cancel`, `POST /api/admin/plans/schedules/{id}/end-now`.
- Start and end take the `plans` advisory lock (§6), claim the row by a conditional status update, and write the
  change row (`schedule_start` / `schedule_end`, the scheduling admin's id and email, summary "(by schedule)").
- Logged `plan_schedule_created`, `_cancelled`, `_started`, `_ended`, `_missed`, `_failed` (the name and the fields).

### Panel (per `Plans`, `DialogScheduleChange`)

- "Schedule…" opens "Schedule these changes": "Pick when the 2 changes start. You can also end them on a date, and the
  old values come back by themselves." Start (date and time, "Yangon time"), Last day (optional), Name ("Shown in the
  Changes list and the Activity log"), the sentence "Pro monthly 9,000 → 7,500 Ks, from 1 Apr to 30 Apr." Admins
  with a price in the edits see "Only a super admin can schedule a price change." and no Schedule button.
- The Changes card shows schedules first: "Starts 1 Apr 2027 · Thingyan offer: Pro monthly 9,000 → 7,500 Ks, ends 30
  Apr · Scheduled · Cancel"; running: "Running until 30 Apr · End now"; finished ones with their outcome.
- The Overview's attention row is not changed.

## Data model (one migration after `a2e6c9f4d7b1`, mirrored in `sql/tables.py`)

```
upgrade_requests  + assigned_to text NULL REFERENCES admins(id) ON DELETE SET NULL
                  + assigned_at timestamptz NULL
                  + quoted_price_mmk integer NULL CHECK (quoted_price_mmk IS NULL OR quoted_price_mmk > 0)
                  index (assigned_to) WHERE status = 'pending'
feedback          + assigned_to, assigned_at (as above); CHECK status IN ('pending','waiting','reviewed','resolved')
                  index (assigned_to, status)
feedback_replies  id text PK, feedback_id text NOT NULL REFERENCES feedback(id) ON DELETE CASCADE,
                  admin_id text, admin_email text NOT NULL, message text NOT NULL CHECK (char_length BETWEEN 1 AND 300),
                  sent_at timestamptz NOT NULL DEFAULT now(), devices integer NOT NULL DEFAULT 0
                  index (feedback_id, sent_at)
saved_groups      id text PK, name text NOT NULL CHECK (char_length BETWEEN 1 AND 60), rules jsonb NOT NULL,
                  created_by_id text, created_by_email text NOT NULL, created_at, updated_at,
                  updated_by_email text, last_used_at timestamptz NULL; unique index lower(name)
broadcasts        CHECK target IN ('all','free','plus','pro','paid','group')
                  + group_id text NULL (no FK: the record outlives the group), group_name text NULL, group_rules jsonb NULL
                  CHECK ((target = 'group') = (group_rules IS NOT NULL))
settings_changes  id text PK, area text NOT NULL CHECK IN ('plans','app_control','announcements'),
                  kind text NOT NULL CHECK IN ('edit','undo','schedule_start','schedule_end'),
                  items jsonb NOT NULL, summary text NOT NULL CHECK (char_length <= 2000),
                  admin_id text, admin_email text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
                  undoes_id text NULL, schedule_id text NULL
                  index (area, created_at DESC); index (undoes_id)
plan_schedules    id text PK, name text NOT NULL CHECK (char_length BETWEEN 1 AND 60),
                  items jsonb NOT NULL ([{key, value}]), before jsonb NULL (captured at start),
                  starts_at timestamptz NOT NULL, ends_at timestamptz NULL CHECK (ends_at IS NULL OR ends_at > starts_at),
                  has_price boolean NOT NULL, status text NOT NULL CHECK IN
                  ('scheduled','running','done','ended','cancelled','missed','failed'),
                  start_change_id text NULL, end_change_id text NULL, error text NULL CHECK (char_length <= 500),
                  created_by_id text, created_by_email text NOT NULL, created_at, cancelled_at, cancelled_by_email,
                  started_at, finished_at
                  index (status, starts_at); index (status, ends_at)
```

No back-fill: the change list and schedules start empty; existing requests and feedback start unassigned with no
quoted price. Admin ids have no foreign key except `assigned_to` (which must clear when an admin is deleted).

## Tests

- New suite `e2e/test_admin_workflow.py` (in `SUITES` after `test_admin_growth` and in `PRINT_ONLY` of
  `e2e/run_backend_suite.py`), sections:
  - `assign`: assignees list; assign, take over, unassign, not assignable (a moderator id), handled request 409, Mine
    filter and counts, admin deletion clears, demotion clears, moderator 403.
  - `feedback`: `waiting` status and filter, stats `waiting`/`mine`, bulk (partial failure), reply (notice stored for the
    person, title in their language, status after, suspended 409, held 404, 300-character limit).
  - `renew`: offered/not offered cases, new end from the current end and from now (Yangon months, 31st clamped),
    `expected_end` 409, linked request closed and reopened on failure, empty amount = today's price, typed amount,
    Growth list kyat hidden from admins.
  - `groups`: each field and op on the test's own people (prefix `wfl-`), validation messages, held and suspended left
    out, live count, preview masking for moderators, Users list/count/CSV with `group`, deleted group 404.
  - `broadcast`: group broadcast copies rules (editing the group after scheduling changes nothing), `last_used_at`,
    test send (own account only, none 409, suspended 409, rate limit), held send delivered after 10 s, cancel within 10
    s sends nothing, restart path via the job's `claim_due`.
  - `history`: Plans and App control saves write rows (before read from the database), no-op saves write none,
    `base_change_id` 409, undo, undo refused after a later change, undo of an undo, announcement create/edit/delete undo,
    moderator masking.
  - `schedules`: create (diff only, contact refused, overlap 409, price needs super admin), start and end by Run now
    after back-dating by SQL, before captured at start, hand edit kept at end, partial revert that breaks the rules →
    failed, missed, cancel, end now, start change undo refused while running.
  - `clean`: everything with the prefix removed; plans and App control restored to their values at the start.
- Existing suites touched: `test_plans` (PUT with and without `base_change_id`), `test_app_control` (same; announcements
  still work), `test_broadcast` (target `group` constraint; synchronous route unchanged),
  `plans_upgrade_request_checks.py` (`quoted_price_mmk` set and updated), `test_admin_growth` (`renew_as_before` on
  `/growth/ending`), `test_jobs` (the new catalogue job).
- `E2E_FAKE_AI=1`; pushes go to the stub's fake FCM; no real email or Telegram. Schedules are never left waiting on the
  clock: tests back-date `starts_at` / `ends_at` by SQL and call Run now; the stub's own minute job may run first, and
  both paths claim by a conditional update, so either finishing it passes.
- Admin: vitest for the pure helpers (rule text, change line text, schedule sentence and Yangon day ends, renew label,
  Mine/assignee display); lint and build clean; main chunk under 500 kB (Saved groups is a lazy page).
- Controller checks each screen in the browser (light, dark, 375 px phone; as super admin, admin and moderator).

## Deploy

Server + admin. One migration (above). No app change. A new scheduler job (`plan_schedules`). Deploy order: Rounds B,
C and D first (this branch is stacked on them), then this round; the auto-deploy migrates before the restart. The new
server text `feedback_reply_title` needs a native Myanmar check.

## Rulings

Each: what — why — cost if wrong.

- **R1** Assignment marks who is on it, never a lock; only admins and super admins are assignable; no Mine tab for
  moderators — moderators can't act on these lists (the design's `ModUpgradeRequests` shows "Mine · 1", which would
  always be empty) — if wrong, one tab to show.
- **R2** Anyone with write may assign, take over or unassign (logged); deletion and demotion clear assignments — a team
  of a few people needs no ownership rules; stuck items help nobody — if wrong, a "only the assignee can reassign"
  check.
- **R3** Only pending requests can be (re)assigned; handled ones keep the assignee — history of who handled it — if
  wrong, nothing is lost.
- **R4** "Waiting on user" is its own status, out of the "waiting for review" counts, never reset by itself — no
  two-way channel to know the person answered — if wrong, the badge shows a few more.
- **R5** Reply is one-way, through the existing notice + push, kept in `feedback_replies` — the app already shows admin
  notices; a conversation needs the Support chat app update — if wrong, replies are a start of that conversation.
- **R6** "As before" = the latest payment over 0 Ks (plan, 1-36 months), from the current end of the same plan or from
  now, Yangon calendar months — a payment is the only record of what someone bought — if wrong, a different length is
  one field.
- **R7** Renew's amount box starts empty (today's listed price) with the last amount shown, never repeated by itself
  (**FLAG for owner**: money) — the recorded amount must be what came in; the admin sees both — if wrong, one click on
  "Use 27,000 Ks".
- **R8** One renew route for both places, guarded by the end the panel showed, linking the request when there is one —
  no double renewals, one code path — if wrong, nothing.
- **R9** Groups are rules evaluated when used, never stored lists — fits people as they are at send time; no personal
  data kept — if wrong, a "freeze" is a later option.
- **R10** A broadcast copies its group's rules when scheduled or sent — what the admin confirmed is what goes out, and
  History shows it — if wrong, a scheduled send ignores a later group edit (the editor says so).
- **R11** Group fields as listed; plan values exclude trials from Plus/Pro/Paid; "last active" is the Users list's;
  no phone or app version — precise and matching what admins see; those two aren't recorded — if wrong, one more field.
- **R12** Live counts instead of hourly — small user base; honest numbers — if wrong, a cache later.
- **R13** Test only to the app account with the admin's own email, inbox and push, no prefix, ≤ 20 an hour — it must
  never reach anyone else — if wrong, linking another account is a later setting.
- **R14** Send now waits 10 seconds (a held scheduled row, timer plus the minute job) with Undo; the old route stays —
  stops the costliest mistake; survives a restart — if wrong, people get it ≤ 1 minute late after a restart.
- **R15** A new change table with before/after per field, empty at deploy — the Activity log has text only — if wrong,
  nothing older can be undone anyway.
- **R16** Undo puts earlier values back as a new change, only while every field still holds what that change set, all
  or nothing, no time limit, undoable again — never rewrites history or overwrites a later change — if wrong, a time
  limit is one check.
- **R17** Saves carry `base_change_id`; a newer change refuses the save — no silent lost updates, including a schedule
  that just started — if wrong, one reload.
- **R18** Before values come from the database under a per-area lock in the save's transaction — the cache can be 60 s
  old in another worker — if wrong, nothing (it is the safe way).
- **R19** Moderators see change lists, tester emails masked; Undo needs edit rights — `ModPlans` draws the list — if
  wrong, hide one card.
- **R20** Scheduled changes are applied and reverted by a minute job writing the stored values — one truth for app,
  panel, grants and Money; each step is in the history — if wrong, up to two minutes of the old price.
- **R21** Start = Yangon date and time; end = a last day, through 00:00 Yangon the day after — "from 1 Apr to 30 Apr"
  means all of 30 Apr — if wrong, a time field on the end.
- **R22** Before values captured at start; at the end only fields still at the scheduled value go back; a partial
  revert that breaks the price rules reverts nothing and fails visibly — hand edits win; never a broken price — if
  wrong, an admin fixes one price by hand.
- **R23** No overlapping schedules on the same field — two offers on one price have no clear end value — if wrong,
  schedule them one after the other.
- **R24** A late start still applies until the end; past the end it is missed; an invalid start fails — an offer meant
  to run should run — if wrong, a "don't start late" option.
- **R25** Schedules with a price: super admins only (create, cancel, end now); without: admins too (**FLAG for owner**:
  money) — an unattended future price change is the owner's call; direct edits keep today's guard — if wrong, one role
  check.
- **R26** Requests keep the price shown when sent; the grant shows it with a "Use" button but never records it by
  itself; payments, plan history and figures unchanged (**FLAG for owner**: money) — the admin decides what came in —
  if wrong, prefill instead of a button.
- **R27** Schedules hold per-plan fields only, not contact texts — nothing to time there — if wrong, two more keys.
- **R28** English + Myanmar broadcasts and Ko Toe Pwar's suggestion wait for a round shared with Texts' suggestion — one
  AI helper, one set of cost and wording decisions — if wrong, broadcasts stay English-only a little longer.
- **R29** Testers-only features and the Tester tag joining the maintenance testers list are moved out of Round E (Round A
  pointed them here) — they change who gets in during maintenance and the switch model — if wrong, a small later round.

## Questions for the owner (the FLAGs)

1. **R7** — Renew as before: should the amount default to today's listed price (as now) or to what they paid last time?
2. **R25** — Should only super admins schedule price changes (as built), or admins too, as for direct edits?
3. **R26** — When a person asked at an offer price that has since ended, should the grant record the offer price by
   itself, or (as built) show it with a "Use" button?

## Left to the builder

Exact component split in `admin/src`, copy within the design's words and the rulings above, module names other than
those named, query shapes, index names other than the migration's, the order of fields in JSON answers, the migration's
revision id.
