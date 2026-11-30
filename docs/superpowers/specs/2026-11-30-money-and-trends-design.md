# Money tab and Overview trends (admin audit area C, step 3)

Date: 2026-11-30. Status: approved; the owner said "just build it with sub agent driven". The reviewer's questions
were all settled as the builder's calls (re-save merging, re-pricing estimates, one transaction for the plan and the
payment, no row for a lower plan, full bills in the current month, rate from a chosen month).

## Why

The owner wants to see how much the app has earned and what it costs to run: money in, AI cost, other bills and
profit. People pay outside the app (Viber, KPay and so on), so the app has never recorded money. The Overview page
also shows only counts as of now, with no history.

## Goals

1. Record money each time an admin gives someone Plus or Pro, with an optional "Amount received". When it is left
   empty, the listed price for the time given is counted.
2. Estimate the money from grants made before this ships, once, from the admin log. It is kept separate and labelled
   "estimated".
3. A list of regular bills (entered once, counted every month) and a dollar-to-kyat rate.
4. A Money tab, for super admins only: money in, AI cost, bills and profit for this month, last month and all time,
   with a monthly chart, the payments list and the bills list.
5. Overview trends for everyone who can see Overview: sign-ups per day and active users per day.

## Non-goals

- Taking payments in the app, refunds, tax or invoices.
- Prorating an upgrade mid-plan (Plus to Pro counts the full Pro months; the owner can type the real amount).
- Paid users per day for past days (the app keeps no plan history). Can come later with a daily snapshot.
- A chart library.
- Currencies other than kyat and US dollars.

## Anti-goals

- Revenue that silently changes after the fact: an old figure must never shift because a price changed or a user was
  deleted.
- Moderators or admins seeing money: only super admins see the Money tab and its data.

## Approaches considered

- **Chosen: store a payment row per grant**, plus stored estimate rows for old grants, a bills table and a rate table.
  The Money tab adds them up when it opens.
- Dropped: working money out from the admin log every time. The amount box has nowhere to live, and estimates would
  shift when users are deleted.
- Dropped: a nightly snapshot job. It is only needed for history the app can't rebuild (paid users per day).
- Dropped: a chart library. A few bar charts don't justify a dependency; the panel draws simple bars itself.

## Decided design

### Months and time zone
All "per day" and "per month" grouping uses Asia/Yangon (`tz_utils.DEFAULT_APP_TIMEZONE`). A month is a calendar
month in that zone.

### Payments (new table `payments`)
One row per grant that brings money in (or is marked as a gift). Fields: id; user_id (kept as NULL when the user is
deleted, the row stays); user email at the time; plan (`plus`/`pro`); months; amount in whole kyat; source
(`entered` / `list_price` / `estimated`); the listed price used (snapshot, NULL for `entered`); paid_at (the grant time);
admin id; created_at; updated_at.

**When a row is written.** In `admin_routes.apply_plan`, which both the plan editor (`PUT /users/{id}/subscription`)
and the one-click grant (`POST /upgrade-requests/{id}/grant`) use. Both requests take a new optional
`amount_received_mmk` (integer, 0 to 100,000,000).

- No row when the new plan is Free, when the plan is already over, or when nothing changed for the user (the existing
  `unchanged` test).
- No row for a change to a lower plan than the user has running (a downgrade or a fix), unless an amount is typed.
- A user on the free trial who is given a paid plan counts as a purchase (the trial is not paid time, so the base is
  now).
- **Time given (days):** new end date minus a base. The base is the user's current end date if they hold a running
  paid plan (not a trial) of at least the new plan's rank, otherwise now (the same rule as `grant_until`).
- **Months** = days / 30, rounded to the nearest whole month.
- **Amount:**
  - typed (`amount_received_mmk` given, 0 included): that amount, source `entered`. 0 means a gift or a correction and
    is shown as "free";
  - empty and months ≥ 1: the listed price, source `list_price`. 12 or more months with a yearly price set: yearly
    price × (months ÷ 12, whole) + monthly price × the remaining months. Otherwise monthly price × months. A plan with
    no price set counts 0;
  - empty and months = 0 (an end date moved back, a small fix): no row;
  - a plan with no end date: no listed price applies; a row only when an amount is typed.
- The row is written in the same database transaction as the plan change (`set_plan` and the payment insert share one
  connection), or not at all. Closing upgrade requests, the notice, the push and the log stay as they are today.
- One "now" per request is used for the base, the months and `paid_at`. The user's plan and end date before the change
  are read inside that transaction with the user's row locked, so two saves at once can't both count the same time.
- The hint under the box also says when nothing will be recorded (a lower plan, no time added, no end date), so the
  admin can type an amount if money did come in.
- The existing log line for the plan change adds the amount, for example `Updated subscription to plus (3 months,
  45,000 Ks, list price)`.

**Correcting.** On the Money tab a super admin can change a row's amount (the source becomes `entered`; the listed
price snapshot stays for reference, and an edited estimate no longer counts in the "estimated" subtotal) or remove the
row, each behind the usual confirm, each logged (`payment_edited` with old -> new, `payment_removed`).

### Estimate for grants before this ships (one-time, in the migration)
The migration builds rows with source `estimated` from `admin_action_logs`:

- **Events:** each `updated_user_subscription` line whose details name `plus` or `pro`. The one-click grant also writes
  `upgrade_request_granted` ("plus until 2027-01-01") moments after; when one matches the same user within a minute,
  its end date is used.
- **Re-saves:** today a plan change is logged even when nothing changed, so a same-plan event less than 25 days after
  the user's previous same-plan event is treated as a re-save or a fix and merged into the earlier one (no separate
  row). A same-plan event 25 days or more later counts as a renewal. This stays an estimate; the owner can correct
  any row.
- **Length:**
  - the end date from a matching grant line, when there is one;
  - else, the user's last event: until their current end date (if the user still exists and the plan matches);
  - else: until the user's next event;
  - a deleted user, or no end date: 1 month.
- Months = days / 30 rounded; events that round to 0 months (a re-save a few days later) are skipped.
- Amount: today's listed price, by the same price rule as above.
- The rows are written once and never recalculated on their own. Running the migration again on a database that
  already has estimated rows adds nothing. Downgrading the migration removes the tables.
- **Prices not set yet:** if Plus or Pro had no price at deploy time, its estimated rows are 0 Ks. The Money tab then
  offers "Re-price estimates with today's prices" (super admin, confirm, logged `estimates_repriced`). It touches
  only estimated rows that were never edited, and it runs only when the owner presses it.

### Bills (new table `bills`)
Fields: id; name; amount (2 decimals); currency (`usd`/`mmk`); every (`month`/`year`); from month; to month (NULL =
still paying); created_at.

- Adding a bill starts it from a month the owner picks (default this month).
- **Changing a price "from this month":** the old row ends last month and a new row with the same name starts this
  month, so past months keep the old amount.
- **Stopping:** set the to-month.
- A yearly bill counts 1/12 of its amount in every month it covers.
- Logged: `bill_added`, `bill_changed` (old -> new), `bill_ended`, `bill_removed` (removing is only for a mistake;
  it changes past months and the confirm says so).

### Dollar-to-kyat rate (new table `exchange_rates`)
Fields: id; kyat per dollar; from month; set by; created_at. A new rate applies from a month the owner picks
(default this month; a past month is allowed, to fix a forgotten change) until the next rate's month. Months before
the first rate use the first rate. With no rate set, the Money tab shows money in (Ks) as usual, shows dollar costs in
dollars, leaves profit out on every card and the chart, and asks for a rate. Logged: `exchange_rate_set`.

### Money tab (super admin only)
New tab "Money", hidden for other roles; every money route is `require_super_admin` (others get 403).

- **Summary cards** for this month, last month and all time: money in (Ks), AI cost, bills, profit. Money in shows the
  estimated part separately ("of which estimated: …").
- A bill counts its full monthly share in every month it covers, the current month included, with no splitting by
  day. The current month's card is labelled "so far", since its money in and AI cost are still growing.
- **Monthly chart**, last 12 months: money in against costs (AI plus bills), with profit per month.
- **Payments list**, newest first, 50 per page: date, person, plan, months, amount, source badge (typed / list price
  / estimated / free); edit and remove.
- **Bills:** the list (current first, ended after), add, change from this month, stop.
- **Rate:** the current rate and "Set new rate".
- AI cost per month comes from `ai_usage.estimated_cost_usd`, converted with that month's rate.

### "Amount received" box
On the plan editor (Users tab, user detail) and on the upgrade request grant. Optional, whole kyat. Under it a hint
shows what an empty box counts, for example "Empty = list price: 45,000 Ks (3 months)", worked out from the chosen plan
and end date. Admins who can grant plans see it (plan prices are already visible to them on the Plans tab); only super
admins see the Money tab and the recorded rows.

### Overview trends (everyone who sees Overview)
New `GET /api/admin/stats/trends?days=30|90` (moderator and above).

- **Sign-ups per day:** users created that day.
- **Active users per day:** people who added an entry to their personal book (`transactions.created_at`, same book
  filter as `transactions_db.active_user_ids`) or sent an AI chat message (`chat_messages.timestamp`, role `user`)
  that day. This matches today's "active" counters, except chat uses each message's time, since a chat session only
  keeps its last update. Backdated entries count on the day they were added, not the date they carry.
- The section shows a 30 / 90 day switch, a bar per day and the period total against the previous period (for
  example "+18% vs previous 30 days").
- Deleted users drop out of past days; the section says counts are of current accounts.

## Constraints

- Server: FastAPI + SQLAlchemy Core, one Alembic migration (3 tables plus the estimate rows). Admin panel: React,
  existing `ui.jsx` confirm and notices, Tailwind; no new dependency.
- No phone app change.
- e2e tests on the local stub, like earlier features.

## Left to the builder

- Indexes the new daily and monthly queries need (check the query plans).
- Exact layout and colours of the cards and bars, in the panel's existing style, readable at phone width.
- Number formatting (thousands separators; dollars to 2 decimals).
