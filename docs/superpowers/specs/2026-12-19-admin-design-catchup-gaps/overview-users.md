# Design gaps: Overview and Users (main 77b7219)

Only Main, Users, DarkUsers and PhoneUsers exist as design screens; there is no PhoneMain or DarkMain. React files: admin/src/Overview.jsx, Trends.jsx, UsersList.jsx.

## Overview (Main.dc.html)

### C: can be matched now
1. **Section order.** Design: header, Needs attention, 4 KPI cards, a row with the Sign-ups chart (2/3 wide) and Plan mix (1/3), then a row with Recent admin activity and In the app. React has a 10-tile flat grid (Overview.jsx:91-93), a "Recent Activity" card (:95), and Trends (:106) with two equal bar charts.
2. **4 KPI cards with sub-lines.**
   - Total users: "318 joined in the last 30 days".
   - Active in 7 days: "34% of all users · 1,302 today".
   - Paid users: "Plus 842 · Pro 284".
   - AI cost this month: "About $0.044 per active user" (data: see A).
   - The other sub-lines are built from stats/systemStats.
3. **Plan mix card:** a stacked 14px bar plus a legend for Free/Plus/Pro with count and %. Colours #3D6FB4, #B7791A, #0B7A5C. The counts are in stats.
4. **New today / New this week** go inside the Plan mix card. Remove the separate Recent Activity card; New This Month and Active This Week are extra.
5. **Transactions and Goals** go into an "In the app" card, not the KPI row. The card's other contents are A.
6. **Header:** a Today / 7 days / 30 days segmented control plus reload. Trends has its own 30/90 control (Trends.jsx:75-80).
7. **Chart:** one card titled "Sign-ups per day" with a Sign-ups / Active users toggle.
   - Subtitle: "Last 30 days · 318 in total, up from 271 the 30 days before".
   - 30 bars with the last one darker, dashed gridlines, a y-axis (3 ticks), and x labels (start / mid / Today).
   - Drop the "Trends" heading and the footnote (:119).
8. **Needs attention second line:** "Oldest waiting 2 days". This needs a date, see A. React says "Waiting for an answer" (:84).
9. **Greeting:** matches. H1 is 28px, weight 800.

### A: needs server data (Round C)
- The other Needs attention cards: feedback/bugs, AI provider failing, broadcast scheduled.
- The oldest waiting request date.
- KPI deltas.
- AI cost this month per active user.
- The Recent admin activity list.
- The rest of "In the app": family books, goals reached, devices by platform.

## Users (Users.dc.html, PhoneUsers, DarkUsers)

### C: can be matched now
1. **Header description:** "Find a person to see their plan, usage and devices, or to change their plan, suspend them or send them a message." React hides the header on phones (UsersList.jsx:80, 84).
2. **Filters:** search filters as you type, with no Search button (:115) and no Clear/reload icon (:116). Plan is a segmented control. Status and Sort are labelled selects with chevrons. Tag is B.
3. **Count line:** "Showing 10 of 12,480 people · Sorted by newest joined". Use stats.total_users when no filter is applied.
4. **Column headers:** Person / Plan / Activity / Last active / Language / "AI cost (Dec, UTC)" (the month name) / Joined / Open (:140-144).
5. **Last column:** an icon-only arrow button labelled "Open <name>". The name itself is a link to the detail page. React has a "View" text button with an Eye icon (:177).
6. **Dates:**
   - Last active shows "Today", "Yesterday" or "16 Dec". React shows "Never" when it is missing (:9, :172).
   - Joined shows "3 Mar 2026".
7. **Expired plan note:** "Plus ended 2 Dec" (:26).
8. **Plurals:** "1 goal" (singular).
9. **"Email not verified" badge** (red/grey) next to the name: the list needs is_verified (A, Round A).
10. **Phone:**
    - Top bar.
    - One line of chips: All plans / Free / Plus / Pro / Suspended. No Status or Sort selects.
    - Count line: "10 of 12,480 · newest first".
    - Card: avatar, name, email, chevron, plan badge, then "Active today · AI $0.82" on one line. Drop the extra line at :211-215.
11. **Load more:** "Load 50 more" (:223).

### A or B: Round A
- Summary cards:
  - All people, with "318 new in 30 days".
  - Paid now.
  - Plan ended recently (needs a server count).
  - Suspended (needs a count).
- Filtered totals.
- Tags and the tag filter, checkboxes, the bulk bar, Download CSV, and the Recently deleted link (Round B).
