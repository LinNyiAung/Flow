# Broadcast history and scheduling: design

Admin audit area C, step 4 (`docs/admin-audit-2026-11-25.md`: "Broadcast: confirm doesn't show how many people
get it; no preview, history or scheduling"). Step 1 already added the reach count and the preview to the confirm.
This step adds the other two: a history of broadcasts and sending one later.

The owner opted out of the design questions ("just get going"). Every decision below is the builder's call, stated
to the owner before the build. Anything marked **(call)** is one of those calls.

## Why

Today a broadcast leaves only one line in the admin action log, and nothing on the Broadcast page shows what went
out, when, from whom, or how many pushes failed. There's also no way to have a message go out at a set time; the
admin has to be at the panel at that moment.

## Goals

- Every broadcast is kept: title, message, type, audience, who made it, when it was meant to go, when it went, and the
  results (people, in-app notices, pushes sent, pushes failed).
- A broadcast can be scheduled for a date and time. The server sends it on its own, and it can be cancelled until it
  goes out.
- The Broadcast page shows the upcoming ones (with Cancel) and the past ones (with Load more).

## Non-goals

- Two languages per broadcast. It stays one title and one message, as now. **(call)**
- Editing a scheduled broadcast. Cancel it and make a new one. **(call)**
- Repeating broadcasts, or picking individual users. The single-user notice in the user detail panel is unchanged.
- Backfilling broadcasts sent before this ships. They stay in the admin action log only. **(call)**

## Anti-goals

- A scheduled broadcast going out twice: from two overlapping job runs, or a retry after a crash.
- A stale message going out long after its time, e.g. a Monday morning notice sent on Tuesday after downtime.
- The send-now path changing behaviour for the app: the same people get the same notice and push as today.

## Data: the `broadcasts` table (one new migration, revising `f1c3d5e7a9b2`)

| Column | Type | Notes |
|---|---|---|
| `id` | text PK | uuid4 |
| `title` | text, not null | at most 100 characters (the form's limit, now also checked by the server) |
| `message` | text, not null | at most 500 characters (same) |
| `notification_type` | text, not null | `system_broadcast` or `admin_announcement` (CHECK) |
| `target` | text, not null | `all`, `free`, `plus`, `pro` or `paid` (CHECK) |
| `status` | text, not null | `scheduled`, `sending`, `sent`, `cancelled`, `missed` or `failed` (CHECK) |
| `send_at` | timestamptz, not null | when it is meant to go; for send-now, the moment it was sent |
| `created_by_id` | text | the admin; no foreign key, so the record outlives a deleted admin (like `payments.admin_id`) |
| `created_by_email` | text, not null | |
| `created_at` | timestamptz, not null, default now | |
| `started_at` | timestamptz | when sending began |
| `sent_at` | timestamptz | when sending finished |
| `cancelled_at`, `cancelled_by_email` | timestamptz, text | |
| `total_users`, `notifications_sent`, `fcm_sent`, `fcm_failed` | integer | null until sent |
| `error` | text | a short reason for `missed` and `failed` |

Indexes: `(status, send_at)` for the job, and `created_at` for the history.

The server checks the lengths of title and message on both endpoints. The existing send-now endpoint uses the same
model, so it gains the checks too.

## Behaviour

### Sending now (existing endpoint, same contract)

`POST /api/admin/broadcast-notification`. The request and response are unchanged, except that the response adds
`broadcast_id`.

1. Count the audience as today. If nobody matches, return 400 as today and **write no row (call)**, because nothing
   was sent.
2. Insert a row with status `sending`, `send_at = started_at = now`.
3. Deliver (the shared function below), then set `sent`, `sent_at` and the four counts.
4. If delivery raises, set the row to `failed` with a short `error`, and return 500 as today. Notices already stored
   stay.
5. The admin action log line is unchanged.

### Scheduling

`POST /api/admin/broadcasts`, admin or super admin. The body is the send-now body plus `send_at` (ISO with offset).

- `send_at` must be at least 1 minute from now and at most 90 days ahead **(call)**; otherwise 422 with a plain
  reason.
- Inserts a row with status `scheduled`. Nobody is counted or notified yet: the audience is worked out when it
  sends, so people who join or upgrade in between are included.
- Admin log line, `broadcast_scheduled`: "Scheduled '<title>' to <target> users for <Yangon time>".
- Returns the row.

### Cancelling

`POST /api/admin/broadcasts/{id}/cancel`, admin or super admin.

- An atomic `UPDATE … WHERE status = 'scheduled'` sets `cancelled`, `cancelled_at` and `cancelled_by_email`.
- If the row exists but isn't scheduled any more (it's sending, already sent, or already cancelled), return 409
  "This broadcast has already gone out or been cancelled". 404 if there's no such row.
- Admin log line, `broadcast_cancelled`.

### The job: `run_due_broadcasts(now)`, every minute

It's registered in `scheduler.py` like the other jobs, with `max_instances=1`, `coalesce`, and a misfire grace of
1 minute. In each run:

1. **Too late:** rows with `status = 'scheduled'` and `send_at < now - 6 hours` become `missed`, with
   `error = 'The server was not running at the time; not sent over 6 hours late'`. **(call: 6 hours)**
2. **Stuck:** rows with `status = 'sending'` and `started_at < now - 15 minutes` become `failed`, with
   `error = 'Sending was interrupted (the server restarted); some people may have got it'`. They're never
   re-sent, because a re-send would duplicate the notices that did go out.
3. **Claim:** an atomic `UPDATE … SET status = 'sending', started_at = now WHERE id IN (SELECT id … WHERE
   status = 'scheduled' AND send_at <= now ORDER BY send_at FOR UPDATE SKIP LOCKED) RETURNING *`. Each row is
   claimed by exactly one run, even if two runs or two servers overlap.
4. **Deliver** each claimed row, one at a time, then set `sent` and the counts. If nobody matches the audience at
   that moment, set `failed` with `error = 'Nobody matched the audience when it was due'`. If delivery raises, set
   `failed` with the exception's class name in `error`, then carry on with the next row.
5. The admin log line `broadcast_notification` is written under the creator's id and email, saying "Sent scheduled
   '<title>' …" with the same counts as today.

### Shared delivery

`broadcast_service.deliver(title, message, notification_type, target, now) -> {total_users, notifications_sent,
fcm_sent, fcm_failed}` holds today's body of the send-now route, moved over unchanged:
- the audience filters, with suspended people left out;
- per-user notification preferences;
- notices inserted in batches of 500;
- pushes to every active device, then removal of dead tokens;
- a device read or token clean-up failure is only logged.

It returns `total_users = 0` without sending when nobody matches. The route turns that into the 400, and the job
turns it into `failed`.

### History

`GET /api/admin/broadcasts?skip=0&limit=50`, moderator or above. It returns:

- `scheduled`: every `scheduled` row, soonest first. There are never many.
- `items`: every other row, newest first by `send_at`, then `id`, with `skip` and `limit` (limit capped at 200).
- `total`: the count of `items` rows, for "Load more (N left)", the same pattern as the Money tab's payments.

## Admin panel (`admin/src/Broadcast.jsx`, split if it grows past about 300 lines)

- **"When" on the form:** "Send now" (the default) or "Send later". "Send later" shows a `datetime-local` input,
  converted with `localInputToIso` and `isoToLocalInput` from `appControlShared.js`, like Announcements.
  - The check shows while the field holds a value: "Pick a time at least a minute from now", or "Up to 90 days
    ahead".
  - The button reads "Schedule broadcast".
- **The schedule confirm** shows the preview, the time in Yangon time, and "It goes to whoever is in <audience> then.
  Right now that's N people (M with a device for a push)." The confirm button says "Schedule".
- **Below the form, "Scheduled":** each upcoming broadcast with title, audience, type and "Sends <Yangon date and
  time>". Each has a Cancel button that opens a danger confirm. Moderators see the list but no Cancel button. Shown
  only when there are any.
- **"History":** one row per past broadcast with:
  - the title;
  - a status badge (Sent, Cancelled, Missed, Failed);
  - the audience and the type;
  - the Yangon date and time;
  - "by <email>";
  - for sent ones, "N people · N in-app · N pushes · N failed";
  - the `error` text for missed and failed ones.

  Clicking a row shows the full message. There's Load more, and an empty state "No broadcasts yet".
- After a send, schedule or cancel, both lists reload.
- Times are shown in Asia/Yangon, with the `moneyFormat.js` helpers or one alongside them.

## Tests

A new e2e suite, `e2e/test_broadcasts.py`, in the same shape as `test_money.py`. It is added to `run_backend_suite.py`
(`SUITES` and `PRINT_ONLY`). The stub server runs the real scheduler, so tests that need the job call
`run_due_broadcasts(now=…)` in-process, with `send_at` far enough ahead that the stub's own minute job can't pick it
up first. Sections:

- **roles**: moderators can read but not send, schedule or cancel. Admins can do all three.
- **checks**: blank title or message, too long, a bad target, `send_at` in the past, less than a minute ahead, more
  than 90 days ahead, and no offset all give 422.
- **send now**: the response's counts equal the row's, the row is `sent`, and the existing behaviour holds (a
  suspended person gets nothing, preferences are respected).
- **schedule and cancel**:
  - scheduling writes a `scheduled` row and no notices;
  - cancel gives `cancelled`;
  - a second cancel gives 409;
  - cancelling a sent row gives 409, and an unknown id 404.
- **the job**:
  - a due row is sent once, and a second run sends nothing more;
  - two runs at once send it once;
  - more than 6 hours late gives `missed` with no notices;
  - a stale `sending` row gives `failed`;
  - an empty audience at send time gives `failed` with its reason;
  - a not-yet-due row is untouched;
  - a cancelled row is never sent.
- **history**: scheduled rows soonest first, the others newest first, and `skip`, `limit` and `total` agree.
- **clean**: no throwaway users, admins or broadcasts are left.

The admin panel needs lint clean and a build. Then a browser check, including at 390 px width: send now, schedule,
cancel, the history with Load more, and the moderator's view.

## Deploy

- One migration, the `broadcasts` table.
- Server and admin panel. No app release: the app sees the same notices as before.
