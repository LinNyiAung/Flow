# Design gap report 1: User detail, Upgrade requests, Feedback, Broadcast, Sign-in / Forgot password, Sidebar / phone top bar / phone menu, Ctrl K search

Compared: docs/admin-redesign/screens/*.dc.html (design) against admin/src (React) at main 77b7219. Nothing in the repo was changed.
Classes: (A) needs data the server does not send today; (B) new feature planned for later (HANDOFF "Changed"/"New"); (C) pure look/layout/wording, matchable now with data the panel already has.
"Design" always means the .dc.html file named; "React" is file:line. The shell, tokens (sizes, radii, colours, pill buttons, 22 px badges, cards) already match the design closely; the gaps below are almost all content, structure and wording, not CSS tokens.

Cross-cutting (C, applies to every page below): every `Mod*` design page opens with a blue note bar "You can view everything here but not change it. Ask a super admin if you need to edit." (role="note", rounded 14, bg blue-container). React has no such bar anywhere. It uses scattered "(read-only)" text in page descriptions (UpgradeRequests.jsx:312, FeedbackManagement.jsx:231, UsersList.jsx:84) and a different lock banner on Broadcast (Broadcast.jsx:201-205). One shared moderator bar in App.jsx for `!canWrite(role)` would fix all pages. Counted once under Sidebar/shell below, not repeated per page.

----------------------------------------------------------------------------------------------------

## 1. User detail
Design: UserDetail.dc.html (+ PhoneUserDetail, ModUserDetail, DarkUserDetail). React: admin/src/UserDetail.jsx (+ UserActions.jsx).

### C: could be matched now
1. Header badges. Design: email, plan badge, grey "Myanmar" language badge, "Email verified" badge (A), green "Active today" badge with dot. React (UserDetail.jsx:390-394): email, plan badge, "Suspended" only. `user.language` and `user.last_active` are already in the user detail response, so a language badge and "Active today / Active 3 Dec" badge can be added.
2. Stat strip. Design order: Transactions, Budgets, Goals, Devices, Last entry ("Today" + "9:41 AM"), Joined ("3 Mar" / "2026"). React (:356-366): Transactions, Goals, Currency, Devices, Joined. `total_budgets` and `last_active` exist in UserDetailResponse (admin_models.py), so Budgets and Last entry can replace Currency. Caveat: `last_active` is the later of last entry and last chat, not strictly last entry; label it "Last active" or accept the small difference. Joined date format: design day-month ("3 Mar"), React `en-US` gives "Mar 3" (:363).
3. Plan card subtitle wording and date style. Design: "Pro until 3 March 2027 · 75 days left". React (:346-353): "Expires Mar 3, 2027 · 75 days remaining" (en-US via `fmtUs`). Design uses long day-month-year everywhere ("3 March 2027", "3 June 2027"); React uses `fmtDay` short month ("3 Jun 2027", :19) in the "New end date" line.
4. "Give a plan" panel. Design: heading "Give a plan"; segmented control only Plus / Pro; duration chips "1 month, 3 months, 6 months, 1 year" (lower-case, no "+", no caption above); one primary button "Give Pro for 3 months" at the right of the "New end date" line. React (:445-508): heading "Subscription management"; Free / Plus / Pro with "(current)" suffix; chips "1 Month..." with "+" prefix when extending and a caption "Extend Pro period"/"Set to Pro for"; extra "Or set a new expiry date" date field, "Amount received" field and "Downgrade to Free" button; button text varies ("Update expiry date", "Extend Pro by 3 months"). Heading, chip casing and the "(current)" suffix are C. The extra fields (custom date, amount received, Free/downgrade) are existing features the design simply omits; they should stay (Step 1 rule: no feature removed), so only restyle them.
5. Plan history table. Design columns: When | Plan | Length | By | Note ("3 Dec 2026 | Pro | 3 months | Su Myat | KBZPay 15,000 Ks"). React (:226-248): Plan | Dates ("3 Dec 2026 to 3 Mar 2027") | Started ("Upgrade request by X") | Ended ("Current"/"Expired"). Can be reshaped now: When = `starts_at`, Length = months from `starts_at`..`ends_at`, By = `granted_by` name, Note = the source label ("Upgrade request", "Set by admin", "Trial"). Ended/end_reason has no design column; keep it as a small subline or drop only with the owner's say.
6. AI usage card text. Design: title "AI usage this month", subtitle "December, counted in UTC. Limits come from the Pro plan.", spend line "AI spend $0.82 of the $2.00 monthly cap", rows "212 of 600". React (:103, 120-134, 147): title "AI usage", a "Plan now" badge row with "(Plus has ended)" and "Cost cap reached" badge, "AI spend this month $0.8200 of a $0.0000 cap" (4 decimals, `fmtUsd` :18), rows "212 of 600 this week". Month name, UTC wording, "Limits come from the X plan" (usage.plan), 2-decimal money and a "Limit reached, resets 1 January" line (month limits; reset date is the 1st of next UTC month) are all computable from data already loaded. React's "Included/Locked" rows have no design counterpart (keep).
7. Devices card. Design: subtitle "2 signed in"; each row = phone icon + name line + sub line, right side last-seen as "Today"/"9 Dec"; "Sign out everywhere" is a secondary button UNDER the list (with a log-out icon). React (:521-536): header action button, subtitle "2 devices", rows "Added Mar 3, 2026 / Last seen Mar 9, 2026". Can match: icon, "2 signed in", last-seen shown as Today/day-month on the right, button placed under the list. Device names/OS/app version are A.
8. Account details card. Design: fields Name, Email (input with hint "Verified on 3 Mar 2026. They will need to sign in again after a change." - the hint's date is A), Default currency shown as "Myanmar kyat (Ks)", Save changes at right. React (:539-559): Name, currency options as "MMK — Myanmar kyat", the sign-in email is plain text with a "Correct sign-in email" button (super admin only, opens a modal). Wording of currency option and showing the email as a (read-only) field with the existing button inside are C; do not make the field directly editable (changes the confirm flow).
9. Danger zone wording. Design: "Suspend account / Signs them out and blocks sign-in, messages and reset codes."; "Delete account / Hidden for 30 days, then removed for good. You can restore it from Recently deleted until then." (B). React (:568-583): "Suspend account / Blocks sign-in, messages and reset codes."; "Delete user account / Their books, entries and chats are deleted. This can't be undone." Do NOT copy the design text: "signs them out" and "restore" are not true today (memory: suspend keeps sign-in; delete is permanent). Only the structure is shared and already matches.
10. Extra elements React has that the design does not: red Suspended banner with reason/by (:406-422) and "Not suspended." line (:414). The design shows suspension only in the Danger zone (and "Account: Not suspended" in the moderator view). This is existing functionality; keep, but the "Not suspended." line could go (C).
11. Moderator view (ModUserDetail). Design: note bar (see cross-cutting), no stat strip or Devices card but one "Account" card with Transactions, Budgets, Goals, Last entry, Email (Verified), Currency, Joined, Account ("Not suspended") as label/value rows; plan card shows only subtitle + history; AI usage shows rows without Reset button. React shows the same stat strip and Devices card as for admins, minus action buttons. Moderator "Account" card layout is C (Email "Verified" row is A).
12. Phone (PhoneUserDetail). Same cards as desktop in one column: header stacks, stat strip wraps, Plan -> AI usage -> Notifications -> Notes -> ... -> Danger zone. React's two flex columns wrap into the same order (left column cards, then right), so order on phone is Plan, AI usage, Devices, Account, Danger (design would have Notifications/Notes/Support access/Sign-in/Fix it between; those are B/A). No C gap beyond items above.

### A: needs data the server does not send today
- "Email verified" badge and the Sign-in card ("Email verified 3 Mar 2026, from the email link", "Last sign-in Today 9:38 AM · 2 devices signed in"). GET /api/admin/users/{id} has no verified-at or last-sign-in.
- Device model, OS and app version (DeviceInfo has only created_at/last_seen_at; HANDOFF "Not recorded today").
- "Paid by KBZPay" badge on the Plan card (payment method is not in the plan history or detail response).
- Plan note input ("Note for the plan history") and the real Note column content ("KBZPay 15,000 Ks"): plan_periods rows only carry source, granted_by, payment_id; the history route returns no note or amount.
- "Notifications sent to them" card (list of last 90 days with Read/Delivered/Failed): no per-user notifications route in admin_routes.py; delivery status is also not recorded (HANDOFF).
- "Their notification settings" card (their on/off prefs): not in the detail response.
- "Books" card (1 personal, 1 family, members, plan): not in the detail response.
- Moderator "Email Verified" row (same missing field).
- Verified date in the Account email hint.

### B: new features planned for later
- Tags (Tester, Shop owner, "+ Add tag").
- Notes card (admin-only notes).
- Support access card (allowed / time left / Open money setup / Download their data).
- Sign-in card's "Reset codes locked ... Unlock now".
- Fix it card (run custom report again, write insight again, refresh phones).
- "Who opened this page" (marked against earlier decision).
- "Give more trial days" and the "Free trial: used ..." line.
- Soft delete with 30-day restore ("Hidden for 30 days").
- "More actions" (...) button in the header (design shows it next to Send reset code; its menu is not drawn anywhere).

Counts: 12 C, 9 A, 9 B.

----------------------------------------------------------------------------------------------------

## 2. Upgrade requests (and empty state)
Design: UpgradeRequests.dc.html, UpgradesEmpty.dc.html, PhoneUpgrade.dc.html, ModUpgradeRequests.dc.html. React: admin/src/UpgradeRequests.jsx.

### C
1. Page description. Design: "People asking for Plus or Pro from the app, with the payment proof they attached. Grant the plan in one step, or change it on their page and the request closes by itself." (the empty-state file drops "with the payment proof they attached"). React (:312): "Users asking for Plus or Pro. Grant the requested plan in one click, or set their plan from the user panel and the request is marked done by itself" + "(read-only)". Use the design's version without the proof clause.
2. Tabs with counts. Design: "Pending · 4 | Mine · 1 | Done | Dismissed". React (:16-20, 317): Pending | Done | Dismissed, no counts. `Segmented` already supports `count`; the pending count is already loaded for the sidebar badge (`pendingRequests` in App.jsx). (Mine and the Done/Dismissed counts are A/B, below.)
3. Reload button placement. Design: round icon button in the page header's right side (actions slot). React (:318): next to the tabs.
4. Hint next to the tabs: "Oldest first, so nobody waits too long." The server already orders pending oldest first (sql/upgrade_requests.py:47). Add the line (pending tab only).
5. Time format. Design: "2 days ago", "Yesterday", "5 h ago", "40 min ago". React (:30, 99): "Dec 16, 2026" (en-US).
6. Note box. Design wraps the note in curly quotes (“Paid with KBZPay.”) and shows no box at all when there is no note. React (:110-112) always shows the box and prints "No note".
7. Contact line. Design: one link "Viber 09 7812 3345" (or "No Viber number: email them") sitting in the action row with the buttons. React (:114-131): two-line block with a small caption "Contact on Viber" above the number. Wording/placement only.
8. Grant flow is a pop-up in React, inline in the design. Design: pressing "Grant Pro" expands the card (first card gets a 1.5 px jade border) into "Grant Pro to Thura": label "Plan ends on" (hint "The end of that day, your time"), "Amount received [Ks]" (hint), quick chips "1 month / 3 months / 1 year", a summary sentence, then Cancel and "Grant Pro until 18 Mar". React (:373-395): ActionModal "Grant Pro?" with sentence "X (email) gets Pro and the request is marked done.", date field "Plan ends at the end of", `AmountReceivedField`; confirm button "Grant". Everything needed exists (grant_until, billing, price hint inside AmountReceivedField). The chips can set the date from the current plan end or now. Moving it inline is a layout change; wording ("Plan ends on", "Grant Pro until 18 Mar") alone is a quick change.
9. Card button label. Design card button: "Grant Pro" (opens the panel). React (:139): "Grant Pro for 1 month"/"for 1 year" (from billing). Billing label "Monthly/Yearly" (:92) and "On trial until ..." (:88) are extra in React; design shows neither. Keep (existing data) unless the owner wants them gone.
10. Empty state (UpgradesEmpty). React (:326-341) already matches text and buttons ("You're all caught up", "See done requests", "Open users"). Only the tab counts differ ("Done · 128", "Dismissed · 9" = A).
11. Phone (PhoneUpgrade). Design: a single request at a time: top bar "back arrow + Upgrade requests", "Request 1 of 4 · oldest first", the card with the grant form already open, "Mark done / Dismiss" side by side under it, "Previous / Next request" at the bottom. React: all cards stacked in one scroll, Grant opens the modal. Matchable with the data already loaded (paged through the loaded list).
12. Moderator (ModUpgradeRequests). Note bar (cross-cutting); each card shows only "Open user" (React already hides the action buttons via `pendingItem`). Masked emails ("th•••@yahoo.com") are Step 2 server work per the Step 1 spec, not C.

### A
- Payment proof block (screenshot, Amount, Transaction no., Paid time, Wallet) and "No payment proof yet".
- "Duplicate transaction number" warning with the earlier request.
- "Amount received" prefilled "from the payment proof" and the sentence "Pro for 3 months is 27,000 Ks. The proof matches. They get a message that their plan is ready."
- Assignee avatar + name or "Not assigned" on each card.
- Done and Dismissed counts on the tabs (empty-state file: "Done · 128", "Dismissed · 9").
- Discount code chip next to the name (NEWYEAR) is data too, but listed under B with its feature.

### B
- Assign to me button and the Mine tab (assignment).
- "Renew as before: Plus, 6 months, 30,000 Ks" primary button on renewals (needs proof amount).
- Discount codes (code used shown on the card).

Counts: 12 C, 5 A, 3 B.

----------------------------------------------------------------------------------------------------

## 3. Feedback
Design: Feedback.dc.html, FeedbackError.dc.html, PhoneFeedback.dc.html, ModFeedback.dc.html, DialogReplyFeedback.dc.html. React: admin/src/FeedbackManagement.jsx.

### C
1. Description. Design: "What people send from the app's Help screen. Read the newest first, then mark each one reviewed or resolved." React (:231): "Manage bug reports and feature requests" (+ "(read-only)").
2. Header buttons. Design: "Support inbox" (B) and a round Reload icon in the header's right side. React puts Reload inside the filter bar (:267).
3. Stat cards. Design: 3 cards: "Waiting for review" (7), "This month" (38), "Average rating" (4.3 with 4 stars). React (:239-251): 4 cards: "Total feedback", "Pending review", "Resolved", "Average rating" (number + one gold star, :245-249), grid 2/4 columns. C: rename "Pending review" to "Waiting for review", show the average as number + five-star row, use the design's 3-card grid. The sublines ("2 of them are bugs", "12 bugs · 15 ideas · 11 other", "From 214 rated messages") and "This month" are A. Dropping Total/Resolved is the design's choice; the owner should say whether to keep them.
4. Filter bar. Design (one row inside the table card): search box, chips "All / Mine / Bugs / Ideas / Usability / General", then a labelled "Status" select (default "Waiting for review"). React (:256-268): chips "All / Bugs / Feature requests / Usability / General", unlabelled select "All statuses / Pending / Reviewed / Resolved". C: chip label "Ideas", visible "Status" label, option text "Waiting for review" for pending. (Mine = B; search box = A.)
5. Table columns. Design: [checkbox] | From | Type | Message | Rating | Status | Assigned | Actions. React (:288-293): "Date / User" | Type | Message | Rating | Status | Actions (super admin only). Reorder/rename to From, drop the email line? The design's From cell shows name + date only (no email); React shows name, email and date (:299-303). Email is useful and harmless; keep unless the owner wants it gone.
6. Date format. Design: "Today, 11:42 AM", "Yesterday", "15 Dec". React (:223): `toLocaleDateString()` in the browser's locale, no time ("12/18/2026" on a US browser). `created_at` is full ISO so time and relative day are available.
7. Type column. Design: plain "Bug / Feature request / Usability / General". React (:305-308): icon + CSS `capitalize` of the raw category, giving "Feature Request". Fix wording case; the icon is optional.
8. Status control. Design shows a pill in the Status column (Pending, Waiting on user, Reviewed, Resolved). React uses an inline select styled as a pill for admins (:52-75): same look; options and "Waiting on user" differ (B). No C gap besides label.
9. Error state (FeedbackError). Design: banner "Couldn't load feedback / The server didn't answer. Nothing was changed." with Retry, and the three stat cards stay on screen with "–" and "Not loaded"; the list says "No feedback to show / Try again with Retry above." React (:236-238, 272-276): a stats failure replaces the whole card row with one ErrorState; a list failure shows the server's message ('Failed to load feedback data') plus the same empty text. C: keep the three cards with "–/Not loaded" and use the design's wording.
10. Phone (PhoneFeedback). Design: page header (People / Feedback / description) is shown below the top bar and the table stays a table (with checkboxes and bulk bar). React hides the header on phones (:227 `hidden md:block`) and turns rows into cards (:321-343). Showing the header is C; cards vs table is a builder's call (Step 1 spec "left to the builder").
11. Moderator (ModFeedback). Note bar (cross-cutting); no Support inbox, no bulk bar, status shown read-only. React already shows a plain Badge for moderators.

### A
- Stat subline "N of them are bugs", "This month" card (count + bug/idea/other split), "From N rated messages". /feedback/stats returns total, pending, resolved, average_rating only.
- Message cell's "Android · 2.8.1" (feedback has no device/app version; HANDOFF "Not recorded today").
- Assigned column.
- Search box (server list takes category/status only; a client-side search would cover just the loaded page).

### B
- Mine tab / assign (Assign to...).
- Row checkboxes and bulk bar ("2 selected, Assign to..., Mark resolved, Waiting on user, Clear").
- "Waiting on user" status.
- Reply (dialog "Reply to feedback", push + in-app inbox, 300 chars, "Mark as resolved").
- Support inbox link and the footer note about replies.

Counts: 11 C, 4 A, 5 B.

----------------------------------------------------------------------------------------------------

## 4. Broadcast
Design: Broadcast.dc.html, PhoneBroadcast, ModBroadcast, DialogBroadcast, DialogCancelBroadcast. React: admin/src/Broadcast.jsx, BroadcastHistory.jsx, broadcastShared.js.
Biggest structural gap of the pages in this report. Design layout: left column "New notification" form, right column "Preview" card (300 px), then "Scheduled" and "History" cards.

### C
1. Description. Design: "Send a push notification to everyone or to one plan, now or at a set time." React (:186): "Send notifications to all users or specific groups".
2. Stat cards row. Design has none; the audience counts live in the "Send to" tiles ("Everyone 12,480 people"). React (:193-199) shows 5 StatCards above the form ("Total Users ... 12,480 / 11,000 with push") and tiles repeat the count as "12,480 users" (:217). Remove the stat row; tiles read "12,480 people"; tile labels "Everyone / Free / Plus / Pro / Paid" instead of "All Users / Free Users ..." (broadcastShared.js:2-6). The "with push" counts have no place in the design (it says "Reaches about 12,480 people. People who turned off notifications still see it in the app's inbox."), so they would go into the Preview card's reach line or the confirm.
3. Card heading. Design: "New notification" + subtitle "Goes to the phones of everyone in the group you pick." React (:207): "Send Broadcast Notification".
4. "Kind" field. Design label "Kind", options "System message" / "Announcement". React (:237, broadcastShared.js:9-12): "Notification Type", "System Broadcast" / "Admin Announcement".
5. Send-later hint. Design: "Your browser's time. That is 6:00 PM in Yangon." (live conversion) under the "Send at" field. React (:232): static "Your browser's time zone. The confirm shows the Yangon time." `fmtYangonDateTime` exists to compute it live.
6. Field labels and counters. Design: "Title in English", "34 of 60 characters", "Message in English", "112 of 300 characters". React (:242-246): "Title" "34/100 characters", "Message" "112/500 characters", placeholders "Enter notification title...". Label/format is C. The 60/300 limits would be new tighter limits; check the server's real limits before copying (A if the server must enforce them).
7. Buttons. Design: hint "You can undo for 10 seconds after it's scheduled or sent." (B) at left, "Send a test to me" (B) and primary "Schedule for 6:00 PM" / (send now) "Send now" at right. React (:250-256): single right-aligned "Send Broadcast Notification" / "Schedule Broadcast".
8. Preview card. Design: separate card "Preview / How it shows on a phone": English/Myanmar toggle (Myanmar is B), phone mock with the clock "6:00", "Friday 18 December", the notification ("Toe Pwar now", title, message) and "Reaches about 12,480 people. People who turned off notifications still see it in the app's inbox." React shows a preview only inside the confirm pop-up (:47-58, 136). A live preview next to the form is C (title, message, target count, `fmtYangonDay`).
9. Gold "Note: This will send notifications to all users. Users who have disabled this notification type will not receive it." (React :258-264) has no design counterpart; its content is covered by the Preview card's reach line. Replace.
10. Confirm pop-ups. Design DialogBroadcast: "Schedule this for everyone?" body: “Title” goes to about 12,480 people on Fri 18 Dec at 6:00 PM, Yangon time. You can cancel it until then.; buttons Cancel / Schedule. React (:131-141): title "Schedule for 5 Dec 2026, 18:00 (Yangon)?" with the phone preview inside and the reach sentence. DialogCancelBroadcast: "Cancel this broadcast?" “Year-end report is ready” to Everyone on Tue 31 Dec, 8:00 PM will not be sent. You can schedule it again later.; buttons "Keep it" / "Cancel broadcast". React (BroadcastHistory.jsx:112-117): message "X will not be sent at ... (Yangon).", default cancel label.
11. Scheduled card. Design: heading "Scheduled", subtitle "1 waiting to go out", row "Title / Everyone · Tue 31 Dec, 8:00 PM · by Su Myat" with a secondary "Cancel" button. React (:143-148, ScheduledRow :18-36): "Scheduled" without subtitle; 4 stacked lines (target · type, "Sends 31 Dec 2026, 20:00", "by email"); red "Cancel" button. The person's name is A (only email is returned).
12. History card. Design: heading "History", subtitle "48 sent", a TABLE: Sent | Title | To | Kind | By ("12 Dec, 7:00 PM | New: split a bill with your family | Everyone · 12,301 | Announcement | Lin Nyi Aung"). React (BroadcastHistory.jsx:38-71): list rows with status badge (Sent/Cancelled/Missed/Failed/Sending), "Everyone · Announcement · 12 Dec 2026, 19:00", "by email", counts line "12,301 people · in-app · pushes · failed", click to expand the message. Dates: design "12 Dec, 7:00 PM"; React `fmtYangonDateTime` "12 Dec 2026, 19:00" (24 h, with year). The "To" cell can be "Everyone · {total_users}" from existing data. Keep status badges for non-sent rows (design only draws sent ones).
13. Moderator (ModBroadcast). Design: note bar, then only Scheduled and History (no stat cards, no form). React (:201-205) shows the stat cards and a blue lock banner "Sending broadcast notifications requires the Admin or Super Admin role...". C: hide stats for moderators, use the shared note bar.
14. Phone (PhoneBroadcast). Same content as desktop in one column, Preview card under the form; History stays a table. React PageHeader shows on phone (good, matches). History as table vs list on phone is a builder's call.

### A
- "by Su Myat"/"Lin Nyi Aung": scheduled and history rows return `created_by_email` only (no admin name).
- 60 / 300 character limits if the owner wants them enforced (React allows 100 / 500).
- Saved-group member counts (see B).

### B
- Saved group select + "Manage groups" link.
- Myanmar title and message boxes, "Ko Toe Pwar's suggestion", "Suggest Myanmar again", "Empty Myanmar boxes send the English to everyone" and the Preview card's English/Myanmar toggle.
- "Send a test to me".
- 10-second undo after sending/scheduling and its hint line.

Counts: 14 C, 3 A, 4 B.

----------------------------------------------------------------------------------------------------

## 5. Sign-in / Forgot password / session check
Design: Login.dc.html, ForgotEmail.dc.html, ForgotReset.dc.html, Verifying.dc.html (LoginTwoStep dropped by the owner). React: App.jsx:56-128 (LoginPage), ForgotPassword.jsx, shell/AuthPage.jsx, BrandMark.jsx, App.jsx:560-571.
These match the design almost exactly (card 400 px, radius 24, padding 36/32, mark 56/48, title sizes, 6 code boxes 44x52, step bars 28x4, "For Toe Pwar staff only." footer, "Checking your session…").

### C
1. Session-ended notice wording. Design: "Your session has ended. Please sign in again." React (App.jsx:505): "Your session has expired. Please sign in again."

### A / B
None. (Two-step sign-in is dropped by the owner and is not counted.)

Counts: 1 C, 0 A, 0 B.

----------------------------------------------------------------------------------------------------

## 6. Sidebar, phone top bar, phone menu
Design: Sidebar.dc.html (+ DarkSidebar), PhoneMenu.dc.html, top bar markup inside any Phone*.dc.html. React: shell/Sidebar.jsx, shell/PhoneTopBar.jsx, nav.js.
Sizes already match: 248 px wide, 14/20 padding, 32 px rows, 11 px uppercase group titles, 38 px pill search with "Ctrl K", gold 22x20 badge, 34 px avatar card, phone rows 40 px, drawer 320 px with 24 px right radius, close button 44 px, top bar 56 px.

### C
1. Footer. Design: the avatar + name + role block is one link to Settings and holds the sign-out icon; there is no separate Settings row and no theme switch. React adds a "Settings" row (nav.js NAV_FOOTER) and a Light/Dark/Match-device `ThemeSwitch` above the user card (Sidebar.jsx:349-353). The design has dark mode as separate screens, so the theme switch is the owner-approved Step 1 addition and Settings still needs a way in; making the name block the Settings link and dropping the extra row would match the design. Decision for the owner.
2. Role text. Design: "Super admin" and "Moderator · view only". React (:296-297, 363-366): CSS-capitalised "Super Admin"/"Moderator" and a " · read-only" suffix.
3. Brand block. Design: the mark + "Toe Pwar / Admin" is a link to Overview. React (:304-309): not clickable.
4. Phone top bar. Design (PhoneFeedback etc.): mark, page title, ONLY the menu button; no search button (Ctrl K search exists only on the desktop sidebar in the design). React (PhoneTopBar.jsx:402-418) adds a Search button (Step 1 spec asked for one). Keep or drop: owner's call.
5. Phone menu. Design (PhoneMenu): brand row with close, nav groups, user card with name/role and sign-out. No search box, no theme switch, no Settings row (the user card links to Settings). React phone menu adds ThemeSwitch (non-compact) and the Settings row. Same decision as item 1.
6. Moderator note bar on every page (cross-cutting, described at the top).
7. Feedback count badge. Design shows gold badges on Upgrade requests (4), Support inbox (6) and Feedback (7). React shows only Upgrade requests. The Feedback "waiting for review" number is `pending` from /api/admin/feedback/stats, an endpoint the panel already calls on the Feedback page; the sidebar would need to call it too (an extra request at load). Treat as C with that note.

### A
- Support inbox badge count (no such data).

### B
- Groups and pages that do not exist yet: Growth group (Renewals, Sign-up funnel, Feature usage, Invite a friend, Challenges); Support inbox, Family books (People); Saved groups, Home cards, Surveys, Delivery (Messaging); First-run setup, Discount codes, Currencies, Budget templates, Help & FAQ, Privacy & terms (App); AI quality (AI); Background jobs, Server health, Alerts & summary (Owner). nav.js intentionally lists only today's pages.

Counts: 7 C, 1 A, 1 B.

----------------------------------------------------------------------------------------------------

## 7. Ctrl K search pop-up
Design: SearchPalette.dc.html. React: shell/SearchPalette.jsx, search.js.
Shell matches the design (640 px, radius 20, top 96 px, 17 px input, Esc keycap, group titles, selected row in jade-container, "Enter ↵" on the selected row, footer "↑ ↓ to move / Enter to open / Ctrl K to search from anywhere").

### C
1. People subtitle. Design: "thura.aung@yahoo.com · active today" / "· active 3 Dec" with plan badge (Plus gold, Free blue). React (:130): "email" plus " · suspended" when suspended. `last_active` is in the users list rows the palette already gets (it uses the Users list request), so "active today / active 3 Dec" can be shown; keep "suspended" too.
2. Group titles. Design: "People", "Upgrade requests", "Family books", "Pages and settings". React: "People", "Pages and settings". (The extra groups are A/B.)

### A
- Result groups that need new search data: "Upgrade requests" (e.g. "Thura Aung asked for Pro, 2 days ago · waiting"), "Feedback from Thura Aung" (message text), individual settings ("Free trial length, Numbers & times · 30 days"). No search endpoint covers requests, feedback text or settings values; each would be an extra request or a settings index.

### B
- "Family books" results (Family books page does not exist).

Counts: 2 C, 1 A, 1 B.

----------------------------------------------------------------------------------------------------

## Summary table
| Page | C | A | B |
|---|---|---|---|
| User detail | 12 | 9 | 9 |
| Upgrade requests (+ empty) | 12 | 5 | 3 |
| Feedback | 11 | 4 | 5 |
| Broadcast | 14 | 3 | 4 |
| Sign-in / Forgot password | 1 | 0 | 0 |
| Sidebar / phone top bar / phone menu | 7 | 1 | 1 |
| Ctrl K search | 2 | 1 | 1 |

Notes for the owner:
- Biggest visible mismatches that are pure C: Broadcast layout (stat cards, "Preview" card, history table), Upgrade requests grant panel inline + relative times + tab counts, Feedback stat/filter/date wording, User detail stat strip and plan-history columns, the moderator note bar on every page.
- Where the design text would be untrue today (do not copy): User detail Danger zone "Signs them out" (suspend keeps sign-in) and "Hidden for 30 days ... restore" (delete is permanent).
- Existing features the design omits that Step 1 must keep: User detail custom expiry date, Amount received, Downgrade to Free, "Correct sign-in email"; Feedback delete (super admin); Upgrade requests billing label and trial line; Broadcast status badges for cancelled/failed/missed rows.
