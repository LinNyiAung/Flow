# Family entry rights: only the person who added an entry changes it (2026-12-18)

## Why
The owner asked whether admins should be able to change entries that real account members added. The answer was no: a
real member can fix their own mistakes, and an admin quietly changing or deleting what someone else entered hurts trust.
It also caused the paid-bill problem: an admin could delete a bill another member had paid from their own account, and
that payment was left behind. The owner approved: "yes, build it that way" (2026-12-18).

## The rule
In a family book, an entry or repeat can be edited, deleted or stopped by:
- the member who added it (this is already the only way to reach a family book: you must be an active member), or
- the owner or an admin, **only when** the adder is no longer an active account member of this family. That covers a
  member who left or was removed (status `former`), a deleted account, an entry with no recorded adder
  (`added_by_member_id` NULL), or an adder id that is not a member of this family.

Plain members never change other people's entries (unchanged). Personal books are unchanged.

## Decisions
- **D1: one rule on the server.** `families/book.py`. `can_change_entry(book, entry, active_ids)` stays pure, and is
  given the set of this family's active account member ids. A new async `require_change_entry` looks the adder up
  (`fdb.active_member_user_id` or the member list), so callers stay short. Repeat lists fetch members once, not once per
  repeat. The test is the member's **status** and kind, never the role: a former admin's row keeps its role.
- **D2: the same refusal.** 403 `not_allowed` with the existing `family_not_allowed_msg`. No new server strings.
- **D3: repeats follow the same rule** for change and for stop: `_can_change`, `_can_stop`, PATCH and stop. A repeat
  makes entries in its setter's name, so the same trust argument applies. The `payer_only` refusal now has no trigger,
  since the payer is always the setter. It stays as a defensive check, with no code removed.
- **D4: no "paid by someone else" guard (changed from the chat proposal).** The code map
  (docs/superpowers/plans/2026-12-18-family-entry-rights-codemap.md §0, §3) shows a bill can only be paid by the member
  who added it. Under the rule above, only the payer can change their own paid bill. The only exception is a payer who
  has left. For that case we keep today's behaviour: an admin may change or delete the bill, and the former member's
  payment stays as their history, with the money staying in the family wallet. Blocking it instead would make the bill
  impossible to fix forever, because a former member cannot reach the family book any more.
- **D5: the app mirrors the rule.** `frontend/lib/utils/family_entries.dart` `canChangeEntry`: the adder is me → true;
  no adder, or an adder who is former or unknown in `FamilyProvider.members` → `isAdmin`; otherwise false. The lock text
  `entryNotYoursReason` changes to "Only the person who added this entry can change it." in EN and MY. The MY text
  needs native review. Repeats already use the server's `can_change` / `can_stop`.
- **D6: no lock-time re-check of the rights.** If an adder leaves while their own edit is running, nothing goes wrong:
  the member row stays.

## Out of scope / noted
- A former row whose account was deleted can be re-claimed by a different person through a linked invite
  (`claim_member` keeps the member id). That person then becomes "the adder" of the old entries. It needs an admin to
  link that invite deliberately. Left as is.
- Specs that state the old rule get a one-line amendment pointing here: family-book design (the rule's home),
  accounts, repeats, family-deletions and entry-fixes (D5 is answered).
