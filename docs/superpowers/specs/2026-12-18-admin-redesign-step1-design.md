# Admin redesign, Step 1: the new look for the current panel

The owner had Claude Design redesign the admin panel (`docs/admin-redesign/`, read `HANDOFF.md` first). On 2026-12-18 I
recommended splitting that design into four steps; the owner said "yes, start step 1. drop two-step sign-in for admins".
Step 1 is the panel we have today, in the new look, plus the panel-wide improvements that need no server or app work.

## Intent

The panel and the app should look like one product (the app's jade theme, Manrope and Noto Sans Myanmar), and the
panel should be usable on a phone and at night. Nothing an admin can do changes: every page keeps its data, buttons,
filters, confirmations and role rules.

## Goals

- All current pages and pop-ups in the new look, matching the design files: Overview, Users, User detail (with its
  actions), Upgrade requests, Feedback, Broadcast (with its history), App control (with announcements), App versions,
  Plans, Texts, Categories, Numbers & times, Ko Toe Pwar, AI providers, AI usage & costs, Money, Admins, Activity log,
  Settings, Sign in, Forgot password, the crash page.
- Sidebar grouped as in `Sidebar.dc.html` (People, Messaging, App, AI, Owner), listing only pages that exist today.
- Dark mode, with a Light / Dark / Match device choice remembered in the browser.
- Phone layout (390 px wide): a top bar with a menu (`PhoneMenu.dc.html`) instead of the sidebar; each page as in its
  `Phone*` file.
- Search everything (Ctrl K / ⌘K, and a search button): the pages the admin can open, and people by name or email.
- The design's loading, empty and error states (`StatesKit`, `UsersLoading`, `UpgradesEmpty`, `FeedbackError`,
  `PageCrash`), and its pop-up and message look (`Dialog*`, `Toasts`).

## Non-goals

- Two-step sign-in (dropped by the owner).
- Anything in the designs that needs server or app work: every yellow "Needs server change" / "Needs an app update"
  note, every new page, and every new card, column, filter, tab or number the server doesn't send today (tags, notes,
  bulk actions, payment proof, "Mine" tabs, recent admin activity on the Overview, and the rest of HANDOFF's "Changed"
  lists). They are left out, not shown as placeholders.
- The four items HANDOFF marks as against earlier decisions (idle sign-out, "who opened this page", gradual rollout,
  the Myanmar checklist).
- The app (`frontend/`), the server and the database: untouched.

## Anti-goals (a failure even if it works)

- An action that worked before no longer works, or no longer asks for confirmation.
- A moderator sees an edit button they didn't see before, or a super-admin-only page shows to others.
- A page half in the old dark-slate look and half in the new one when the branch is merged.

## Approaches

1. **Colour tokens as CSS variables, shared building blocks, then page by page (chosen).** One set of named colours
   (page, card, ink, muted, line, jade, gold, blue, red…) with a light and a dark value each; Tailwind classes use the
   names, so a page is written once and works in both modes. Shared pieces (button, card, badge, page header, fields,
   table, segmented control, pop-up shell, states) are built first; each page is then rewritten on them.
2. **Tailwind `dark:` variants on every class.** Every colour written twice in every page; easy to miss one, and a
   later colour change means editing every file. Rejected.
3. **Copy the design's HTML into React.** The design files are inline-styled markup for a canvas; HANDOFF itself says
   to match them in React rather than copy markup. Rejected.

## My calls (for the owner to check)

- **Moderators' emails stay as today.** The design shows moderators part of each email. Hiding it only in the panel
  would be for show: the full email still reaches the moderator's browser. It moves to Step 2, done on the server.
  Moderators keep exactly today's read-only view (the server already refuses their changes; the panel already hides
  most edit buttons, and Step 1 makes that consistent on every page).
- **No Undo in Step 1.** The messages after an action get the new look and room for an action button, but Undo itself
  waits for Step 2 ("Undo for settings" needs server history, and actions like suspend or a plan change already sent
  the person a message that Undo can't take back).
- **Fonts are bundled with the panel** (`@fontsource` packages), not loaded from Google, so the panel makes no
  third-party requests and works on slow connections.
- **Theme choice:** Light / Dark / Match device (default Match device), kept in the browser's local storage, set from
  the sidebar footer and the phone menu.
- **Browser tab title** "Toe Pwar admin".
- **Overview** keeps today's numbers and charts in the new layout; the design's "Needs attention" row shows only what
  the panel already loads (pending upgrade requests; feedback waiting to be reviewed, if the panel already loads it),
  and nothing else from that row.
- **Tests:** the panel has no test runner today. Vitest is added for the pure logic this step writes (theme choice,
  sidebar by role, search matching). Pages are checked in a browser against the local test server, in light, dark,
  phone width and as a moderator.

## Constraints

- React 19, Vite 7, Tailwind 3, lucide-react icons (already in the panel); no other UI library.
- Colours and sizes from HANDOFF's table and the `X` / `DarkX` files; the chart series order from HANDOFF.
- Existing helpers keep their behaviour: `useConfirm`, `useNotify`, `AmountReceivedField`, `canWrite`,
  `isSuperAdmin`, everything in `api.js`.
- Branch `admin-redesign-1`; merged only with the owner's go-ahead; the owner pushes.

## Left to the builder

Component names and file split, how each table becomes cards on a phone where the `Phone*` file shows cards, and
spacing details the design leaves open.
