# Entry fixes: second delete answers 404, account checks under the money lock

> Amended 2026-12-18: D5's open product question is answered in docs/superpowers/specs/2026-12-18-family-entry-rights-design.md.

Owner's request (2026-12-17): "fix those small issues" — (1) a second delete of an entry answers 500 instead of 404;
(2) check whether other writers of an entry's payment link / account can race with delete/edit, and fix what is real.
The investigation below (read-only, at 1b0ad07) found the payment link safe, and 7 races around the *account* an entry
or leg is written to (R1-R7), plus one non-race bug in recurring copies.

## Decisions (my calls under the owner's standing "choose what is best long term")

- D1. Delete re-reads under the lock and answers 404 "Transaction not found" when the entry is gone; the `deleted == 0`
  branch answers the same 404; the goal-allocation guard and snapshot use only the fresh entry. No app change needed
  (the app already shows any non-200 message).
- D2. Every writer that puts an entry or leg on an account re-checks that account (exists, in the book, not archived,
  same currency) *under the personal book's money lock* — the lock account currency change and delete already take:
  R1 entry edit (target account), R2 personal create (add the lock), R3 batch create, R4 set-balance (re-read; 404
  `account_not_found` if gone, fresh currency), R5 recurring copies (add the lock), R6 paid recurring copies (re-read the
  payer's account under the locks; if gone/archived/other currency, insert the copy without the payment, as
  `repeat_payer` would), R7 archive/restore takes the personal lock.
- D3. A re-check that fails answers what the existing pre-lock check answers for that case (same code/status/message);
  no new error strings. Existing pre-lock checks may stay as a fast early answer.
- D4. Recurring copies also require the account's currency to equal the repeat's currency (non-race bug); when it does
  not (or the account is gone/archived), the copy falls back to the default account as the archived case does today.
- D5. Out of scope, noted: a book deleted while a request waits for its lock gives a 500 (`LookupError` in
  `books_db.money_lock`); data stays right. The admin-deletes-a-bill-another-member-paid behaviour (payment move kept)
  is a product question for the owner, unchanged here.

## Tests

e2e, deterministic, using the existing pause point in `e2e/stubenv.py` (extend it to wrap the account-check function
the request calls before the lock): hold a request after its first account check, change the account's currency (or
archive/delete it) in another request, release, and assert the request is refused with the existing answer and no row
was written on the changed account. Plus: a double delete answers 404 (never 500 or 400); a recurring copy whose repeat
account changed currency lands on the default account.

---

## Investigation findings
## 1. A second delete answers 500, not 404

Route: `backend/transaction_routes.py` `delete_transaction`, lines 1050-1111.

- **The entry is already gone at the first read** (a delete after the first one has committed): line 1058 reads None,
  so lines 1060-1064 answer **404 "Transaction not found"**. That case is fine.
- **The entry disappears between the first read and the re-read under the lock.** This is the real case: a double tap, two
  devices, or the app retrying while the first delete still holds the lock. Both requests pass line 1058. The second one
  waits on `_money_locks` (1073). After the first commits:
  - 1074 `fresh = None`, so 1075 `paying = None` and the retry branch 1076 is skipped.
  - 1081 `_ensure_goal_allocations_covered(book.id, fresh or transaction, None)` runs on the **stale** `transaction`.
    For a deleted *inflow* in a book with money allocated to goals, it subtracts the amount a second time. Because the
    balance already lacks it, this can answer a wrong **400 "would make your available balance negative"** before the
    500 is even reached.
  - 1086 `snapshot = None` (guarded by `and fresh`).
  - 1088 `deleted = delete_transaction(...)` = **0**.
  - 1089 and 1091 are skipped, and the lock block commits nothing.
  - 1103-1107: **`if deleted == 0: raise HTTPException(500, "Failed to delete transaction")`**. This is the 500.

How other routes in this file answer a missing entry:
- `get_transaction` (916-917), `update_transaction` before the lock (933-934), the re-read under the lock (1013-1014)
  and "deleted meanwhile" after the write (1040-1041) all answer `HTTPException(404, "Transaction not found")`.

What the app expects (`frontend/lib/providers/transaction_provider.dart` 195-214, `api_service.dart` 1445-1453):
- Only 200 counts as success. Any other status becomes `writeError` text, with `writeErrorCode` (only
  `entry_changed` is special-cased in `edit_transaction_screen.dart` 1345).
- So a 404 shows "Transaction not found" instead of "Failed to delete transaction". Nothing in the app depends on the
  500.

**Minimal fix:** mirror the edit route's re-read check, right after line 1074:

```python
            fresh = await transactions_db.get_transaction(transaction_id, book.id)
            if fresh is None:  # deleted meanwhile (a second tap, another device): nothing to do
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
```

Then:
- `fresh or transaction` at 1081 and 1109 can become `fresh`, and `and fresh` at 1087 can be dropped. This also removes
  the spurious goal-allocation 400.
- Turn the `deleted == 0` branch (1103-1107) into the same 404 rather than 500, belt and braces. Under the lock,
  `fresh` non-None means the delete removes 1 row, because every other deleter of a non-leg entry holds this book's
  row lock.
- Raising inside the `async with` rolls back an empty transaction, exactly as the edit route does at 1014.
- Optional app nicety: treat a 404 on delete as "already gone" and remove the row locally. This is not needed for
  correctness.

Related 500 (aside): if the whole book is deleted while a delete or edit waits for the lock (family deleted, or the
payer's account deleted), `books_db.money_lock` raises `LookupError("no book â€¦")` (`sql/books.py` 119-120). There is no
handler for it, so the answer is 500. The data stays right, because the books-row `FOR UPDATE` serialises with the
cascade.

## 2. Every writer of `transactions.paid_by_move_id` / `transactions.account_id`, plus move and account deletes

### Facts from `backend/sql/tables.py`
- 105: `account_id` FK to `accounts.id` has **no ON DELETE** (NO ACTION). An account with entries cannot be deleted, so
  the database itself makes "entry on a deleted account" impossible. The losing writer gets SQLSTATE 23503, which
  `main.py` 309-322 turns into a **500**.
- 107: `move_id` FK to `money_moves` is **CASCADE**: deleting a move deletes its legs.
- 109: `paid_by_move_id` FK to `money_moves` is **SET NULL**: deleting a payment move unlinks the bill.
- `money_moves` has no book FK. `created_by` is SET NULL on user delete. Book, family and user deletes never delete
  moves.
- Money lock: `utils.get_book_money_lock` / `get_books_money_locks` (utils.py 232-254) take the in-process lock, then
  `SELECT books â€¦ FOR UPDATE` (sql/books.py 117-121), all in one transaction.
  - `_money_locks(book, payment)` (transaction_routes.py 700-705) takes the entry's book, plus the caller's personal
    book when they paid the bill.
  - A personal entry's edit or delete takes only the personal book's lock.

### Table

| # | Path | file:line | Lock held | Race? | Scenario | Proposed fix |
|---|---|---|---|---|---|---|
| A | Entry delete (drops the payment via `drop_family_payment`, which sets `paid_by_move_id` NULL through the cascade) | transaction_routes.py 1071-1099 | `_money_locks(book, payment)`: family book (+ payer's personal book) | No (data); 500 bug in Â§1 | Re-reads under the lock and retries for the personal lock | Â§1 |
| B | Entry edit: writes `account_id` (1035, from `for_update` at 981); sets `paid_by_move_id` via `attach` (1025); drops (1028) or syncs (1030) the payment | transaction_routes.py 965-1038 | `_money_locks(book, payment or attach)`; re-checks the entry's own `paid_by_move_id`/`account_id` (1012-1017) | **Yes, personal book (R1)** | The *target* account is checked only before the lock (981, `_checked`). 1) PUT /transactions/E `{account_id: Y}`: Y is USD like E, so the check passes. 2) PATCH /accounts/Y `{currency: EUR}` takes the personal lock: `has_entries(Y)` is false, so Y becomes EUR; commit. 3) The edit takes the lock; `fresh.account_id` is still X, so there is no 409, and it writes `account_id=Y`. **Result: a USD entry on an EUR account; Y's balance and `currency_balances` add USD into EUR.** If Y was *deleted* in step 2: FK 23503, so 500 (no bad row). If Y was *archived* (no lock, see R6): the entry moves onto an archived account. | Inside `async with _money_locks(...)`, after the `fresh` check, recompute `new_account = await entry_accounts.for_update(book, fresh, named, new_currency)` (it re-reads Y) and set `update_data["account_id"]` from that (move lines 981-983 under the lock). The personal book's lock is the one account update and delete already take. The family wallet and payer paths already re-check under the lock (`_start_payment` / `sync_family_payment` call `for_create` inside). |
| C | Personal entry create: inserts `account_id` | transaction_routes.py 774 (check), 804-810 (insert) | **None** (only `db_transaction()`) | **Yes (R2)** | 1) POST /transactions `{account_id: Y, currency: USD}`: `for_create` passes. 2) PATCH /accounts/Y currency EUR under the personal lock: `has_entries(Y)` is false (the insert has not happened, or is uncommitted; its FK KEY SHARE lock does not block a non-key UPDATE); commit. 3) The insert commits. **USD entry on an EUR account.** Delete instead of the currency change: 23503, so 500. | Wrap the non-paying branch in `async with get_book_money_lock(book.id):` (the personal book) and re-run `account_id = await entry_accounts.for_create(book, transaction_data.account_id, transaction_data.currency, own_account=True)` inside it before the insert. The paying branch (`create_family_payment`) already does this. |
| D | Batch create: inserts `account_id` for N entries | transaction_routes.py 1356 (check), 1401-1409 (insert) | `get_book_money_lock(book.id)`, but accounts are checked **before** it | **Yes (R3)** | Same as R2: 1356 checks Y, then the account PATCH changes Y to EUR, then 1405 inserts USD entries on Y. | Re-run `accounts = [await entry_accounts.for_create(...) â€¦]` inside the `async with get_book_money_lock(book.id)` at 1401 and put the results into the docs before `insert_many`. The moves in the same batch already re-check (`write_own_move` â†’ `resolve_own` under the lock). |
| E | Account set-balance: inserts a correction entry with `account_id` | accounts/service.py 192 (read), 196 (lock), 206 (uses `account["currency"]`) | `get_book_money_lock(book.id)`, but the account is read **before** it | **Yes (R4)** | 1) PUT /accounts/Y/balance reads Y (USD). 2) PATCH Y currency EUR (lock, no entries; commit). 3) Under the lock: diff = target - opening; it inserts a **USD correction on the EUR account**. If Y was deleted: 23503, so 500. | Under the lock, re-read `account = await accounts_db.get_account(account_id)` and refuse 404 `account_not_found` if it is None (or no longer in `book.id`); use its fresh currency. |
| F | Recurring copy (not paid): inserts `account_id` = the repeat's account | recurring_transaction_service.py 267-273 (check), 305-308 (insert) | **None** | **Yes (R5)**, plus a non-race bug | Bug: 272 checks only `archived_at`, never the currency. `repeats.account_id` survives an account currency change (`accounts/service.update` checks `has_entries` only), so after the repeat's entries are deleted or moved off Y and Y is switched to EUR, every later copy (USD) lands on EUR Y. Race: same as R2 between 271 and 306. If Y is deleted: 23503, so this repeat's run fails and is logged (400-402), then retried next run. | 272: also require `account["currency"] == repeat["currency"]`. Insert under `get_book_money_lock(repeat["book_id"])`, re-reading the account inside (fall back to `account_id=None`, the default account, as today). |
| G | Paid recurring copy: inserts the copy, the payment legs (`account_id` = payer's own account and the wallet) and sets `paid_by_move_id` | moves.py 374-389 (`insert_paid_repeat`); source account checked in `repeat_payer` 363-371 | `get_books_money_locks((family book, payer's personal book))` at 380, but the source account is checked **before** it | **Yes (R6)**, narrow | 1) The job's `repeat_payer` reads payer account Y (USD, not archived). 2) The payer archives Y (no lock), or changes its currency (only possible if Y has no entries) under the personal lock. 3) 380-384 writes the out-leg on Y: the payment comes from an archived account, or **a USD leg sits on an EUR account**. If Y was deleted: 23503, so the copy is rolled back and logged. `paid_by_move_id` itself is safe: the copy is inserted and linked in one locked transaction and is invisible until commit. | In `insert_paid_repeat`, under the locks, re-read `source = await accounts_db.get_account(source["_id"])`. If it is None, archived or in another currency, insert the copy without a payment (wallet only), as `repeat_payer` would have decided. |
| H | Family payment create: inserts the bill with `account_id`=wallet and `paid_by_move_id` | moves.py 284-300 | `get_books_money_locks((family, personal))` at 291; the account is re-checked under it (`_start_payment` â†’ `for_create`, 276) | No | The new row is invisible until commit, and the account is re-checked under both locks. | n/a |
| I | Attach payment (recorder switches a wallet bill to their own account): sets `paid_by_move_id` | moves.py 303-309, called at transaction_routes.py 1025 | both locks (`_money_locks(book, attach)`), account re-checked inside `_start_payment` | No | A concurrent delete or edit holds the family lock and re-reads `paid_by_move_id`, so it gets 409 or a retry. | n/a |
| J | Sync payment: writes the out-leg's `account_id` (`pay_from`) and the in-leg's (wallet in the new currency) | moves.py 322-347, called at transaction_routes.py 1030 | both locks; `pay_from` re-checked under them (334) | No | n/a | n/a |
| K | Drop payment: deletes the payment move, which removes its legs (CASCADE) and sets the bill's `paid_by_move_id` NULL | moves.py 350-354, called at transaction_routes.py 1028, 1090 | both locks (only reached with `payment`/`paying` set) | No | The only code that deletes a `family_payment` move. | n/a |
| L | Undo move: deletes a move (legs CASCADE) | moves.py 211-251 | `get_books_money_locks(legs' books)` at 236 | No | Refuses `kind == family_payment` (224; kind is immutable), so it never deletes a move that a `paid_by_move_id` points to. | n/a |
| M | Create move / batch own move: inserts legs with `account_id` | moves.py 177-195 (lock 187), 165-174 (inside batch lock 1401) | both books' locks; accounts re-read by `_resolve` under them | No | n/a | n/a |
| N | Account delete | accounts/service.py 177-184 | personal lock (180) + `has_entries` | No (data) | The FK (NO ACTION) makes an entry on a deleted account impossible. Against the unlocked or pre-checked writers (C, D, E, F, G, and B's target), one side gets 23503, which becomes 500. Fixing R1-R5 turns those into a clean 422 `account_invalid` / 404. | Nothing extra needed once B-G re-check under the personal lock. |
| O | Account currency change | accounts/service.py 132-155 | personal lock (144) + `has_entries` | It is the other half of R1-R6 | Correct by itself; unsafe only because those writers check the account outside this lock. | Fixed by the B-G fixes. |
| P | Account archive / restore | accounts/service.py 167-174 | **None** | **Yes (R7)**, low severity | Any writer that checked "not archived" before its write (B target, C, D, F, G) can put a new entry or leg on an account archived meanwhile. Balances stay right; this breaks only the rule that a new entry never uses an archived account. | Wrap it in `async with get_book_money_lock(user["personal_book_id"]):`, so it serialises with the re-checks added for B-G. |
| Q | Delete account (user) â†’ personal book cascade (its entries, accounts, and payment out-legs) | sql/users.py 217 via auth_routes.py 577-, admin_routes.py 1046- | none explicitly, but the cascaded `DELETE books` row waits for any money lock's `FOR UPDATE` on that row | No | Serialised by the books-row lock. A family bill keeps `paid_by_move_id` to a move whose out-leg is gone (by design, like `move_gone`). `created_by` becomes NULL, so nobody is the payer any more. | n/a (the in-flight request may 500 via LookupError, see Â§1 aside) |
| R | Delete family (owner, or last member's account delete) â†’ family book cascade (bills, in-legs, wallets) | families/service.py 233, 406; sql/families.py 34 | same books-row serialisation | No | Payment moves and out-legs stay in personal books (by design). | n/a |
| S | Family member flows: remove, leave, transfer, placeholder delete | families/service.py 303-366, 371-414 | family row lock (`lock_family`), not the money lock | No | They write only `family_members` (`set_former`, `delete_member` for untagged placeholders, which never add entries). They never touch `paid_by_move_id` or `account_id`. `payer_move` reads the member from the request's `Book`, so at worst a delete or edit by someone removed mid-request completes; its writes stay consistent. | n/a |
| T | repeat_routes.py (edit repeat account / payer) | repeat_routes.py 131-147 | n/a | n/a | Writes `repeats.account_id` / `pay_from_account_id` only, never `transactions`. Its values feed F and G, which are fixed there. | n/a |

### Aside (design, not a race)
An admin or owner deleting a family bill that *another* member paid holds only the family lock (`payer_move` returns
None for a non-payer). The bill goes; its `family_payment` move and both legs stay. The wallet keeps the money, the payer
keeps the outflow, and the payer cannot undo it (`undo_move` refuses `move_is_payment`). The e2e test "delete: admin"
(test_entry_races.py 146-148) treats this as intended. It is worth a product decision, not a lock fix.
