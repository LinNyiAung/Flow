# Sign-in codes off `users`, and the family-bill payment race — design

Date: 2026-12-17. Branch `auth-and-bill-race`, off main a4ea15f (family deletions merged, not yet pushed).
The owner asked to "fix both" of the leftovers reported after the schema review:

- **A.** The password-reset and e-mail-verification columns left on `users` (and the same reset columns on `admins`),
  which plan history deliberately left out (its spec, Non-goals).
- **B.** A pre-existing race found by the family-deletions final review: an entry's payment link can change while a
  delete or an edit waits for the money lock, leaving a payment move with no bill.

The owner's standing instruction for this schema work: "choose what is proper and best for long term and build it with
sub agent driven". Pre-production, no real users. Every "how" choice below is my call.

---

## A. Sign-in codes move to their own tables

### Why

`users` still carries nine columns that are only in-flight sign-in secrets and their counters, and `admins` carries five
of the same:

| users | admins |
|---|---|
| `verification_token`, `verification_token_expires_at` | — |
| `password_reset_otp`, `password_reset_otp_expiry` | same two |
| `password_reset_attempts`, `password_reset_attempts_since`, `password_reset_locked_until` | same three |
| `password_reset_token`, `password_reset_token_expiry` | — |

They are empty for almost everyone almost always, they are written by four different code paths, and the verification
token is stored **as sent** (a database read gives working links), unlike the reset code and reset token which are
stored hashed.

### Goals

1. Two new tables hold this state; the fourteen columns leave `users` (27 -> 18 columns) and `admins`.
   - `email_verifications`: one row per person with a verification link out. Columns: `user_id` (PK, FK users ON DELETE
     CASCADE), `token_hash` (NOT NULL), `expires_at` (NOT NULL), `created_at`.
   - `password_resets`: one row per person **or** admin with a reset in flight or a lockout running. Columns: `id` (PK),
     `user_id` (FK users ON DELETE CASCADE, unique, nullable), `admin_id` (FK admins ON DELETE CASCADE, unique,
     nullable), exactly one of the two set (CHECK); `otp_hash`, `otp_expires_at`, `attempts` (NOT NULL, default 0),
     `attempts_since`, `locked_until`, `token_hash`, `token_expires_at`; CHECKs that `otp_hash` and `otp_expires_at`
     are both set or both NULL, the same for `token_hash`/`token_expires_at`, that an admin row never has a token (the
     admin flow sets the password straight from the code), and `attempts >= 0`.
2. The verification token is stored hashed (sha256, like the reset token). Links already sent keep working: the
   migration hashes the stored tokens.
3. Every flow behaves exactly as today, seen from outside: same answers, same messages, same timings (code 10 minutes,
   reset token 10 minutes, verification link 48 hours, 5 wrong codes -> 30-minute lockout that survives new code
   requests, request limits 1/minute and 5/hour), same single-use guarantees, same "no account enumeration" answers.
   The atomic "consume one attempt only if a live code exists, the budget isn't spent and no lockout runs" stays one
   statement.
4. A finished flow leaves no row behind where today it leaves NULLs: verification deletes the `email_verifications`
   row; a successful password reset deletes the `password_resets` row. A row kept only for a running lockout is
   harmless after it ends (the next request starts a fresh window, exactly as the columns do today); no cleanup job.
5. `is_verified`, `verified_at`, `verified_via` **stay on `users`**: they are the account's lasting state, read at every
   sign-in, not in-flight secrets.

### Non-goals

- No change to the app or the admin panel (no API field changes).
- No change to e-mail sending, SMTP settings, limits, TTLs or messages. (Configurable SMTP is a separate later change.)
- No history of past codes; rows are working state, not a log.
- Suspension columns stay on `users`.

### Anti-goals (failure even if it "works")

- Any sign-in flow answers differently, or a lockout can be dodged (e.g. by requesting a new code, or by a race between
  two code checks), or a code/token becomes usable twice.
- A code, token or link is stored or logged in a form that works if read from the database.
- Two sources of truth (new tables plus leftover columns) at any commit after the move.

### Approaches considered

1. **Purpose tables 1:1 with the owner (chosen).** Columns move almost as they are, grouped by flow; the lockout lives
   with the reset it belongs to. Smallest change to security code; each table's CHECKs state its rules.
2. **One generic `auth_codes` table (owner, purpose, hash, expiry, attempts).** Neater on paper, but the reset lockout is
   not a code: it must outlive the code it locked, so it needs a second table or nullable hacks, and every query gains a
   purpose filter. More moving parts in the riskiest code for no user-visible gain. Rejected.
3. **Leave the columns, only hash the verification token.** Fixes the one real weakness, keeps the wide tables the
   review flagged. Rejected: the owner asked for the long-term structure.

### Migration

One Alembic revision after `d4f8b2a6c9e1`: create both tables; copy every non-empty in-flight state (a verification
token becomes `encode(sha256(convert_to(token,'UTF8')),'hex')`, a NULL legacy expiry becomes `now() + 48 hours`); copy
reset state for users and admins; drop the fourteen columns. Downgrade re-adds the columns and copies back, except that
verification tokens cannot be un-hashed: their rows are dropped on downgrade (people re-request a link), which the
downgrade's docstring states.

### Builder's calls

The SQL module layout (one `sql/auth_codes.py` or two modules), function names, whether upsert uses
`ON CONFLICT`, the id format for `password_resets` (follow existing tables), how the e2e tests reach the new tables.

---

## B. The family-bill payment race

### Why

`delete_transaction` and `update_transaction` read the entry, decide from it which money locks to take and whether a
payment move goes with it, and only then take the locks. Meanwhile another request can change the bill's payment:

- **Delete vs. edit:** a bill paid from the family wallet is switched to the recorder's own account (a payment move is
  created) while its delete waits. The delete held only the family book's lock, finds a payment it did not plan for,
  and deletes the bill without it: the money left the person's account for a bill that no longer exists.
- **Edit vs. edit:** two edits both switch a wallet-paid bill to an own account; each creates a payment move, the second
  overwrites the bill's link, and the first move is orphaned. Other pairs (one switches to the wallet, the other syncs)
  act on a payment that is already gone.

### Goals

1. **Delete:** under the locks, the payment is worked out again from the entry as re-read there. When it now needs a lock
   not held (the personal book's), the delete lets go and starts over with the right locks; after 3 tries it answers
   409 `entry_changed`. The payment dropped, and the `payment_removed` / `paid_by` in the deletion record, come from
   the re-read entry. Nothing else about delete changes.
2. **Edit:** under the locks, the entry is re-read first. If its payment link (`paid_by_move_id`) or its account
   (`account_id`) differs from what the request's checks were based on, nothing is written and the answer is 409
   `entry_changed`. (The edit's checks depend on those two fields; redoing them under the lock would mean moving the
   whole route under it. A rare refusal the person can repeat is the honest answer.)
3. `entry_changed` gets an English and Myanmar message through the server's existing message mechanism, meaning
   "This entry was changed meanwhile. Reload it and try again." The app shows it like other refusals and reloads the
   entry; the builder checks how the app shows a 409 with a code today and adds only what is missing.
4. Tests show: a delete that meets a switched-to-own-account bill removes the new payment move too; an edit that meets
   a changed link writes nothing and answers 409; no family payment move is left without its bill. Deterministic where
   possible (a test-only way to hold a lock or to change the entry between the read and the lock is acceptable if it is
   off in production); otherwise a repeated concurrent run that checks the invariant.

### Non-goals

- Other routes' pre-lock reads (moves, goals, budgets) are not in scope: the final review checked them and found them
  re-read under their locks.
- No change to who may edit or delete what.

### Anti-goals

- A delete or edit that waits for a lock can leave a payment move whose bill is gone, or a bill pointing to a move that
  is gone.
- A retry loop that can spin forever or hold one lock while waiting for another out of order.

### Builder's calls

How the retry is structured (loop vs. helper), the exact test technique, where the message strings live.

---

## Order and deploy

B first (small, independent), then A. Deploy: one migration with the server restart; no app or admin change is required
for A, and B's message is server-side (the app change, if any, ships with the next app release; an older app shows the
server's message as it does for other refusals — the builder confirms).
