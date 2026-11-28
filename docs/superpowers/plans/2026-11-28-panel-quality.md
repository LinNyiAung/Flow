# Admin Panel Mistake-Proofing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The whole admin panel confirms in-page, names what each action affects, never fails silently, summarises a
Plans save, shows a Broadcast's reach and preview, and pages its long lists, with no browser pop-ups left.

**Architecture:** One shared UI module (`admin/src/ui.jsx`) holds the in-page confirm and a notice stack, offered to
every tab through two hooks (`useConfirm`, `useNotify`) from providers mounted once in the Dashboard. The tabs that
still live inside `App.jsx` and have pop-ups move to their own files as they are converted. No server changes.

**Tech Stack:** React 18 + Vite + Tailwind (admin/src), lucide-react icons, react-dom portals.

**Spec:** `docs/superpowers/specs/2026-11-28-panel-quality-design.md` (binding).

## Global Constraints

- No browser pop-ups: when the plan is done, `git grep -n -E "window\.confirm|\balert\(|[^.a-zA-Z]confirm\(" -- admin/src`
  finds nothing (the new `confirm` from `useConfirm` is called as `confirm({...})` on a hook value and is allowed;
  name the hook result `askConfirm` to keep the search clean).
- Every confirm names what it affects (the person by name and email, the admin by email, the version by number, the
  audience by name and count) and says what happens. Destructive actions (delete, downgrade, deactivate) use the red
  `tone: 'danger'`; others `tone: 'warning'`.
- Results: success and info notices fade after 5 seconds; error notices stay until closed. At most 4 notices show;
  the oldest goes first.
- Form checks show under the form and keep the submit button disabled while the form can't be sent; they are never
  notices.
- The panel's text is English (as now). No server, migration or app changes.
- Admin checks: `Set-Location C:\projects\Flow\admin; npm run lint; npm run build` — lint baseline is exactly 1
  pre-existing error in App.jsx (`'error' is defined but never used`, in `openUser`'s catch); any task that moves
  that code may fix it, and the baseline then becomes 0.
- Commits: before each commit `git checkout -- frontend/linux frontend/macos frontend/windows` (if the classifier
  denies it, confirm `git status` shows no frontend changes); message written to a file and committed with
  `git commit -F`; messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never read `.env`
  files.

## Review Focus

1. **A double click on a confirm's button** runs the action twice: the confirm button and Cancel are disabled while
   the action runs (Task 1).
2. **Closing a confirm with Escape or the backdrop while the action runs** leaves the action half-reported: while
   busy, the dialog can't be closed; when idle, Escape and the backdrop cancel without running (Task 1).
3. **An action that throws** inside a confirm leaves the dialog stuck busy: the dialog closes and an error notice
   shows the server's message (Task 1).
4. **Broadcast counts that fail to load** block sending: the confirm says "Couldn't load how many people this
   reaches" and still allows sending (Task 4).
5. **Plans prices typed as text** ("5000" vs 5000) show as false changes: the summary compares in draft form
   (Task 6).

---

### Task 1: Shared confirm and notices

**Files:**
- Create: `admin/src/ui.jsx`
- Modify: `admin/src/App.jsx` (remove the local `ConfirmDialog`, mount the providers in `Dashboard`, stop passing
  `ConfirmDialog` as a prop), and every tab that receives it as a prop today: `Announcements.jsx`, `AppControl.jsx`,
  `TextRow.jsx` / `Texts.jsx`, `Tunables.jsx`, `UpgradeRequests.jsx`, `UserActions.jsx`

**Interfaces:**
- Produces (all exported from `admin/src/ui.jsx`):
  - `ConfirmDialog({ title, message, confirmLabel = 'Confirm', tone = 'danger', busy = false, onConfirm, onCancel })`
    — same props and look as today's App.jsx version, always rendered through `createPortal(…, document.body)` above
    any modal (z-index above the user window), Escape and backdrop call `onCancel` only when not busy.
  - `ConfirmProvider({ children })` and `useConfirm() -> askConfirm(options) => Promise<boolean>` where `options` is
    `{ title, message, confirmLabel, tone, run? }`. With `run` (an async function), the dialog stays open and busy
    while `run` runs, closes when it settles, resolves `true` on success; if `run` throws, the dialog closes, an
    error notice shows `errorMessage(err)`, and it resolves `false`. Without `run`, it resolves `true`/`false` on
    Confirm/Cancel.
  - `NoticeProvider({ children })` and `useNotify() -> notify(kind: 'success' | 'info' | 'error', text: string)`;
    notices render as a stack fixed at the bottom-right (on phones, bottom, full width minus 16px), with the
    Global Constraints timing and limit, each with a close button; `role="status"` for success/info, `role="alert"`
    for errors.
- Tabs that receive `ConfirmDialog` as a prop import it from `./ui` instead; behaviour unchanged.
  `UpgradeRequests.jsx` and `UserActions.jsx` keep their own inline notices in this task (Tasks 7 and 5 move them).

- [ ] **Step 1: Implement `ui.jsx`**, move `ConfirmDialog` out of App.jsx, mount `NoticeProvider` and
  `ConfirmProvider` around the Dashboard's content, switch the prop users to imports.
- [ ] **Step 2: Verify**: lint at baseline, build passes; `git grep -n "ConfirmDialog={" -- admin/src` finds nothing.
- [ ] **Step 3: Commit** — `refactor(admin): shared in-page confirm and notices`.

### Task 2: App versions in its own file, no pop-ups

**Files:**
- Create: `admin/src/AppVersions.jsx` (today's `AppVersionManagement` and `compareVersions`, App.jsx ~397-1040)
- Modify: `admin/src/App.jsx` (mount it)

**Interfaces:**
- Consumes: Task 1's `useConfirm`, `useNotify`.
- Its own existing confirm state (`setConfirm({…, run})`, `runConfirmed`) is replaced by `askConfirm`.
- The `alert`s become: required-field checks ("Version and Download URL are required.") under the form with the save
  button disabled; failures (`Failed to save app version`, `Action failed`, toggling active/force, load more) as
  error notices; successes as success notices naming the version ("Version 1.4.2 saved.").
- Confirms name the version number and platform and say what happens (e.g. "Force-update every Android user to
  1.4.2? They can't use the app until they update.").

- [ ] **Step 1: Implement**; **Step 2:** lint at baseline, build passes, the grep of Global Constraints finds nothing
  in `AppVersions.jsx`; **Step 3: Commit** — `refactor(admin): app versions in their own file, in-page confirms`.

### Task 3: Admins and the admin's own settings in their own files

**Files:**
- Create: `admin/src/Admins.jsx` (the Admins tab: list, create, delete; App.jsx ~1615-1680 and the handlers
  ~1200-1216), `admin/src/ProfileSettings.jsx` (App.jsx ~295-396)
- Modify: `admin/src/App.jsx` (mount them; the admins list moves out of the Dashboard's data loader into
  `Admins.jsx`, which loads it itself with an error panel and Retry like the other tabs)

**Interfaces:**
- Consumes: Task 1's hooks.
- Create admin: the checks ("Please fill in all fields", "Password must be at least 8 characters") under the form with
  Create disabled until valid; success → notice "Admin <email> created."; failure → error notice.
- Delete admin: red confirm "Delete admin <email>? They can no longer sign in to the panel." → notice
  "Admin <email> deleted.".
- Profile: email change keeps today's behaviour (sign out after) but the message is a notice shown on the sign-in
  page (the login page's existing `notice` prop); name change → success notice; password change: "New passwords
  don't match" under the form with the button disabled; success → notice.

- [ ] **Step 1: Implement**; **Step 2:** lint, build, grep clean in both files; **Step 3: Commit** —
  `refactor(admin): admins and profile settings in their own files, in-page confirms`.

### Task 4: Broadcast with reach and preview

**Files:**
- Create: `admin/src/Broadcast.jsx` (the Broadcast tab, App.jsx ~1688-~1770, its handler ~1218-1235,
  `BROADCAST_TARGETS`, `EMPTY_BROADCAST_FORM`)
- Modify: `admin/src/App.jsx` (mount it; the broadcast stats move out of the Dashboard's data loader into
  `Broadcast.jsx`, with an error panel and Retry)

**Interfaces:**
- Consumes: Task 1's hooks; `GET /api/admin/broadcast-stats` (keys `total_users`, `free_users`, `plus_users`,
  `pro_users`, `paid_users` and push keys `users_with_push_enabled`, `free_with_push`, `plus_with_push`,
  `pro_with_push`, `paid_with_push`).
- Each target maps to its count key and push key (all → total_users / users_with_push_enabled, free → free_users /
  free_with_push, plus, pro, paid likewise).
- Send: title and message required (under the form, Send disabled). The confirm re-fetches the stats when it opens
  and says "Send to <N> <audience sentence>? <P> of them have a device for a push; everyone sees it in the app." If
  the re-fetch fails: "Couldn't load how many people this reaches." and sending is still allowed. The confirm shows a
  preview: a phone-notification card with the app name "Toe Pwar", the title (bold, one line, ellipsis) and the
  message (up to 3 lines).
- Result → success notice "Sent to <total_users> people: <notifications_sent> in-app notices, <fcm_sent> pushes
  (<fcm_failed> failed)."; failure → error notice.

- [ ] **Step 1: Implement**; **Step 2:** lint, build, grep clean in the file; **Step 3: Commit** —
  `feat(admin): broadcast confirm shows its reach and a preview`.

### Task 5: The user window in its own file; Users list without pop-ups

**Files:**
- Create: `admin/src/UserDetail.jsx` (the selected-user window App.jsx ~1777-~1900, `UserUsagePanel` ~111-222, the
  plan handlers ~1237-1300, `PLAN_DURATIONS`)
- Modify: `admin/src/App.jsx` (mount it; the Users list stays), `admin/src/UserActions.jsx` (its inline notice →
  `notify`)

**Interfaces:**
- Consumes: Task 1's hooks.
- Plan controls: "Subscription updated!" → success notice "<name>: Plus until 27 Dec 2026."; the custom-date checks
  ("Please select an expiry date", "Invalid date", "Expiry date must be in the future") under the date input with the
  button disabled; "Downgrade to Free?" → red confirm "Move <name> (<email>) to Free now? Their paid features stop
  at once."
- Delete user: red confirm "Delete <name> (<email>)? Their books, entries and chats are deleted. This can't be
  undone." → success notice "<email> deleted." and the window closes.
- Users list "Load more" failure and opening a person that fails → error notices.
- `UserActions.jsx`: its inline notice and the scroll-into-view code are replaced by `notify` (the notice stack is
  always visible); its confirms may stay on the prop-free `ConfirmDialog` or move to `askConfirm`.

- [ ] **Step 1: Implement**; **Step 2:** lint, build, grep clean in `UserDetail.jsx`, `UserActions.jsx` and App.jsx's
  Users section; **Step 3: Commit** — `refactor(admin): the user window in its own file, in-page confirms`.

### Task 6: Plans save with a summary

**Files:**
- Modify: `admin/src/PlansSettings.jsx`

**Interfaces:**
- Consumes: Task 1's `useConfirm`, `useNotify`.
- Produces: `planChanges(before: Draft, after: Draft, features: string[]) -> Array<{ group: string, label: string,
  from: string, to: string }>` in `PlansSettings.jsx`, comparing `toDraft(saved)` with `draft` field by field: per
  plan (Free, Plus, Pro) each feature limit, the monthly AI cost cap, each price; then contact text per language and
  the owner details. Values are shown as the panel shows them (a limit's "Unlimited" / "Locked" / "5 a week").
- Save opens a warning confirm "Save these changes?" listing the changes grouped (`group` heading, `label: from →
  to`), with "The app picks up the change within about a minute." No changes → Save stays disabled (as now via
  `dirty`). The existing inline success message becomes a success notice; the inline error list stays (it lists the
  server's per-field problems).

- [ ] **Step 1: Implement**; **Step 2:** lint, build; **Step 3: Commit** — `feat(admin): plans save shows what will change`.

### Task 7: No silent failures; Feedback and Upgrade Requests without pop-ups

**Files:**
- Modify: `admin/src/FeedbackManagement.jsx`, `admin/src/UpgradeRequests.jsx`, `admin/src/AdminLogs.jsx`,
  `admin/src/App.jsx` (the badge comment only)

**Interfaces:**
- Consumes: Task 1's hooks.
- Feedback: its 4 pop-ups → confirms naming the feedback's sender and first words, and notices; the stats load
  (swallowed today) shows "Couldn't load the totals." with Retry where the totals would be.
- Upgrade Requests: its pop-ups (`handle` for Done and Dismiss) → confirms naming the person and plan ("Dismiss
  <name>'s request for Plus? They are told it was declined."); its inline notice → `notify`; the list's load error
  gets a Retry.
- Logs: the filters load error (console only today) shows "Couldn't load the filter choices." with Retry above the
  filters.
- The pending badge: unchanged (a failure keeps the last count); its comment says so.

- [ ] **Step 1: Implement**; **Step 2:** lint, build; the grep of Global Constraints over all of `admin/src` now finds
  nothing; **Step 3: Commit** — `fix(admin): no silent load failures; feedback and upgrade requests confirm in-page`.

### Task 8: "Load more" for AI usage and Upgrade Requests

**Files:**
- Modify: `admin/src/AIUsageStats.jsx`, `admin/src/UpgradeRequests.jsx`

**Interfaces:**
- AI usage people (`GET /api/admin/ai-usage/users` with `skip`, `limit`): page size 50; "Load more" shows when the
  last page was full; an empty page shows "No more."; changing the sort or the date range restarts from page one;
  the summary and budget panels don't reload on "Load more"; a "Load more" failure → error notice, the loaded rows
  stay.
- Upgrade Requests (`GET /api/admin/upgrade-requests` with `skip`, `limit`, `status`): page size 50, same rules;
  changing the status filter restarts; after Grant, Done or Dismiss the row is removed from the Pending list (or
  updated in place in other lists) without refetching; the Refresh button reloads from page one.

- [ ] **Step 1: Implement**; **Step 2:** lint, build; **Step 3: Commit** — `feat(admin): load more for AI usage and upgrade requests`.

After Task 8 the controller checks every converted confirm, notice and form check in a browser against the local
stub with throwaway admins and people, including a Broadcast sent to the local test database, a forced load failure
showing Retry, and "Load more" on both lists, then runs `npm run lint` and `npm run build` once more.
