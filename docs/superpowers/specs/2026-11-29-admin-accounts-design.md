# Admin accounts: roles, password resets, idle sign-out, a lasting lockout (design)

Date: 2026-11-29. Step 2 of 4 of area C in `docs/admin-audit-2026-11-25.md`. The owner agreed to items 1-4 now and
two-step sign-in later ("ok").

## Intent

The owner is the only admin today; others may join. Before that, the admin accounts themselves need the basics: a
super admin can change someone's role or help them back in without ever knowing their password; a panel left open
signs itself out; and the wrong-password lock can't be wiped by a restart.

## Goals

1. **Change an admin's role** (super admin only): moderator, admin or super admin, from the Admins tab.
   - There is always at least one super admin: the last super admin can't be demoted or deleted.
   - The change applies at once (the role is read from the database on every request) and is logged
     (`admin_role_changed`, "admin -> moderator").
   - A super admin can't change their own role (another super admin can), so nobody locks themselves out by mistake.
2. **Admin password reset, no one sees a password** (the consumer pattern already used for users):
   - The admin sign-in page gets "Forgot password?": enter the email, receive a 6-digit code by email (10 minutes),
     enter it with a new password. The same rules as for users: rate limited, a generic answer whether or not the
     address is an admin, 5 wrong codes lock resets for that admin for 30 minutes.
   - A super admin can press "Send reset code" on another admin's row; the same email goes out (same limits).
   - A completed reset signs that admin out everywhere (the existing password-version check) and is logged
     (`admin_password_reset`; `admin_reset_code_sent` when a super admin sent the code).
   - The email is English (the panel is English only).
3. **Idle sign-out**: after 30 minutes with no mouse, keyboard or touch activity in any open panel tab, the panel
   signs out and the sign-in page says "Signed out after 30 minutes without activity." One minute before, a dialog
   says "You'll be signed out in 60 seconds" with "Stay signed in". Activity in one tab counts for all tabs, and
   signing out in one tab signs out all of them. The 8-hour limit on a sign-in stays.
4. **The wrong-password lock is kept in the database**: same rule as today (5 wrong passwords for the same address
   from the same network address within 15 minutes locks that pair for 15 minutes), but stored in a table, so a
   server restart or several server copies can't reset it. Old rows are cleaned up.

## Calls I made (for the owner to check)

1. Idle sign-out is done in the panel, not on the server: the panel forgets its sign-in after 30 quiet minutes. A
   sign-in copied out of the browser would still work until its 8 hours run out (as today). Tracking every request on
   the server would cover that too, but costs a write per request; not worth it with a handful of admins.
2. 30 minutes, with a one-minute warning. It's a constant in the panel; it can become a Numbers & times setting later.
3. A super admin can't change their own role or delete themselves (delete already refuses self today, keep it).
4. "Forgot password?" is on the admin sign-in page as well as the super admin's button, so the owner, as the only
   super admin, can get back in alone.
5. Reset codes for admins are separate from users' codes (an admin and a user can share an email address).

6. The reset is two screens: "enter your email" sends the code; "enter the code and a new password (twice)" checks
   the code and sets the password in one call. Admin passwords need at least 8 characters, as admin passwords do
   today (users' 6 doesn't apply).
7. What is stored in the database: the 5-wrong-codes reset lock (on the admin's row, like users') and the
   wrong-password sign-in lock (its own table). The limits on how often a code can be sent (1 a minute, 5 an hour per
   address) stay in memory like users': they only slow emails, and a restart resetting them costs at most a few extra
   emails.
8. The sign-in lock table has one row per (lower-cased email, network address) with a failure count, the window's
   start and a lock end, updated in one statement so two attempts at once count correctly. Expired rows are deleted
   when the table is written to.
9. Role changes are checked in the database in the same statement, so two super admins demoting each other at the
   same moment can't leave none. Moderators and admins get "not allowed" (403) for role changes and resets.
10. "Stay signed in" and any mouse, keyboard, touch or scroll activity, during the warning too, reset the 30 minutes;
    the warning closes by itself when there is activity. It does not extend the 8-hour sign-in.
11. The admin reset email is English, in the same card layout as the users' emails, subject "Your admin panel reset
    code", and says it was asked for on the admin sign-in page or by a super admin.
12. "Send reset code" by a super admin answers with the reason when nothing was sent (sent a moment ago, too many this
    hour, locked), as for users; the sign-in page's "Forgot password?" always gives the generic answer.

## Non-goals

- Two-step sign-in (later, before others join, if the owner wants it).
- Admin invitations by email, admin self sign-up, admin audit of who viewed what.
- Changing the users' own lockout or reset rules.

## Anti-goals

- No path that shows or sets an admin's password for someone else.
- The panel left with no super admin.
- A restart or a second server copy wiping the wrong-password lock.
- An idle panel that stays signed in, or that signs out while the admin is typing.

## Approaches

- Idle sign-out: **in the panel (chosen)** vs a server-side last-activity check per request (covers copied sign-ins,
  costs a database write per request).
- Lock storage: **a small table keyed by (email, network address) (chosen)** vs columns on `admins` (doesn't cover
  unknown addresses, which the lock must also slow down).
- Admin reset: **reuse the users' code flow shape with admin columns and an admin route (chosen)** vs a shared table
  for both (an email can belong to both an admin and a user; mixing them risks resetting the wrong one).

## Left to the builder

Table and column names, the migration, route shapes, how the panel tracks activity across tabs (a shared browser
storage key is enough), the dialog's look.

## Testing

Backend e2e: role change rules (last super admin, self, moderator/admin refused, log line); the admin reset flow
(generic answer, limits, wrong-code lock, sign-out everywhere, logs; a user with the same email is untouched); the
lock in the database (5 failures lock, a new server process still sees the lock, the lock expires, cleanup).
Admin panel: lint and build; a browser check of the role change, "Send reset code", "Forgot password?" end to end,
and idle sign-out with the warning (with a shortened timer for the check).

## Deploy

One migration (the lock table and the admin reset columns). Server and admin panel; no app release.
