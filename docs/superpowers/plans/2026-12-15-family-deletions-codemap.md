# Family book deletions - code map

Spec: `docs/superpowers/specs/2026-12-15-family-deletions-design.md`. Plan: `docs/superpowers/plans/2026-12-15-family-deletions.md`.
Paths are repo-relative. Line numbers are as of `da550ad` on branch `plan-history`.

- This project starts after plan history's Tasks 1-6. Those tasks change `backend/sql/users.py`, `backend/sql/families.py:42-102`, `auth_routes.py`, `admin_routes.py` and `subscription_service.py`, so lines there may have moved: find them by name.
- Alembic head after plan history: `c3e7a1f5b9d2` (`backend/alembic/versions/20261215_c3e7a1f5b9d2_plan_history.py`). The new revision is `d4f8b2a6c9e1` (`20261215_d4f8b2a6c9e1_book_deletions.py`).
- Tool note: use the Read/Grep/Glob tools or PowerShell. Git Bash crashes on this machine.

## 1. Database

| Where | What | Task |
|---|---|---|
| `backend/sql/tables.py:20-27` | naming convention (`ck_%(table)s_%(name)s`, `fk_%(table)s_%(col)s_%(ref)s`, `pk_%(table)s`) | 1 follows |
| `backend/sql/tables.py:29-31` | `TS`, `WALL_CLOCK`, `MONEY = Numeric(18, 2)` | 1 uses |
| `backend/sql/tables.py:42-44` `_book_fk(index=True)` | book FK, CASCADE; pass `index=False` (the composite index leads with book_id, as `accounts` does at `:149-150`) | 1 |
| `backend/sql/tables.py:206-220` | `family_members` (never deleted while the family exists, except untagged placeholders) | 1 FK target |
| `backend/sql/tables.py:142`, `:332` | house style: an index on each FK to `family_members` ("the SET NULL FK's index") | 1 follows |
| `backend/sql/tables.py:376-383` | `budget_alerts`, the last book-data table; put `book_deletions` right after it | 1 |
| `backend/sql/tables.py:781-792` | `currencies` (FK target of `currency`) | 1 |
| `backend/alembic/versions/20261213_a4e7c2d9b1f6_budget_alerts.py` | new table with written-out constraints and `op.f()` names; downgrade drops it | 1 copies |
| `backend/alembic/versions/20261215_c3e7a1f5b9d2_plan_history.py:17-18` | `revision = 'c3e7a1f5b9d2'`: the new `down_revision` | 1 |
| `e2e/pgcompat.py` `reset_postgres` | TRUNCATEs every `metadata` table, so the new table is reset for free | none |

## 2. Transactions and money locks

| Where | What |
|---|---|
| `backend/sql/db.py:10-13` | every helper inside `transaction()` joins it (the ContextVar `_current`, `:37`); nested blocks are savepoints |
| `backend/sql/db.py:113-127` `transaction()` | Task 1 adds `in_transaction() -> bool` next to it |
| `backend/sql/books.py:108-121` `money_lock(book_id)` | opens `transaction()` and takes the books row `FOR UPDATE` |
| `backend/sql/books.py:64-65` `family_book_id(family_id)` | the family book id (Task 4) |
| `backend/utils.py:232-238` `get_book_money_lock(book_id)` | in-process lock, then `books_db.money_lock`: one transaction (goal delete, Task 3) |
| `backend/utils.py:241-254` `get_books_money_locks(ids)` | several books, one transaction (move undo, a paid bill's delete) |
| `backend/sql/docs.py:29-33` `money()` | float -> Decimal cents for MONEY columns |

## 3. The four delete paths

### Entries: `DELETE /api/transactions/{id}` (Task 2)

| Where | What |
|---|---|
| `backend/transaction_routes.py:1021-1057` `delete_transaction` | reads the entry **before** the lock (`:1029`), `_not_a_move_leg` (`:1036`), `require_change_entry` (`:1037`), `payer_move` (`:1038`); inside `_money_locks` (`:1040-1047`): the goal-allocation guard, the delete, `drop_family_payment` when the caller paid it, the stale flag. `deleted == 0` -> 500 after the block (`:1049-1053`) |
| `backend/transaction_routes.py:600-616` `EntryPeople`, `_entry_people(book, docs)` | member id -> current name (former members included), entry -> for-whom ids, entry -> the caller's own paying account (payer only) |
| `backend/transaction_routes.py:623-656` `_transaction_response(t, people)` | the `GET /api/transactions` item shape; `paid_from_account_id` at `:655` is the caller-dependent field the snapshot drops |
| `backend/transaction_routes.py:679-684` `_money_locks(book, payment)` | one book's lock, or both books' when the caller paid the bill |
| `backend/transaction_routes.py:818-851` `get_transactions` | the list the snapshot's `item` mirrors |
| `backend/transaction_routes.py:51` | `from sql.db import transaction as db_transaction` (already imported) |
| `backend/sql/transactions.py:125-128` `get_transaction(id, book_id)` | the fresh read under the lock |
| `backend/sql/transactions.py:115-116` `delete_transaction` | returns the row count |
| `backend/sql/accounts.py:71-72` `get_account(id)` | the entry's account: name only when `kind == 'family_wallet'` |
| `backend/models.py` `TransactionResponse` | the item model (`model_dump(mode="json", exclude={"paid_from_account_id"})`) |

### Moves: `DELETE /api/moves/{id}`, `family_wallet` only (Task 2)

| Where | What |
|---|---|
| `backend/move_routes.py:32-36` | the route; no book context ("X-Book doesn't matter") |
| `backend/moves.py:51-56` `_family_book(person)` | the caller's family book whatever X-Book says, or None |
| `backend/moves.py:197-232` `undo_move(person, move_id)` | creator only (`:208`); `family_payment` refused (`:210-211`); `family_wallet` needs the caller's family book (`:215-220`); under `get_books_money_locks` (`:222-228`): re-reads the legs, then `delete_move` (legs cascade). The record goes right after `:228` |
| `backend/moves.py:111-120` `_leg` | a leg's fields; the family leg has `added_by_member_id` = the mover |
| `backend/moves.py:293-300` `payer_move(book, entry)` | the bill's payment move, only when the caller recorded the bill and made the move |
| `backend/moves.py:331-335` `drop_family_payment` | removes the payment move and its legs |
| `backend/sql/transactions.py:131-139` `get_move`, `move_legs` | move row and legs (`transaction_doc` shape, with `book_id`, `type`, `amount`, `currency`, `date`, `description`, `account_id`) |
| `backend/sql/tables.py:170-178` `money_moves` | kinds `own_accounts`, `family_wallet`, `family_payment` |

Not recorded (out of scope): `own_accounts` undos, `drop_family_payment` (its bill's record covers it), `insert_paid_repeat`.

### Goals: `DELETE /api/goals/{id}` (Task 3)

| Where | What |
|---|---|
| `backend/goal_routes.py:431-460` `delete_goal` | no transaction, no lock today: read (`:439`), delete (`:449`), stale flag (`:455`) |
| `backend/goal_routes.py:186-214` `get_goal` | builds `GoalResponse` inline; the same block is repeated at `:138-155`, `:291-305`, `:415-429`. Task 3 extracts `_goal_response` |
| `backend/goal_routes.py:217-246` `get_goal_history` | `GoalHistoryResponse`; names from `families_db.list_members` (`:231`); `limit` capped at 50 (`:220`) |
| `backend/goal_routes.py:308-392` `contribute_to_goal` | Add/Withdraw under `get_book_money_lock` (`:324`): the race the goal delete must serialise with |
| `backend/sql/goal_entries.py:31-35` `list_entries(goal_id, limit, offset)` | newest first, `(created_at, id)` desc; Task 3 adds `all_entries(goal_id)` |
| `backend/sql/goals.py:38`, `:73-74` | `get_goal` (computes `current_amount`), `delete_goal` |
| `backend/goal_models.py:47-72` | `GoalResponse`, `GoalEntryResponse`, `GoalHistoryResponse` |

### Budgets: `DELETE /api/budgets/{id}` (Task 3)

| Where | What |
|---|---|
| `backend/budget_routes.py:488-525` `delete_budget` | no transaction today; a blanket `except Exception` turns any failure into 500 (`:521-525`). The transaction block must sit inside the `try`, so a failure still rolls back before the 500 |
| `backend/budget_routes.py:65-87` `_budget_response(b)` | the `GET /api/budgets/{id}` shape, with `category_budgets` lines |
| `backend/sql/budgets.py:286` `delete_budget` | returns the row count; the rollover child's parent link is SET NULL by the FK |

### Permission helpers (unchanged)

`backend/families/book.py:89-113`: `require_writable`, `require_admin`, `can_change_entry`, `require_change_entry`.

## 4. Family routes that ignore X-Book (Task 4)

| Where | What |
|---|---|
| `backend/family_routes.py:117-125` `/breakdown` | `family = book.family if book.is_family else await service.family_of(book.person)`: the pattern for `/deletions` |
| `backend/family_routes.py:128-145` `_spending_scope`, `/spending` | the same pattern; `refuse(person, 422, ...)` for bad input |
| `backend/family_routes.py:148-157` `/spending/person` | `refuse(person, 404, "not_found")`: the refusal reused for an unknown cursor |
| `backend/families/book.py:64-78` `get_book` | X-Book `family` outside a family: 409 `no_family` |
| `backend/families/service.py:50-62` `STATUS` | `"no_family": 409` ("one status for one code") |
| `backend/families/service.py:135-137` `family_of(user)` | the caller's family or 409 `no_family` (its docstring says 404; the map says 409) |
| `backend/families/service.py:174-195` `overview(user)` | `GET /api/family`; Task 4 adds `deletions_recent` |
| `backend/families/service.py:224-232` `delete_family` | cascades to the book, so to `book_deletions` |
| `backend/families/service.py:257`, `:301`, `:335`, `:369` | `update_member` (admins rename former members), `remove_member`, `leave`, `before_account_delete`: members become `former`, never deleted |
| `backend/sql/families.py:90-92` `list_members(family_id)` | every member, active and former |
| `backend/main.py` | `family_routes.router` is already included; nothing to register |

## 5. The Flutter app (Tasks 5-6)

| Where | What |
|---|---|
| `frontend/lib/models/family.dart:200-242` `FamilyOverview` | add `deletionsRecent` (from `deletions_recent`) |
| `frontend/lib/models/family.dart:138-152` `FamilyMemberRef.tryParse` | parses `deleted_by` |
| `frontend/lib/models/transaction.dart:86`, `goal.dart:41`, `goal_entry.dart:46-62`, `budget.dart:171` | `fromJson` of the snapshot items (`Transaction`, `Goal`, `GoalEntry`, `GoalHistoryPage`, `Budget`) |
| `frontend/lib/providers/family_provider.dart:48-81` | getters over the overview; add `deletionsRecent` |
| `frontend/lib/providers/family_provider.dart:94-117` `refresh()` | keeps what is shown while it reloads |
| `frontend/lib/services/api_service.dart:2739-2923` | the FAMILY section; `_familyUri` at `:2743`; add `getFamilyDeletions` after `getFamilyPersonSpending` (`:2909-2923`) |
| `frontend/lib/screens/family/family_screen.dart:37-59` | the screen's keys; add `deletedKey` |
| `frontend/lib/screens/family/family_screen.dart:69-78` `initState` | refreshes only when not loaded; Task 5 refreshes on every open |
| `frontend/lib/screens/family/family_screen.dart:385-405` | after the former-members card, before "Manage": the new "Deleted items" card |
| `frontend/lib/screens/family/family_screen.dart:212-220` | an `AppListRow` with subtitle and chevron that pushes a screen (the pattern) |
| `frontend/lib/screens/family/family_spending_screen.dart:15-40`, `:81` | the injectable `loader` typedef pattern for testable screens |
| `frontend/lib/screens/family/family_ui.dart` | `FamilySectionHeader`, `FamilyConfirmSheet`, `showFamilyError` |
| `frontend/lib/screens/goals/goal_entry_tile.dart:15-22` `GoalEntryTile` | one goal-history row (`showName: true` in a family) |
| `frontend/lib/utils/family_entries.dart:12-13` `showsFamilyBook`, `:43-50` `memberRefName`, `:18-21` `moveLabel` | family-mode test, names with "(former)", move labels |
| `frontend/lib/utils/category_names.dart:8-11` `categoryName(en, my, lang)` | the Myanmar category name when there is one |
| `frontend/lib/utils/money.dart` `formatMoney`; `frontend/lib/utils/date_format.dart` `AppDates.full` | amount and date text |
| `frontend/lib/services/localization_service.dart:1340-1427` | EN family strings (`transferToFamily` / `transferFromFamily` at `:1421-1422`, `wholeFamily` `:1401`, `addedByName` `:1417`) |
| `frontend/lib/services/localization_service.dart:2709-2797` | the same MY strings; new MY lines carry `// needs native review` (as at `:1678-1684`) |
| `frontend/lib/services/localization_service.dart:4224-4335` | the getters (`String x(int n) => translate('x').replaceAll('{n}', '$n')`) |

### Delete confirmations (Task 6)

| Where | Today |
|---|---|
| `frontend/lib/screens/transactions/edit_transaction_screen.dart:1241-1300` `_showDeleteSheet` | message `deleteConfirmMessage` at `:1262`, then the repeat note `:1263-1266` |
| `frontend/lib/screens/transactions/move_detail_view.dart:46-61` `_confirmUndo` | `FamilyConfirmSheet` with `undoTransferConfirm`; `t.moveKind` says `family_wallet` |
| `frontend/lib/screens/goals/goal_detail_screen.dart:550-590` `_showDeleteDialog` | `AlertDialog` content `deleteGoalConfirmation` at `:562` |
| `frontend/lib/screens/budgets/budget_detail_screen.dart:84-97` | the sheet's `deleteBudgetAlert` text |

### Flutter tests

| Where | What |
|---|---|
| `frontend/test/family_spending_test.dart:58-92` | `_Loader` + `_pump` with an injected loader: the pattern for the list screen |
| `frontend/test/family_api_test.dart:14-23`, `:82-91` | one `MockClient` per file, `http.runWithClient`, `SharedPreferences.setMockInitialValues({'access_token': 'tok'})` |
| `frontend/test/family_screen_test.dart:69-111`, `:231` | `_FakeFamily` (`debugApply(overview)`) and `_pump` for `FamilyScreen` |
| `frontend/test/family_entry_test.dart` | pumps `EditTransactionScreen` and `MoveDetailView` in both books (Task 6 adds the note checks there) |
| `frontend/test/family_budgets_goals_test.dart:207` `_pumpAs(tester, widget, mode:, role:)` | budget and goal detail in either book (Task 6) |

## 6. e2e harness

| Where | What |
|---|---|
| `e2e/run_backend_suite.py:17-20` `SUITES` | last entry `"test_plan_history"`; append `"test_family_deletions"` |
| `e2e/test_family.py:42-46` `check` | the `[PASS]`/`[BUG]` printer (keep a module-level `failures`) |
| `e2e/test_family.py:64-74` `_violates` | "the database refuses this statement" helper |
| `e2e/test_family.py:136-144` `_backend_async` | run backend async code in-process (fresh engine per call) |
| `e2e/test_family.py:235-261` | `BASE`, `_code(r, status, code)`, `_registrar(c, tag, made)` (verified account on a plan) |
| `e2e/test_family.py:288-292` `_cleanup_people` | deletes the people and their families |
| `e2e/test_family.py:678` | `FAM = {"X-Book": "family"}` |
| `e2e/test_family.py:1737-1751` | `wallet`, `move`, `ids` helpers for family-wallet moves |
| `e2e/test_family.py:1800-1813` | building a family: create, invite, accept, read member ids and the book id |
| `e2e/test_family.py:3408-3440` | `SECTIONS` dict and `main()` running named sections |
| `e2e/test_accounts.py:404-406` `_acct`, `:1331-1336` `_fpost`, `:1343-1346` `_legs_of` | personal accounts and a family bill paid from one |
| `e2e/test_accounts.py:1378-1437` | the family-payment privacy checks (`paid_from_account_id`, no personal account name in other members' answers) |
| `e2e/test_plans.py:40-74` | `connect`, `alembic`, `current_revision`, `table_names`, `accepted` (import as `import test_plans as t`) |
| `e2e/test_goal_history.py:782` | a sibling suite with `schema` and `migration` sections |
| `e2e/plan_fixture.py` | `set_plan_sql(uid, plan, expires)`; `set_plan_sql(owner, "free")` makes a family read-only |

## Surprises

1. **`no_family` is 409 here, not 404.** The spec says 404 for `/deletions` outside a family, "like `/breakdown` and `/spending`". Those answer 409 (`STATUS["no_family"]`; checked at `e2e/test_family.py:1286`, `:1478`). The plan follows the codebase (Planner's calls).
2. **The entry and budget deletes read before the row is gone.** A concurrent second delete answers 404 when its read came after the winner's commit. When its read came first, it gets `deleted == 0`, which answers 500 today. The plan keeps both answers and writes no record.
3. **The payer of a paid bill is always its recorder.** `create_family_payment` and `attach_family_payment` use the caller as both. `repeat_payer` requires the repeat's adder to be the payer. So `paid_by.member_id` is the bill's `added_by_member_id`, and no personal data is read to find it.
4. **An admin's delete of a paid bill leaves the payment move.** Its wallet in-leg stays in the family book, hidden from the family list. That is existing behaviour; the record says `payment_removed: false`.
5. **The budget delete swallows every exception into a 500.** The new `transaction()` block must sit inside the `try`.
6. **`GoalResponse` is built inline four times** in `goal_routes.py`, and the history API caps `limit` at 50. The snapshot needs one builder and every entry.
7. **App wording.** The app's existing move labels are "Moved to family wallet" / "Taken from family wallet". The spec's stored title is "Moved to/from family wallet". The app shows its own label, chosen by the snapshot's direction.
