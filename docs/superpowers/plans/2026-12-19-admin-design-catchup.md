# Admin design catch-up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every existing admin page match its Claude Design screen wherever the panel already has the data. Only look, layout and wording change; no server change and no change to what admins can do.

**Architecture:** Admin-only changes in `admin/src`, using the Step 1 kit (`admin/src/kit`) and tokens (`admin/src/index.css`, `tailwind.config.js`). The work goes page by page. Each page's to-do list is the **C items** in the gap reports.

**Tech Stack:** React 19, Vite 7, Tailwind 3, lucide-react, Vitest.

**Spec:** this file's "Spec" section below, plus the gap reports in
`docs/superpowers/specs/2026-12-19-admin-design-catchup-gaps/`:
- `overview-users.md`
- `people-messaging.md`
- `app-ai-owner.md`

Design screens: `docs/admin-redesign/screens/`. `HANDOFF.md` explains them.

## Spec

**Why:** after Step 1 the owner noticed the Overview and Users pages "don't exactly look like the design yet". A page-by-page comparison found about 190 differences, all fixable with data the panel already has (the reports' **C items**). The owner wants the panel to match the design. Differences that need server data (**A**) or new features (**B**) belong to Step 2 Rounds A-E and are **out of scope**.

**Rulings** (by the controller; the owner opted out of design questions):
1. **Truth over the design's words.** Where the design describes behaviour the server doesn't have, keep today's true wording:
   - Suspend does **not** sign the person out.
   - Delete is permanent (the 30-day restore comes in Round B).
   - Any other such case the reports flag is handled the same way.
2. **Never remove an existing feature** to match a design that omits it. Examples:
   - The Facebook and Messenger contact fields on Plans stay.
   - Restyle the kept feature to sit naturally in the design's layout.
3. **App control switches follow the design: on = the feature runs.** This reverses Step 1's "on = paused".
   - The switch shows the opposite of the server's `paused` flag.
   - Its label and confirmation words must say what happens ("Turn off AI chat for everyone?").
   - The maintenance switch stays "on = maintenance on", as the design shows.
4. **Moderator note bar:** every page shows the design's blue bar ("You can view everything here but not change it…", exact words from any `Mod*.dc.html`) for moderators, under the page header. It is built once in the shell or kit and is not repeated per page.
5. **Placeholders for missing data:** a design element whose data is **A** is left out entirely. Never show made-up numbers, empty cards or "coming soon" text.
   - Exception: a card that mixes A data with available data is built with the available rows only (for example Overview "In the app" shows Transactions and Goals).
6. **Overview range control:** the Today / 7 days / 30 days control changes the KPI and chart window only where the data exists. The Trends endpoint supports 30/90 days today.
   - Build the control with the ranges the server supports: **7 days / 30 days / 90 days**. Map 7 days onto the 30-day data, showing the last 7 bars.
   - Leave out "Today" unless the stats already give today's figure. This deviates from the design.
7. **Money rate history** uses the existing `GET /api/admin/money/rates`. The "Set by" column is left out (A).

## Global Constraints

- **Files:** admin only (`admin/`). Do not touch `backend/`, `frontend/`, `e2e/`. No new npm dependencies.
- **Styling:**
  - Colours only through existing tokens or classes; no hex values in JSX.
  - The design's chart colours already exist as tokens from Step 1 (check `tailwind.config.js` and `index.css`). If one is missing, add it to both the light and dark token sets, never inline.
- **Every changed page must work in:**
  - light, dark, and "match device";
  - phone width 390 px;
  - moderator view, where write controls are hidden or disabled exactly as today.
- **Keyboard and screen readers:**
  - Keep focus outlines and aria labels.
  - Icon-only buttons need `aria-label` (e.g. `Open <name>`).
- **Dates:**
  - Shown in Yangon time with the existing helpers (`yangonTime` module).
  - New shared formats ("Today", "Yesterday", "16 Dec", "3 Mar 2026") go in one helper with vitest tests.
  - Never call `toLocaleString` ad hoc.
- **Encoding:**
  - Source files stay UTF-8. Never rewrite a source file with PowerShell `Get-Content`/`Set-Content`/`Out-File`; use the Edit/Write tools.
  - Before committing, grep the changed files for `â€`, `Â`, `Ã`. There must be no matches.
- **Checks per task:** run these in `admin/`, all with exit 0:
  - `npm run lint`
  - `npx vitest run`
  - `npm run build`
- **Commits:** each commit message ends with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Write the message with the Write tool to a file in your own temp folder, then use `git commit -F`.
  - Never stage `.claude/`, `admin/dist/`, `progress.md`, or `docs/category-list-proposal.md`.
- **Shell:** PowerShell. Never open `.env` files.
- **Local preview:** an admin dev server may be started only by the controller. Implementers verify with lint/test/build. The controller checks each page in the browser.

## Review Focus

1. **Moderator view.** A restyle that moves buttons must not show a write control to a moderator that was hidden before.
2. **Phone width (390 px).** New card rows and 2/3 + 1/3 grids must stack, with no sideways scrolling.
3. **Dark mode.** New bars, legends and badges use tokens, so they stay readable on dark surfaces.
4. **Empty and zero data.** With no data (fresh local database), the following must not break or show `NaN` / `Infinity` / `undefined`:
   - Plan mix with 0 people;
   - the chart with all zeros;
   - "Showing 0 of 0";
   - "Last 12 months" with no months.
5. **Kept behaviour.** Search-as-you-type must not send a request on every key. Debounce at 300 ms, and keep the "keeps its place" scroll fix in `App.jsx`. Live filters must not break the users list's loading or scroll restore.

---

### Task 1: Shell and shared pieces

**Files:** `admin/src/App.jsx` (shell, header, moderator bar), the sidebar, phone top bar and phone menu components, the Ctrl K search component, the sign-in, forgot-password and session-check screens, `admin/src/kit/*`, a new or extended date helper with its test.

**To do:**
- C items in `people-messaging.md` §5 (Sign-in), §6 (Sidebar / phone top bar / phone menu) and §7 (Ctrl K).
- The **cross-page** section of `app-ai-owner.md`:
  - card title style;
  - page description wording pattern;
  - date formats;
  - the header Reload icon on Money, Admins and Activity log;
  - unit suffixes inside inputs.

  Build each as a shared kit piece or helper that later tasks reuse. Apply it to the pages owned by later tasks only where the change is shell-level.
- **Ruling 4:** the moderator note bar.
- The date helper: `fmtRelativeDay(date)` gives "Today" / "Yesterday" / "16 Dec" (this year) / "16 Dec 2025" (other years). `fmtDay(date)` gives "3 Mar 2026". Both work in Yangon time. Vitest cases:
  - Today and Yesterday across Yangon midnight;
  - same year;
  - other year;
  - null gives "—".

- [ ] Write the failing vitest for the date helper; run `npx vitest run`, expect FAIL.
- [ ] Implement the helper; tests pass.
- [ ] Implement the remaining items.
- [ ] lint, test and build; grep for mojibake; commit `style(admin): shell, sign-in, search and shared pieces match the design`.

### Task 2: Overview

**Files:** `admin/src/Overview.jsx`, `admin/src/Trends.jsx` (and any chart component they use).

**To do:**
- All C items in `overview-users.md` → Overview.
- Rulings 5 and 6.
- Reuse Task 1's kit pieces.
- Plan mix percentages must handle a total of 0 (show 0%, empty bar).
- [ ] Implement; lint, test and build; mojibake grep; commit `style(admin): Overview matches the design`.

### Task 3: Users list and the person's page

**Files:** `admin/src/UsersList.jsx`, `admin/src/UserDetail.jsx` and its parts.

**To do:**
- C items in `overview-users.md` → Users.
- C items in `people-messaging.md` §1 (User detail).
- Search-as-you-type with a 300 ms debounce, replacing the Search button. The scroll-restore code in `App.jsx` (`scrollBack`, `showUser`) must keep working.
- "Showing N of T people" uses `stats.total_users` only when no filter is applied. Otherwise it says "Showing N people".
- Ruling 1 for the Suspend and Delete wording.
- [ ] Implement; lint, test and build; mojibake grep; commit `style(admin): Users and the person's page match the design`.

### Task 4: Upgrade requests, Feedback, Broadcast

**Files:** the components for those three pages, found from `App.jsx`.

**To do:** the C items in `people-messaging.md` §2, §3 and §4.

- [ ] Implement; lint, test and build; mojibake grep; commit `style(admin): Upgrade requests, Feedback and Broadcast match the design`.

### Task 5: App control, App versions, Plans, Texts

**Files:** `AppControl.jsx`, `AppControlParts.jsx`, `Announcements.jsx`, `AppVersions.jsx`, `PlansSettings.jsx`, `Texts.jsx`, `TextRow.jsx`.

**To do:**
- C items in `app-ai-owner.md` §1–4.
- Ruling 3 (switch polarity). Every confirmation must still send the same server value as before for the same real outcome. Add a vitest for the pure mapping helper (`switchOn = !paused`).
- Ruling 2 (keep the Facebook and Messenger fields).
- [ ] Implement; lint, test and build; mojibake grep; commit `style(admin): App control, App versions, Plans and Texts match the design`.

### Task 6: Categories, Numbers & times, Ko Toe Pwar, AI providers, AI usage

**Files:** `Categories.jsx`, `Tunables.jsx`, `TunableField.jsx`, `KoToePwar.jsx`, `AISettings.jsx`, `AIUsageStats.jsx`.

**To do:** the C items in `app-ai-owner.md` §5–9.

- [ ] Implement; lint, test and build; mojibake grep; commit `style(admin): Categories, Numbers & times, Ko Toe Pwar and AI pages match the design`.

### Task 7: Money, Admins, Activity log, Settings

**Files:** `Money.jsx`, `MoneyBills.jsx`, `MoneyPayments.jsx`, `Admins.jsx`, `AdminLogs.jsx`, `ProfileSettings.jsx`, and `api.js` (one new call for the rates list, if missing).

**To do:**
- C items in `app-ai-owner.md` §10–13.
- Ruling 7 (rate history from `GET /api/admin/money/rates`; "Set by" left out).
- "Last 12 months" is summed from the `months` array the page already has, and handles an empty array.
- [ ] Implement; lint, test and build; mojibake grep; commit `style(admin): Money, Admins, Activity log and Settings match the design`.
