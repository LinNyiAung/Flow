# Admin redesign Step 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every page of today's admin panel in the new design (light, dark, phone), with a grouped sidebar and Ctrl K search, and no change to what an admin can do.

**Architecture:** Named colour tokens as CSS variables (a light and a dark value each) feed Tailwind colour names; a small kit of shared components is built on them; the shell (sidebar, phone menu, search, sign-in) and then each page are rewritten on the kit. Pages keep their data loading, API calls and role checks; only markup and classes change, plus splitting the Overview and Users list out of `App.jsx`.

**Tech Stack:** React 19, Vite 7, Tailwind 3, lucide-react, `@fontsource` fonts, Vitest (new, for pure logic only).

**Spec:** `docs/superpowers/specs/2026-12-18-admin-redesign-step1-design.md` (read it; it has the goals, non-goals and my calls). Design: `docs/admin-redesign/HANDOFF.md` and `docs/admin-redesign/screens/`.

## Global Constraints

- Work in `admin/` only. Never change `backend/`, `frontend/`, `e2e/` or the design files.
- Every page keeps all of today's data, buttons, fields, filters, confirmations, notices, keyboard behaviour and role rules (`canWrite`, `isSuperAdmin`). No new API calls except the people search in Task 2, which reuses the Users list's existing request.
- Leave out anything in a design that the panel cannot show from data it already loads: every yellow "Needs server change" / "Needs an app update" note, and every new page, card, column, tag, filter, tab, bulk action or number not in today's page (spec, Non-goals). No placeholders or "coming soon" text.
- Colours only through the tokens (Task 1); no raw hex, no `slate-*`/`violet-*`/`emerald-*` etc. classes, no `dark:` variants in pages. Light values from HANDOFF's table and the `X.dc.html` files; dark values from the matching `DarkX.dc.html`.
- Look rules from HANDOFF: pill buttons 40 px (32 px small), jade primary, white secondary with a grey outline; badges 22 px in tone pairs; cards white, 16 px radius, 1 px border; fonts Manrope + Noto Sans Myanmar; chart series `#0B7A5C`, `#B7791A`, `#3D6FB4` in that order.
- Phone: at widths under 768 px a page must match its `Phone*.dc.html` file (no sideways page scroll; wide tables scroll inside their card, or become cards where the Phone file shows cards).
- Moderator: shows exactly what it shows today (edit buttons hidden where `canWrite` is false). The `Mod*` files are a guide for which buttons disappear; their part-hidden emails are NOT built (spec, My calls).
- No Undo buttons (spec, My calls).
- Every task ends with `npm run lint`, `npm run build` and `npx vitest run` passing in `admin/`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never stage `admin/dist/`.

## Review Focus

- A moderator signed in: every page still opens, and no page shows a button that changes something (Plans, Texts, Numbers, Ko Toe Pwar, App control, Categories and User detail are the easy ones to miss).
- A super admin vs an admin: Money, Admins and Activity log stay super-admin only in the sidebar, the phone menu and search results.
- Myanmar text (Texts page, Ko Toe Pwar, Categories' Myanmar names) renders in Noto Sans Myanmar in both modes, without clipped tall letters.
- Dark mode set to "Match device" follows the computer's setting when it changes, without a reload.
- Long values (a long email, a 9-digit kyat amount, a long category name) on a 390 px phone don't push the page sideways.

---

### Task 1: Tokens, fonts, theme and the shared kit

**Files:**
- Modify: `admin/package.json` (add `@fontsource/manrope`, `@fontsource/noto-sans-myanmar`, dev `vitest`; script `"test": "vitest run"`), `admin/tailwind.config.js`, `admin/src/index.css`, `admin/index.html` (title "Toe Pwar admin"), `admin/src/ui.jsx` (restyle `ConfirmDialog`, notices, `AmountReceivedField`; behaviour unchanged), `admin/src/main.jsx` (font imports, apply the saved theme before first render).
- Create: `admin/src/theme.js`, `admin/src/theme.test.js`, `admin/src/kit/` (one file per component below, plus `kit/index.js`).

**Interfaces:**
- Produces, `theme.js`: `THEME_KEY = 'admin_theme'`; `THEME_CHOICES = ['system', 'light', 'dark']`; `readThemeChoice(storage) -> 'system'|'light'|'dark'` (anything unknown or a storage error → `'system'`); `resolveTheme(choice, prefersDark: boolean) -> 'light'|'dark'`; `applyTheme(theme, root = document.documentElement)` sets `data-theme` and `color-scheme`; `useTheme() -> { choice, setChoice, theme }` (saves the choice; follows `prefers-color-scheme` changes live while the choice is `'system'`).
- Produces, Tailwind colour names (CSS variables in `index.css` under `:root` and `[data-theme="dark"]`, written as `rgb(var(--x) / <alpha-value>)`): `page`, `card`, `ink`, `body` (secondary text, `#3F4A45`), `muted` (`#5A655F`), `outline` (field/button border), `line` (card border), `line-soft` (row divider), `hover`, `track` (segmented background), `jade`, `jade-container`, `jade-deep`, `on-jade` (text on a jade button), and for each of `gold`, `blue`, `red`: `<tone>` and `<tone>-container`; `chart-1..3`. Dark values come from the Dark files (e.g. `page` `#0F1412`, `card` `#171E1B`, `ink` `#E4EAE6`, `jade` `#7FD9BE`, `jade-container` `#00513F`).
- Produces, `kit/`: `Button({ variant: 'primary'|'secondary'|'ghost'|'danger', size: 'md'|'sm', icon, busy, ...buttonProps })`, `IconButton({ label, icon, size, ...props })` (label → `aria-label`), `Card({ title, actions, padded = true, children })`, `StatCard({ label, value, note })`, `Badge({ tone: 'jade'|'gold'|'blue'|'red'|'grey', children })`, `PageHeader({ group, title, description, actions })`, `Segmented({ options: [{ value, label, count? }], value, onChange, label })`, `TextField`, `SelectField`, `TextArea` (each `{ id, label, hint, error, ...inputProps }`), `DataTable` (a `<table>` with the design's `.t` look, wrapped in a sideways-scrolling box), `Modal({ title, onClose, footer, size, children })` (portal, Escape closes, focus stays inside), `EmptyState({ icon, title, text, action })`, `ErrorState({ title, text, onRetry })`, `Skeleton({ className })`, `Spinner`.

- [ ] **Step 1:** Add Vitest and write `theme.test.js`: `readThemeChoice` returns the stored `'dark'`; returns `'system'` for a missing key, for `'purple'`, and when `getItem` throws; `resolveTheme('system', true) === 'dark'`, `resolveTheme('system', false) === 'light'`, `resolveTheme('light', true) === 'light'`; `applyTheme('dark', el)` sets `el.dataset.theme === 'dark'` and `el.style.colorScheme === 'dark'`. Run `npx vitest run` — fails (no module).
- [ ] **Step 2:** Write `theme.js`; tests pass.
- [ ] **Step 3:** Tokens in `index.css` and `tailwind.config.js` (font family Manrope, Noto Sans Myanmar, system-ui; drop the old float/slide keyframes only if nothing still uses them); fonts imported in `main.jsx` (weights 400–800 Manrope, 400/600/700 Noto Sans Myanmar); the saved theme applied before `createRoot` renders.
- [ ] **Step 4:** Build the kit to match `StatesKit.dc.html`, `Toasts.dc.html`, `DialogSuspend.dc.html` (pop-up shell) and the buttons, badges, cards and fields in `Users.dc.html` / `DarkUsers.dc.html`. Restyle `ConfirmDialog`, the notices and `AmountReceivedField` in `ui.jsx` on the kit and tokens; their props and behaviour stay the same.
- [ ] **Step 5:** `npm run lint`, `npm run build`, `npx vitest run` pass. Commit.

### Task 2: The shell: sidebar, phone menu, search, sign-in, crash page

**Files:**
- Create: `admin/src/nav.js`, `admin/src/nav.test.js`, `admin/src/search.js`, `admin/src/search.test.js`, `admin/src/shell/Sidebar.jsx`, `admin/src/shell/PhoneTopBar.jsx`, `admin/src/shell/SearchPalette.jsx`, `admin/src/shell/ThemeSwitch.jsx`.
- Modify: `admin/src/App.jsx` (use the shell; sign-in screen), `admin/src/ForgotPassword.jsx`, `admin/src/ErrorBoundary.jsx`.

**Interfaces:**
- Consumes: Task 1's kit, tokens and `useTheme`.
- Produces, `nav.js`: `NAV_GROUPS` — `[{ title, items: [{ id, label, icon }] }]` with today's tab ids (`overview`, `users`, `upgrade-requests`, `feedback`, `broadcast`, `app-control`, `app-versions`, `plans`, `categories`, `texts`, `numbers`, `ko-toe-pwar`, `ai`, `ai-usage`, `money`, `admins`, `logs`, `settings`) in `Sidebar.dc.html`'s group order and labels: no title (Overview); People (Users, Upgrade requests, Feedback); Messaging (Broadcast); App (App control, App versions, Plans, Categories, Texts, Numbers & times); AI (Ko Toe Pwar, AI providers, AI usage & costs); Owner (Money, Admins, Activity log). Settings sits in the sidebar footer with the theme switch and Sign out, as in the design. `navFor(role) -> groups` drops the Owner group unless `isSuperAdmin(role)`, and drops any group left empty.
- Produces, `search.js`: `matchPages(query, pages) -> pages` — case-insensitive match on the label's words (`'ai'` finds "AI providers" and "AI usage & costs"; `'up req'` finds "Upgrade requests"); empty query → all pages; result order = nav order.
- Produces: `SearchPalette({ open, onClose, pages, onOpenPage, onOpenUser })` — opened by Ctrl K / ⌘K anywhere and by a search button in the sidebar and the phone top bar; lists `matchPages` results, and for queries of 2+ characters people from the same users request the Users list uses today (debounced 300 ms, at most 8, a stale answer dropped); arrow keys move, Enter opens, Escape closes; matches `SearchPalette.dc.html`.

- [ ] **Step 1:** Write `nav.test.js` (`navFor('moderator')` and `navFor('admin')` have no `money`/`admins`/`logs`; `navFor('super_admin')` has them under "Owner"; every tab id appears exactly once across `NAV_GROUPS` + the footer) and `search.test.js` (the cases in Interfaces, plus `'xyz'` → `[]`). Run — fails.
- [ ] **Step 2:** Write `nav.js`, `search.js`; tests pass.
- [ ] **Step 3:** Sidebar (`Sidebar.dc.html` / `DarkSidebar`), with the pending-requests badge it has today; phone top bar and menu under 768 px (`PhoneMenu.dc.html`); `ThemeSwitch` (Light / Dark / Match device); the search palette.
- [ ] **Step 4:** Sign-in (`Login.dc.html`, `DarkLogin`), Forgot password (`ForgotEmail.dc.html`, `ForgotReset.dc.html`), the session check screen (`Verifying.dc.html`) and the crash page (`PageCrash.dc.html`), all keeping today's behaviour.
- [ ] **Step 5:** lint, build, tests pass. Commit.

### Task 3: Overview and Users list

**Files:**
- Create: `admin/src/Overview.jsx`, `admin/src/UsersList.jsx` (moved out of `App.jsx`, same state and requests).
- Modify: `admin/src/App.jsx`, `admin/src/Trends.jsx`, `admin/src/Bars.jsx`, `admin/src/planLabels.js` (plan badge tones: Free blue, Plus gold, Pro jade, as in the design).

**Design:** `Main.dc.html`, `DarkOverview`, `PhoneOverview`, `ModOverview`; `Users.dc.html`, `DarkUsers`, `PhoneUsers`, `ModUsers`, `UsersLoading.dc.html`.

- [ ] **Step 1:** Move the Overview and Users list out of `App.jsx` without changing behaviour; lint and build pass; commit.
- [ ] **Step 2:** Overview in the new layout: greeting, today's numbers as stat cards, today's charts in the chart colours, and a "Needs attention" row with only the pending upgrade requests count the panel already loads (no other card from that row).
- [ ] **Step 3:** Users list: today's search, plan filter (as a segmented control), status filter, sort, columns and paging, in the new look; loading skeleton as `UsersLoading`; phone cards as `PhoneUsers`. No checkboxes, tags, bulk bar, "Recently deleted" link or CSV button.
- [ ] **Step 4:** lint, build, tests pass. Commit.

### Task 4: User detail and its actions

**Files:** Modify `admin/src/UserDetail.jsx`, `admin/src/UserActions.jsx`.
**Design:** `UserDetail.dc.html`, `DarkUserDetail`, `PhoneUserDetail`, `ModUserDetail`; pop-ups `DialogSuspend`, `DialogDeleteUser`, `DialogChangeEmail`, `DialogSendMessage`, `DialogResetUsage`, `DialogSignOutAll`, `PickerDate`.

- [ ] **Step 1:** Rewrite on the kit: header, stat cards, plan card with history, usage, devices, and every action and pop-up the page has today, each in its design pop-up look. Leave out Notes, "Fix it", the Sign-in card's new parts, Support access, trial days, tags and "Who opened this page".
- [ ] **Step 2:** lint, build, tests pass. Commit.

### Task 5: Upgrade requests and Feedback

**Files:** Modify `admin/src/UpgradeRequests.jsx`, `admin/src/FeedbackManagement.jsx`.
**Design:** `UpgradeRequests.dc.html`, `DarkUpgradeRequests`, `PhoneUpgrade`, `ModUpgradeRequests`, `UpgradesEmpty.dc.html`, `DialogDismiss`; `Feedback.dc.html`, `DarkFeedback`, `PhoneFeedback`, `ModFeedback`, `FeedbackError.dc.html`.

- [ ] **Step 1:** Upgrade requests: today's tabs, list, grant and dismiss flows in the new look; empty state as `UpgradesEmpty`. No payment proof, "Mine" tab, assignee, discount code or "Renew as before".
- [ ] **Step 2:** Feedback: today's filters, list, status changes and delete (super admin) in the new look; error state as `FeedbackError`. No assignee, "Mine", "Waiting on user", bulk actions or replies.
- [ ] **Step 3:** lint, build, tests pass. Commit.

### Task 6: Broadcast and App control

**Files:** Modify `admin/src/Broadcast.jsx`, `admin/src/BroadcastHistory.jsx`, `admin/src/broadcastShared.js` (only if labels/tones need it), `admin/src/AppControl.jsx`, `admin/src/Announcements.jsx`, `admin/src/AppControlParts.jsx`, `admin/src/appControlShared.js`.
**Design:** `Broadcast.dc.html`, `DarkBroadcast`, `PhoneBroadcast`, `ModBroadcast`, `DialogBroadcast`, `DialogCancelBroadcast`; `AppControl.dc.html`, `DarkAppControl`, `PhoneAppControl`, `ModAppControl`, `AnnouncementEditor.dc.html`, `DialogMaintenance`, `DialogPauseSignups`.

- [ ] **Step 1:** Broadcast and its history: today's form, targets, scheduling, history and cancel in the new look. No saved groups, test send, Undo or Myanmar text box.
- [ ] **Step 2:** App control and announcements: today's switches, maintenance (with its testers), sign-up pause and announcements in the new look. No change history, tester-only features or rating question.
- [ ] **Step 3:** `appControlShared.js`'s `card`/`field` and `AppControlParts` now use tokens (Texts, Categories, Ko Toe Pwar and Numbers still import them until their tasks).
- [ ] **Step 4:** lint, build, tests pass. Commit.

### Task 7: App versions and Plans

**Files:** Modify `admin/src/AppVersions.jsx`, `admin/src/PlansSettings.jsx`.
**Design:** `AppVersions.dc.html`, `DarkAppVersions`, `PhoneAppVersions`, `ModAppVersions`, `FormEditVersion`, `DialogDeleteVersion`; `Plans.dc.html`, `DarkPlans`, `PhonePlans`, `ModPlans`, `PickerPlanLimit`, `DialogPlansReview` (only as the look of today's save confirmation).

- [ ] **Step 1:** App versions in the new look with today's fields and actions. No "What's new" in two languages or gradual rollout.
- [ ] **Step 2:** Plans in the new look: today's prices, limits, AI caps, trial and save flow. No scheduled changes, change history, payment methods editor or the two new limit rows.
- [ ] **Step 3:** lint, build, tests pass. Commit.

### Task 8: Texts, Categories, Numbers & times

**Files:** Modify `admin/src/Texts.jsx`, `admin/src/TextRow.jsx`, `admin/src/Categories.jsx`, `admin/src/Tunables.jsx`, `admin/src/TunableField.jsx`.
**Design:** `Texts.dc.html`, `DarkTexts`, `PhoneTexts`, `ModTexts`; `Categories.dc.html`, `DarkCategories`, `PhoneCategories`, `ModCategories`; `Numbers.dc.html`, `DarkNumbers`, `PhoneNumbers`, `ModNumbers`.

- [ ] **Step 1:** Texts: today's search, rows, edit, reset and conflict handling in the new look. No "Ko Toe Pwar suggests" or Myanmar checklist.
- [ ] **Step 2:** Categories and Numbers & times in the new look with today's behaviour.
- [ ] **Step 3:** lint, build, tests pass. Commit.

### Task 9: Ko Toe Pwar, AI providers, AI usage & costs

**Files:** Modify `admin/src/KoToePwar.jsx`, `admin/src/AISettings.jsx`, `admin/src/AIUsageStats.jsx`.
**Design:** `KoToePwar.dc.html`, `DarkKoToePwar`, `PhoneKoToePwar`, `ModKoToePwar`; `AIProviders.dc.html`, `DarkAIProviders`, `PhoneAIProviders`, `ModAIProviders`, `EditorAIFeature`; `AIUsage.dc.html`, `DarkAIUsage`, `PhoneAIUsage`, `ModAIUsage`.

- [ ] **Step 1:** Ko Toe Pwar: today's personality, Myanmar style, Try it, save and reset. No new "what he may read" switches.
- [ ] **Step 2:** AI providers and AI usage & costs in the new look with today's data and actions; charts in the chart colours. No "Ko Toe Pwar is slow" notice settings.
- [ ] **Step 3:** lint, build, tests pass. Commit.

### Task 10: Money, Admins, Activity log, Settings, and the final sweep

**Files:** Modify `admin/src/Money.jsx`, `admin/src/MoneyBills.jsx`, `admin/src/MoneyPayments.jsx`, `admin/src/MoneyParts.jsx`, `admin/src/Admins.jsx`, `admin/src/AdminLogs.jsx`, `admin/src/ProfileSettings.jsx`; any file still holding old classes.
**Design:** `Money.dc.html`, `DarkMoney`, `PhoneMoney`, `FormAddBill`, `DialogBillPrice`; `Admins.dc.html`, `DarkAdmins`, `PhoneAdmins`, `DialogDeleteAdmin`; `ActivityLog.dc.html`, `DarkActivityLog`, `PhoneActivityLog`; `Settings.dc.html`, `DarkSettings`, `PhoneSettings`.

- [ ] **Step 1:** Money (summary, rate, bills, payments) in the new look with today's behaviour. No profit per plan, rate history, bookkeeping export or Match payments link.
- [ ] **Step 2:** Admins, Activity log (today's filters only) and Settings in the new look. No two-step sign-in section.
- [ ] **Step 3:** Sweep: `rg -n "slate-|violet-|emerald-|amber-|from-|bg-gradient|#[0-9A-Fa-f]{6}" admin/src` finds nothing outside `index.css`/`theme.js`/chart colour constants; unused CSS keyframes, components and exports removed.
- [ ] **Step 4:** lint, build, tests pass. Commit.
