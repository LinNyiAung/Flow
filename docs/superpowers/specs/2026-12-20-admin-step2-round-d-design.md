# Admin redesign Step 2, Round D: growth and money — design

**Date:** 2026-12-20. **Base:** branch `admin-step2-d` at 87a703c (Rounds A, B and C; none of B and C merged or
deployed). Alembic head `f9b4c7d2e6a8`.
**Design source:** `docs/admin-redesign/` (HANDOFF.md lines 101, 111-115, 174-187, 189-193; screens `Funnel`,
`ModFunnel`, `PhoneFunnel`, `DarkFunnel`, `Renewals`, `ModRenewals`, `PhoneRenewals`, `DarkRenewals`, `Money`,
`PhoneMoney`, `DarkMoney`, `Sidebar` (Growth group)). The design has `Mod*` screens for the two Growth pages, so
moderators see them; Money has none (Owner group, super admin only).
**Code map:** read 2026-12-20; the facts a decision rests on are repeated below with their file.

---

## Why

Round D of Step 2 (owner's split, 2026-12-18): "growth and money" — the sign-up funnel, renewals and paid people over
time, profit per plan, the dollar-rate history and a bookkeeping export. Every item is server work plus panel work; the
app is not touched.

The owner opted out of design questions and is asleep. Every choice below is a **Ruling** of mine. Owner-only calls
(privacy; money: how revenue and profit are computed, what counts as paid, currency conversion; reversing an earlier
owner decision; anything needing an app release) take the conservative option and are marked **FLAG for owner**. All
rulings are collected in "Rulings" at the end in the form "what — why — cost if wrong".

## Goals

1. Anyone who can open the panel sees where new people stop between signing up and using the app regularly, by month
   of sign-up, and how each week's new people keep using it.
2. Anyone who can open the panel sees who is about to lapse, who already did, how many trials become paid plans, how
   many paid people there were at the end of each month, and whether people renew after each reminder. Kyat figures
   on that page are for super admins only.
3. A super admin sees, for a month, whether each plan pays for itself: people, money in, AI cost, profit per person.
4. A super admin sees who set each dollar rate and when, and no saved rate is lost when a month's rate is set again.
5. A super admin downloads one bookkeeping file per month for the accountant, with no more personal data than
   bookkeeping needs.
6. Two small Round C leftovers are fixed first.

## Non-goals (this round)

- "Renew as before" on the Renewals page (Round E builds it with the upgrade requests' "Renew as before").
- "Message unverified people" on the funnel: unverified people can't sign in (`auth_routes.py:366`), so no push or
  in-app message reaches them, and emailing people who never confirmed their address is a new kind of outbound mail
  (R14).
- The funnel's "Ideas" sentence and "Their emails mostly go to Gmail's Promotions tab": the server knows neither (R15).
- "No reminder: turned off in the app" on the reminders card: the reminder job stamps a period whether or not the
  person's notifications are on (`subscription_service.send_plan_renewal_reminders` claims before sending), so who had
  them off is not known (R16).
- "Match payments" on the Money page (payment statement matching is a later round).
- An Excel (.xlsx) file: no library for it is installed, and a CSV with a byte-order mark opens in Excel (R13).
- Daily dollar rates: rates stay monthly, as the owner decided in `2026-11-30-money-and-trends-design.md` (R4, FLAG).
- Feature usage, Invite a friend and Challenges (the rest of the Growth group: other rounds, most need an app update).
- Anything that needs a new app version.

## Anti-goals

- A figure that changes after the fact for a reason nobody chose: a past month's kyat must not move because today's
  rate changed, a person was deleted from the plan history (payments and AI cost keep their rows), or a price changed.
- A saved dollar rate disappearing without a trace when the same month is set again.
- Personal data in a file or a page that doesn't need it: the bookkeeping file holds no name or email; the funnel holds
  counts only; moderators get masked emails and no kyat.
- A held account (an admin's 30-day delete, Round B) showing up in a Growth list or count as if alive.
- Panel copy that promises more than the server does, or a figure the server doesn't have.
- A test that sends a real email, Telegram message or AI call.

## Roles (existing)

`super_admin` > `admin` > `moderator`; guards in `backend/admin_utils.py`.

- **Ruling R1:** the Growth read routes (funnel, renewals, the ending and lapsed lists) are
  `require_moderator_or_above`, because the design draws `ModFunnel` and `ModRenewals`. Emails in them go through
  `email_for` (masked for moderators). Kyat figures on them (`monthly_mmk`) are `null` for anyone but a super admin
  (**FLAG for owner**: money; `ModRenewals` shows "About 210,000 Ks a month" to moderators, but the money-and-trends
  anti-goal says only super admins see money).
- **Ruling R2:** every download in this round (funnel CSV, renewals CSV, bookkeeping CSV) is `require_super_admin`, and
  every Money route stays `require_super_admin`. The design shows no Download button to moderators; the task rule is
  that export pages are super admin only unless the design clearly says otherwise.
- No new write route except the existing `POST /api/admin/money/rates`, which keeps its guard (super admin). Every
  download is logged with `log_admin_action`.

## What exists today (read from the code)

| What | Where | Fact |
|---|---|---|
| People | `sql/tables.py` `users` | `created_at`, `is_verified`, `verified_at` (set when verified; may be NULL for accounts verified before the column), `deleted_at` (held by an admin's delete; `sql/users.not_deleted()`). Unverified people can't sign in (`auth_routes.py:366`). |
| Activity | `sql/trends.py` | The Overview's "active" = an entry created in a personal book or a chat message the person sent, by Yangon day of creation; counts current accounts only (held accounts are not filtered there). Indexes on `transactions.created_at` and `chat_messages.timestamp`. |
| Budgets, goals | `sql/tables.py` | `budgets`, `goals` keyed by `book_id` with `created_at`; personal book = `books.person_id`. Deleted ones leave no row. |
| Plan history | `sql/plan_periods.py`, `plan_periods` | One row per stretch of Plus/Pro; `source` `trial` / `admin` / `request` / `migrated`; `ends_at` (NULL lifetime), `ended_at` + `end_reason` (`expired`, `replaced`, `ended_by_admin`); `payment_id` (SET NULL); `reminder_soon_at`, `reminder_last_at` stamps. The expiry job closes a lapsed period at its own `ends_at`. The migration that made the table (2026-12-15/16) back-filled only each person's current or last period, with `starts_at` = their sign-up time and `created_at` = the migration time. |
| Upgrade requests | `upgrade_requests` | `plan` (`plus`/`pro`), `status` (`pending`/`done`/`dismissed`), kept after handling; at most one pending per person. |
| Payments | `payments`, `sql/money.py` | One row per grant: `plan`, `months`, `amount_mmk` (whole kyat, always kyat: plan prices are kyat only, `plan_settings.price_*_mmk`), `source` (`entered` / `list_price` / `estimated`; `entered` 0 = a gift), `list_price_mmk`, `paid_at`, `user_email` (kept when the person is deleted; `user_id` SET NULL). |
| AI cost | `ai_usage` | `estimated_cost_usd` per call; `user_id` (SET NULL), or `book_id` of a family book with `user_id` NULL; both NULL after deletions. Index on `created_at`. |
| Bills, rates | `bills`, `exchange_rates`, `money_periods.py` | Bills in `usd`/`mmk`, monthly or yearly (1/12 a month). Rates are **monthly**: `exchange_rates(from_month UNIQUE, mmk_per_usd, set_by = admin email, created_at)`; `sql/money.set_rate` **upserts**, so setting a month again overwrites the old value (the Activity log keeps an `exchange_rate_set` line). A month uses the latest rate at or before it, else the earliest (`money_periods.rate_row_for_month`). |
| Money tab | `money_routes.py`, `admin/src/Money.jsx` | Super admin only. Summary (this month, last month, last 12 months, all time), chart, rate card (`MoneyRate.jsx`: From and Rate columns, no "Set by"), bills, payments. Lazy chunk. |
| Downloads | `users_bulk_routes.py`, `users_csv.py`, `ExportDialog.jsx`, `api.downloadUsersCsv` | CSV with BOM, `safe_cell` formula guard, Yangon times, `Cache-Control: no-store`, logged `users_exported`; the Activity log's Downloads tab = actions ending `_exported` (`sql/admins.py`). |
| Reminders | `subscription_service.py`, `tunables.py` | "Ends soon" `ends_soon_days` before the end (setting 2-14, default 3) and "last day" 1 day before; stamped on the period before sending; trial length `trial_days` (default 30). |
| Leftovers | `alerts_routes.put_alerts`, `e2e/test_admin_ops.py:2870` | `close_switched_off` runs outside a try after the save; `_alerts_quiet_closes` reads the Overview count and the Alerts page in two requests. |

## 0. Round C leftovers (first task)

- `put_alerts`: the call to `alert_rules.close_switched_off(cfg)` goes in a `try`; a failure is logged with
  `logger.exception` and the route carries on (log row, answer), because the settings are already saved. The next
  5-minute check closes the rows anyway (it closes switched-off rules' rows on its own).
- `_alerts_quiet_closes`: the count comparison reads the Alerts page, then the attention count, then the page again, and
  passes when the attention count equals either page count (the stub's own check may close or open a row in between).

## 1. Shared definitions (all **Rulings**; one module each, used by every route below)

- **Yangon days and months** (R3): every "day", "week", "month" and "quarter" boundary is Asia/Yangon
  (`tz_utils.DEFAULT_APP_TIMEZONE`), using `money_periods.month_start_of` / `add_months` and an instant helper like
  `trends._start_instant`. A sign-up at 23:50 Yangon on 30 November (17:20 UTC) is a November sign-up. Weeks start on
  Monday.
- **Current accounts** (R5): every Growth count and list leaves out held accounts (`not_deleted()`), like the Users list
  (Round B: a held account is hidden from every list and count). People removed for good are gone from the plan
  history (it cascades), so past Growth counts are of current accounts; pages say so. Money figures (payments, AI cost)
  never drop: they keep their own rows.
- **Active** (R6): the Overview's definition, one everywhere: on a day, a person added an entry to their personal book
  or sent Ko Toe Pwar a message. The funnel's "3+ days in week 1", "still active after 30 days" and the weekly groups all
  use it. (The design's weekly card says "still adding entries"; the copy becomes "still using the app".)
- **A paid period** (R7, **FLAG for owner**: what counts as paid): a `plan_periods` row that is not the free trial
  (`source <> 'trial'`) and is not a recorded gift (its `payment_id` doesn't point to a payment of 0 Ks). Periods with
  no payment row (migrated plans, lifetime plans, a plan moved to a lower one without an amount) count as paid, because
  the app can't tell those from paid ones. Used by renewals, trial to paid, paid people over time, the ending list and
  "back on Free". Profit per plan counts gifts as people on their plan (they use the plan's AI), see section 4.
- **A period's real end**: the earlier of `ended_at` and `ends_at` (Postgres `LEAST` ignores NULL; both NULL = still
  running with no end).
- **Up for renewal in month M** (R8, **FLAG for owner**: what counts as a renewal): a paid period whose `ends_at` falls
  in M, unless an admin took it away before its end (`end_reason = 'ended_by_admin'` and `ended_at < ends_at`) or it was
  replaced more than 30 days before its end (a plan change, not a renewal: `end_reason = 'replaced'` and
  `ended_at < ends_at - 30 days`). A `replaced` period whose paid successor (same person, `starts_at` = its
  `ended_at`) ends no later than it (`ends_at` NOT NULL and <= its `ends_at`) is not up for renewal either: that
  successor, a plan change that kept the end date, carries the renewal question, so the plan counts once (refined in
  Task 4 review).
  - **Renewed**: the same person has another paid period that started after this one's start, no earlier than 30 days
    before its `ends_at` and no later than 14 days after it (the **grace**: someone who pays a few days late renewed).
    That period must also reach past this one's end (`ends_at` NULL or later than this one's `ends_at`): a plan change
    that keeps the end date is not a renewal (refined in Task 4 review).
  - **Waiting**: not renewed yet and the grace hasn't run out (now < `ends_at` + 14 days).
  - **Lapsed**: the rest.
  - **Renewal rate** = renewed ÷ (renewed + lapsed); `null` when both are 0. Waiting periods are left out of the rate
    and shown as a count.
- **Shares** are 4-decimal fractions in answers (`0.7812`); the panel shows whole percents ("78%"), one decimal under
  10% ("9.4%").

## 2. Sign-up funnel (Growth, all roles)

### Route

`GET /api/admin/growth/funnel?month=YYYY-MM` (moderator and up; default the last full Yangon month; 422
`{code: "month_in_future"}` for a month after the current one; months from 2000-01) →

```
{month, today,
 steps: [{id, count, counted}],          // in this order
 previous: {month, steps: [...]},         // the month before, same shape, for "Up from 74%"
 first_entry_median_minutes: int | null,
 weeks: [{week_start, people, shares: [w1, w2, w3, w4]}]}   // 5 newest weeks, newest first
```

The cohort is the current accounts created in the month. Steps (each counted up to now, "followed until today"):

| id | Counts | counted (the people who had the chance) |
|---|---|---|
| `signed_up` | everyone in the cohort | the cohort |
| `verified` | `is_verified` true | the cohort |
| `first_entry` | has any entry in their personal book | the cohort |
| `budget_or_goal` | has a budget or a goal in their personal book now | the cohort |
| `active_week1` | active on 3 or more different Yangon days in the 7 days after signing up | people who signed up at least 7 days ago |
| `active_after_30` | active on any day 30 or more days after signing up | people who signed up at least 30 days ago |

**Ruling R9:** a step that needs time is a share of the people who have had that time (`counted`), and the panel says
how many aren't counted yet ("Not final: 120 joined less than 30 days ago"), instead of showing a share that only grows.
Steps are not nested (someone can be active after 30 days with no budget); each is a share of its own `counted`, as the
design's percentages are each of the sign-ups.

`first_entry_median_minutes`: the median time from signing up to the first personal entry, over the cohort's people
who have one; `null` when none. (The design's "within 10 minutes of verifying" is replaced by "Half of them added it
within 12 minutes of signing up": `verified_at` is missing for older accounts.)

**Weekly groups:** the 5 newest Monday-start Yangon weeks, the current one included. A week's group = current accounts
created in it. Share in week k (1-4) = the part of the group active on any day in the 7 days that start 7(k−1) days
after each person's own sign-up. A share is `null` until every person in the group has finished their week k (the
week's start + 7 days + 7k days ≤ now). A group of 0 people has `people: 0` and every share `null`.

**Deleted entries:** an entry, budget or goal a person deleted leaves no row, so "first entry" and "budget or goal"
count only what still exists; the page says "Counts what still exists".

### Download

`GET /api/admin/growth/funnel.csv?month=` (super admin) → CSV (BOM, `safe_cell`, `\r\n`), file
`toe-pwar-funnel-2026-11.csv`: rows `Step, People, Of, Share` for the month and the month before, then `Joined week of,
People, Week 1, Week 2, Week 3, Week 4`. Counts only, no person. Logged `funnel_exported` ("2026-11").

### Panel (per `Funnel`, `ModFunnel`, `PhoneFunnel`, `DarkFunnel`)

New sidebar group **Growth** after People, for every role: "Renewals" and "Sign-up funnel" (design order). Page
"Sign-up funnel", eyebrow "Growth", "Where new people stop on the way to using Toe Pwar every week." Actions: Download
CSV (super admin only), Reload. Moderators see the kit's `MODERATOR_NOTE` bar (as other read-only pages).

- Stat cards: Signed up (count, "<Month>"), Verified (% , "Up from 74%" / "Down from 80%" / "Same as October" against
  the previous month; nothing when the previous month had nobody), First entry (% , "Of everyone who signed up"), Active
  after 30 days (% , the comparison, or "Not final yet").
- Card "From sign-up to a regular user", "People who joined in <Month>, followed until today", a month switch (this
  month and the 3 before, newest first; default last month). One bar per step with count and "· 78%", and a line under
  some steps: verified "296 haven't verified their email yet"; first entry the median sentence; the two timed steps
  their "Not final" sentence when some aren't counted. Under the card: "Counts what still exists, of current accounts."
- Card "Biggest drop" (gold): the step whose share falls the most from the step before it: "Verify email · 22% never
  verify" (verified), else "<Step> · 31% stop here". Nothing else (R15). Hidden when there are no sign-ups.
- Card "Weekly groups", "Share of each week's new people still using the app": Joined week of, People, Week 1-4; cells
  shaded with the jade token at stepped opacities (darker = a bigger share); "–" for `null`. Note: "Darker is a bigger
  share. A dash means the week hasn't happened yet for everyone in the group."
- A month with no sign-ups: `EmptyState` "Nobody signed up in <Month>."

## 3. Renewals & conversion (Growth, all roles)

### Routes (prefix `/api/admin/growth`)

`GET /renewals?month=YYYY-MM` (moderator and up; default the last full month; same month checks as the funnel) →

```
{month, grace_days: 14,
 renewal: {due, renewed, waiting, lapsed, rate},           // section 1 rules, for plans whose ends_at is in month
 renewal_previous: {month, due, renewed, waiting, lapsed, rate},
 trial_to_paid: {from, to, joined, trial, asked, paid, paid_after_asking, trials_running, rate, previous_rate},
 trial_days,
 ending_7d: {count, monthly_mmk},                          // monthly_mmk null unless super admin
 back_on_free_30d,
 paid_over_time: {history_start, months: [{month, plus, pro, so_far}]},   // 12 months ending this month
 reminders: {month, ends_soon_days, rows: [{kind, sent, renewed, lapsed}]}}
```

- **Trial to paid:** the current accounts that signed up in the 3 months ending with `month` (the design's "joined 1
  Sep – 30 Nov"); `trial` = has a trial period; `asked` = sent an upgrade request (any status); `paid` = has a paid
  period (R7) at any time up to now; `paid_after_asking` = paid and asked; `trials_running` = their trial is still
  running; `rate` = paid ÷ joined; `previous_rate` the same for the 3 months before.
- **Ending in 7 days:** open paid periods with `ends_at` in the next 7 days. `monthly_mmk` (super admin only) = the sum
  of each one's plan's monthly listed price today ("about … a month if none renew"; R20, **FLAG for owner**: money; a
  yearly payer counts the monthly price too); plans with no price count 0.
- **Back on Free:** current accounts with no period covering now whose latest paid period really ended in the last 30
  days (expired, or taken away by an admin).
- **Paid people over time** (**Ruling R10**): for each of the last 12 months, the people with a paid period covering the
  end of the month (the start of the next Yangon month; now for the current month, `so_far: true`), by plan.
  `history_start` = the earliest `plan_periods.created_at` (the day the plan history began). A month that ends before
  `history_start` has `plus` and `pro` `null`: the back-filled history knows only each person's last period, with a
  made-up start, so earlier months can't be counted. Gifts and trials are not counted.
- **Reminders** for the periods up for renewal in `month`: `soon` = those with `reminder_soon_at`, `last` = those with
  `reminder_last_at`, `none` = neither (a period can be in both `soon` and `last`); `renewed` / `lapsed` by the
  section 1 rules (waiting left out). `ends_soon_days` is today's setting (the panel says so).

`GET /ending?days=7|14|30&skip=0&limit=50` (moderator and up; `limit` 1-200) →
`{items: [{user_id, name, email, plan, ends_at, days_left, status, monthly_mmk}], total, monthly_mmk}` — open paid
periods ending in the next `days` days, soonest first. `email` through `email_for`; `monthly_mmk` null unless super
admin. `days_left` = whole Yangon days from today to the end day (0 = today). `status`, first that applies:
`asked_upgrade` (a pending upgrade request for a higher plan), `asked_renew` (a pending request for the same or a lower
plan), `reminded_last` (`reminder_last_at` set), `reminded` (`reminder_soon_at` set), `none`.

`GET /lapsed?days=30&skip=0&limit=50` (moderator and up; `days` 1-90) →
`{items: [{user_id, name, email, was_on, ended_at, paid_months}], total}` — the "Back on Free" people, newest end
first; `was_on` the plan of that period; `paid_months` = the sum of `months` of their payments over 0 Ks (`0` = none
recorded).

`GET /renewals.csv?list=ending|lapsed&days=` (super admin) → CSV `toe-pwar-renewals-ending-7-days-2026-12-20.csv` /
`…-lapsed-30-days-…`: Name, Email, Plan / Was on, Ends / Ended (Yangon date), Days left / Paid months, Status. Full
emails (**FLAG for owner**: privacy; the file is for contacting people before or after their plan ends, like the Users
CSV). At most 10 000 rows, `X-Truncated: 1` beyond. Logged `renewals_exported` ("ending, 7 days, 23 rows").

### Panel (per `Renewals`, `ModRenewals`, `PhoneRenewals`, `DarkRenewals`)

Page "Renewals & conversion", eyebrow "Growth", "Who is about to lapse, who already did, and how many trials turn into
paid plans." Actions: Download CSV (super admin; the ending list with the chosen days), Reload. `MODERATOR_NOTE` for
moderators.

- Stat cards: Renewal rate (% , "Of plans that ended in November" / "No plans ended in November"; "+ 6 still in the 14
  days' grace" when some wait), Trial to paid (% , "Up from 7.8% the 3 months before"), Ending in 7 days (count; super
  admin "About 210,000 Ks a month", others "Paid plans"), Back on Free (count, "In the last 30 days").
- Card "Paid people over time": "On the last day of each month, from the plan history. Trials and gifts not counted."
  Stacked bars Plus (`chart-2`, gold) and Pro (`chart-1`, jade) with a legend (changed in Task 8 review: matches the plan badges and the Overview's Plan mix); months before `history_start` drawn empty with the
  note "The plan history began on 16 Dec 2026; earlier months aren't known."
- Card "Ending in the next <n> days": a 7 / 14 / 30 switch; subtitle "23 paid plans" plus, for super admins, " · about
  210,000 Ks a month if none renew"; table (cards on phone) Person (name and email), Plan, Ends, Left, Status badge
  ("Asked for Pro", "Asked to renew", "Last-day reminder sent", "Reminder sent", "No reminder yet"), "Open" (the
  person's page, where Message and the plan editor are). "Load more". The design's "Renew as before" is Round E.
- Card "Trial to paid", "People who joined 1 Sep – 30 Nov, followed until today": the shared funnel bars: Joined,
  Claimed the free trial ("Trial is 30 days of Plus"), Asked to upgrade ("Sent an upgrade request from the app"), Paid
  for Plus or Pro ("68% of people who asked; 14 trials still running").
- Card "Didn't renew", "57 in the last 30 days are back on Free": Person, Was on, Ended, Paid before ("Paid 6 months" /
  "No payments recorded"), "Open"; "See all 57" loads the rest in pages.
- Card "Plan ending reminders", "<Month> · did people renew after each reminder?": Reminder (Ending soon / Last day / No
  reminder), When ("3 days before" / "1 day before" / "—"), Sent (Plans for the last row), Renewed after, Rate. Note:
  "“Ending soon” comes from Numbers & times (2 to 14 days; this uses today's setting). The last-day reminder is fixed."
  "Change timing" opens Numbers & times, for admins and super admins only.
- The page notes "Counts current accounts. Plans an admin gave free (0 Ks) don't count as paid."

## 4. Money: profit per plan (super admin)

`GET /api/admin/money/per-plan?month=YYYY-MM` (default this month; same month checks) →

```
{month, so_far, at, rate: {mmk_per_usd, from_month} | null,
 rows: [{plan, people, money_in_mmk, ai_cost_usd, ai_cost_mmk, bills_mmk, profit_mmk,
         ai_cost_per_person_usd, profit_per_person_mmk}],      // plan: free, trial, plus, pro
 unlinked: {ai_cost_usd, ai_cost_mmk},
 totals: {people, money_in_mmk, ai_cost_usd, ai_cost_mmk, bills_mmk, profit_mmk}}
```

All **Rulings, FLAG for owner** (money: how profit is computed):

- **People** (R11): current accounts on each plan at `at` = the end of the month (the start of the next Yangon month),
  or now for the current month. `trial` = on the free trial; `plus` / `pro` = on a non-trial period of that plan,
  **gifts included** (a gift costs the plan's AI like any member); `free` = every other current account created by
  `at`.
- **Money in** per plan = the month's payments by `payments.plan`, counted in the month received (as the Money tab
  already does; a 12-month payment is not spread). Free and trial have none.
- **AI cost** per plan = each AI call counted under the plan the person had at the moment of the call (trial calls
  under `trial`). A family book's call (`user_id` NULL) counts under its current owner's plan at that moment. Calls
  with no person and no family left (deleted accounts or families) are `unlinked`: shown as their own line "Deleted
  accounts" so the column adds up to the Money card's AI cost.
- **Trial is its own row**: it brings no money, so folding it into Plus would make Plus look worse than it is. (The
  design shows Free, Plus, Pro.)
- **Bills** are shared out by number of people (the design's rule): each row gets the month's bills in kyat × its
  people ÷ all people. `unlinked` gets none.
- **Kyat** from dollars uses that month's recorded rate (R4); without any rate every `*_mmk` cost and profit field is
  `null` and the panel asks for a rate. Rounding: each row's kyat are rounded once; `totals` are computed from the exact
  figures, so `totals.money_in_mmk`, `ai_cost_usd` and `profit_mmk` equal the Money summary's figures for that month
  (rows may differ from the total by a kyat or two of rounding; the note says so).
- `profit_per_person_mmk` and `ai_cost_per_person_usd` are `null` for a row with 0 people.

Panel: card "Per plan" on the Money page under the chart and rate: a month select (this month default, back 24 months,
no future), subtitle "<Month> so far · is each plan paying for itself?" (or "<Month>"); table Plan, People, Money in,
AI cost, AI cost per person, Profit per person (red when negative); a "Deleted accounts" line (AI cost only) when not
zero. Note: "Free people cost about 16 Ks each in AI this month. Bills are shared out by number of people. People are
counted on the last day of the month (today for this month); gifts count on their plan. Rows are rounded separately."

## 5. Money: dollar-rate history (super admin)

**Ruling R12:** rates stay one per month (the owner's money-and-trends design); what is new is that no value is lost.

- New table `exchange_rate_changes` (append-only): `id`, `from_month date`, `mmk_per_usd numeric(12,4)`,
  `previous_mmk_per_usd numeric(12,4) NULL`, `admin_id text NULL`, `admin_email text`, `changed_at timestamptz`,
  `before_history boolean`. No foreign key (a change outlives a rate row; the panel never deletes rates).
- **From now on:** `POST /api/admin/money/rates` (unchanged body and answer) runs in one transaction that takes
  `pg_advisory_xact_lock` for rates, reads the month's current value, upserts as today, and inserts a change row with
  the previous value — only when the value is new or different (saving the same value again changes nothing and adds
  no row; it is still logged as today). Two saves at once chain correctly (each change row's previous value is the
  other's value).
- **Before now:** the migration copies each existing `exchange_rates` row into a change row with `before_history true`,
  `previous NULL`, `admin_email = set_by`, `changed_at = created_at`. Values overwritten before the deploy are not
  known; the panel says "Earlier changes to a month are in the Activity log" for those rows.
- `GET /api/admin/money/rates` keeps every key and adds `set_by` (email), `set_by_name` (the admin's name, `null` when
  that admin is gone), `set_at` (`created_at`) and `changes` (the month's change rows).
- `GET /api/admin/money/rates/changes?month=YYYY-MM` (optional month; newest first, at most 100) → `{items: [{id,
  from_month, mmk_per_usd, previous_mmk_per_usd, admin_email, admin_name, changed_at, before_history}]}`.
- **Conversion rule (R4, FLAG for owner: currency conversion):** every conversion of dollars into kyat in Round D (per
  plan, bookkeeping) uses the rate recorded for the Yangon month the cost falls in, never today's rate — "the rate of
  that day" is the rate in force for that day's month. Setting a past month's rate again (allowed today, to fix a
  forgotten change) still changes that month's kyat, deliberately; the change list shows it.

Panel (`MoneyRate.jsx`, per `Money`): the current line "4,450 Ks per US dollar, from December · set 1 Dec by Lin Nyi
Aung"; the table gains "Set by" (name, or the email when the admin is gone, and the date); a month with more than one
change shows "Changed 3 times" which opens the month's changes (value, previous, who, when). The existing note stays.

## 6. Money: bookkeeping export (super admin)

`GET /api/admin/money/bookkeeping.csv?month=YYYY-MM` (default last month; the current month allowed, marked "so far";
422 `month_in_future`) → CSV, UTF-8 with BOM, `\r\n`, `safe_cell`, file `toe-pwar-bookkeeping-2026-11.csv`,
`Cache-Control: no-store`. One table (an accountant's ledger), columns:

`Section, Date, Item, Plan, Months, Listed price (Ks), Amount, Currency, Rate (Ks per $), Amount in Ks, Note`

- Header lines (Section `About`): the month, "so far, made <Yangon time>" for the current month, the rate used ("4,450
  Ks per $1, set for December 2026"; or "No dollar rate set: dollar lines have no kyat").
- `Money in`: one line per payment with `paid_at` in the month: Yangon date, Item "Payment " + the first 8 characters
  of its id, plan, months, listed price, amount (Ks), Note the source ("Typed", "List price", "Estimated", "Free").
- `Bill`: one line per bill counted in the month: its name, the month's share in its currency (Note "Yearly bill:
  1/12 of 300,000.00 Ks"), the rate for dollar bills, the share in Ks.
- `AI cost`: one line per AI provider (OpenAI, Gemini, Claude): dollars, rate, Ks. Note: "Yangon month; provider
  invoices use UTC months, so a few hours at each end may fall in another month."
- `Total`: Money in, Costs (AI and bills, Ks), Profit — the same figures as the Money card for that month.

**Ruling R13, FLAG for owner (privacy):** the file holds no name, email or person id. A payment is identified by a short
reference; a super admin finds the person on the Money page's payments list if the accountant asks. CSV, not Excel.
Logged `bookkeeping_exported` ("2026-11", Downloads tab).

Panel: card "Bookkeeping export", "One file per month for your accountant": Month (select; last month default; this
month "so far"), File "CSV (opens in Excel)", "Payments with the listed and the paid price, bills, AI cost in dollars
and kyat, and the rate used. No names or emails." Button "Download <Month>". The download is written in the Activity
log (the card says so).

## Tests

- Server: a new suite `e2e/test_admin_growth.py` (in `SUITES` after `test_admin_ops` and in `PRINT_ONLY` of
  `e2e/run_backend_suite.py`), sections `rates`, `funnel`, `weeks`, `renewals`, `lists`, `paidtime`, `perplan`,
  `bookkeeping`, `privacy`, `clean`. The leftovers are tested in `e2e/test_admin_ops.py` (section `alerts`).
- Counts are never asserted globally: tests back-date their own people, entries, periods, payments and AI usage into
  reserved past months (the funnel in 2002, renewals in 2003, money in 2004, rate changes in 2005), where nothing else in
  the stub lives, and call the routes with `month=` there; lists relative to now (ending, lapsed) are checked for the
  test's own people by id. Everything is deleted in `finally` and by the `clean` section (prefix `grw-`).
- `E2E_FAKE_AI=1`; no real email, Telegram or AI. Nothing races the stub's scheduler: renewal reminders are set by SQL
  where a status depends on them, and test periods are created closed or far from the reminder windows.
- Admin: vitest for each new pure helper; lint and build clean; main chunk under 500 kB (the two Growth pages are lazy;
  the Money additions live in the lazy Money chunk).
- Controller checks each screen in the browser (light, dark, 375 px phone; as super admin, admin and moderator).

## Deploy

Server + admin. One migration (`exchange_rate_changes` with its back-fill, an index on `plan_periods(ends_at)`). No app
change. Deploy order: Rounds B and C first (this branch is stacked on them), then this round; the auto-deploy migrates
before the restart.

## Rulings

Each: what — why — cost if wrong.

- **R1** Growth pages and their read routes for every role, emails masked for moderators, kyat only for super admins
  (**FLAG for owner**: money; the design shows "About 210,000 Ks a month" on `ModRenewals`) — the design draws `Mod*`
  screens; money has been super-admin-only since the Money tab — if wrong, moderators miss one kyat estimate; showing
  it is one condition in the route.
- **R2** Every download in this round is super admin only — the design gives moderators none, and export pages are
  super admin only by the task's rule — if wrong, an admin asks a super admin for a file.
- **R3** Yangon days, Monday weeks, Yangon months everywhere — the panel's existing rule — if wrong, a sign-up near
  midnight moves a day.
- **R4** Dollars become kyat at the rate recorded for the cost's Yangon month, never today's; rates stay monthly
  (**FLAG for owner**: currency conversion; the brief says "the rate of that day", the owner's earlier design made rates
  monthly) — if wrong, daily rates are a new table and a panel field; nothing here would be thrown away.
- **R5** Growth counts and lists leave out held accounts; money keeps every row — a held account must not look alive
  (Round B) — if wrong, a held person is missing from one count for at most 30 days.
- **R6** One meaning of "active" (an entry or a message to Ko Toe Pwar), the Overview's — two meanings would disagree
  on the same page — if wrong, the weekly groups count chat-only people too.
- **R7** Paid = any Plus/Pro period except the trial and a plan recorded as given free (0 Ks); periods with no payment
  row count (**FLAG for owner**: what counts as paid) — the app can't tell a migrated or unpriced paid plan from a gift
  — if wrong, a few gifted people count as paid (or, the other way, unrecorded payers wouldn't); it is one SQL clause.
- **R8** Up for renewal = a paid period ending that month, unless taken away early or replaced more than 30 days early;
  renewed = a new paid period from 30 days before to 14 days after the end; waiting ones left out of the rate
  (**FLAG for owner**: what counts as a renewal) — an upgrade months early isn't a renewal, and a few days late is — if
  wrong, the rate moves a few points; the 30 and 14 are constants. A renewing period must reach past the old end
  (no end, or a later one) (refined in Task 4 review). A period replaced by a paid successor starting at that moment
  and ending no later is not up for renewal; the successor is, so a same-end plan change counts once (refined in Task 4
  review).
- **R9** Timed funnel steps are shares of the people who had the time — otherwise last month's "active after 30 days"
  would always look bad — if wrong, the panel shows a lower share; the counts are the same.
- **R10** Paid people over time from the plan history, months before it began shown empty — the back-filled history
  knows only each person's last period — if wrong, nothing is invented; older months simply aren't drawn.
- **R11** Profit per plan: people counted at the month's end, gifts on their plan, money in the month received, AI by
  the plan at the moment of each call, family books under their owner's plan, trial its own row, deleted accounts'
  AI cost on its own line, bills shared by people (**FLAG for owner**: how profit is computed) — each is the simplest
  rule that keeps the totals equal to the Money card — if wrong, the per-plan split shifts; totals don't.
- **R12** Rate history: every save from now on kept in `exchange_rate_changes`; the existing rows copied in as "before
  history" — values overwritten before the deploy can't be recovered (only the Activity log line) — if wrong, nothing
  is lost from now on; older values stay in the Activity log.
- **R13** The bookkeeping file has no names, emails or person ids, only a short payment reference, and it is CSV (with a
  BOM) rather than Excel (**FLAG for owner**: privacy) — an accountant needs amounts and dates, not who; no new
  dependency — if wrong, adding a name column is one line, and an `.xlsx` needs a library.
- **R14** No "Message unverified people" — unverified people can't sign in, and an email campaign to unconfirmed
  addresses is a new kind of outbound mail the owner hasn't chosen — if wrong, it is a new email template and route.
- **R15** No "Ideas" text and no "emails go to Promotions" claim — the server can't know them — if wrong, the owner adds
  advice by hand later.
- **R16** The reminders card's third row is "No reminder" (neither stamp), not "Turned off in the app" — the job stamps
  a period whether or not notifications are on — if wrong, the row's label overstates nothing.
- **R17** Renewals CSV has full names and emails, super admin only (**FLAG for owner**: privacy) — its purpose is to
  contact people; the Users CSV already carries emails — if wrong, the email column is dropped.
- **R18** "Renew as before" and per-row Message are not on the Renewals page; "Open" goes to the person's page where
  Message and the plan editor already are — Round E builds "Renew as before" — if wrong, one more click.
- **R19** The funnel's default month is the last full month, with this month and the 3 before to switch to — the design
  shows three past months; with no users yet, this month matters too — if wrong, one more or fewer tab.
- **R20** "About … Ks a month if none renew" = each ending plan's monthly listed price today, a yearly payer included,
  unpriced plans 0 (**FLAG for owner**: money) — it is an estimate of what is at stake, not of revenue — if wrong, the
  figure is a little high for yearly payers; the label says "about".
- **R21** `month_in_future` is the one new refusal code (422) for the funnel, renewals, per-plan and bookkeeping routes;
  the panel never offers a future month, so it is a guard — if wrong, nothing.

## Left to the builder

Exact component split in `admin/src`, copy within the design's words and the rulings above, query shapes (CTEs,
lateral joins), index names other than the migration's, the order of fields in JSON answers.
