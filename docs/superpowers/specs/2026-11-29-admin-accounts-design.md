# Admin accounts: role changes and password resets (design)

Date: 2026-11-29. Step 2 of 4 of area C in `docs/admin-audit-2026-11-25.md`. The owner first agreed to four items
("ok"), then left out the database-backed wrong-password lock and idle sign-out ("yes leave these"); two-step sign-in
comes later.

## Intent

The owner is the only admin today; others may join. The admin accounts need two basics: a super admin can change
someone's role, and any admin (the owner included, as the only super admin) can get back in after forgetting a
password, without anyone ever knowing their password.

## Goals

1. **Change an admin's role** (super admin only): moderator, admin or super admin, from the Admins tab.
   - There is always at least one super admin: the last super admin can't be demoted or deleted.
   - The change applies at once (the role is read from the database on every request) and is logged
     (`admin_role_changed`, "admin -> moderator").
   - A super admin can't change their own role (another super admin can), so nobody locks themselves out by mistake.
2. **Admin password reset, no one sees a password** (the consumer pattern already used for users):
   - The admin sign-in page gets "Forgot password?": enter the email, receive a 6-digit code by email (10 minutes),
     enter it with a new password. Rate limited, a generic answer whether or not the address is an admin, and 5 wrong
     codes lock resets for that admin for 30 minutes.
   - A super admin can press "Send reset code" on another admin's row; the same email goes out (same limits).
   - A completed reset signs that admin out everywhere (the existing password-version check) and is logged
     (`admin_password_reset`; `admin_reset_code_sent` when a super admin sent the code).
   - The email is English (the panel is English only).

## Calls I made (for the owner to check)

1. A super admin can't change their own role or delete themselves (delete already refuses self today, keep it).
2. "Forgot password?" is on the admin sign-in page as well as the super admin's button, so the owner, as the only
   super admin, can get back in alone.
3. Reset codes for admins are separate from users' codes (an admin and a user can share an email address).
4. The reset is two screens: "enter your email" sends the code; "enter the code and a new password (twice)" checks
   the code and sets the password in one call. Admin passwords need at least 8 characters, as admin passwords do
   today (users' 6 doesn't apply).
5. The 5-wrong-codes reset lock is stored on the admin's row (like users'). The limits on how often a code can be sent
   (1 a minute, 5 an hour per address) stay in memory like users': they only slow emails, and a restart resetting
   them costs at most a few extra emails.
6. Role changes are checked in the database in the same statement, so two super admins demoting each other at the
   same moment can't leave none. Moderators and admins get "not allowed" (403) for role changes and resets.
7. The admin reset email is English, in the same card layout as the users' emails, subject "Your admin panel reset
   code", and says it was asked for on the admin sign-in page or by a super admin.
8. "Send reset code" by a super admin answers with the reason when nothing was sent (sent a moment ago, too many this
   hour, locked), as for users; the sign-in page's "Forgot password?" always gives the generic answer.

## Non-goals

- Two-step sign-in (later, before others join, if the owner wants it).
- Idle sign-out and a database-backed wrong-password lock (the owner left these out: the laptop's own screen lock
  covers an unattended panel, and the lock counts per network address, so storing it doesn't stop a determined
  guesser).
- Admin invitations by email, admin self sign-up, admin audit of who viewed what.
- Changing the users' own lockout or reset rules.

## Anti-goals

- No path that shows or sets an admin's password for someone else.
- The panel left with no super admin.

## Approaches

- Admin reset: **reuse the users' code flow shape with admin columns and admin routes (chosen)** vs a shared table
  for both (an email can belong to both an admin and a user; mixing them risks resetting the wrong one).
- Role change: **a role select on each row of the Admins tab with a confirm (chosen)** vs an edit window for the
  whole admin (no other field needs editing today).

## Left to the builder

Column names, the migration, route shapes, the sign-in page's layout for the two reset screens.

## Testing

Backend e2e: role change rules (last super admin, self, moderator/admin refused, log line); the admin reset flow
(generic answer, limits, wrong-code lock, sign-out everywhere, logs; a user with the same email is untouched).
Admin panel: lint and build; a browser check of the role change, "Send reset code", and "Forgot password?" end to
end.

## Deploy

One migration (the admin reset columns). Server and admin panel; no app release.
