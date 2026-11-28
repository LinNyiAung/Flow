# Admin panel: mistake-proofing for daily use (design)

Date: 2026-11-28. Step 1 of 4 of area C in `docs/admin-audit-2026-11-25.md` ("Panel quality and safety"). The owner
said "all" to the order: 1 this, 2 admin accounts, 3 Overview trends, 4 Broadcast history and scheduling.

## Intent

The owner is the only admin today; others may join later. The panel's newer tabs (App control, Texts, Numbers &
times, user actions, Grant, Logs) confirm in-page, name what they affect and show errors in place. The older parts
still use browser pop-ups (`window.confirm` / `alert`, about 35: App.jsx, FeedbackManagement.jsx, UpgradeRequests.jsx), save Plans with no summary, send a Broadcast after
"Send to all users?" with no head count, and swallow a few load errors. This step makes the whole panel behave like
the newer tabs, so a slip is caught before it happens and a failure is never silent.

## Goals

1. **No browser pop-ups.** Every `window.confirm` and `alert` in `admin/src` is replaced:
   - a question before an action → the panel's in-page confirm dialog, naming what is affected (the person, the
     admin, the version, the audience) and what happens; destructive ones in the red style;
   - a result ("Saved", "Admin deleted", "Failed: ...") → an in-page message: success messages fade after a few
     seconds, errors stay until closed;
   - a form check ("Fill in title and message", "Password must be at least 8 characters") → shown under the form,
     and the button stays disabled while the form can't be sent.
2. **Plans: confirm with a summary.** Save opens a confirm listing each change, old → new, grouped by plan
   (limits, cost cap, prices) and then contact and owner details, like the Numbers & times confirm. No change, no
   save.
3. **Broadcast: who gets it, and how it looks.** The confirm states the number of people the audience reaches now
   (from the counts the tab already loads; suspended people are already excluded) and how many have a device for a
   push, and shows a preview of the notification (title and message as the phone shows them). After sending, the
   result (people, notices, pushes sent and failed) shows in-page.
4. **No silent failures.** Every load that fails shows an error where its data would be, with a Retry:
   - the tab data App.jsx loads (overview stats, users, admins, broadcast counts): an error panel with Retry inside
     the tab that failed; other tabs are unaffected;
   - feedback list and stats (stats are swallowed today), the logs filters (console only today), Upgrade Requests
     (shows the error today but has no Retry). AI usage and Plans already show an error; they only need a Retry if
     they lack one.
   - The pending-requests badge is the one exception: a failed count hides the badge and is retried on the next
     refresh (it comes from the overview stats' server count, so paging below doesn't change it).
5. **Lists that stop short get "Load more".** AI usage (people) and Upgrade Requests load 50 at a time with a
   "Load more", like Users and Feedback. The server already pages both (no total is returned):
   - "Load more" shows when the last page came back full; a load that returns nothing says "No more".
   - Changing the AI usage sort or date range, or the Upgrade Requests status filter, starts again from page one.
     AI usage's summary and budget panels don't reload on "Load more".
   - Upgrade Requests: after Grant, Done or Dismiss, that row is updated or removed in place (no refetch that would
     drop the loaded pages); the Refresh button reloads from page one.
6. **App.jsx shrinks where this work touches it.**
   - The in-page confirm (`ConfirmDialog`, today defined in App.jsx and passed to tabs as a prop) and the new shared
     message component move to a shared file that every tab imports; the tabs that receive `ConfirmDialog` as a prop
     today (Announcements, AppControl, TextRow, Tunables, UpgradeRequests, UserActions) import it instead.
   - App versions, Broadcast, Admins, the admin's own settings, and the user detail window (its plan controls,
     usage, stats and delete) move to their own files. The Users list stays in App.jsx; its pop-ups are fixed in
     place.

## Calls I made (for the owner to check)

1. One shared message component for results (success fades, errors stay), used by every tab, instead of each tab
   styling its own.
2. The Broadcast head count is the count when the confirm opens (re-fetched as it opens); people who join in the
   seconds before sending still get it (as now). If the count can't be loaded, the confirm says so and still allows
   sending: the count is information, not a guard.
3. The badge failure stays quiet (it is decoration; the Upgrade Requests tab itself shows the error).
4. Deleting a user or an admin asks the admin to type nothing extra; the red confirm naming the person is the
   guard, as for suspend. (Typing the email to confirm is possible later if the owner wants it.)
5. Upgrade Requests' own notice moves to the shared message component (errors stay, successes fade).
6. The Plans summary compares the draft with the saved values in the same draft form, so a price typed "5000" vs
   stored 5000 isn't listed as a change.

## Non-goals

- Steps 2-4 of area C (admin accounts, trends, Broadcast history and scheduling).
- A visual redesign; new features in the tabs.
- Server changes, except if a load the panel needs has no endpoint (none expected).

## Anti-goals (a failure even if it works)

- An action that asked for confirmation before now runs without one.
- An error that was shown before is now hidden, or a new silent failure.
- A confirm that doesn't say what it affects.

## Approaches

- **Reuse the panel's existing in-page confirm and add one shared message component (chosen).** The newer tabs
  already use the confirm; the message component replaces the ad-hoc notices.
- A UI library's modal and toast system: more weight and a second style beside the existing one.
- Keep pop-ups and only add the summaries: leaves the main complaint (pop-ups block the page, look foreign, can be
  suppressed by the browser) in place.

## Left to the builder

The message component's look and placement, the file split's names, how the Plans diff is computed (from the saved
and draft objects already in `PlansSettings.jsx`).

## Testing

Admin lint (baseline: 1 pre-existing error) and build; a search shows no `window.confirm`, `confirm(` or `alert(`
left in `admin/src`; a browser check of every replaced confirm and message, the Plans summary, the Broadcast confirm
with count and preview (sent to a throwaway audience on the local stub), a forced load failure showing Retry, and
"Load more" on both lists.

## Deploy

Admin panel only. No migration, no server or app release.
