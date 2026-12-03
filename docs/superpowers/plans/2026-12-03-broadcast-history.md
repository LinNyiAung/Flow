# Broadcast History and Scheduling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep every admin broadcast in a `broadcasts` table, let admins schedule and cancel one, have the server send due ones by itself, and show upcoming and past broadcasts on the Broadcast page.

**Architecture:**
- **Data:** a new `broadcasts` table (Alembic migration) and a `sql/broadcasts.py` data layer.
- **Sending:** `broadcast_service.py` holds the delivery code, moved out of the send-now route, and the per-minute job.
- **Routes:**
  - `broadcast_routes.py` adds schedule, cancel and history under `/api/admin/broadcasts`;
  - the existing send-now route in `admin_routes.py` now writes a row around the shared delivery.
- **Admin panel:** `Broadcast.jsx` gains "Send later"; a new `BroadcastHistory.jsx` lists scheduled and past broadcasts.

**Tech Stack:** FastAPI, SQLAlchemy Core (asyncpg), Alembic, APScheduler, React 19 + Vite + Tailwind (admin panel), and e2e scripts against the stubbed server (`e2e/`).

**Spec:** `docs/superpowers/specs/2026-12-03-broadcast-history-design.md`

## Global Constraints

- **Lengths:** title at most 100 characters, message at most 500, both counted after trimming; blank is refused. The server checks both endpoints.
- **Allowed values:**
  - `target`: `all`, `free`, `plus`, `pro`, `paid`;
  - `notification_type`: `system_broadcast`, `admin_announcement`;
  - `status`: `scheduled`, `sending`, `sent`, `cancelled`, `missed`, `failed`.
- **`send_at`:** at least 1 minute from now and at most 90 days ahead, and it must carry a time zone offset. Otherwise 422, with the detail `Pick a time at least a minute from now`, `Pick a time up to 90 days ahead` or `send_at needs a time zone offset`.
- **Missed:** a scheduled row more than **6 hours** past `send_at` is never sent. It becomes `missed` with the error `The server was not running at the time; not sent over 6 hours late`.
- **Stuck:** a `sending` row whose `started_at` is over **15 minutes** old becomes `failed` with the error `Sending was interrupted (the server restarted); some people may have got it`. It is never re-sent.
- **Empty audience** when a scheduled broadcast is due: the row becomes `failed` with the error `Nobody matched the audience when it was due`.
- **Cancelling** a row that isn't scheduled gives 409 with `This broadcast has already gone out or been cancelled`. An unknown id gives 404 with `Broadcast not found`.
- **Roles:** reading the history needs moderator or above (`require_moderator_or_above`). Send, schedule and cancel need admin or super admin (`require_admin_or_super`).
- **Send-now endpoint:**
  - `POST /api/admin/broadcast-notification` keeps its request and response, plus `broadcast_id` in the response;
  - if nobody matches, it still returns 400 `No users found matching the criteria` and writes **no** row;
  - its admin action log line is unchanged.
- **Times:** the panel shows all times in Asia/Yangon.
- **Migration:** it revises `f1c3d5e7a9b2` and must not import backend modules.
- **Cleanup:** every e2e throwaway row uses the prefix `bc-`.

## Review Focus

1. **Overlapping runs.** Two job runs, or a restart in the middle of one, must still send each scheduled broadcast exactly once. Task 3 tests two runs at once, and a run after a stuck send.
2. **A deleted creator.** If the admin who scheduled it was deleted before it was due, it is still sent, and the log line still names their email. Task 3 has the test.
3. **A browser outside Yangon.** The admin's browser may not be on Yangon time. The confirm and the lists show Yangon time, so a mismatch is visible before scheduling. This is a browser check in Task 4.
4. **Double-clicking "Schedule".** It must create one row, not two. The confirm's run disables its button while it works. Browser check in Task 4.
5. **Long text on a phone.** A 100-character title or 500-character message must wrap in the history at 390 px, not overflow. Browser check in Task 4.

---

### Task 1: The `broadcasts` table, the shared delivery, and send-now writing a row

**Files:**
- Create: `backend/alembic/versions/20261203_a6c2e8f4b1d9_broadcasts.py` (revision `a6c2e8f4b1d9`, down_revision `f1c3d5e7a9b2`)
- Modify: `backend/sql/tables.py` (add the `broadcasts` table next to `announcements`)
- Create: `backend/sql/broadcasts.py`
- Create: `backend/broadcast_service.py`
- Modify: `backend/admin_models.py:159-179` (the length checks; `broadcast_id` in the response)
- Modify: `backend/admin_routes.py:1126-1240` (the send-now route uses the service and writes the row)
- Create: `e2e/test_broadcasts.py`
- Modify: `e2e/run_backend_suite.py` (add `test_broadcasts` to `SUITES`, at the end, and to `PRINT_ONLY`)

**Interfaces:**
- Produces, in `sql/broadcasts.py` (rows are plain dicts keyed by column name, `id` included; every function joins an open `transaction()`):
  - `insert(row: dict) -> dict`: makes `id` (uuid4) when missing and returns the inserted row.
  - `get(broadcast_id: str) -> dict | None`
  - `mark_sent(broadcast_id: str, counts: dict, now: datetime) -> dict | None`: sets status `sent`, `sent_at=now`, and `total_users`, `notifications_sent`, `fcm_sent` and `fcm_failed` from `counts`.
  - `mark_failed(broadcast_id: str, error: str, now: datetime) -> dict | None`: sets status `failed`, `error`, and `sent_at=now`.
- Produces, in `broadcast_service.py`:
  - constants `MAX_TITLE = 100`, `MAX_MESSAGE = 500`;
  - `async def deliver(title: str, message: str, notification_type: str, target: str, now: datetime) -> dict`, which returns `{"total_users", "notifications_sent", "fcm_sent", "fcm_failed"}` (ints). When nobody matches, it returns `total_users: 0` with the others 0 and sends nothing.
- Produces, in `e2e/test_broadcasts.py`:
  - the helpers `check`, `_backend_async`, `_admin(c, role)` and `_person(c, made, label)`, copied in shape from `e2e/test_money.py`;
  - `SECTIONS`, which later tasks extend;
  - `section_clean`, always the last section.

- [ ] **Step 1: Write the failing e2e sections**

`e2e/test_broadcasts.py`, with these sections:

- `send_now`: an admin sends `{"title": "bc-" + uuid, "message": "hello", "target_users": "all"}`.
  - The response has `broadcast_id`.
  - `SELECT * FROM broadcasts WHERE id = broadcast_id` gives `status == "sent"`, `target == "all"`, `created_by_email ==` the admin's email, a non-null `sent_at`, and `total_users`, `notifications_sent`, `fcm_sent` and `fcm_failed` equal to the response's.
  - The count of `notifications` rows with that title equals `notifications_sent`.
  - A suspended `_person` gets no notice: set `users.suspended_at` the way `test_user_admin.py` does.
- `checks`, each giving 422 on `POST /api/admin/broadcast-notification`:
  - a title of `"  "`;
  - a title of 101 characters;
  - a message of 501 characters;
  - `target_users: "everyone"`.

  A title of exactly 100 characters with spaces around it gives 200.

**Empty audience, in-process:** monkeypatch `sql.users.count_users` to return 0, then call `admin_routes.broadcast_notification(BroadcastNotificationRequest(title="bc-…", message="m"), current_admin=<a dict with _id and email>)` through `_backend_async`. It raises `HTTPException` with status 400 and detail `No users found matching the criteria`, and there's no `broadcasts` row with that title.
- `roles`: a moderator's send-now gives 403.
- `clean`: delete the `bc-` notices, broadcasts, users and admins, and check none are left.

Add `test_broadcasts` to `SUITES` (last) and to `PRINT_ONLY` in `e2e/run_backend_suite.py`.

- [ ] **Step 2: Run it and see it fail**

Run (with the stub up, from `e2e/`): `python test_broadcasts.py send_now checks roles clean`
Expected: `[BUG]` lines. There's no `broadcast_id`, and the `broadcasts` table doesn't exist.

- [ ] **Step 3: The table and the migration**

- **Table:** `broadcasts` in `sql/tables.py`, with exactly the spec's columns:
  - timestamps use the file's `TS` type;
  - `send_at` is not null;
  - `created_at` defaults to `func.now()`;
  - the counts are `Integer`, nullable;
  - three CheckConstraints, named `notification_type`, `target` and `status`, with the Global Constraints' value lists;
  - `Index("ix_broadcasts_status_send_at", status, send_at)` and `Index("ix_broadcasts_created_at", created_at)`.
- **Migration:** creates the table and indexes as literal DDL through `op.create_table` and `op.create_index`; the downgrade drops them. Check the CHECK constraint names against how `tables.py`'s naming convention renders them, as the money migration does.

- [ ] **Step 4: The data layer and the delivery**

- `sql/broadcasts.py`: `insert`, `get`, `mark_sent`, `mark_failed`, as in Interfaces.
- `broadcast_service.deliver`: the body of today's `broadcast_notification` route, from the audience conditions through `delete_tokens`, moved over unchanged. It returns the counts instead of logging and answering. Keep the comments that explain the suspended filter, the 500-row batches and the try/excepts around devices.

- [ ] **Step 5: The send-now route around the delivery**

- **Model:** `BroadcastNotificationRequest._not_blank` now also raises `ValueError(f"must be at most {limit} characters")` when the trimmed text is longer than `MAX_TITLE` or `MAX_MESSAGE`. Use the constants from `broadcast_service`; if that creates an import cycle, define them in `admin_models` and import them from there in `broadcast_service`.
- **Response:** `BroadcastNotificationResponse` gains `broadcast_id: Optional[str] = None`.
- **Route order:**
  1. Count the audience with `users_db.count_users` and the same conditions. Move those conditions into a helper, `broadcast_service.audience_conditions(target) -> list`, so `deliver` and the route share them. If the count is 0, raise the existing 400 with no row written.
  2. `insert` a row: status `sending`, `send_at = started_at = now`, `created_by_id` and `created_by_email` from `current_admin`.
  3. `deliver`.
  4. `mark_sent`.
  5. Write the unchanged log line.
  6. Return the response with `broadcast_id`.

  If `deliver` raises, `mark_failed(id, type(e).__name__, now)` in its own try, then raise the existing 500. If `deliver` still finds 0 people (they changed after the count), `mark_failed` with the empty-audience error and return the 400.

- [ ] **Step 6: Migrate the test database and run the sections**

Run: `restart_stub.ps1 -Fresh`, then `python test_broadcasts.py send_now checks roles clean`, then `python test_api.py` and `python test_devices.py` (the existing broadcast checks).
Expected: all `[PASS]`, exit 0, no `[BUG]` in the two older suites.

- [ ] **Step 7: Commit**

```bash
git add backend/alembic/versions/20261203_a6c2e8f4b1d9_broadcasts.py backend/sql/tables.py backend/sql/broadcasts.py backend/broadcast_service.py backend/admin_models.py backend/admin_routes.py e2e/test_broadcasts.py e2e/run_backend_suite.py
git commit -m "feat(broadcast): keep every broadcast in a broadcasts table"
```

---

### Task 2: Schedule, cancel and history endpoints

**Files:**
- Create: `backend/broadcast_routes.py` (`router = APIRouter(prefix="/api/admin/broadcasts", tags=["admin", "broadcasts"])`)
- Modify: `backend/main.py` (import it and `app.include_router` it after `money_router`)
- Modify: `backend/sql/broadcasts.py`
- Modify: `e2e/test_broadcasts.py`

**Interfaces:**
- Consumes: Task 1's `insert`, `get`, `MAX_TITLE` and `MAX_MESSAGE`, and the request model `BroadcastNotificationRequest`.
- Produces, in `sql/broadcasts.py`:
  - `cancel(broadcast_id: str, admin_email: str, now: datetime) -> dict | None`: one `UPDATE … WHERE id = :id AND status = 'scheduled' RETURNING *`. It returns `None` when no row changed.
  - `list_scheduled() -> list[dict]`: status `scheduled`, ordered by `send_at` then `id`.
  - `list_done(skip: int, limit: int) -> list[dict]`: every status except `scheduled`, ordered by `send_at` descending, then `id` descending.
  - `count_done() -> int`
- Produces, the API:
  - `POST /api/admin/broadcasts`, with the body `ScheduleBroadcastRequest` (`BroadcastNotificationRequest` plus `send_at: datetime`). It returns the row as JSON (201).
  - `POST /api/admin/broadcasts/{broadcast_id}/cancel` returns the row.
  - `GET /api/admin/broadcasts?skip=0&limit=50` returns `{"scheduled": [row], "items": [row], "total": int}`. `limit` must be 1–200 and `skip` 0 or more (Query bounds).
  - Row JSON: every column, with datetimes as ISO strings with an offset, plus `id`. Write one `_row_out(row) -> dict` helper.

- [ ] **Step 1: Write the failing sections**

In `e2e/test_broadcasts.py`, with `ahead = datetime.now(UTC) + timedelta(days=2)`:

- `schedule`:
  - Posting with `send_at = ahead.isoformat()` gives 201. The row is `status == "scheduled"`, `send_at` equals `ahead` to the second, and the counts are null. No notice with that title exists.
  - The admin action log has a `broadcast_scheduled` row naming the title.
  - Cancelling gives 200 and `status == "cancelled"`, with `cancelled_by_email ==` the admin's email. The log has `broadcast_cancelled`.
  - Cancelling again gives 409 with the exact detail. Cancelling Task 1's sent row gives 409. Cancelling `uuid4()` gives 404.
- `checks` (extend), each giving 422 with the exact detail where the Global Constraints give one:
  - `send_at` 30 seconds ahead;
  - `send_at` in the past;
  - `send_at` 91 days ahead;
  - `send_at` without an offset (`"2026-12-31T09:00:00"`).

  `send_at` 89 days ahead gives 201; cancel it afterwards.
- `roles` (extend):
  - a moderator gets 200 on `GET /api/admin/broadcasts`, and 403 on schedule and on cancel;
  - an admin gets 201 on schedule.
- `history`:
  - Schedule two rows, at `+3 days` and `+2 days`. `scheduled` lists the `+2 days` one before the `+3 days` one.
  - `items` is ordered by `send_at` descending.
  - `total` equals `SELECT count(*) FROM broadcasts WHERE status <> 'scheduled'`.
  - `skip=1&limit=1` returns the second item of the `skip=0&limit=2` page.
  - `limit=0` and `limit=201` give 422.
  - Cancel the two afterwards.

- [ ] **Step 2: Run and see it fail**

Run: `python test_broadcasts.py schedule checks roles history clean`
Expected: `[BUG]`; the endpoints give 404 or 405.

- [ ] **Step 3: Implement the routes and the queries**

- **Schedule:**
  - Validate `send_at` after the model, in the route, against `now = datetime.now(UTC)`. Naive datetimes are refused by a field validator with the exact detail.
  - Insert status `scheduled` with the creator fields.
  - Log `broadcast_scheduled`: `Scheduled '<title>' to <target> users for <YYYY-MM-DD HH:MM> Yangon`. Format with `zoneinfo.ZoneInfo("Asia/Yangon")` or `tz_utils`' default zone.
  - Return 201.
- **Cancel:**
  - `cancel(...)`. When it returns `None`, use `get` to decide between 404 and 409.
  - Log `broadcast_cancelled`: `Cancelled scheduled broadcast '<title>'`.

- [ ] **Step 4: Run the sections, plus Task 1's**

Run: `python test_broadcasts.py`
Expected: all `[PASS]`, exit 0.

- [ ] **Step 5: Commit**

```bash
git add backend/broadcast_routes.py backend/main.py backend/sql/broadcasts.py e2e/test_broadcasts.py
git commit -m "feat(broadcast): schedule, cancel and list broadcasts"
```

---

### Task 3: The per-minute job that sends due broadcasts

**Files:**
- Modify: `backend/sql/broadcasts.py`
- Modify: `backend/broadcast_service.py`
- Modify: `backend/scheduler.py` (register the job)
- Modify: `e2e/test_broadcasts.py`

**Interfaces:**
- Consumes: `deliver`, `mark_sent` and `mark_failed` (Task 1), and `log_admin_action` from `admin_utils`.
- Produces, in `sql/broadcasts.py`:
  - `mark_missed(due_before: datetime, error: str, now: datetime) -> list[dict]`: scheduled rows with `send_at < due_before` become `missed`, with `error` and `sent_at = now`.
  - `fail_stuck(started_before: datetime, error: str, now: datetime) -> list[dict]`: `sending` rows with `started_at < started_before` become `failed`, with `error` and `sent_at = now`.
  - `claim_due(now: datetime) -> list[dict]`: `UPDATE broadcasts SET status = 'sending', started_at = :now WHERE id IN (SELECT id FROM broadcasts WHERE status = 'scheduled' AND send_at <= :now ORDER BY send_at FOR UPDATE SKIP LOCKED) RETURNING *`, ordered by `send_at` in Python.
- Produces, in `broadcast_service.py`:
  - constants `MISSED_AFTER = timedelta(hours=6)` and `STUCK_AFTER = timedelta(minutes=15)`, plus `MISSED_ERROR`, `STUCK_ERROR` and `EMPTY_ERROR`, holding the exact error strings from the Global Constraints;
  - `async def run_due_broadcasts(now: datetime | None = None) -> dict`, which returns `{"missed": int, "stuck": int, "sent": int, "failed": int}`.

- [ ] **Step 1: Write the failing `job` section**

In-process through `_backend_async`, with `import broadcast_service as bs`. Each case schedules a `bc-` row through the API at `ahead = now + 2 days`, unless it says otherwise:

1. **Due:** `bs.run_due_broadcasts(now=ahead + 1 min)` gives `sent >= 1`. The row is `sent` with counts, and the notice count for its title equals `notifications_sent`. A second run at the same `now` gives the same notice count and the row is still `sent`.
2. **Two at once:** another row; `asyncio.gather(bs.run_due_broadcasts(now=t), bs.run_due_broadcasts(now=t))` inside one `_backend_async` call. The notice count equals `notifications_sent`, which is not doubled, and the two results' `sent` add up to 1 for this row.
3. **Missed:** another row; `run_due_broadcasts(now=ahead + 7 h)` makes it `missed` with `error == MISSED_ERROR` and no notice.
4. **Stuck:**
   - Insert a row directly with `db.sql`: status `sending`, `started_at = now - 20 min`, `send_at = now - 20 min`.
   - After a run at `now`, it's `failed` with `error == STUCK_ERROR`.
   - A `sending` row started 5 minutes ago stays `sending`; mark it failed in cleanup.
5. **Empty audience:** another row; monkeypatch `bs.deliver` to return `{"total_users": 0, "notifications_sent": 0, "fcm_sent": 0, "fcm_failed": 0}`. The run makes it `failed` with `error == EMPTY_ERROR`.
6. **Raising delivery:** another row; monkeypatch `bs.deliver` to raise `RuntimeError`. The row becomes `failed` with `error == "RuntimeError"`. A second due row in the same run is still sent: unpatch for it, or patch by title.
7. **Not yet due:** a row at `ahead`, run at `ahead - 1 min`, stays `scheduled`.
8. **Cancelled:** a row cancelled through the API, run at `ahead + 1 min`, stays `cancelled` with no notice.
9. **Deleted creator** (Review Focus 2):
   - Schedule with a throwaway admin, then delete that admin's row.
   - Run: the broadcast is `sent`.
   - An `admin_logs` row with action `broadcast_notification` has `admin_email ==` that email and details that start `Sent scheduled '`.
10. **Registered:** in-process, patch `apscheduler.schedulers.asyncio.AsyncIOScheduler.start` to do nothing, then call `scheduler.start_scheduler()`. `[j.id for j in sched.get_jobs()]` (pending jobs are listed before a start) includes `"due_broadcasts"`, and that job's trigger fires every minute: `str(job.trigger)` contains `minute='*'`.

- [ ] **Step 2: Run and see it fail**

Run: `python test_broadcasts.py job clean`
Expected: `[BUG]` or an AttributeError, because `run_due_broadcasts` doesn't exist.

- [ ] **Step 3: Implement the job**

`run_due_broadcasts`:
1. `now = now or datetime.now(UTC)`.
2. `mark_missed(now - MISSED_AFTER, MISSED_ERROR, now)`.
3. `fail_stuck(now - STUCK_AFTER, STUCK_ERROR, now)`.
4. `claim_due(now)`.
5. For each claimed row:
   - run `deliver`;
   - if `total_users == 0`, `mark_failed(EMPTY_ERROR)`; otherwise `mark_sent`, then `log_admin_action(admin_id=row["created_by_id"], admin_email=row["created_by_email"], action="broadcast_notification", details=f"Sent scheduled '{title}' to {target} users ({n} notifications, {m} FCM sent)")`;
   - any exception: `logger.exception`, then `mark_failed(type(e).__name__)`, and carry on.

Wrap steps 2–4 in a try that logs and returns zeros, so a database outage never kills the scheduler.

Register it in `scheduler.py`, next to `custom_insight_sweeper`:

```python
scheduler.add_job(run_due_broadcasts, trigger=CronTrigger(minute="*", timezone=timezone.utc),
                  id="due_broadcasts", name="Send scheduled broadcasts that are due",
                  replace_existing=True, coalesce=True, misfire_grace_time=60, max_instances=1)
```

- [ ] **Step 4: Run the whole suite file and the neighbours**

Run: `python test_broadcasts.py`, then `python test_jobs.py`
Expected: all `[PASS]`, exit 0.

- [ ] **Step 5: Commit**

```bash
git add backend/sql/broadcasts.py backend/broadcast_service.py backend/scheduler.py e2e/test_broadcasts.py
git commit -m "feat(broadcast): send scheduled broadcasts when due, once"
```

---

### Task 4: The admin panel

**Files:**
- Modify: `admin/src/api.js` (three calls)
- Modify: `admin/src/Broadcast.jsx` (the "When" choice, the schedule confirm, rendering the history)
- Create: `admin/src/BroadcastHistory.jsx`
- Create: `admin/src/yangonTime.js`

**Interfaces:**
- Consumes: Task 2's API and row JSON.
- Produces, in `api.js`:
  - `getBroadcasts(token, skip, limit, signal)`
  - `scheduleBroadcast(token, body)`
  - `cancelBroadcast(token, id)`
- Produces, in `yangonTime.js`: `fmtYangonDateTime(iso) -> string`, e.g. `5 Dec 2026, 09:00`, using `Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Yangon', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })`.
- Produces, in `BroadcastHistory.jsx`: `<BroadcastHistory token writable refreshKey onChanged />`. It reloads when `refreshKey` changes and calls `onChanged()` after a cancel.

- [ ] **Step 1: The form**

- **When:** two buttons styled like the Target Users choice, "Send now" (the default) and "Send later". "Send later" shows `<input type="datetime-local">` using the `field` class from `appControlShared.js`. Convert with `localInputToIso` and `isoToLocalInput`.
- **Checks** (shown while the field holds a value, and on a send attempt):
  - empty: `Pick a date and time`;
  - under a minute ahead: `Pick a time at least a minute from now`;
  - over 90 days ahead: `Pick a time up to 90 days ahead`.
- **The button** reads `Schedule Broadcast` in "Send later" mode.
- **The confirm, when scheduling:**
  - title: `Schedule for <fmtYangonDateTime> (Yangon)?`;
  - body: `It goes to whoever is in <audience> then. Right now that's N people (M with a device for a push).`, then the preview;
  - `confirmLabel: 'Schedule'`;
  - `run`: `scheduleBroadcast`;
  - on success, notify `Scheduled for <time> (Yangon).`, then reset the form and bump the history's `refreshKey`.
- **Sending now** stays as it is, but also bumps `refreshKey`.
- **The amber note** reads `This will send notifications to …` for "Send now", and `When it's due, this goes to …` for "Send later".

- [ ] **Step 2: `BroadcastHistory.jsx`**

- **Load:** `getBroadcasts(token, 0, max(50, loaded))`, keeping what's loaded on a refresh, like `MoneyPayments.jsx`. "Load more (N left)" appends the next 50. Abort on unmount.
- **"Scheduled" card** (only when there are any). Per row:
  - the title;
  - the audience label (reuse the labels from Broadcast's `BROADCAST_TARGETS`: export it, or move it to a small shared module);
  - the type label;
  - `Sends <fmtYangonDateTime>`;
  - `by <email>`;
  - a red Cancel button, for writable admins only. It opens `askConfirm` with `tone: 'danger'`, `title: 'Cancel this broadcast?'`, a message naming the title and time, `confirmLabel: 'Cancel broadcast'`, `errorText: 'Could not cancel the broadcast'`. When the API gives 409, it shows the API detail and reloads.
- **"History" card.** Per row:
  - the title;
  - a status badge: Sent (emerald), Cancelled (slate), Missed (amber), Failed (red), Sending (blue);
  - the audience and the type;
  - the Yangon time: `sent_at` for sent ones, `send_at` otherwise;
  - `by <email>`;
  - for sent ones, `N people · N in-app · N pushes · N failed`;
  - the `error` text for failed and missed ones;
  - for cancelled ones, `Cancelled by <email>`.

  Clicking a row toggles the full message (`whitespace-pre-line break-words`). The empty state is `No broadcasts yet.`. A load error shows a Retry, as Broadcast's stats card does.
- **Layout:** long titles wrap (`break-words min-w-0`). No horizontal scroll at 390 px.

- [ ] **Step 3: Lint and build**

Run (in `admin/`): `npm run lint` then `npm run build`
Expected: 0 problems, and the build succeeds.

- [ ] **Step 4: Browser check against the stub**

Against the stub with the admin panel dev server:

1. Send now: the History shows it as Sent, with counts.
2. Schedule two days ahead: it appears under Scheduled with the right Yangon time.
3. Cancel it: it moves to History as Cancelled.
4. Double-click "Schedule" in the confirm: one row is created (Review Focus 4).
5. Change the browser time zone to `Asia/Bangkok` with the browser pane's emulation: the confirm still says the Yangon time, 30 minutes later than the typed local time (Review Focus 3).
6. Long text at 390 px: a 100-character title and a 500-character message wrap (Review Focus 5).
7. As a moderator: History and Scheduled show, with no form and no Cancel.

- [ ] **Step 5: Commit**

```bash
git add admin/src/api.js admin/src/Broadcast.jsx admin/src/BroadcastHistory.jsx admin/src/yangonTime.js
git commit -m "feat(admin): schedule broadcasts and see their history"
```
