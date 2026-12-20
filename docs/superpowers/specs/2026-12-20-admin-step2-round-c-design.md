# Admin redesign Step 2, Round C: running the app — design

**Date:** 2026-12-20. **Base:** branch `admin-step2-c` at 9b85bdb (Rounds A and B; Round B's final-review fixes land
before Task 1). Alembic head `e8a3b6c1d5f7`.
**Design source:** `docs/admin-redesign/` (HANDOFF.md lines 68-69, 101-102, 131-135, 174-187, 189-193; screens `Jobs`,
`PhoneJobs`, `DarkJobs`, `ServerHealth`, `PhoneServerHealth`, `DarkServerHealth`, `AdminAlerts`, `PhoneAdminAlerts`,
`DarkAdminAlerts`, `DailySummaryEmail`, `Main` (Overview), `ModOverview`, `PhoneOverview`, `DarkOverview`,
`ActivityLog`, `PhoneActivityLog`, `DarkActivityLog`, `Sidebar` (Owner group)). There are no `Mod*` screens for the
Owner pages: they are super admin only.
**Code map:** read 2026-12-20; the facts a decision rests on are repeated below with their file.
**Gap list used:** `docs/superpowers/specs/2026-12-19-admin-design-catchup-gaps/app-ai-owner.md` section 12 (Activity log).

---

## Why

Round C of Step 2 (owner's split, 2026-12-18): "running the app" — background jobs, server health, alerts and a daily
summary, the full Overview "Needs attention" row with recent admin activity, Activity log filters, and configurable
SMTP for Z.com Email Hosting (owner's choice for release, 2026-12-16; the domain is not bought yet).

The owner opted out of design questions and is away. Every choice below is a **Ruling** of mine. Owner-only calls
(privacy, money, reversing an earlier owner decision, anything needing an app release) take the conservative option
and are marked **FLAG for owner**. All rulings are collected in "Rulings" at the end in the form "what — why — cost if
wrong".

## Goals

1. A super admin sees every scheduled job: when it last ran, how it went, how long it took, when it runs next, its
   failures in 24 hours; and can run a safe one now.
2. A super admin sees whether the server is healthy: database, migrations, scheduler, email, AI providers, disk and
   memory, version and restarts.
3. The owner is told when something breaks (Telegram if a bot key is on the server, email to super admins who ask for
   it), once per problem, and gets a short morning summary.
4. The Overview shows what needs an answer first; super admins see the latest admin actions; the Activity log filters
   by kind.
5. Mail server, port, security, login, password and From address come from server settings, with today's Gmail values
   as the fallback, so nothing changes until the owner sets new ones.

## Non-goals (this round)

- "Behind schedule" on Background jobs (which repeat or budget a job couldn't make, and why): the jobs don't record
  per-item reasons; see Rulings R6.
- Off-server backups, the downtime alert, the web certificate and deploy history on Server health: the server process
  can't see them (Rulings R13).
- Alerts for "forced update blocking people" and "push notifications failing": the data isn't recorded (HANDOFF
  "Not recorded today"); see R21.
- Per-admin Telegram connections ("Each admin sets their own … Disconnect"): one bot, one chat, both set on the server
  by hand (task brief: secrets only in server settings).
- The "Opened people" Activity log tab (R25, FLAG).
- Feature usage in the daily summary (Round D builds feature usage).
- Anything that needs a new app version. The app is not touched.

## Anti-goals

- A secret leaving the server: the SMTP password and the Telegram bot token never appear in a response, a log row, a
  job record, an alert, a summary, the panel or the repo. Missing settings mean the feature is off, and the panel says
  so.
- A person's name, email, entries or money in an alert or the daily summary (they may go through Telegram, a third
  party): counts, job names and provider names only (R17, FLAG).
- An alert storm: one message when a problem starts, a reminder at most every 6 hours while it lasts, one when it is
  fixed.
- "Run now" doing anything the next scheduled run wouldn't, running a job twice at once, or deleting data for good.
- Panel copy that promises more than the server does, or a figure the server doesn't have.
- A real email or Telegram message sent by a test.

## Roles (existing)

`super_admin` > `admin` > `moderator`; guards in `backend/admin_utils.py`. **Ruling:** every route of Background jobs,
Server health, mail settings and Alerts is `require_super_admin` (they are the design's Owner pages; `nav.js` already
shows the Owner group only to super admins). The Needs attention route is `require_moderator_or_above`, with the
super-admin-only parts left `null` for other roles. The Activity log stays `require_super_admin` (unchanged). Every
write is logged with `log_admin_action`.

## What exists today (read from the code)

| What | Where | Fact |
|---|---|---|
| Scheduler | `backend/scheduler.py` | One `AsyncIOScheduler` in the API process (uvicorn `--workers 1`, `docs/hosting-zcom-move.md`), default zone `SCHEDULER_TIMEZONE` (Asia/Yangon). 10 jobs: `local_jobs_tick` and `local_insights_tick` (every 15 min UTC), `expire_paid_plans` (hourly :05), `send_trial_reminders` and `send_plan_renewal_reminders` (hourly :20), `sign_in_reminders` (hourly :35), `stale_devices` (daily 03:15), `custom_insight_sweeper` (every 5 min), `due_broadcasts` (every minute), `purge_held_accounts` (hourly :50). APScheduler's default `max_instances` is 1. Started in `main.py` startup; kept on `app.state.scheduler`. |
| Job records | — | None. A job's result goes only to the process log. `local_job_runs` (`sql/local_job_runs.py`) holds per-subject day claims of the local jobs, released on failure, deleted after 7 days. |
| Job results | each job | Return a count (`expire_paid_plans`, `send_*_reminders`, `delete_stale_devices`, `fail_stuck_reports`, `purge_due`), a dict (`run_due_broadcasts`: missed, stuck, sent, failed; `run_due_local_jobs`: runs per local job). Several swallow errors and log them. `local_jobs._run` logs and releases a failed subject; the tick never learns it failed. |
| Existing checks | `e2e/plans_custom_insight_checks.py:1023`, `e2e/test_calendar_dates.py:1388`, `:1441` | Check `job.func is <the job function>` and compare a tick's counts with `==` to a plain dict. |
| Email | `backend/email_service.py:278-358` | Four senders, each `smtplib.SMTP('smtp.gmail.com', 587)` + `starttls()` + `login(EMAIL_SENDER, EMAIL_PASSWORD)`, From = `EMAIL_SENDER`, no timeout; all run as FastAPI background tasks (thread pool). Failures are printed; reset codes re-raise. |
| Health | `main.py:1464` | Only `GET /` (used by the deploy's health check). No admin health route. |
| AI provider state | `ai_admin_routes.py:169-209`, `ai_providers/health.py` | In-memory cool-offs; `ai_provider_status` stores last error / last success; `GET /api/admin/ai/status` computes `cooling` / `failing` / `working` / `unused` and backup answers in 24 h. |
| Cost cap | `plans/quota.py:81-119` | Per person, per month in their zone (or since a usage reset); refusal raises `PlanError plan_cost_cap`. Nothing records who hit it. |
| Overview | `admin/src/Overview.jsx` | Needs attention has one tile (upgrade requests, from `/stats/system`). No recent activity. In the main bundle. |
| Activity log | `admin/src/AdminLogs.jsx`, `admin_routes.py:1611`, `sql/admins.py:119` | Super admin only; filters action, admin, a person's email; 50 a page. |
| Deploy | `deploy/server/deploy.sh` | Code from `/opt/toepwar/app` (a git checkout the backend's user owns), migration then restart; backups in `/var/backups/toepwar` (root only, 700). Settings in `/etc/toepwar/backend.env`. |
| Stub | `e2e/stubenv.py` | `smtplib.SMTP` / `SMTP_SSL` replaced by a recorder writing `{"kind": "smtp", "method", "args"}` lines to `e2e/outbox.jsonl` (host and port are not recorded). No Telegram. The stub runs the real scheduler. |

## 1. Background jobs

### Recording every run (fails visibly, changes no job)

- **Ruling R1:** runs are recorded by an APScheduler event listener, not by wrapping the job functions. The two
  existing `job.func is …` checks stay true, no job's code changes, and a job added later is recorded without anyone
  remembering to wrap it.
- New table `job_runs`: `id text PK` (uuid hex), `job_id text`, `started_at timestamptz`, `finished_at timestamptz
  NULL`, `status text` (`running`, `ok`, `problem`, `failed`, `skipped`, `missed`, `interrupted`), `trigger text`
  (`schedule`, `manual`), `triggered_by text NULL` (admin id, no foreign key), `summary text NULL` (≤ 200), `problems
  int` (≥ 0), `error text NULL` (≤ 500), `detail jsonb NULL`. Index `(job_id, started_at DESC)` and `(started_at)`.
  Every reader is bounded (final-review fix wave): "the newest n finished runs of each job" and "each job's newest
  run" read one short index range per catalogue job (`LIMIT` per job, not a scan of the 14 days); the 24 h counts
  read the last 24 h by `started_at`. The same migration adds an index on `local_job_runs(done_at)` for the "Done in
  24 h" count.
- Listener (`job_events.py`), on the event loop, never blocking it, never raising:
  - submitted → insert a `running` row (trigger `manual` and the admin id when a Run now asked for it, else
    `schedule`); remembers the row and a monotonic start per job (at most one run per job: `max_instances` 1).
  - executed → `ok`, or `problem` when the job's describer counts problems; `summary` from the describer; duration.
  - error → `failed`; `error` = exception class + its message, cut to 200 characters, passed through
    `ai_providers.errors.redact` and an email mask (**Ruling R2**: an exception text may hold a value; the record
    keeps the kind, not data).
  - max instances (a run skipped because the last one still runs) → a `skipped` row, "Still running from before".
  - missed (later than its misfire grace) → a `missed` row.
  - The finish write waits for its start write; writes are tasks held in a set until done (no lost task).
- At startup, before the scheduler starts, rows still `running` that started before this process are marked
  `interrupted` ("The server restarted during this run").
- **Problems a job reports without raising** (the describers, in `job_catalog.py`): `due_broadcasts` → problems =
  missed + stuck + failed; the two local ticks → subjects that failed. `run_due_local_jobs` keeps returning a dict that
  compares `==` to today's (a `dict` subclass `TickResult` with an extra attribute `failed: {job_id: n}`), so
  `test_calendar_dates.py:1441` and `test_tunables.py:816` still hold; the listener reads `retval.failed`. Every other
  job: summary from its count, no problems. A job that swallows an error and returns zeros is recorded as it reports
  (**Ruling R3**: changing what each job raises is out of scope; the alert rules read broadcasts' own statuses).
- Kept 14 days. A new daily job `tidy_records` (03:25 Yangon) deletes older runs, alert events resolved over 90 days
  ago and server starts beyond the newest 50. (About 2 900 rows a day, mostly the every-minute broadcast job.)

### The catalogue

`job_catalog.py` lists every scheduled job: id, plain name (the design's), schedule text ("Every minute", "Every 5
minutes", "Every 15 minutes", "Hourly at :05", "Daily at 3:15 AM"), `run_now` (bool), `alert_after` (problem runs in a
row before an alert: 3 for jobs that run every 15 minutes or more often, else 1; the two local ticks are 3 since the
final-review fix wave, so one person's failed reminder that works at the next tick sends no Problem / Fixed pair),
and `describe(retval) -> (summary,
problems)`. Summaries: "Nothing due", "2 moved to Free", "9 sent", "27 removed", "0 stuck", "Sent 1, missed 0",
"312 runs, 0 failed".

**Run now (Ruling R4):** offered for jobs that only do what their next scheduled run would do and can't remove data
for good: `due_broadcasts`, `custom_insight_sweeper`, `local_jobs_tick`, `expire_paid_plans`, `send_trial_reminders`,
`send_plan_renewal_reminders`, `sign_in_reminders`, `stale_devices`, `alert_checks`, `tidy_records`. Not offered:
`purge_held_accounts` (removes accounts for good) and `local_insights_tick` (calls the paid AI; **FLAG for owner**:
money — it would only spend what the next tick spends, but the conservative call is to leave paid AI work to the
schedule).

Run now = `scheduler.modify_job(job_id, next_run_time=now)`: the scheduler runs it through its own executor, so
`max_instances`, coalescing and the listener apply exactly as for a scheduled run, and the regular schedule resumes
after it (**Ruling R5**). Refused with 409 `job_running` when the listener has the job running, 409
`job_not_runnable` for the two above, 404 `job_not_found`, 503 `scheduler_off` when the scheduler isn't running.
Logged `job_run_now` ("<job name>").

### Routes (prefix `/api/admin/jobs`, super admin only)

- `GET ""` → `{server: {started_at, commit, scheduler_running}, jobs: [{id, name, schedule, run_now, running,
  next_run_at, last_run, runs_24h, failed_24h, failing}], local_jobs: [{id, name, time, day, done_24h, failed_24h}]}`.
  `failing` is the alert rule's own test (`job_catalog.failing_jobs`: the job's newest `alert_after` finished runs all
  went wrong).
  `last_run` = `{id, started_at, finished_at, status, trigger, summary, problems, duration_ms, error} | null`.
  `failed_24h` counts runs with status `failed` or `problem`. `local_jobs`: one row per `local_jobs.LOCAL_JOBS` entry,
  `time` its current setting ("09:00"), `day` "Monday" / "1st" / null, `done_24h` = `local_job_runs` rows of that job
  with `done_at` in the last 24 h, `failed_24h` = sum of that job's failures in the ticks' `detail` in the last 24 h.
- `GET "/{job_id}/runs?limit=24"` (1..100) → `{items: [...]}` newest first; 404 `job_not_found` for an id not in the
  catalogue.
- `POST "/{job_id}/run"` → 202 `{started: true}`.

### Panel (per `Jobs`, `PhoneJobs`, `DarkJobs`)

Owner group, after Activity log: "Background jobs". Header "The work the server does on its own: plan expiry,
reminders, scheduled broadcasts, insights. See when each last ran and run one now if needed." Problem banner when a
job is failing by the alert rule (`failing`; a run that went wrong earlier with good runs since only shows in the
counts — final-review fix wave) ("<job>: failed 3 times in 24 h" + the latest error, "See runs"); no "Retry" button (local job
failures retry on the next tick by themselves; the banner says so). Stat cards: Jobs (count, "Plus 9 daily jobs run for each
person or book"), Healthy ("n of m", "Every job's last run went well" or the count that didn't), Failed in 24 h, Server ("Up
12 days", "Last restart 6 Dec, 2:10 AM"). Table: Job, Runs, Last run (Yangon time), Result (badge + summary), Took,
Next run, Run now (button for `run_now` jobs, else "Runs on its own"). Note: "Times are Yangon time. People's local
jobs run in each person's own time zone." Card "People's local jobs" (Job, Time, Done in 24 h, Failed attempts in 24
h). Card "Last runs: <job>" opened from a row (24 runs). After Run now the page polls every 2 s until the manual run
finishes (at most 2 minutes), then shows a message.

## 2. Server health

`GET /api/admin/health` (super admin only), computed on request, each part on its own (one failing part is `null`
with an `error` word, the rest still answer):

- `server`: `started_at`, `uptime_s`, `commit` (short hash read from the checkout's `.git` files without running git;
  "unknown" when it can't be read — **Ruling R7**), `restarts` (last 10 `server_starts` rows: time, commit,
  migration). A new table `server_starts (id, started_at, commit, migration)` gets a row at every startup, so deploys
  show as restarts with their commit (**Ruling R13**: the honest part of the design's "Deploys" card).
- `database`: `ping_ms` (`SELECT 1`), `size_bytes` (`pg_database_size`), `connections` (this database's
  `pg_stat_activity`), `migration_db` (`alembic_version`), `migration_code` (Alembic script head), `migration_ok`.
- `disk` (`shutil.disk_usage` of the backend folder): `total`, `used`, `free`, `pct`. `memory` (`/proc/meminfo`;
  `null` where there is no `/proc`): `total`, `available`, `swap_total`, `swap_used`, `process_rss`. `load`
  (`os.getloadavg`, `null` where missing): `one`, `five`, `cpus`. **Ruling R8:** standard library only, no new
  dependency; thresholds Watch at 80% disk / under 15% memory available, Problem at 90% / under 5%.
- `scheduler`: `running`, `minute_job_last_at` (latest finished `due_broadcasts` run: a heartbeat), `jobs_failing`.
- `email`: the mail settings view (section 6) and the counters since the server started (`sent`, `failed`, by kind,
  `last_success_at`, `last_error` = `{at, kind, error}` with class and SMTP code only).
- `telegram`: `configured`, `chat` (the chat id with all but its last 3 characters hidden), `last_error`.
- `ai`: the AI provider status list (the same function `GET /api/admin/ai/status` uses, moved to
  `ai_providers/status.py`) and `cost_cap_hits_today` (people stopped by their AI cost cap today, Yangon day, since
  the server started — **Ruling R9**: counted in memory where `quota._at_cost_cap` answers true; nothing new is stored
  about a person).
- `things`: `broadcasts_missed_24h`, `broadcasts_failed_24h`, `reports_stuck` (custom insights pending over 20
  minutes), `jobs_failed_24h`.

Panel (per `ServerHealth`, `PhoneServerHealth`, `DarkServerHealth`): Owner group after Background jobs, "Server
health", "Is the server healthy, and did anything get stuck? Only super admins see this page." Cards API, Database,
Disk, Memory (each with Fine / Watch / Problem; Memory says "Not available on this server" when `null`); "Things that
need a look" (Background jobs, Scheduled broadcasts, Custom reports, Emails, AI providers, AI cost cap), each with a
link to its page where one exists. The Background jobs row is Problem only while a job is failing by the alert rule
(`scheduler.jobs_failing` > 0); runs that went wrong in 24 h with no job failing now are a plain count ("1 run failed
in 24 h, none failing now", Fine) — final-review fix wave, so health and the alert check never disagree. "Email
sending" card (section 6); "Restarts" ("Each deploy restarts the server":
When, Commit, Database version). No backup, downtime, certificate or deploy-result cards (R13).

## 3. Alerts and the daily summary

### Channels

- **Telegram** (`telegram_alerts.py`, standard library only): on only when both `TELEGRAM_BOT_TOKEN` and
  `TELEGRAM_CHAT_ID` are set in the server's environment (read at each send, never cached, never stored, never
  logged). Plain text `sendMessage` to `https://api.telegram.org/bot<token>/sendMessage` with
  `disable_web_page_preview`, 10 s timeout, in a thread; messages cut to 4 000 characters. An error keeps only its
  class and HTTP status; the token is removed from any text before it is kept or printed. Off → the panel says
  "Telegram is off: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID aren't set on the server."
- **Email**: to super admins who ticked "Email me alerts" / "Email me the daily summary" (two new `admins` columns,
  default off — **Ruling R10**: nobody gets mail they didn't ask for, and a broken mail setup can't hide the alert that
  says so). Only super admins: the content is Owner-level. Sent with the configurable sender (section 6), English, the
  existing email layout.
- **Ruling R11:** the `email_failing` alert goes by Telegram only (email is what is broken).

### Rules (`alert_rules.py`)

| Rule id | When (plain words shown in the panel) | Key | Default |
|---|---|---|---|
| `job_failed` | A background job raised an error, or reported items it couldn't do — for jobs that run every 15 minutes or more often, 3 runs in a row | job id | on, Telegram + email |
| `ai_provider_failing` | An AI provider is cooling off after errors, or its last request failed in the last 15 minutes (configured providers only) | provider | on, Telegram + email |
| `email_failing` | The last 3 emails the server tried to send failed | `email` | on, Telegram |
| `disk_low` | 90% or more of the server's disk is used | `disk` | on, Telegram + email |
| `broadcast_failed` | A scheduled broadcast was missed or failed (last 24 h) | broadcast id | on, Telegram + email |
| `ai_cost_high` | Today's AI cost is more than twice the daily average of the last 7 days, and at least $1 | Yangon date | on, Telegram + email |
| `cost_cap_reached` | Someone new was stopped by their plan's AI cost cap today | Yangon date | on, Telegram + email |

**Ruling R12 (de-duplication and quiet rules)**, one table `alert_events` (`id`, `rule`, `key`, `label`, `once bool`,
`opened_at`, `last_sent_at`, `sent_count`, `value numeric NULL`, `resolved_at NULL`, `closed_quietly bool`); unique
`(rule, key)` among open non-`once` rows, and unique `(rule, key)` among `once` rows:

- A problem starts → the check inserts the open row (`ON CONFLICT DO NOTHING`); only the inserter sends "Problem: …".
- Still true → a reminder "Still: …" only when the row's `last_sent_at` is 6 hours old, claimed by a conditional
  `UPDATE … WHERE last_sent_at = <read value>` (one sender).
- No longer true → a conditional `UPDATE … SET resolved_at` sends one "Fixed: …".
- `broadcast_failed` and `ai_cost_high` are `once` (one message per broadcast / per day, nothing to fix).
- `cost_cap_reached` sends again the same day only when the count rose and the last message is over an hour old; its
  row closes silently when the day changes (as do `ai_cost_high`'s).
- A check sends at most 10 messages; the rest are listed in one "And n more problems" message.
- Keys the check didn't evaluate are left alone, never resolved by it with a "Fixed".
- Closed silently, with no message, and marked `closed_quietly` (final-review fix wave; the panel shows these
  "Ended" in grey, never a green "Fixed"): a date-keyed row once its day is over; every open row of a rule that is
  switched off (at each check, and at once when the switch is saved off; if the rule comes back on and the problem is
  still there it opens as a new Problem); open rows of a rule the code no longer has; and a `job_failed` row whose job
  is no longer in the catalogue and has had no run for 24 hours. So "Open problems" and the Overview's open alerts
  count only problems the check still looks at.
- No quiet hours (**Ruling**): the owner mutes the Telegram chat if wanted; the 6-hour reminder already limits noise.

The check runs as a new job `alert_checks` every 5 minutes (UTC), `max_instances` 1, coalesced. Because every send is
claimed in the database first, two checks at once (or a manual Run now) send each message once.

### Daily summary

- Settings: on/off (default on), time (default 08:30 Yangon, 15-minute steps), channels (Telegram default on, email
  per admin opt-in), what to include.
- Sent by `alert_checks` once the Yangon time has passed the set time, claimed per Yangon day in `app_settings`
  (`alerts_summary_day`, a conditional update), so a restart, a late tick or two checks never send it twice and a
  missed morning sends it at the next check that day.
- Content (counts only, **Ruling R17, FLAG**): "Needs you today" (upgrade requests waiting and the oldest's age, a
  held account's left out as on the Overview tile — final-review fix wave; jobs
  that failed in 24 h by name; paid plans ending in the next 7 days; new bug reports), then figures: new people
  (yesterday, 7 days), AI cost (yesterday, USD), new feedback (yesterday). **Money in** (yesterday's payments in Ks) is
  an include option, **off by default** (**FLAG for owner**: revenue would go to Telegram, a third party; the owner
  switches it on if wanted). Feature usage is not offered (Round D).
- The panel shows the next summary as it would be sent ("See an example") from `GET /api/admin/alerts/summary-preview`
  (no send).

### Settings storage and routes (prefix `/api/admin/alerts`, super admin only)

Stored as JSON in `app_settings` key `alerts` (rules: `{on, telegram, email}` each; summary: `{on, time, telegram,
email, include}`); unknown keys dropped, missing ones take the code defaults, so later rules arrive switched on.

- `GET ""` → `{rules: [{id, title, when, on, telegram, email, email_allowed}], summary: {...}, include_options:
  [{id, label, default}], channels: {telegram: {configured, chat}, email: {configured, alert_recipients: [{name,
  email}], summary_recipients: [...]}}, me: {alert_email, summary_email}, open_alerts: [...], recent: [...]}`
  (`recent` = the last 30 alert events).
- `PUT ""` with `{rules, summary}` → the same; 422 for an unknown rule, a time not on a 15-minute step, an unknown
  include id, or email on for `email_failing`. Logged `alert_settings_changed` with what changed.
- `PUT "/me"` `{alert_email?, summary_email?}` → `me`. Logged `alert_email_choice_changed`.
- `POST "/test"` → sends "Test: alerts from Toe Pwar reach you here." on every channel now, synchronously; → `{telegram:
  "sent" | "off" | "failed", telegram_error, email: {sent, failed} | null}`; 429 `alert_test_too_soon` within 60 s of
  the last test (not `too_soon`: the panel already uses that code for another refusal). Logged `alert_test_sent`.
- `GET "/summary-preview"` → `{text, html, day}`.

### Panel (per `AdminAlerts`, `PhoneAdminAlerts`, `DarkAdminAlerts`, `DailySummaryEmail`)

Owner group, last: "Alerts & summary", "Get told when something breaks, and a short summary each morning, on Telegram
or email." Card "Where alerts go": Telegram state (on with the masked chat, or the off sentence), "Email me alerts" /
"Email me the daily summary" switches (the caller's own), who else gets them, "Send a test alert". Card "Alerts":
table When / On / Telegram / Email (email switch disabled with a note for `email_failing`), each rule's "when" text
from the server. Card "Daily summary": On, Send at (select), Telegram, Email, Include (checkboxes; Money in with the
note 'This also goes to the Telegram chat while "Send it to Telegram" is on.', or, while Telegram is not set up on the
server, "If Telegram is set up, this also goes to the Telegram chat."), "See an example" (preview pop-up). Before any
save that starts sending Money in to Telegram (Money in ticked while the summary goes to Telegram, the summary's
Telegram switch turned on while Money in is in, or the summary turned on with both) the page asks first (R22,
final-review fix wave); Telegram switched on later in the server's settings can't be asked about, hence the note. A
failed test alert is told in plain words ("Telegram didn't accept the message (it answered 401). Check the bot key and
chat id on the server."), not the server's class name. Card "Open problems" and "Recent alerts" (Open red, Fixed
green, Ended grey for a row closed without a message, Sent grey for a one-off). Note: "Alerts come from the server itself, so nobody is told if the whole server stops.
An outside uptime check is needed for that." Save with the panel's `UnsavedBar`.

## 4. Overview: Needs attention and recent admin activity

`GET /api/admin/attention` (moderator and up) → `{upgrade_requests: {pending, oldest_at}, feedback: {pending,
bugs}, ai: {failing: [{id, label, backup_answers_1h}]}, broadcasts: {scheduled, next_at}, jobs: {failed_24h, failing:
[{id, name}]} | null, alerts: {open} | null}`; `jobs` and `alerts` only for super admins. Pending upgrade requests use
the same conditions as `count_pending` (held accounts hidden). No email or name of anyone.

Tiles (design `Main`): upgrade requests ("Oldest waiting 2 days" / "Nothing is waiting"), feedback to review ("2
marked as bugs"), AI providers failing ("A backup answered 14 requests in the last hour" / "All answering"),
broadcasts scheduled ("Today at 6:00 PM" / "None scheduled"), and for super admins a "jobs failed" tile only when
there are any. Each tile opens its page. **Ruling R14:** the AI tile is always shown (a zero is good news worth
seeing); the jobs tile only when non-zero (it is Owner information).

Recent admin activity: the newest 5 "changes" from `GET /api/admin/logs?kind=changes&limit=5`, a card with initials,
who, the action name, the person (as logged) and "12 min ago", and "Activity log" opening the page. **Ruling R15,
FLAG for owner:** shown to super admins only, because the Activity log (with full emails) is super admin only; the
design's `ModOverview` shows it to moderators.

**Ruling R16:** the new Overview parts are separate lazy chunks (`OverviewAttention`, `RecentActivityCard`) with a
skeleton, so the main bundle stays under 500 kB.

## 5. Activity log filters

`GET /api/admin/logs` gains `kind` (`changes` | `sign_ins` | `downloads`). Kinds are one mapping in `sql/admins.py`:
sign-ins = `admin_login`, `admin_login_failed`, `admin_locked_out`, `admin_reset_code_sent`, `admin_password_reset`;
downloads = every action ending in `_exported` (today `users_exported`; later exports join by name — **Ruling R18**);
changes = everything else. `kind` combines with the existing filters. Panel: tabs "Everything / Changes / Sign-ins /
Downloads" (a `Segmented`) above the existing selects and the person's-email search, which are kept (never remove a
feature). The header text becomes the design's "Every change an admin makes, newest first. Times are in Yangon time."

## 6. Configurable mail sending

`email_service.mail_settings()` reads the environment at each send (so a test can change it in-process; production
changes need a restart anyway):

| Setting | Fallback (today's behaviour) |
|---|---|
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_SECURITY` (`starttls` or `ssl`) | `ssl` when the port is 465, else `starttls` |
| `SMTP_USERNAME` | `EMAIL_SENDER` |
| `SMTP_PASSWORD` | `EMAIL_PASSWORD` |
| `EMAIL_FROM` (the From header, e.g. `Toe Pwar <no-reply@toepwar.com>`) | `EMAIL_SENDER` |

- One `_deliver(msg, kind)` sends every email: `SMTP_SSL` for `ssl`, else `SMTP` + `starttls()`; `login` when a
  username is set; 20 s timeout (**Ruling R19**: today there is none, so a hung server ties up a worker thread
  forever). The four `build_*` functions set From from `EMAIL_FROM`. Each send updates the in-memory counters
  (thread-safe). The existing print and re-raise behaviour of each sender stays.
- **Ruling R20:** no unencrypted option; an unknown `SMTP_SECURITY` or a port that isn't a number falls back to the
  defaults and the panel shows a warning ("SMTP_PORT isn't a number, so 587 is used").
- `GET /api/admin/mail` (super) → `{configured, host, port, security, username, from, password_set, warnings,
  using_fallback: {host, port, security, username, password, from}}` — the password only as `password_set`.
- `POST /api/admin/mail/test` (super) → sends "Test email from Toe Pwar" to the caller's own admin address only, in a
  thread, and answers after it: `{sent: true, to}` or 502 `{code: "mail_failed", error: "<class> (<smtp code>)"}`; 429
  `test_email_too_soon` within 60 s (not `too_soon`, as above). Logged `mail_test_sent` ("sent" or "failed: <class>").
- Panel: the "Email sending" card on Server health: Server "smtp.gmail.com:587 · STARTTLS", Login, From, Password
  "Set on the server" / "Not set", "Today's Gmail values are used" when every value is a fallback, the warnings, the
  counters, "Send a test email to me".

## Tests

- Server: a new suite `e2e/test_admin_ops.py` (in `SUITES` and `PRINT_ONLY` of `e2e/run_backend_suite.py`), sections
  `records`, `jobs`, `mail`, `health`, `channels`, `alerts`, `summary`, `attention`, `logkinds`, `clean`.
- The stub: `stubenv.py` sets fake `TELEGRAM_BOT_TOKEN` (`e2e-telegram-SECRET-token`) and `TELEGRAM_CHAT_ID`, imports
  `telegram_alerts` and replaces its `_post` with a recorder writing `{"kind": "telegram", "chat_id", "text"}` to the
  outbox (its API base is also pointed at a dead local port); the SMTP recorders record `host`, `port`, `ssl`,
  `starttls`, `login_user` and `password_set` (never the password). No real email or Telegram leaves a test.
- No test races the stub's own scheduler: rule and run-record logic is tested in-process with test-only job ids and
  keys the stub ignores; Run now is exercised on `tidy_records` and `due_broadcasts` only; summary claims use a past
  day; local ticks are never run now by a test.
- Admin: vitest for each new pure helper; lint and build clean; main chunk under 500 kB.
- Controller checks each screen in the browser (light, dark, 375 px phone; as super admin; as moderator the Overview
  and that the Owner pages are absent).

## Deploy

Server + admin. One migration (`job_runs`, `alert_events`, `server_starts`, two `admins` columns). No app change. One
push; the auto-deploy migrates before the restart. Nothing changes for email until the owner sets values.

Owner's steps (by hand, never in chat or the repo), when ready:
1. Telegram: create a bot with @BotFather, start a chat with it (or add it to a group), find the chat id; add
   `TELEGRAM_BOT_TOKEN=…` and `TELEGRAM_CHAT_ID=…` to `/etc/toepwar/backend.env`; restart; press "Send a test alert".
2. Z.com mail (after buying the domain and the mailbox, with SPF, DKIM and DMARC records): add `SMTP_HOST`,
   `SMTP_PORT` (587 or 465, as Z.com says), `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM`; restart; "Send a test
   email to me" on Server health. Until then Gmail keeps working unchanged.
3. Tick "Email me alerts" / "Email me the daily summary" on Alerts & summary if wanted.

## Rulings

Each: what — why — cost if wrong.

- **R1** Runs recorded by a scheduler event listener — no job code changes, existing `job.func` checks hold, new jobs
  are covered automatically — if wrong, a job run outside the scheduler (a test, a route) isn't recorded; nothing else.
- **R2** A failed run keeps the exception class and a redacted, email-masked 200-character message — records may be
  read for weeks and must not hold data — if wrong, a little less detail for debugging; the full trace is in the
  process log.
- **R3** Jobs that swallow errors are recorded as they report; only broadcasts and local ticks report problems — changing
  what each job raises is a wider change than this round — if wrong, a silent job failure stays silent until a later
  round adds problem counts to it.
- **R4** Run now for all jobs except the purge and the insight tick — the purge removes accounts for good; the insight
  tick spends AI money (**FLAG for owner**: money) — if wrong, the owner waits up to 15 minutes for insights; making it
  runnable is a one-line catalogue change.
- **R5** Run now moves the job's next run to now inside the scheduler — same executor, `max_instances` and records as a
  scheduled run, schedule resumes — if wrong, nothing is lost; a direct call would need its own lock.
- **R6** No "Behind schedule" card — the jobs keep no per-item reasons; showing names would also need a privacy rule —
  if wrong, support can't see which repeat failed; local job failure counts are shown instead.
- **R7** The commit is read from the checkout's `.git` files — no git process, no change to the root-installed deploy
  script — if wrong, it shows "unknown"; nothing else depends on it.
- **R8** Disk, memory and load from the standard library, with fixed thresholds (80/90% disk, 15/5% memory) — no new
  dependency on a 2 GB server — if wrong, one reading may be missing on a non-Linux machine.
- **R9** Cost cap hits counted in memory per Yangon day — nothing new stored about a person — if wrong, the count resets
  at a restart (the panel says "since the server started").
- **R10** Alert and summary emails only to super admins who opt in, default off — nobody gets mail they didn't ask for —
  if wrong, alerts go only to Telegram until the owner ticks the box.
- **R11** `email_failing` goes by Telegram only — email is the broken thing — if wrong, nothing: an email about broken
  email can't arrive.
- **R12** One message per problem, a reminder every 6 hours, one "Fixed", 10 messages a check at most, no quiet hours, all
  claimed in the database — no storm, exactly once with two checkers — if wrong, a 6-hour reminder may feel slow or
  noisy; it is one constant.
- **R13** Server health leaves out backups, downtime, the web certificate and deploy results; restarts with their commit
  stand in for deploys — the server process can't see the root-only backups or itself being down, and a certificate
  check would call the internet from tests — if wrong, the owner checks those on the VPS by hand, as today.
- **R14** The AI tile is always on the Overview; the jobs tile only when something failed, for super admins — good news
  is worth seeing; jobs are Owner information — if wrong, one tile more or less.
- **R15** Recent admin activity only for super admins (**FLAG for owner**: privacy; the design shows it to moderators) —
  the Activity log with full emails is super admin only — if wrong, moderators miss a convenience; widening it needs
  masked emails in the logs route.
- **R16** The new Overview parts are lazy chunks — the main bundle is about 473 kB of the 500 kB limit — if wrong, a
  short skeleton flash on the Overview.
- **R17** Alerts and the summary carry counts, job names and provider names, never a person's name, email or money
  (**FLAG for owner**: privacy; the design's summary names "one has a reused transaction number" and person-level
  detail) — Telegram is a third party — if wrong, the owner opens the panel for the names.
- **R18** "Downloads" = actions ending in `_exported` — later rounds' exports join without a code change — if wrong, an
  export named otherwise shows under Changes.
- **R19** A 20-second SMTP timeout — today a hung mail server ties up a worker thread forever — if wrong, a very slow but
  working server could time out; the code is re-sent by the person.
- **R20** No unencrypted SMTP option; bad values fall back with a panel warning — passwords never go in clear, and a typo
  doesn't stop sign-in emails — if wrong, a server needing plain SMTP on port 25 can't be used (Z.com blocks 25
  anyway).
- **R21** No alerts for forced updates or push failures — the data isn't recorded — if wrong, those problems are seen
  only in the app.
- **R22** The daily summary's "Money in" is off by default (**FLAG for owner**: money and privacy, revenue through
  Telegram) — if wrong, the owner ticks one box.
- **R23** One Telegram chat from server settings, no per-admin Telegram — secrets only in server settings — if wrong, a
  second admin who wants Telegram joins the same group chat.
- **R24** Only super admins can receive alert email, and all Round C routes except Needs attention are super admin only
  — they are the design's Owner pages — if wrong, an admin who should see health asks a super admin.
- **R25** No "Opened people" tab (**FLAG for owner**: logging who opened a person's page was left out by an earlier
  owner decision, `docs/superpowers/specs/2026-11-29-admin-accounts-design.md` line 54; HANDOFF lists "Who opened this page"
  as against it) — if wrong, building it is one log call in the user detail route plus one tab.
- **R26** The test email goes only to the caller's own admin address, once a minute — the button can't mail anyone else
  — if wrong, nothing.
- **R27** Job records kept 14 days, resolved alerts 90 days, the last 50 restarts — enough for "24 h" figures and recent
  history at about 3 000 rows a day — if wrong, older history is gone; nothing reads it.

## Left to the builder

Exact component split in `admin/src`, copy within the design's words and the rulings above, query shapes, index
names, the order of fields in JSON answers.
