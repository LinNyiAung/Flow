# Repeats: repeating payments get their own home (design)

> Amended 2026-12-18: repeats follow the entry rule: only the member who set one up changes or stops it; the owner and admins only once that member is no longer an active account member (`payer_only` stays as a defensive check); see docs/superpowers/specs/2026-12-18-family-entry-rights-design.md.

Schema review item 2. Owner chose option 2 (data move plus a Repeats list) on 2026-12-13.

## Why

Today a repeat's schedule lives on the entry that started it (`transactions.recurrence_*` columns), and every copy is
made from that first entry: its amount, category, account, note, who it is for and who pays. So:

- deleting the first entry silently stops the repeat (copies lose their link, `parent_transaction_id` goes NULL) and
  nobody is told;
- correcting an old entry (say last month's bill amount) changes every future copy, because the first entry is the
  template;
- there is no place that lists a person's repeating payments.

The owner wants the long-term shape: an entry is just an entry, a repeat is just a repeat, with one rule people can
learn.

## Goals

- A repeat is its own thing: it holds everything a copy is made from, plus its schedule and how far it has got.
- Every entry a repeat made (the first one included) carries a link to its repeat.
- Editing or deleting any entry only ever changes that entry. The repeat keeps going.
- A Repeats list per book: every repeat, active and stopped. Open one to change it or stop it.
- Changing a repeat (amount, category, account, note, who it is for, schedule, end date) applies from the next copy
  on. Copies already made are never touched.
- Existing data moves over with no lost repeats and no duplicate copies across the deploy.

## Non-goals

- Pausing a repeat. Stop only; to start again, make a new repeat.
- Deleting a repeat. Stopped repeats stay in the list under "Stopped".
- Repeating money moves (transfers between accounts). Not possible today; still not.
- The 09:00 "looks like a monthly payment" reminders (`notification_service._detect_recurring_payments_for_book`).
  They guess from spending patterns and are left as they are.
- AI changes. Ko Toe Pwar does not read repeats today; it still won't.
- Changing how copies are dated: the 06:00 per-book job, the 31-day catch-up and the end-date rules
  (`recurring_transaction_service`) stay as they are.

## Anti-goals (a failure even if it works)

- A copy made twice, or a day skipped, by the move to the new place.
- An edit to an old entry that changes what future copies look like.
- A repeat that keeps adding entries with no way for its owner to stop it.

## Constraints

- No real users yet (see hosting notes), so the app and server ship together; the old app does not need to keep working
  against the new server. Deploy: migration with the server, then the app.
- Family rules stay what they are for entries (`families/book.py:can_change_entry`): in a family book the owner and
  admins may change any repeat, a member only the repeats they set up. Stopping a repeat is allowed even in a read-only
  family, as a repair (today's R21 rule for `disable-recurrence`). Changing one is not.
- Family bills paid from a member's own account (T5-S1, `moves.repeat_payer`): each copy is paid from that member's
  account only while today's checks hold (still an active member and the one who set it up, the account exists, isn't
  archived and is in the repeat's currency, the repeat is spending). Otherwise from the wallet alone.
- Copies keep the repeat's category even after it is hidden (as today).
- If the repeat's account is archived, copies use the book's default account in that currency (as today).
- New app text needs English and Myanmar; the owner checks the Myanmar drafts before release.

## Approaches considered

1. **Schedule moves out, the first entry stays the template.** Smaller change, but correcting an old entry would still
   change future copies, the main trap. Ruled out.
2. **The repeat holds the whole template and the schedule (chosen).** Copies are made from the repeat; entries only
   link to it.

On the screens, the owner first saw "behind the scenes only" (keep editing repeats on the first entry) against "add a
Repeats list" and chose the list: with the first entry no longer special, there is no confusing rule about whether
editing it means "fix this entry" or "change the repeat".

## Design

### Data

A new `repeats` table, one row per repeat:

- `id`, `book_id` (cascade with the book), `added_by_member_id` (family books: who set it up);
- the template: `type`, `category_id`, `amount`, `currency`, `account_id`, `description`, and for family books who it
  is for (its own small table, like `transaction_beneficiaries`) and, for a bill paid from a member's own account, the
  payer and the account it is paid from;
- the schedule: frequency, the day fields, `end_date`, the start (the first entry's date and time of day: copies keep
  that time of day), and the pointer (the date of the last copy handled);
- `status`: active, stopped (by a person) or ended (reached its end date), with when it stopped or ended;
- `created_at`, `updated_at`.

`transactions` gets `repeat_id` (nullable, link to `repeats`). The `recurrence_*` columns and `parent_transaction_id`
are dropped.

Copy ids stay `"<repeat id>:<YYYYMMDD>"`, and a copy is still skipped when the repeat already has an entry on that date.

### Moving existing data

One migration:

- Every transaction with a stored schedule (`recurrence_frequency` set) becomes a repeat whose **id is that
  transaction's id**. Copy ids were built from the parent's id, so copies made before and after the deploy share the
  same ids and cannot be doubled.
- The template is taken from that transaction's current values (who it is for from its beneficiaries; payer and account
  from its payment move, if any). Enabled means active; disabled means stopped.
- That transaction and every entry whose `parent_transaction_id` points to it get `repeat_id` set.
- Entries whose parent was already deleted (`parent_transaction_id` NULL) cannot be traced; they stay plain entries.
- The migration prints counts: repeats made (active and stopped) and entries linked.
- Downgrade puts the schedule back on each repeat's first linked entry (the oldest one) and rebuilds the parent links.
  Changes made to a repeat after the upgrade come back only as far as that entry can hold them.

### Server

- **Making an entry with Repeat on** (`POST /api/transactions` and the batch route, same `recurrence` input as today):
  creates the repeat from the entry's values, then the entry, linked. Pointer = the entry's date.
- **Editing an entry** only changes that entry. A `recurrence` field sent on update is ignored.
- **Deleting an entry** only deletes that entry. The repeat keeps going.
- **New routes, per book** (same book access as entries):
  - list the book's repeats (active first, then stopped and ended), each with a short schedule summary and the date of
    the next copy (none if stopped or ended);
  - get one repeat;
  - change one: any of amount, category, account, currency, note, who it is for, schedule, end date. A schedule change
    sets the pointer so the past is not back-filled (`rearmed_recurrence_pointer`, as today). Other changes leave the
    pointer alone. A stopped or ended repeat cannot be changed;
  - stop one. The person who set it up gets the "stopped" notice (today's `recurring_transaction_disabled`).
- **A repeat paid from a member's own account:** only that member may change it; anyone else allowed to change entries
  may only stop it. (Today someone else may stop it but not change its schedule, and an admin's amount edit quietly
  ends the payment from the member's account. This makes the rule one line.)
- `disable-recurrence` and `disable-parent-recurrence` are removed; the preview route stays.
- **The 06:00 job** reads active repeats instead of recurring entries. On reaching the end date the repeat becomes
  ended, and the notice is sent as today.
- **Entries** in responses carry `repeat_id` instead of `recurrence` and `parent_transaction_id`.
- **Notices** keep their types and settings. "Created" still links the new entry. "Ended" and "stopped" link the repeat
  (`repeat_id`) and open it in the app. Older notices with only an entry link still open the entries list as today.

### App

- **Entries screen app bar:** a Repeats button (repeat icon), in both personal and family books. It opens the Repeats
  list for the current book.
- **Repeats list:**

  ```
  Repeats
  Active
    Rent              K300,000   Monthly on the 1st    next: 1 Jan
    Netflix             $15.99   Monthly on the 12th   next: 12 Dec
  Stopped
    Gym                K50,000   Weekly on Monday      stopped 3 Nov
    Phone bill         K10,000   Monthly on the 20th   ended 20 Oct
  ```

  In a family book, each line also shows who set it up. An empty state explains that turning on Repeat when adding an
  entry creates one.
- **One repeat:** its template and schedule, editable for those allowed (the same pickers as adding an entry, plus the
  existing Repeat sheet for the schedule and end date). A "Stop repeat" button with a confirm. A note says changes
  apply from the next copy. A link shows the entries it made (the entries list filtered to this repeat).
- **Adding an entry:** the Repeat switch and sheet stay as today.
- **Editing an entry:** the Repeat row and the "made by a repeat" cards go. An entry with `repeat_id` shows one line,
  "Part of a repeat · Monthly on the 1st ›", that opens the repeat. Saving never touches the repeat.
- **Deleting an entry that is part of a repeat:** the confirm adds one line, "The repeat keeps going. You can stop it in
  Repeats."
- **Notices:** "ended" and "stopped" open the repeat.

### Edge cases (settled after the builder check; each marked as the controller's call unless the code already decides)

- **Account deleted.** An account can only be deleted while it has no entries (`accounts/service.delete`), but a repeat
  can still point at one (its entries were deleted). *Call:* the repeat's account link (and a paid repeat's
  pay-from account) is set to empty when the account goes. Copies then use the book's default account in the currency,
  the same as an archived account; a paid repeat is then paid from the wallet alone.
- **Category deleted.** Categories are only hidden, never deleted (category IDs work), so the repeat's category link
  is a plain required link.
- **The member who set it up leaves the family.** As today: copies keep being made. Only the owner and admins can
  then change or stop it. Notices go to the member who set it up only while they are an active account member
  (`_notice_recipient`), else nobody. `added_by_member_id` is cleared if the member row is deleted, like entries.
- **Ended repeats.** *Call:* an ended repeat can be brought back by moving its end date later. It becomes active again
  and the pointer is set so the past is not back-filled (as for a schedule change). A stopped repeat cannot be changed
  or restarted.
- **Start and pointer.** As today: the start is the first entry's date and time; the pointer starts at that date, so
  the first copy is the next occurrence after it (a future-dated first entry gives copies only after that date). A
  schedule change re-arms the pointer from the later of the pointer and the start, through today
  (`rearmed_recurrence_pointer`). "Next copy" in the list is the next occurrence after the pointer, or none.
- **Deleted copies are not made again.** The job only makes copies dated after the pointer, and the pointer has
  already moved past every copy it made, so deleting any entry (a copy or the first one) never brings it back. A test
  pins this.
- **Migrated stop dates.** *Call:* the old data has no "stopped on" date, so migrated stopped repeats have none, and
  the list shows just "Stopped". A migrated repeat whose end date has already passed becomes ended, with that end date.
- **A copy that has its own schedule** (possible through the API, not the app). *Call:* in the migration, a
  transaction with a schedule always becomes the first entry of its own repeat, and links to that one, not to the
  repeat it was copied from.
- **Read-only family.** The Repeats button and list still show. The repeat screen offers Stop to those allowed, and
  nothing else.

### Settled while planning (from the code map)

- **A new repeat's id is its first entry's id**, the same as for migrated repeats. "The first entry" is then always
  the entry whose id is the repeat id, and the duplicate guard ignores it.
- **The repeat stores its own payer and pay-from account.** Today's check that the first bill's payment matches the
  bill's amount goes away: only the payer can change a paid repeat, so a raised amount keeps paying from their account.
- **A family placeholder tagged by a repeat can't be deleted**, the same as one tagged on an entry.
- **Notices.** Older "ended" and "stopped" notices link an entry id. For migrated repeats that id is also the repeat's
  id, so the app tries to open the repeat and falls back to the entries list if there's none.
- **Deploy:** two migrations (the copy, then the column drop) with the server, then restart the server straight away,
  then the app. The first migration prints how many repeats it made, by status, and how many entries it linked.

## Left to the builder

Table, column and route names; how the list and filter are paged; how the schedule summary is worded (reuse
`RecurrenceConfig.getDisplayText`); the migration's SQL; how the e2e and Flutter tests are split.
