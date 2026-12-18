# Design vs React gap report, part 2 (13 pages)

Repo C:\projects\Flow at main 77b7219. Design = docs/admin-redesign/screens/*.dc.html. React = admin/src (page components found via App.jsx).

Classes: (A) needs data the server does not send today. (B) new feature planned for later (HANDOFF "Changed"/"New"). (C) pure look/layout/wording, matchable now with data the panel already has.

Method notes:
- The Dark* variants are byte-for-byte the same content as the light screens (only colours differ). The Phone* variants have the same content plus the top bar ("PhoneMenu"). Phone-specific table behaviour was not separately checked beyond that; the Phone files carry identical text, so no extra phone-only items were found.
- Mod* variants: every page has the blue note "You can view everything here but not change it. Ask a super admin if you need to edit." (design `role="note"`, 14 px/600, blue container, full width, above the header) and hides edit controls. React has no such banner anywhere; it appends "(read-only)" to the page description instead (e.g. AppControl.jsx:200, AppVersions.jsx:341, Texts.jsx:96, Categories.jsx:187, KoToePwar.jsx:339, Tunables.jsx:150, PlansSettings.jsx:456, AISettings.jsx:524). This is one (C) item that applies to every page below; it is counted once here and not repeated in each page's count.

## Cross-page items (C, apply to all 13 pages; not counted per page)

X1. Card header: design h2 is 16 px / weight 700 with a 13 px muted subtitle directly under the title, inside the card (and an actions slot on the right). React kit Card (kit/Card.jsx) has a 15 px / 800 title and no subtitle prop; pages work around it with `<p className="m-0 -mt-2 ...">` (AppControl.jsx:211-214) or put `<h2 className="text-[17px] font-extrabold">` plus a paragraph OUTSIDE the card (PlansSettings.jsx:466/521/539/558/567, AppControl.jsx:243, AISettings.jsx:533/552, AIUsageStats SectionToggle). A `subtitle` prop on Card plus 16/700 would fix most of it.
X2. Page description wording: every design page has its own sentence; React sentences differ on all 13 (listed per page).
X3. Date/time wording: design uses relative or short forms ("Today, 7:31 AM", "12 Dec 2026", "18 Dec, 10:14 AM", "1 min ago", "Yesterday", "9 Dec"). React uses `toLocaleString` / en-US "Dec 12, 2026" in several places (AppVersions.jsx:112, Announcements.jsx:34, Admins.jsx fmtLastLogin/fmtCreated, AdminLogs.jsx fmtWhen, AISettings fmtDateTime). A shared `formatWhen()` would match all of them.
X4. Header Reload icon button (40 px round, top right): present in design on App control, App versions, Plans, Texts, Categories, Ko Toe Pwar, Money, Activity log. React has it on most, but NOT on Money (Money.jsx:174-181 shows a spinner only), Admins (no reload) and Activity log (reload sits inside the filter bar, AdminLogs.jsx ~line 108, not in the header).
X5. Inputs: design inputs are 40 px, 12 px radius, with a unit suffix drawn inside the box (days, Ks, USD, x). React fields have no inside-suffix (Tunables, Plans, Money rate use label text or a "$" prefix beside the box).
X6. Dark mode and phone are handled by the shell already; nothing page-specific found.

---

## 1. App control (AppControl.dc.html; React AppControl.jsx + AppControlParts.jsx + Announcements.jsx)

### C items
1. Header text. Design: "Switch parts of the app on and off, show a banner, or close the app for maintenance. The app picks up changes within about a minute." React: "Pause features, put the app into maintenance, and show announcements" (AppControl.jsx:200).
2. Unsaved-changes bar. Design: a bar right under the header, "1 unsaved change: Custom reports off", with Discard (secondary) and "Save changes" (primary) at the right. React: bare "Save" button at the very bottom of the editable area plus a grey "Unsaved changes" hint, and no Discard (AppControl.jsx:259-278). The "what changed" summary can be built from `draft` vs `saved` (the page already computes `dirty`); Discard = `setDraft(toDraft(saved, keys))`.
3. Maintenance card. Design: one card whose TITLE is the state ("Maintenance mode is off" / on), a shield-style icon, one sentence "Everyone can use the app. Turn it on to show a message and keep people out while you work.", and the on/off switch at the right of the title. Below it a collapsed `<details>` "Message and testers for next time" holding: English message (optional), Myanmar message (optional) as single-line inputs, "Back by (optional)" with "Your local time" help, and "Testers who can still get in" with "One email per line". React: card titled "Maintenance" (AppControl.jsx:211) + paragraph, a row "Maintenance mode" with an Off/On Badge and a gold toggle, then always-open bilingual textareas with "n/500 characters" counters and a "Users see: ..." preview line, a datetime-local box labelled "Back by (optional, your local time)", and a testers textarea with "n/50 testers".
4. Switch direction. Design: every switch is ON (jade) = the feature is running; turning it off pauses it. React: the toggle is ON (gold) = PAUSED, with a "Running"/"Paused" Badge and aria-label "Pause Chat" (AppControl.jsx SwitchRow :73-98; AppControlParts Toggle uses `bg-gold` when checked). To match, render `checked = !paused` in jade and drop the Running/Paused badge. The saved data (`paused`) does not change.
5. Switch rows. Design: name + a one-line description under it ("Ask Ko Toe Pwar about your money", "Read amounts from a photo", "Suggested budgets from past spending", "Weekly and monthly insights", "Insights for a period the person picks", "Insights in Myanmar and English", "New people can create an account", "New accounts get the free trial", "People can start a new family book"). React: name + the raw key in small grey (`chat`, `voice`, ...) and, for EVERY switch, always-visible bilingual textareas, counters and a "Users see:" line (AppControl.jsx:73-98). Design shows the message editor only for a switch that is off, as "What people see while it's paused (optional)" with single-line English and Myanmar inputs. The descriptions are static text keyed by switch key (no server data needed); the server's `name_en` is already used for the label.
6. Layout of switch groups. Design: "Ko Toe Pwar features" card on the left of a two-column auto-fit grid (min 360 px) and "Accounts" + "Family" cards stacked on the right. Each card has its own title and subtitle INSIDE it. React: a separate "Features" h2 (17 px) + paragraph "Each switch pauses one thing for everyone. Leave a message empty to show the standard sentence." (AppControl.jsx:243-247), then three full-width stacked cards. Subtitle wording differs: design "Pausing one refuses new requests. Saved reports, chats and translations stay readable." vs React "AI features. Pausing one refuses new requests; saved reports, chat history and stored translations stay readable." (AppControl.jsx:17).
7. Testers card. Design: separate "Testers" card ("People who get features set to 'Testers' and can still sign in during maintenance") with an "Add tester" button and a row of chips (avatar initials + name). React has no such card; the testers are only the emails textarea inside Maintenance. The chip row can be shown now with the emails (initials from the email); names need (A).
8. Announcements card (Announcements.jsx:148-196). Design: subtitle "A banner at the top of the app's home screen."; each announcement is a row with a state label with a dot ("Live now" jade / "Scheduled" grey), a meta line "Info . All plans . until 17 Apr" or "Warning . All plans . from Sun 21 Dec, 1:30 AM", a text "Edit" button and an icon delete button, then the English text (with an underlined "Read more" link) and the Myanmar text. React: three groups "Live (1) / Scheduled (1) / Ended" with counts, meta line "Dec 12, 2026, 7:00 AM to no end . info . All plans" (Announcements.jsx:61), icon-only edit and delete, and two coloured banner preview boxes captioned "English" / "Myanmar". Also React's long intro paragraph ("A banner signed-in users see in the app during its time window. If several are live, the newest one shows. ...") is not in the design.
9. Moderator view (ModAppControl). Design: a separate summary page with description "What is switched on in the app right now.", a "Maintenance mode is off / Everyone can use the app." row, feature rows with plain "On"/"Off" text instead of switches, and announcements "1 live, 1 scheduled" as one-line rows ("... Live until 17 Apr", "... From Sun 21 Dec"). React shows the full editor with disabled fields (AppControl.jsx `fieldset disabled`). Plus the shared read-only banner (see top).

### A items
1. Tester chips with names (design "LN Lin Nyi Aung ..."): the app-control document stores only tester emails (`maintenance.testers`).

### B items
1. Voice entries with Off / Testers / Everyone and the "6 testers" badge (features for testers only; today the tester list exists for maintenance only).
2. "Ask how we're doing" rating-question card (on/off, ask after N entries, at least N days, not again for N days, skip bug reporters, asked/answered/average stats). Needs an app update.
3. "Changes" log table with Undo (and the "Changed" badge beside "Custom reports").
4. Tester list auto-filled from the user-page "Tester" tag (Users tags are new).

Page summary: 9 C-items, 1 A, 4 B (plus the shared read-only banner).

---

## 2. App versions (AppVersions.dc.html; React AppVersions.jsx)

### C items
1. Header. Design description "Tell the app which versions are current, and which versions must update before they can be used."; button "Publish new version". React: "Control app versions and force-update enforcement" and "Publish New Version" (AppVersions.jsx:340-343). Title-case vs sentence case also appears in the modal title (:489) and empty-state text (:413).
2. Top summary. Design: two platform cards side by side, "Android" and "iOS", each with a small icon, then "Latest 2.8.1" and "Must update below 2.6.0". React: three StatCards "Total Versions / Active Versions / Active Forced Versions" with a note (AppVersions.jsx:348-358). "Latest" (highest active version for that platform) and "Must update below" (highest active `min_supported_version` for that platform plus All platforms) are computable from the loaded versions (the page already computes `effectiveMin`).
3. Explanation note. Design: placed after the platform cards, neutral note with an info icon: "On start, the app checks the active versions for its platform and for All platforms. A person must update if any active version newer than theirs is marked Forced, or if theirs is below the minimum." React: blue panel placed before the table, longer text ("How it works: On startup the app checks all active versions ... Inactive versions are ignored entirely.") with the current minimum inlined (AppVersions.jsx:362-370).
5. "All versions" card header. Design: h2 + subtitle "6 published . 5 active" and a three-button Segmented filter "All / Android / iOS" (plus the Reload icon in the page header). React: h2 only, a native select "All Platforms / Android / iOS / All" (the last two choices are confusing) and a Reload icon inside the card header (AppVersions.jsx:375-390).
6. Table columns. Design (9): Version ("v2.8.2" plain bold) | Platform (plain text, "All platforms") | Min supported ("2.6.0" plain) | Update ("Optional"/"Forced" badge) | Status (small switch + "Active"/"Off") | Who gets it | Released | Release notes | Actions (icon buttons). React (8): Version (with release notes truncated under it, max 140 px) | Platform (coloured Badge, "All Platforms") | Download URL (link) | Force Update (clickable chip with icons, "Forced (inactive)") | Min Supported (gold badge "≥ v2.6.0") | Status (pill switch, "Active"/"Inactive") | Published ("Dec 12, 2026" + creator email under it) | Actions (AppVersions.jsx:420-452). Differences to match: remove Download URL column (design keeps it only in the publish/edit form), move Release notes to its own column, plain Platform/Min text, "Off" instead of "Inactive", Released as "Today" / "12 Dec 2026" without the creator email, no "Forced (inactive)" variant.
7. Phone card list (React `md:hidden` list) mirrors the same content; it needs the same column changes.
8. Mod view: design shows "On Active"/"Off Off" as static text beside a read-only switch glyph; React shows a plain Badge (AppVersions.jsx ActiveChip, non-writable branch).

### A items
1. Platform cards: "81% of devices . 74% on the latest" and "19% of devices . 68% on the latest". `user_devices` has no platform or app version (HANDOFF "Not recorded today").

### B items
1. "Who gets it" column (gradual rollout, e.g. "25% . rising to 100% on Mon") and the 10/25/50%/Everyone control in the publish form (HANDOFF marks this against an earlier decision, owner to decide).
2. "What's new" in English and Myanmar (design publish form has two textareas; React has one "Release Notes").
3. Publish form card as designed (FormEditVersion) is partly new: rollout selector, bilingual notes. The Version/Platform/Min supported/Download link/Force update fields exist today.

Page summary: 7 C-items (numbered 1, 2, 3, 5, 6, 7, 8 above; there is no item 4), 1 A, 3 B.

---

## 3. Plans (Plans.dc.html; React PlansSettings.jsx)

### C items
1. Header. Design: "Limits, prices and family sizes for Free, Plus and Pro. The app picks up a change within about a minute." React: "What each plan includes, how often each AI feature can be used, the monthly AI cost cap and the prices" (PlansSettings.jsx:456-458).
2. Unsaved bar at the top of the page: "2 unsaved changes: Pro chat 500 -> 600, Pro yearly price" with Review / Schedule... / Save now. React: bare "Save" button at the bottom (PlansSettings.jsx:600-620) and the same list only in a confirm dialog. The summary text is available from the existing `changes` array (planChanges). "Save now" = today's save. Review and Schedule are (B).
3. Section structure. Design puts each block in a titled card: "Limits" (subtitle "What each plan can use. Pick a cell to lock it, include it, or count it per week or month."), "Plus prices", "Pro prices", "Family limits" ("Most people per family book"), "Upgrade contact" ("Shown in the app when someone taps Upgrade."), "Your contact details" ("Where upgrade requests tell people to reach you."). React: free-floating h2 17 px + long paragraph outside the cards (PlansSettings.jsx:466, 521, 539, 558, 567). React paragraphs are much longer than the design subtitles (e.g. family limits explanation, upgrade contact explanation).
4. Limits table header. Design column headers show the plan name, its price ("5,000 Ks a month", "9,000 Ks a month", "Free") and people count ("842 people"); a chip "Free never gets translated insights" sits in the card header. React: plain uppercase "FREE / PLUS / PRO" header (PlansSettings.jsx:~471), and the note appears as a line inside the cell "Always locked: Free never gets translated insights." Price in header is C (draft prices are on the page); people count is (A).
5. Limit cell. Design: one compact button per cell showing "**30** a month", "Locked" (lock icon), "Included" (check icon) with a chevron; clicking opens a picker (PickerPlanLimit: lock / include / count per week or month). React: every cell is always expanded with a mode select, a quota input and a period select (LimitCell, PlansSettings.jsx:185-237), which makes rows tall. Feature label: design shows only the name; React also prints the key under it (`chat_advanced`) (PlansSettings.jsx ~480).
6. Cost cap row. Design: "Monthly AI cost cap" / "Per person, in USD. People never see it." with USD as an inside suffix, values like "0.10". React: "Monthly cost cap" / "AI spend per user (USD). Users never see it." with a "$" before the input (PlansSettings.jsx:499-513). The row is in the table body in the design, in a tinted footer row in React.
7. Prices. Design: two separate cards "Plus prices" and "Pro prices", each with a plan badge, "Monthly" and "Yearly (optional)" fields with "Ks" suffix, and a fixed line 'The app shows "Save 17%" next to the yearly price.' React: one "Prices" block with both plans, labels "Monthly price (MMK)" / "Yearly price (MMK, optional)", and live helper lines ("5,000 Ks a month", "50,000 Ks a year . save 17%") (PlansSettings.jsx:291-316).
8. Family limits. Design: a small table "Plan | Members | Placeholders" (Free 1/0, Plus 3/2, Pro 6/4); React: three columns of inputs labelled "Family members (max)" / "Placeholders (max)" with range hints (PlansSettings.jsx:318-337, 539-556). Table form needs either inline inputs in cells or a click-to-edit; same data.
9. Contact blocks. Design: "Upgrade contact" (English + Myanmar textareas) and "Your contact details" side by side in a two-column grid; contact details have three fields: Email, Viber (hint "With the country code, or 09 ..."), Telegram. React: stacked full-width cards; five fields: Email, Viber number, Telegram number or username, Facebook page link, Messenger link, each with long hints (PlansSettings.jsx:574-591). Decision needed: the design drops Facebook and Messenger; both exist in the server data today, so removing them from the form would be a feature removal, not a restyle.
10. Mod view (ModPlans): cells show plain text, no chevrons; no unsaved bar; Payment methods show "On"/"Off" text instead of a switch.

### A items
1. People count per plan in the limits header ("11,354 people", "842 people", "284 people"); the plans endpoint does not send it (the same numbers feed Money "Per plan").

### B items
1. "Schedule..." and "Review" in the bar; "Schedule a change" dialog; scheduled/past "Changes" card with Cancel and Undo (also "Undo for settings", HANDOFF "Need server work").
2. Payment methods card (KBZPay, Wave Pay, AYA Pay: logo, number, account name, shown switch; Add method). Needs app work to read them from the server.
3. Two new limit rows tagged "New": "Export my data (CSV)" and "Split one entry by amounts" (need app update).

Page summary: 10 C-items, 1 A, 3 B.

---

## 4. Texts (Texts.dc.html; React Texts.jsx + TextRow.jsx)

### C items
1. Header. Design: "Change the words the app shows, in English and Myanmar, without a new release. Reset brings back the default." React: "Edit the words the app and its emails show. Keep every {placeholder} exactly as listed." (Texts.jsx:93-97).
2. Page structure. Design is master-detail: a 220 px left card (search box "Search all texts", two status filters, an "AREAS" caption and a list of areas with counts: Upgrade screen 12, Notifications 18, ...; selected area has the jade container highlight) and the selected area as a card on the right. React shows a full-width search bar + "Changed (n)" toggle, then ALL areas stacked as cards with "(n)" counts in the title (Texts.jsx:103-135). Area names and counts are available (`item.area`).
3. Area card. Design: h2 area name; subtitle "13 texts . 2 changed . 1 needs Myanmar . 1 needs review"; one "Save 1 change" button at the top right that saves every edited text in the area. React: title "Upgrade screen (13)"; no subtitle; each language box has its own Save / Reset buttons and an "Unsaved" hint (TextRow.jsx LangEditor ~ lines 150-165). "n texts . n changed" is computable; the single area-level Save is a behaviour change on the client (the server's per-language PUT stays), so it needs care for the 409 conflict flow.
4. Row. Design: key as a code chip, then a "Changed" badge, then a Reset button in the row header (one Reset for the text, not per language); English and Myanmar as single-line inputs (the design uses `<input>`); "Default: Upgrade to Pro" line below a changed row. React: key chip, then a line "Area . Must keep: {x}" under it, two textareas with "n/1000 characters" counters, "Default:" line only when changed, Reset per language (TextRow.jsx:166-192). The design shows no placeholder line and no character counter; keep them only if the owner wants them.
5. "Default changed since your edit" badge in the row header (design) vs a gold warning line under the box (React TextRow.jsx ~ line 120). The data exists (`override.default_changed`).
6. Empty/loading states: React has "No texts match." / "No texts have been changed yet." (Texts.jsx:121-125); design has none for this page. Design drops the "Changed (n)" filter.
7. Mod view: same content, banner, and no Save/Reset buttons; React keeps readOnly boxes.

### A items
(none)

### B items
1. "Needs Myanmar (6)" and "Needs review (4)" filters, the per-row "Needs Myanmar"/"Needs review" badges and "Mark reviewed" (HANDOFF flags this against the earlier dropped decision).
2. "Ko Toe Pwar suggests ..." line with "Use this" / "Edit" under an empty Myanmar box.

Page summary: 7 C-items, 0 A, 2 B.

---

## 5. Categories (Categories.dc.html; React Categories.jsx)

### C items
1. Header. Design: "The spending and income categories people pick from. Drag to reorder; a hidden category stays on entries that already use it." React: "The spending and income categories people choose from. Hiding one keeps old entries as they are." (Categories.jsx:187-188). The design promises drag reordering.
2. Toolbar. Design: Segmented "Spending . 14 / Income . 6" (with counts) on the left and a search box "Find a category" (round, 40 px) on the right. React: Segmented without counts and no search (Categories.jsx:193-195).
3. List look. Design: every main category is its own card (14 px radius, 14 px padding): drag handle icon, a 38 px icon tile (jade-filled with a white glyph for the selected one, light for the rest), name (15/700), Myanmar name inline (13 px), "- 4 subcategories", then the subcategories as always-visible small chips and an "Add sub" text chip; one circular pencil button on the right. The selected category is highlighted (jade container + 1.5 px jade border). React: one shared Card with divided rows; a chevron toggles the subs (collapsed by default), subs are indented rows each with 4 icon buttons (up, down, edit, hide) and the icon key as text ("restaurant . 4 subs") (Categories.jsx:60-105, 197-255).
4. Edit panel. Design: a right-hand card "Edit category" with subtitle "Food & drink . Spending", fields English name and Myanmar name (optional), an "Icon" picker as a grid of 12 glyph buttons, a switch "Shown in the app" ("Hidden ones stay on old entries."), and Cancel / Save. React: an inline form that replaces the row (English name, Myanmar name, Icon as a native select of raw keys), no switch; Hide/Unhide is an eye icon with a confirm dialog (Categories.jsx:19-50, 134-150). Glyphs need a map from the Flutter icon keys to the lucide icons (static).
5. Reorder: drag handle in design; React uses up/down arrow buttons (Categories.jsx:77-82). The server reorder endpoint is the same.
6. "Add sub": chip in the card (design) vs ghost button in a footer row under the subs (React :232-241). "Add main category" is a full-width dashed/secondary button at the bottom of the list in design vs a ghost button in a footer row in React.
7. Mod view: no pencil buttons, same cards, banner.

### A items
(none)

### B items
(none; HANDOFF marks Categories as "Same")

Page summary: 7 C-items, 0 A, 0 B.

---

## 6. Numbers & times (Numbers.dc.html; React Tunables.jsx + TunableField.jsx)

### C items
1. Header. Design: "The 13 numbers the app runs on: trial length, reminder days, unusual-spending rules, invite length and job times. Each one is checked against its allowed range before it saves." React: "Trial length, reminder days, unusual-spending bars and job times. Changes apply within a minute." (Tunables.jsx:148-151). The count 13 can be the settings length.
2. Status strip under the header. Design: "1 changed from the default . saved 18 Dec, 10:14 AM" at the left and a small "Reload" text button (32 px, icon + label) at the right. React: a header Reload icon only. "N changed from the default" is computable (`rows.filter(r => r.changed)`).
3. Group cards. Design: one card per group with h2 and, for two groups, a subtitle ("Unusual spending": "What counts as a large expense or an unusual week. Amounts are minimums in each currency."; "Job times": "In each person's own time. A change applies today if that time hasn't passed yet; nothing runs twice in a day."). React: title only, rows have no card subtitle (Tunables.jsx:186-199). Static text keyed by group name.
4. Row layout. Design: two columns: left = label (14/700), note, "Default: **30 days** . Allowed: Whole days, 7 to 90"; right = the input (max 440 px) with an inside unit suffix ("days", "x", "Ks", "USD") and a screen-reader-only label. React: single column: label, note, input, then the Default/Allowed line under the input (TunableField.jsx:62-93). The text "Default: ... . Allowed: ..." is already built by formatValue/allowedText.
5. Amounts. Design shows three boxes MMK / USD / THB with thousands separators ("150,000") and "Use default" beside; React uses `type=number` boxes without separators and a 3-column grid of labels `MMK USD THB` (TunableField.jsx:12-23).
6. Time pickers: design shows a select with chevron, "9:00 AM". React uses a select with `timeOptions` (check the label format matches "9:00 AM").
7. Save flow. The design screen shows no Save button on this page (a saved-state strip only); React has a bottom Save button, "n unsaved changes", "Saved" tick and a confirm dialog listing old -> new values (Tunables.jsx:201-243). Owner to say whether the confirm stays; the design may expect the same sticky unsaved bar as App control/Plans.
8. Labels/notes: design wording (e.g. '"Ends soon" reminder', 'Budget "ending soon"', "Large expense: times the average", "Unusual week: smallest difference") should be compared with the server `label`/`note` fields; any differences are server catalogue text (tunables.py), not React.
9. Mod view: same page without "Use default" and with selects shown as plain text (ModNumbers).

### A items
1. "saved 18 Dec, 10:14 AM": the tunables response carries only an integer `version` (tunables_routes.py `_state`), no saved-at time or who saved it.

### B items
(none; HANDOFF "Same")

Page summary: 9 C-items, 1 A, 0 B.

---

## 7. Ko Toe Pwar (KoToePwar.dc.html; React KoToePwar.jsx)

### C items
1. Header. Design: "His personality and how he speaks. Try a question on the right before you save." React: "Edit his personality and how he speaks Myanmar. The rules about money and figures stay fixed." (KoToePwar.jsx:337-340).
2. Two-column page. Design: left column = intro card, Personality, How he speaks Myanmar, What he may read; right column = "Try it" card ("Uses the text on the left, saved or not."). React: single column, three cards stacked, Try it last, hidden for moderators (KoToePwar.jsx:343-356).
3. Intro card with the mascot. Design: card with the Ko Toe Pwar picture, h2 "Ko Toe Pwar" and "The money helper inside the app. These words shape how he answers chat questions and writes weekly reports." No such card in React. (Mascot placement rules in memory: fine here, it is not the sign-in/register page.) Asset: the mascot image must be added to admin/src/assets.
4. Persona cards. Design: title + subtitle ("Who he is and how he talks to people." / "Rules for Myanmar replies."), the "Changed from the original" badge or "Unsaved" badge in the header (right), one textarea, counter "185 of 2,000 characters", footer with Reset to original on the left and Save on the right (primary). React: title "Personality"/"How he speaks Myanmar", "Used in: Chat and every report" line, 10-row textarea, counter "185 / 1,500", Save then Reset to original side by side on the left, "Unsaved" shown after the buttons (KoToePwar.jsx:98-163). The counter limit is the server's `max` (design example shows 2,000; whatever the server sends is right).
5. Try it. Design: Chat / Weekly report toggle, an input "Question" with an inline "Ask" button; the reply appears with the mascot avatar and English and Myanmar answers each in a card, with the footer "Each try sends one AI request."; React: toggle, question box, "Try it" button below, help "Uses the texts in the boxes above, saved or not. Each try costs a fraction of a cent.", plain answer boxes (KoToePwar.jsx:~175-255). Button label "Ask" vs "Try it" (and "Trying..."). Note: React's chat answer is one box ("Answer") while the design shows English and Myanmar together for chat.
6. Mod view: switches shown as On/Off text; no Reset/Save; no Try it (matches React for moderators).

### A items
(none)

### B items
1. "What he may read" card: six switches (entries and categories always on; budgets and goals; accounts and balances; goal history and repeating payments marked "Needs server change"; family "who was it for" tags) and "Try it uses these switches too."

Page summary: 6 C-items, 0 A, 1 B.

---

## 8. AI providers (AIProviders.dc.html; React AISettings.jsx)

### C items
1. Header. Design: "See which AI services are healthy, and choose which one answers each feature." React: "Choose the provider and model for each AI feature, and watch how the providers are doing" (AISettings.jsx:519-526).
2. Provider status: design is ONE card with a table: columns Provider (name + "Main for 2 features") | State (dot + Working/Failing) | Last success ("1 min ago", "10:52 AM") | Backup answers (24 h) | Cooling models ("None", "1 for 4 min") | Test (button). Subtitle "Updated every few minutes from real requests." and a Reload icon in the card header. React: three cards (one per provider) with label/value rows (State chip, Last success full date, Backup answers, a list of cooling models, "Last error" box) and a full-width Test button, with the text "sends one tiny request (costs a fraction of a cent)" and the inline test result (AISettings.jsx:90-160). "Configured / Not configured" badge exists only in React.
3. "Main for N features": count of features whose main provider is that provider; computable from the settings rows (`row.effective.main.provider`).
4. Failing banner. Design: red/gold note above the table: "Gemini is failing since 10:52 AM (rate limited). Chat and AI entries are being answered by their backups." React shows the failing state only on that provider's card; "Last error" is a raw message at the bottom of the card. The banner can be built from `status.state === 'failing'`, `last_error_at`, `last_error`, and the features whose main is that provider.
5. Features: design is a table (Feature | Main, then backups | Setting | Edit): the chain drawn as "Gemini -> (1) OpenAI -> (2) Claude", "No backups" text, a "Main is failing" red line under the feature name when its main provider is failing, "Setting" = "Custom" / "Server setting", and an "Edit" button that opens a dialog (EditorAIFeature). React: a 2-column grid of full editor cards, each with the label, the key (`chat`), a source Badge ("Admin panel / Server setting / Built-in"), main provider+model selects, backups mode select, Save and "Use server setting" (AISettings.jsx:209-330). "Admin panel" and "Built-in" map to design "Custom"/"Server setting"; check the mapping with the owner. The editor itself can move into a modal later (EditorAIFeature.dc.html).
6. Feature names: design "Chat, Weekly & monthly insights, Translation, AI entries (text), Receipt photos, Voice, Budget suggestions"; React prints server `row.label`; compare with the server catalogue labels (ai_admin_routes / settings catalogue) and fix on the server side if they differ.
7. Section headings: React h2 "Provider status" / "Features" 18 px outside cards plus a paragraph; design inside cards (see X1).
8. Mod view: Edit and Test hidden, "On On" row for the notice card (the on/off switch becomes text).

### A items
(none for the status table; all fields exist: state, last_success_at, backup_answers_24h, cooling_models, last_error, last_error_at)

### B items
1. "Automatic 'Ko Toe Pwar is slow' notice" card: on/off, "Show when" (main failing 5 minutes), "Hide after" (10 minutes healthy), English and Myanmar text, and "Last shown 12 Dec ... Written to the Activity log each time."

Page summary: 8 C-items, 0 A, 1 B.

---

## 9. AI usage & costs (AIUsage.dc.html; React AIUsageStats.jsx)

### C items
1. Header. Design: "What the AI features cost, which ones people use, and who uses them most. Dates are counted in UTC." React: "Monitor AI API usage and costs across all features" (AIUsageStats.jsx:282-285). (The UTC claim matches the existing date params; confirm.)
2. Filter bar. Design: no card title: "From [1 Dec 2026] to [18 Dec 2026]", "Feature [All features]", "Apply". React: a card with "Start Date" / "End Date (inclusive)" native date inputs, a "Filter" button and a Reload icon (AIUsageStats.jsx:293-316). Labels "From/To", date format "1 Dec 2026", "Apply".
3. Top stats. Design: four StatCards: Cost "$186.40" + "About $10.36 a day"; Requests "96,412" + "5,356 a day on average"; Tokens "41.2M" (compact) + "Input 33.9M . output 7.3M"; "People using AI" "3,870" + "31% of all users". React: 8+ StatCards with raw labels in Title Case ("Total Requests", "Total Tokens", "Total Cost", "Active Users", "OpenAI Cost", "Gemini Cost", "Claude Cost", "Weekly Insights", "Chat Requests") in a collapsible "Overall Statistics" section (AIUsageStats.jsx:322-345). Per-day figures come from the date range; "a day" notes are C. Per-provider cost cards have no place in the design (they sit in the per-user table instead in React).
4. Cost by feature: horizontal bars (Feature | bar | Cost | Requests), eight features. React has no such chart. Only budgets and transactions features have per-feature cost in the API (`/stats/budgets`, `/stats/transactions`), see A.
5. People by AI cost: design table "Person | Plan | Requests | Tokens | Cost | Most used" with a Sort select ("Sort by cost"), names as links to the user page. React: table with User (avatar + name + email), Requests, Tokens (In/Out two lines), Total Cost, one column per provider, Chat, Insights (W/M), and a "Detail" button that opens a modal of raw records (AIUsageStats.jsx:378-450 and modal :456+). The design has no provider columns, no per-user detail modal and no Chat/Insights columns.
6. Collapsible section headers ("Overall Statistics", "Budget Features Usage", "Transaction Extraction Usage", "User AI Usage") are React-only; design shows everything open in cards with titles. The Budget/Transaction feature breakdowns (cards of requests/tokens/cost/users) are not in the design; the data they use is what "Cost by feature" needs.
7. Family books table: design "Family books by AI cost" (Family book | Owner | Members | Plan | Requests | Cost | Open). React mixes family-book rows into the user table (rows with `book_id`; the Detail button uses the book endpoint). The split is client-side (rows with `book_id`).
8. Mod view: Feature select/Sort select and "Open" links hidden.

### A items
1. "Cost by feature" for chat, weekly insights, monthly insights, text extraction, audio, images, translation: the overall stats return request counts for some (chat, weekly, monthly, translation) but cost only per provider; per-feature cost exists only for budgets/transactions.
2. Tokens split "Input 33.9M . output 7.3M": overall stats return `total_tokens` only (per-user rows have input/output).
3. "Request outcomes" (Answered / Rejected over limit / Cancelled / Cost estimated): not recorded or not returned.
4. People table: Plan and "Most used" columns, and the family-book table's Owner, Members and Plan: not in `/ai-usage/users` rows.
5. "Feature" filter in the filter bar: the stats endpoints take only start_date/end_date (users endpoint adds sort_by); no feature filter.
6. "31% of all users": needs total user count (the panel has it on Overview's stats but this page does not receive it; could pass it).

### B items
1. "Open" link to the new Family books page (new page).

Page summary: 8 C-items, 6 A, 1 B.

---

## 10. Money (Money.dc.html; React Money.jsx, MoneyBills.jsx, MoneyPayments.jsx)

### C items
1. Header actions. Design: "Match payments" link button (to a new page) and a Reload icon. React: spinner only. (The link is B; the Reload icon is C.)
2. Period cards. Design titles "December so far" / "November" / "Last 12 months" (month names). React: "This month (so far)" / "Last month" / "All time" (Money.jsx:185-187). The third card is "Last 12 months" in design but "All time" in React; the `months` array in the same response (12 entries with money_in, estimated, ai_cost, bills, costs, profit) can be summed client-side. Design card shows a big "Profit 4,839,300 Ks" and the `dl` rows exactly like React; "of which estimated" is always shown in design (React hides it when 0, Money.jsx:44-46).
3. Page order and layout. Design: periods -> two-column row [chart card (left) | Dollar rate card + Bookkeeping export card (right)] -> "Per plan" table -> two-column row [Bills (left) | Payments (right)]. React: periods -> chart -> Dollar rate -> Payments -> Bills, all full width (Money.jsx:183-194).
4. Chart. Design: titled "Last 12 months" with subtitle "Millions of kyat. Every month made a profit." (the sentence is derived), legend "Money in / Costs (AI and bills)", a y axis (8, 4, 0), two bars per month (Jan..Dec, calendar month names) and hover titles ("Jan: money in 3.1M Ks"); there is no separate profit chart. React: "Last 12 months" + "Jan 2026 to Dec 2026, in kyat" subtitle, a first bar list of money in/costs, then a second "Profit per month" bar list with "Green is a profit, red is a loss." (Money.jsx:53-83 using Bars.jsx). Values in millions with one decimal.
5. Dollar rate card. Design: big "4,450 Ks" + "per US dollar . set 1 Dec by Lin Nyi Aung", a New rate field (Ks suffix) + "Save rate" button always visible, a history table (From | Rate | Set by) and "Each month's costs keep the rate that applied then." React: sentence "4,450 Ks per $1, from Dec 2026." + a "Set new rate" button that opens a form with "Kyat per $1" and "From month" (Money.jsx:85-136). Rate history: the server already has `GET /api/admin/money/rates` (list of id, mmk_per_usd, from_month) which the panel does not call yet, so the From and Rate columns are C. The design has no "From month" picker (defaults to the current month).
6. Payments card. Design: columns When ("18 Dec") | Person (name) | Plan (badge "Pro") | Amount ("9,000 Ks" with an inline "Estimated" badge), header buttons "Re-price estimates" and "CSV", subtitle "From granted upgrade requests"; no edit/remove buttons in this screen. React: When (day text) | Person (email) | "Plus, 3 months" | Source badge | Amount | Actions with edit and delete icons, "Showing n of total", "Load more" (MoneyPayments.jsx:100-190). Keep edit/remove (existing actions) but match the columns: plan as a badge, Estimated badge beside the amount, subtitle.
7. Bills card. Design: header "Add bill" (primary), table Bill | Price ("$25.00") | Every ("Month") | Actions (one icon button); subtitle "Running costs paid every month or year". React: "Add a bill", Bill (name + "from Dec 2026, until ...") | "$25.00 a month" | three text buttons "Change price / Stop / Remove" (MoneyBills.jsx:~195-259); an Ended badge. The design's one icon button implies the three actions move into a menu or editor dialog.
8. Mod: no Money screen for moderators (Money is super admin only).

### A items
1. Person names in Payments ("Thura Aung"): payment rows carry `user_email` only.
2. "set 1 Dec by Lin Nyi Aung" and the "Set by" column: `money_db.set_rate` records the admin email, but `_rate_json` returns only id, mmk_per_usd, from_month.
3. "Per plan" table figures: AI cost per plan and per person (the AI cost by month is not split by plan).

### B items
1. "Match payments" page link.
2. "Bookkeeping export" card (month + file type + Download).
3. "Per plan" table (profit per plan; HANDOFF "Money: profit per plan"). Needs A3.
4. Payments "CSV" button.
5. Dollar-rate history card (HANDOFF lists it as new; the list data exists as noted in C5, so only "Set by" is missing).

Page summary: 7 C-items, 3 A, 4 B (C8 is not a gap).

---

## 11. Admins (Admins.dc.html; React Admins.jsx)

### C items
1. Header. Design: "Who can use this panel and what they are allowed to change." + "Add admin" button. React: "Manage administrator accounts and permissions" + "Create New Admin" with a shield icon (Admins.jsx:185-190). Design has no Reload; React neither.
2. Table card. Design: card "Admins" with subtitle "4 people can sign in to this panel" (count from the list). React: bare table in a card without title (Admins.jsx:194+).
3. Columns. Design (5): Admin (avatar initials; name with a "You" pill; email stacked under the name) | Role | Last sign-in | Added | Actions. React (6): Admin (avatar + name + crown icon for super admin) | Email | Role | Last Login | Created | Actions (Admins.jsx:206-215). Merge Email into the Admin cell, rename headers, drop the crown.
4. Role cell. Design: a labelled select "Role for Su Myat" (admin/moderator, with chevron) or a "Super admin" badge for yourself; React: native select styled small (roleCell Admins.jsx:164-171), badge for own row (role tone colours similar).
5. Actions. Design: "Send reset code" text button + a trash ICON button (no text); own row shows "Your account". React: "Send reset code" with key icon and a danger "Delete" TEXT button; own row shows "Current User" (Admins.jsx:173-182).
6. Date formats. Design "Today, 11:20 AM", "Yesterday", "9 Dec", "2 Jan 2025". React: "Never" or "Dec 18, 11:20 AM", "Mar 14, 2025" (fmtLastLogin/fmtCreated). 
7. Add form. Design: an inline card "Add an admin" ("They can change the password after they sign in.") with Full name, Email, Temporary password, Role select, and "Add admin" button, placed below the table next to a "What each role can do" card. React: a modal "Create New Admin" with three role tiles (Moderator "Read-only access" / Admin "Full access" / Super Admin "All privileges") (Admins.jsx:272-325). The header "Add admin" button in the design presumably scrolls to the card.
8. "What each role can do" card (design): Moderator "Sees everything except owner pages. Cannot change anything."; Admin "Can change users, plans, texts and app settings."; Super admin "Everything, plus Money, Admins, the Activity log and Background jobs."; footnote "Change someone's role from the Role column in the table above." Static text; React has only the short descriptions in the modal tiles. "Background jobs" is a new page, so mention it only if the page is built.

### A items
(none)

### B items
(none; HANDOFF "Same". Two-step sign-in is new but is shown on the Settings page, not here.)

Page summary: 8 C-items, 0 A, 0 B.

---

## 12. Activity log (ActivityLog.dc.html; React AdminLogs.jsx)

### C items
1. Header. Design: "Every change an admin makes, newest first. Times are in your local time." + Reload icon in the header. React: "Audit trail of all admin actions, newest first. Times are in your local time." and the Reload icon inside the filter bar (AdminLogs.jsx:~85-110).
2. Card structure. Design: one card: first a row of five tab-style buttons "Everything / Changes / Opened people / Sign-ins / Downloads", then selects "Action [All actions]" and "Admin [All admins]", then "Newer / Older" at the top right of the card. React: card with "Action" and "Admin" selects, a person's-email search, and Reload; "Newer / Older / Page n" paging at the BOTTOM (AdminLogs.jsx:96-112, ~150-160). Design has no person's-email search (React-only; keep or drop?).
3. List grouped by day: day headings ("Today, 18 December", "Yesterday, 17 December") above each group; each entry is a row: time "11:42 AM" at the left, an avatar with the admin's initials, bold admin name, an action pill ("Plan given"), a sentence ("Gave **Kyaw Zin Htet** Plus for 3 months"), and an optional "Note: ..." line. React: a flat list; each entry has a circle icon, Title Case action ("Plan Given"), "by admin@email", "on person@email", full timestamp ("Dec 18, 2026, 11:42:05 AM") at the right, and `details` in a monospace box (AdminLogs.jsx:122-147). Grouping by local date, time-only text, initials, and pill-style action labels (sentence case instead of `actionLabel`'s Title Case) are all C.
4. Action vocabulary. Design pills like "Plans changed", "Broadcast scheduled", "Feedback", "Opened a person", "User suspended", "App control" are display strings; React derives them from the action code by splitting underscores. A mapping table keyed by action (static) would give the design's names.
5. "not an admin" gold badge exists only in React (AdminLogs.jsx:135).
6. Empty/loading: React shows skeleton rows and "No activity matches these filters" / "No activity logs found"; design shows none for these states (StatesKit may cover them).

### A items
1. Admin NAME next to the initials/avatars (log rows carry `admin_email` only; a name lookup from the Admins list is possible for super admins, but the log endpoint does not send it).
2. Natural-language sentences ("Gave Kyaw Zin Htet Plus for 3 months", "Pro . Chat: 500 -> 600 a month"): the log `details` is a free-text string written by each route; target person NAME is not sent (only `target_user_email`).

### B items
1. Tabs "Changes / Opened people / Sign-ins / Downloads" (filters over new event kinds; Opened people and Downloads are not logged today; HANDOFF "Activity log (Changed)").

Page summary: 6 C-items, 2 A, 1 B.

---

## 13. Settings / "Your account" (Settings.dc.html; React ProfileSettings.jsx)

### C items
1. Title and description. Design: h1 "Your account" (no eyebrow), "Your name, email and password for this panel." React: "Settings" / "Manage your profile and security settings" (ProfileSettings.jsx:52). (The sidebar entry label is a separate decision.)
2. Layout. Design: auto-fit grid of cards (min 340 px) with the extra cards below; React: fixed `max-w-4xl` two-column grid (ProfileSettings.jsx:53-54), narrower than the design's 1240 px content width.
3. Profile card. Design: title "Profile", subtitle "How you appear in the Activity log", an avatar (initials) block with name + role label ("Super admin"), fields "Full name" and "Email", help "Changing your email signs you out. Sign in again with the new one.", button "Save profile". React: title "Profile Details", no subtitle or avatar, labels "Full Name" and "Email Address", hint "Note: Changing your email will require you to log in again.", button "Update Profile" (ProfileSettings.jsx:55-65).
4. Password card. Design: title "Password", subtitle "Changing it signs you out on other browsers.", labels "Current password / New password / Repeat new password", button "Change password". React: title "Security", no subtitle, labels "Current Password / New Password / Confirm Password", button "Change Password" (ProfileSettings.jsx:67-80). The subtitle is only true if the server rotates sessions (React comment says the server revokes the old session token and returns a fresh one for this browser; other browsers: confirm before copying the wording).

### A items
1. "Signed in on" list (browser/device, place, "now / 2 h ago", Sign out per row, "Sign out everywhere else"): the server does not keep a session/device list for admin sign-ins.
2. "Set up 2 Dec 2026 . 8 backup codes left" for two-step: nothing stored today.

### B items
1. "Two-step sign-in" card (authenticator app, Show backup codes, Turn off, and the Set up dialog).
2. "Signed in on" card with "You're signed out after 30 minutes without activity" (idle sign-out is against an earlier decision, owner to decide; "Sign out everywhere else" also new).

Page summary: 4 C-items, 2 A, 2 B.

---

## Per-page tally

- App control: 9 C, 1 A, 4 B
- App versions: 7 C, 1 A, 3 B
- Plans: 10 C, 1 A, 3 B
- Texts: 7 C, 0 A, 2 B
- Categories: 7 C, 0 A, 0 B
- Numbers & times: 9 C, 1 A, 0 B
- Ko Toe Pwar: 6 C, 0 A, 1 B
- AI providers: 8 C, 0 A, 1 B
- AI usage & costs: 8 C, 6 A, 1 B
- Money: 7 C, 3 A, 4 B
- Admins: 8 C, 0 A, 0 B
- Activity log: 6 C, 2 A, 1 B
- Settings: 4 C, 2 A, 2 B

(Shared read-only banner and X1-X5 cross-page items are in addition to these counts.)
