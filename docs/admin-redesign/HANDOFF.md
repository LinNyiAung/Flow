# Admin panel redesign: handoff

The redesign of the Toe Pwar admin panel (`admin/`). The live, clickable version is the design canvas at
https://claude.ai/artifact/FQrazfHbYJitQpV87HybFW (private to Lin Nyi Aung). This folder is a copy of its files, so the
design can be read while building.

The designs use made-up people and numbers. Where a number in a design isn't something the server records today, the
screen says so (see "Needs server or app work").

## The files

- `screens/*.dc.html`: one file per screen. Each is plain HTML with inline styles: read it for layout, words, spacing and
  colours. They open fully only on the canvas (they load the canvas runtime `support.js`, which isn't here).
- `canvas.json`: the canvas layout: which screens exist, their titles, sizes and the rows they sit in.
- Names:
  - `Main.dc.html` is the Overview.
  - `Sidebar.dc.html` is the shared navigation. Every page pulls it in with
    `<dc-import name="Sidebar" active="...">`; the list of pages and their order is in its script (`groups`).
  - `Phone*`: the same page on a phone (390 px wide). The sidebar becomes a top bar with a menu (`PhoneMenu`).
  - `Dark*`: dark mode.
  - `Mod*`: what a moderator sees: read only, no edit buttons, emails partly hidden.
  - `Dialog*`, `Picker*`, `Form*`, `Editor*`: pop-ups and forms.
  - `StatesKit`, `UsersLoading`, `UpgradesEmpty`, `FeedbackError`, `PageCrash`: loading, empty and error states.
- Small markup used across screens (match these in React rather than copying markup):
  - `{{ name }}` holes and `<sc-for>` / `<sc-if>`: the canvas template language (only the Sidebar and Overview use them).
  - Buttons: pill-shaped, 40 px (32 px small), jade primary, white secondary with a grey outline.
  - Badges: 22 px rounded labels in tone pairs (jade, gold, blue, red, grey).
  - Cards: white, 16 px radius, 1 px border `#E1E8E4`.

## Look

The app's own theme (`frontend/lib/theme/app_theme.dart`), so the panel and the app match:

| Token | Light | Use |
|---|---|---|
| Jade | `#0B6B54` | primary buttons, active nav, links |
| Jade container | `#DCEFE8` | active nav background, selected things |
| Ink | `#101815` | headings and main text |
| Muted | `#3F4A45` / `#5A655F` | secondary text |
| Outline | `#C6D0CB` | field and button borders |
| Surface | `#F6FAF8` | page background |
| Gold | `#6E5411` on `#FBF3DE` | warnings, Plus, "needs app update" notes |
| Blue | `#2F4B7C` on `#E8EEF9` | information, Free |
| Red | `#B3261E` on `#FBE3E0` | errors, danger |
| Chart series | `#0B7A5C`, `#B7791A`, `#3D6FB4` | in this order (checked for colour blindness) |

Fonts: Manrope, with Noto Sans Myanmar for Myanmar text. Dark mode colours: compare any `X` and `DarkX` file.

## What is new and what changed

Compared with the panel in `admin/src` as of 18 Dec 2026. **New** = no such page or feature today. **Changed** = the page
exists; the listed parts are added. **Same** = same features, new look only.

### Whole panel
- Same features, new look: sidebar grouped into People, Growth, Messaging, App, AI and Owner.
- New:
  - Search everything (Ctrl K)
  - Dark mode
  - Phone layouts
  - Moderator read-only view
  - Loading/empty/error states
  - Confirmation pop-ups instead of browser `confirm()`
  - Messages with Undo after an action
  - Two-step sign-in
  - ⚠ Sign-out-when-idle pop-up

### Pages that exist today
- **Overview** (Changed): Needs attention row (requests waiting, feedback, failing AI provider, scheduled broadcast),
  plan mix, recent admin activity, numbers from inside the app.
- **Users** (Changed): tags (Tester, VIP, Shop owner), checkboxes with bulk actions (message, give or extend a plan, add
  a tag, download CSV), a tag filter, a link to Recently deleted.
- **User detail** (Changed):
  - New cards:
    - Notes (only admins see them)
    - "Fix it" tools (run a stuck custom report again, write this week's insight again, refresh plan limits on their phones)
    - Sign-in (verified email, reset-code lockout with Unlock, last sign-in)
    - Support access (see the Money setup page)
  - "Give more trial days" (only for people on a trial).
  - Deleting keeps the account for 30 days with Restore.
  - ⚠ "Who opened this page".
- **Upgrade requests** (Changed):
  - The payment proof the person attached: screenshot, amount, transaction number, time, wallet.
  - A warning when a transaction number was already used.
  - The amount received filled in from the proof.
  - "Renew as before".
  - Assign to me, with a Mine tab.
  - The discount code they used.
- **Feedback** (Changed): assign to someone, Mine tab, "Waiting on user" status, bulk actions, replies that reach the
  person in the app, a link to the Support inbox.
- **Broadcast** (Changed): pick a saved group, send a test to yourself, 10-second undo, English and Myanmar text (Ko Toe
  Pwar suggests the Myanmar; each person gets their app language).
- **App control** (Changed): list of past changes with Undo, features for testers only (the tester list exists today for
  maintenance only), the in-app rating question.
- **App versions** (Changed): "What's new" in both languages. ⚠ Gradual rollout (10 / 25 / 50% / everyone).
- **Plans** (Changed): schedule a change for later (e.g. a Thingyan price), past changes with Undo, payment methods
  editor (KBZPay, Wave Pay, AYA Pay: name, logo, number, account name, on/off), two new limit rows (Export my data, Split
  one entry by amounts).
- **Texts** (Changed): Ko Toe Pwar suggests the Myanmar text. ⚠ Needs Myanmar / Needs review checklist.
- **Ko Toe Pwar** (Changed): switches for what he may read (goal history and repeating payments are new and off).
- **AI providers** (Changed): automatic "Ko Toe Pwar is slow" notice in the app while a main provider keeps failing.
- **Money** (Changed): profit per plan, dollar-rate history, monthly bookkeeping export, a link to Match payments.
- **Activity log** (Changed): filters for changes, opened people, sign-ins and downloads.
- **Categories, Numbers & times, AI usage & costs, Admins, Settings, sign-in, forgot password** (Same).

### New pages
- People:
  - Support inbox
  - Money setup (a person's accounts, repeating payments, budgets and goals, read-only, only while the person allows it in the app)
  - Recently deleted
  - Family books
- Growth:
  - Renewals & conversion (with paid people over time and how many renew after each reminder)
  - Sign-up funnel
  - Feature usage
  - Invite a friend
  - Savings challenges
- Messaging:
  - Saved groups
  - Home cards
  - Surveys
  - Notification delivery
- App:
  - First-run setup
  - Discount codes
  - Currencies (with an optional gold price)
  - Budget templates
  - Help & FAQ
  - Privacy & terms
- AI:
  - AI quality
- Owner (super admins only):
  - Match payments
  - Background jobs (with "Behind schedule": repeating payments and self-renewing budgets the jobs couldn't make)
  - Server health
  - Alerts & daily summary

### New pop-ups
Review plan changes, Reply to feedback, Download CSV, Set up two-step sign-in, Schedule a change, Give more trial days,
⚠ Idle sign-out. Every other pop-up is an existing action, restyled.

### ⚠ Against earlier decisions (owner to decide before building)
- Idle sign-out: left out in `docs/superpowers/specs/2026-11-29-admin-accounts-design.md`.
- "Who opened this page": an audit of who viewed what was left out in the same note.
- Gradual rollout: listed as a non-goal in `2026-11-25-app-control-design.md`.
- Myanmar checklist on Texts: proposed and dropped in `2026-11-26-editable-texts-design.md`.

## Needs server or app work

The yellow "Needs an app update" / "Needs server change" notes in the designs mark these. Main ones:

- **Not recorded today:**
  - Each device's phone type and app version (`user_devices` has only first and last seen). Used by the Devices card,
    the platform split and version shares.
  - Whether each notification reached the phone (only broadcasts count FCM success and failure). Used by Notification delivery.
  - Feedback linked to the account and the app version (the table has email and name only); the app never fills `screenshot_url`.
  - Thumbs up/down on Ko Toe Pwar answers. Used by AI quality.
- **Need an app update:**
  - Payment proof on upgrade requests
  - Support access permission
  - Support chat and in-app replies
  - Home cards
  - Surveys
  - First-run setup
  - Invite a friend
  - Savings challenges
  - Budget templates
  - Help & FAQ from the server
  - Privacy & terms from the server
  - Payment methods from the server (today `accepted_payments.dart` is fixed)
  - The rating question
  - Export my data
  - Split by amounts
  - Gold accounts
- **Need server work only:**
  - Currencies editor (the table and its 1-minute reload exist; no admin routes)
  - Family books admin routes
  - Reset-code unlock
  - Payment statement matching
  - Paid people over time (from `plan_periods`)
  - Sign-up funnel
  - Server health readings
  - Alerts by Telegram/email
  - Discount codes
  - Saved groups
  - Tags and notes
  - Scheduled plan changes
  - Undo for settings

## Privacy rule used in the designs

Admins manage accounts, plans and settings, but never add, edit or delete anyone's entries, budgets, goals or accounts.
A person's money is shown only on Money setup, only while they allow it from the app, and every look is written to the
Activity log. "Behind schedule" on Background jobs shows the kind of item and the reason, never its name or amount.

One screen doesn't follow this yet: **Family books** has a "Recently deleted in this book" card that shows entry names and
amounts. Either show only counts there, or leave deleted items to the family's own Deleted items screen in the app.
