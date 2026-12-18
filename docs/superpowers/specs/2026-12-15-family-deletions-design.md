# Family book deletions — design

> Amended 2026-12-18: an admin deletes another member's paid bill only once that member has left (payment stays, `payment_removed` false); see docs/superpowers/specs/2026-12-18-family-entry-rights-design.md.

Date: 2026-12-15. Built after plan history, on top of the `plan-history` branch (both add a migration; stacking them
keeps one migration chain). Schema-review item: "no deletion history in family books".

## Why

In a family book several people write to the same money record. Today every delete is a hard `DELETE`: when a
member deletes an entry, a family-wallet move, a goal (with all its "who added money" history) or a budget, the row is
gone and nobody else in the family can see that it existed, what it was, or who removed it. For a shared household
record that is a trust problem ("where did my 50,000 K entry go?") and a support problem (no way to answer it).

The family-book design already treats history as precious ("Lost history" is an anti-goal: leaving must not delete or
rewrite history). Deletes are the remaining hole.

The owner asked for the proper long-term structure and opted out of design questions; every "how" choice is my call.

## Goals

1. Every delete of a shared item in a family book leaves a permanent record: what it was (a full snapshot), who deleted
   it, and when.
2. Every active family member can see a "Deleted items" list for their family book, newest first, and open one to see
   what it was.
3. Live tables and every sum, budget, report, AI input and balance stay exactly as they are (deleted data is out of
   them, as today).
4. The record is detailed enough that a later "restore" of the family side could be built from it without guessing.
   The personal side of a bill a member paid from their own account is deliberately not recorded (privacy beats
   restore completeness): a restore would re-create such a bill and ask the payer again how it was paid.

## Non-goals

- No restore/undo in this project (the snapshot keeps the door open; restoring an entry correctly means re-creating
  moves, account legs and goal allocations, which deserves its own design).
- No edit history (who changed an amount). Possible follow-up; the table is not shaped to block it. This includes
  switching a bill from "paid from my own account" back to the family wallet, which today silently removes that
  payment's family-wallet leg: an edit, so out of scope here, listed as a known gap for an edit-history project.
- No notifications on delete (the family-book design's "no per-entry notifications" stands).
- Personal books: a person deleting their own data needs no trace for anyone else; nothing changes there.
- Deleting the whole family: everything goes for everyone, by design and with the owner's typed confirmation; no
  trace (there is no one left to show it to).
- Insights / custom reports deletes (AI output, admin-only in a family), repeat "stop" (already visible: stopped
  repeats stay listed), member removal and leaving (already kept as `former` members).

## Anti-goals

- Soft-deleted rows lingering in live tables, so that some query somewhere forgets `deleted_at IS NULL` and a deleted
  entry comes back into a total.
- A delete that succeeds while its record fails to write (or the reverse): the record and the delete are one
  transaction.
- Showing a deleted personal-book item, or anything from another family, to anyone.
- Losing the record when the person who deleted it later leaves or deletes their account.

## Approaches considered

1. **Soft delete** (`deleted_at` / `deleted_by` on transactions, goals, budgets, moves). Keeps rows in place, restore
   is trivial — but every read path (lists, sums, budgets, reports, AI context, balances, goal allocations, exports,
   admin money) must filter, forever, and the anti-goal above is one forgotten filter away. Rejected.
2. **Per-table archive tables** (`deleted_transactions`, `deleted_goals`...) mirroring each schema. Strong typing, but
   every schema change must be repeated in the mirror, and four new tables for one feature. Rejected.
3. **One append-only `book_deletions` table with a JSON snapshot (chosen).** Live tables untouched; one place to read;
   the snapshot is the item as the family already sees it (the API fields, plus the display names they refer to), so the app can render it
   with the widgets it has and a later restore has everything. The cost: snapshots are not schema-checked — acceptable
   for a read-only record, and the snapshot carries a `version` number.

## Design

### Table `book_deletions`

| column | type | notes |
|---|---|---|
| id | Text PK | |
| book_id | Text FK books CASCADE, indexed with deleted_at | goes when the family book goes |
| item_type | Text NOT NULL | CHECK in ('entry','move','goal','budget') |
| item_id | Text NOT NULL | the deleted row's id (no FK — it is gone) |
| deleted_by_member_id | Text NOT NULL FK family_members CASCADE | member rows are never deleted while the family exists (leaving and account deletion turn them `former`; only untagged placeholders are deleted, and a placeholder cannot delete anything), so this always resolves. The list shows the member's *current* display name, like everywhere else in the app (admins can rename former members) |
| deleted_at | TS NOT NULL default now() | |
| title | Text NOT NULL | one-line label for the list (entry: description or category name; goal/budget: its name; move: "Moved to/from family wallet") |
| amount | MONEY NULL | entry/move amount, goal saved total, budget total |
| currency | Text FK currencies NULL | |
| snapshot | JSONB NOT NULL | `{"version": 1, "item": <API shape>, ...related}` |

Index (book_id, deleted_at DESC, id DESC) for the paged list.

Rows are only ever inserted (no update/delete endpoint). They go only when the family book goes.

### What is recorded, per delete path (family books only)

| path | item_type | snapshot holds |
|---|---|---|
| `DELETE /api/transactions/{id}` | entry | the entry's fields as `GET /api/transactions` returns them, built from a fresh read under the money lock, **without** the caller-dependent `paid_from_account_id`; plus resolved names for display (category name, for-whom member names, the family wallet's name when the account is the wallet). For a bill a member paid from their own account: `paid_by` {member_id} and `payment_removed` (true when the payment move went with it — today only when the payer deletes their own bill; false when an admin deletes it and the move stays), never the personal account |
| `DELETE /api/moves/{id}` for a `family_wallet` move (the only family kind that route deletes) | move | kind, amount, currency, date, direction (into / out of the family wallet), which member made it. The family book comes from `moves._family_book(person)` (the route has no book context). Never the member's personal account name or balance |
| `DELETE /api/goals/{id}` | goal | the goal as the API returns it, plus its full money history (`GET /api/goals/{id}/history` shape) — this is the history that is lost today |
| `DELETE /api/budgets/{id}` | budget | the budget as the API returns it, with its category lines |

The record is written in the same transaction as the delete, by one helper (`record_deletion(book_id, member_id,
item_type, item_id, title, amount, currency, snapshot)`; the database helpers join the ambient `transaction()` through
their ContextVar, so no connection is passed), called only when the book is a family book. Entry and move deletes
already run inside a transaction under the money lock. Goal and budget deletes today run statement by statement: they
are wrapped in one `transaction()` (the goal delete also under the book's money lock, so a concurrent Add/Withdraw
cannot slip past the snapshot). If the snapshot cannot be built, the delete fails (anti-goal: no silent hole). The
existing permission rules decide who may delete; this project does not change them.

### Who can see it

`GET /api/family/deletions?limit=&before=`: the caller's family book whatever the app's current book is (like
`/api/family/breakdown` and `/spending`), 404 `no_family` outside a family. Any active member of the family (owner,
admin, member), including when the family is read-only. Newest first, paged by (deleted_at, id). Each row: id,
item_type, title, amount, currency, deleted_at, deleted_by {member_id, display_name (current)}, snapshot. Admin panel:
nothing in this project.

### App

- Family screen: a "Deleted items" row (with the count of the last 30 days when non-zero) opening a list screen.
- List: one line per record — icon by type, title, amount, "Deleted by {name} · {date}". Tapping opens a read-only
  detail sheet showing the snapshot the way the item looked (entry: category, amount, date, note, added by, for whom;
  goal: target, saved, its money history; budget: period, total, category lines; move: amount, direction, who).
- English and Myanmar strings (Myanmar to be checked by a native speaker with the other pending strings).
- Nothing changes in the delete flows themselves, except the delete confirmation in a family book says it will be
  listed under Deleted items for the family (so nobody is surprised).

### Migration

One revision after the plan-history revision (this project is built after plan history, on its branch tip, so its
`down_revision` is plan history's): create `book_deletions` and its index. No backfill (past deletes are
gone). Downgrade drops the table.

### Tests

- e2e `test_family_deletions.py`: each of the four paths records exactly one row with the right fields and snapshot,
  in the same transaction (a forced failure leaves neither); personal-book deletes record nothing; moves between two
  personal accounts record nothing; every active member sees the list, former members and outsiders do not, another
  family's records never leak; paging; the record survives the deleter leaving and deleting their account (still
  listed, with the former member's current name); an admin deleting a bill another member paid from their own account
  (payment stays, `payment_removed` false) vs the payer deleting it (`payment_removed` true); deleting the family
  removes its records; snapshots never contain a member's personal account names
  or balances; up-down-up migration.
- Flutter tests for the list and detail rendering of each type, empty state, and paging.
- Full backend suite and app tests unchanged otherwise.

## Left to the builder

Exact snapshot keys beyond those listed (follow the API response models); the screen's layout within the lines above;
the page size (suggest 30); where the helper lives (`families/` package).
