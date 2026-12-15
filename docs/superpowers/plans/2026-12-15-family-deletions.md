# Family Book Deletions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every delete of an entry, a family-wallet move, a goal or a budget in a family book leaves a permanent record. The record holds a snapshot of the item, who deleted it and when. Every active member can read the records in a "Deleted items" list in the app.

**Architecture:**
- **One append-only table.** `book_deletions` has a JSONB snapshot. Live tables and every read path stay as they are.
- **One helper.** `families.deletions.record_deletion(...)` writes a row inside the caller's ambient `transaction()`, and refuses to run outside one.
- **Four callers.** Each delete path builds its snapshot from a fresh read and calls the helper in the same transaction as the delete, only for a family book.
  - The entry and move deletes already hold the money lock.
  - The goal delete gains the money lock. The budget delete gains a `transaction()`.
- **One read route.** `GET /api/family/deletions` pages the records. `GET /api/family` gains a 30-day count for the Family screen's row.
- **App.** A list screen and a read-only detail sheet, both of which reuse the existing item models. Each delete confirmation in a family book gains one sentence.

**Tech Stack:** FastAPI, SQLAlchemy Core on asyncpg, Alembic, PostgreSQL 18; Flutter (EN and MY strings). The e2e checks are print-only Python scripts in `e2e/` that run against the local stub.

**Spec:** `docs/superpowers/specs/2026-12-15-family-deletions-design.md` (binding).
**Code map:** `docs/superpowers/plans/2026-12-15-family-deletions-codemap.md` gives the file:line of every place the tasks touch, and its "Surprises".

**Prerequisite:** plan history's Tasks 1-6 are committed on `plan-history`, and `alembic heads` shows `c3e7a1f5b9d2`.

## Global Constraints

- **Table `book_deletions`**, exactly as in the spec table:
  - `id` Text PK, made with `str(uuid.uuid4())`.
  - `book_id` Text NOT NULL → books CASCADE. No single-column index (`_book_fk(index=False)`).
  - `item_type` Text NOT NULL, CHECK `item_type IN ('entry','move','goal','budget')`.
  - `item_id` Text NOT NULL, no FK.
  - `deleted_by_member_id` Text NOT NULL → family_members CASCADE.
  - `deleted_at` TS NOT NULL, server default `now()`.
  - `title` Text NOT NULL.
  - `amount` MONEY NULL, with CHECK `amount IS NULL OR (amount > -1e16 AND amount < 1e16)` (name `amount_finite`).
  - `currency` Text NULL → currencies.code.
  - `snapshot` JSONB NOT NULL.
  - Indexes: `ix_book_deletions_book_deleted` on `(book_id, deleted_at DESC, id DESC)`, and `ix_book_deletions_deleted_by_member_id`.
  - Constraint names follow the metadata convention (`pk_book_deletions`, `ck_book_deletions_item_type`, `fk_book_deletions_<col>_<table>`).
  - No update or delete path, ever. Rows go only with their book.
- **Snapshot.** Always `{"version": 1, "item": {...}, ...related}`. `record_deletion` adds `version`; callers pass the rest.
  - **entry:**
    - `item` is the `GET /api/transactions` item without `paid_from_account_id`.
    - `for_whom_names` is `[{"member_id", "display_name"}]`.
    - `account_name` is the wallet's name when the account is a `family_wallet`, else null.
    - `paid_by` is `{"member_id": <the bill's added_by_member_id>}` when `paid_by_move_id` is set, else null.
    - `payment_removed` is a bool: true only when the payer deleted their own paid bill.
  - **move:** `item` = `{"move_id", "kind": "family_wallet", "amount", "currency", "date", "description", "direction": "into_family"|"out_of_family", "member_id", "member_name", "family_transaction_id", "wallet_account_id"}`.
  - **goal:** `item` = the `GET /api/goals/{id}` body; `history` = a `GoalHistoryResponse` holding **every** entry (`{"entries": [...], "total": n}`).
  - **budget:** `item` = the `GET /api/budgets/{id}` body (with `category_budgets`).
  - **Never** a member's personal account id, name or balance. This rules out the move's personal side, `paid_from_account_id`, and the payment's out-leg.
- **Titles** (stored in English):
  - entry: its stripped description, else its `sub_category`;
  - goal and budget: `name`;
  - move: `"Moved to family wallet"` (into) or `"Moved from family wallet"` (out of).
- **Amounts:** entry or move `amount`; goal `current_amount`; budget `total_budget`. Currency is the item's.
- **One transaction.**
  - The record is written after the delete succeeds (row count 1), inside the same transaction.
  - Any failure rolls back both.
  - No record for a personal book, for an `own_accounts` move, or when nothing was deleted.
- **Permissions and answers unchanged.** The routes keep their refusals, status codes and bodies. The delete flows change only as stated here.
- **Read route:** `GET /api/family/deletions?limit=&before=`.
  - `limit` defaults to 30 (range 1-100). `before` is the id of the last record already shown.
  - It reads the caller's family book whatever X-Book says. Any active member may read it, the read-only family included.
  - Outside a family it answers **409 `no_family`** (Planner's calls). A `before` that isn't a record of this book answers 404 `not_found`.
  - Order: `deleted_at DESC, id DESC`.
  - Body: `{"items": [...], "next_before": <id or null>}`. Each item is `{"id", "item_type", "title", "amount", "currency", "deleted_at", "deleted_by": {"member_id", "display_name"}, "snapshot"}`.
    - `amount` is a float or null; `deleted_at` is ISO.
    - `display_name` is the member's **current** name.
    - `next_before` is the last item's id when the page is full, else null.
- **`GET /api/family`** gains `"deletions_recent"`: the number of the family book's records with `deleted_at > now - 30 days`. It is absent outside a family.
- **No admin panel change. No notifications.**
- **App strings.**
  - EN, and MY with `// needs native review` on each new MY line.
  - New keys: `familyDeletedItems`, `familyDeletedRecent`, `familyDeletedNone`, `familyDeletedBy`, `familyDeletedLoadMore`, `familyDeletedLoadFailed`, `familyDeletedEntry`, `familyDeletedGoal`, `familyDeletedBudget`, `familyDeletedMove`, `familyDeletedListedNote` (values in Tasks 5 and 6).
  - Reuse existing keys everywhere else (`wholeFamily`, `addedByName`, `transferToFamily`, `transferFromFamily`, the goal and budget screens' labels).
- **Migration.**
  - One revision, `backend/alembic/versions/20261215_d4f8b2a6c9e1_book_deletions.py`, with `revision = 'd4f8b2a6c9e1'` and `down_revision = 'c3e7a1f5b9d2'`.
  - Upgrade creates the table and both indexes. There is no backfill. Downgrade drops the table.
  - Frozen SQL and `op` calls only; never import app code.
- **Commands and environment** (PowerShell only; Git Bash crashes):
  - `$S = 'C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad'`
  - The e2e stub is at `127.0.0.1:8765`, Postgres at `127.0.0.1:54329`, database `flow_e2e`. Restart the stub after backend edits with `& $S\restart_stub.ps1`. `-Fresh` drops the database and migrates it to head.
  - Run a suite: `Set-Location C:\projects\Flow\e2e; $env:E2E_FAKE_AI = '1'; $env:PYTHONIOENCODING = 'utf-8'; & $S\venv\Scripts\python.exe -u test_family_deletions.py [section ...]`.
  - The full suite is `run_backend_suite.py`, about 90 min. Run tests in the foreground.
  - App tests: `Set-Location C:\projects\Flow\frontend; flutter test <file>`. The full run is `flutter test`, plus `flutter analyze` (no new issues).
  - Never read or print `.env*` files.
- **Git.**
  - Never stage `.claude/` or `docs/category-list-proposal.md`.
  - Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Nothing is pushed.
- **Changed expectations.** Any existing e2e or Flutter expectation that changes is a ruling. List it in the task report with file:line, the old and new expectation, and why. None is expected.

## Review Focus

1. **Two deletes of the same item at once** (a double tap, or two admins). Exactly one record. The loser gets the route's existing answer and writes nothing:
   - goal: 404 (its re-read waits on the lock);
   - entry and budget: 404, or 500 when its read came before the winner's commit.

   Test: Task 2 (entry race), Task 3 (goal and budget races).
2. **An Add/Withdraw racing the goal's delete.** Whichever wins, a record's `amount` equals the sum of its snapshot history's amounts, and its `item.current_amount`. Test: Task 3.
3. **A goal with more history than one API page (more than 50 entries).** The snapshot holds every entry and `total` matches. Test: Task 3.
4. **Entries from before "who added" existed, or tagged for a former member.**
   - An admin's delete of an entry with `added_by_member_id` NULL is recorded with `item.added_by` null.
   - A former member in `for_whom` keeps their name in `for_whom_names`.

   Test: Task 2.
5. **Paging edges.** Two records with the same `deleted_at` are neither skipped nor repeated across pages. A `before` from another family, or unknown, is 404 `not_found` and leaks nothing. Test: Task 4.

---

### Task 1: The `book_deletions` table, the migration and `record_deletion`

**Files:**
- Modify: `backend/sql/tables.py`. Add `book_deletions` after `budget_alerts` (code map §1), with the Global Constraints shape. Write a short comment above it: append-only; goes with its book.
- Create: `backend/alembic/versions/20261215_d4f8b2a6c9e1_book_deletions.py`, written out as `a4e7c2d9b1f6_budget_alerts.py` is (`op.create_table` with explicit `op.f()` names, then `op.create_index` twice). Downgrade: `op.drop_table('book_deletions')`.
- Modify: `backend/sql/db.py`. Add `in_transaction() -> bool` (`_current.get() is not None`).
- Create: `backend/sql/book_deletions.py` (house style: plain Core, rows as dicts with `id`, joins the ambient transaction).
- Create: `backend/families/deletions.py`. It holds the helper and the constants. It imports `sql` modules only, never `families.service` or `families.book`, so `service.overview` can import it.
- Create: `e2e/test_family_deletions.py`.
  - Module docstring listing the sections; `check`/`failures` as `e2e/test_family.py:42-46`; `SECTIONS` + `main()` as `test_family.py:3408-3440`.
  - Section order: `schema`, `entries`, `moves`, `goals_budgets`, `list`, `lifecycle`, `migration`. `migration` always runs last.
  - Reuse `test_family`'s `_registrar`, `_cleanup_people`, `_code`, `_backend_async`, `FAM` and `BASE` (`import test_family as tf`), and `import test_plans as t` for the migration helpers.
- Modify: `e2e/run_backend_suite.py:20`. Append `"test_family_deletions"` after `"test_plan_history"`.

**Interfaces:**
- Produces:
  - `sql.tables.book_deletions` (Table). Revision `d4f8b2a6c9e1`.
  - `sql.db.in_transaction() -> bool`.
  - `sql.book_deletions`:
    - `insert_deletion(deletion_id: str, book_id: str, member_id: str, item_type: str, item_id: str, title: str, amount: Optional[float], currency: Optional[str], snapshot: Dict[str, Any]) -> None`.
    - `cursor_of(book_id: str, deletion_id: str) -> Optional[Tuple[datetime, str]]`.
    - `list_page(book_id: str, limit: int, before: Optional[Tuple[datetime, str]]) -> List[Dict[str, Any]]`. Rows are newest first, each with `deleted_by_name` from a join to `family_members`.
    - `count_since(book_id: str, since: datetime) -> int`.
  - `families.deletions`:
    - `ITEM_TYPES = ("entry", "move", "goal", "budget")`, `SNAPSHOT_VERSION = 1`, `PAGE_SIZE = 30`, `RECENT_DAYS = 30`.
    - `async record_deletion(book_id: str, member_id: str, item_type: str, item_id: str, title: str, amount: Optional[float], currency: Optional[str], snapshot: Dict[str, Any]) -> str` returns the new id.
      - It raises `RuntimeError` when `not in_transaction()`, and `ValueError` for an unknown `item_type`.
      - It stores `{"version": SNAPSHOT_VERSION, **snapshot}` with `money(amount)`.
    - `entry_title(description: Optional[str], sub_category: str) -> str`.

- [ ] **Step 0: Baseline.** If the ledger has no full-suite count at the plan-history tip, run `& $S\restart_stub.ps1 -Fresh`, then `run_backend_suite.py`. Record PASS/INFO/BUG and the names of the BUG lines.
- [ ] **Step 1: Write the failing checks.**
  - **Section `schema`.** Use SQL fixtures as `test_family.py:109-134` does: a user, a family, its book, a member, and a second member. Delete them in a `finally`.
    - `book_deletions` has these columns:
      - `id`, `book_id`, `item_type`, `item_id`, `deleted_by_member_id`, `deleted_at`, `title` and `snapshot` are NOT NULL;
      - `amount` and `currency` are nullable;
      - `snapshot` is `jsonb`.
    - `pg_indexes` holds `ix_book_deletions_book_deleted`, whose `indexdef` contains `book_id, deleted_at DESC, id DESC`, and `ix_book_deletions_deleted_by_member_id`.
    - `_violates` refuses each of these:
      - `item_type 'note'`;
      - `amount 1e16`;
      - `currency 'zzz'`;
      - an unknown `book_id`;
      - an unknown member;
      - a NULL `snapshot`.
    - A valid row is accepted with `deleted_at` defaulted.
    - Deleting the second member removes only that member's rows. Deleting the family removes the rest.
    - `record_deletion`, run through `tf._backend_async`:
      - Outside a transaction it raises `RuntimeError` and writes no row.
      - Inside `transaction()` with `snapshot={"item": {"x": 1}}`, it returns an id. The row's snapshot is `{"version": 1, "item": {"x": 1}}` and its amount is `Decimal('12.35')` for `12.345`.
      - With `item_type="note"` it raises `ValueError`.
    - `entry_title("  Rice ", "Groceries") == "Rice"`, `entry_title("   ", "Groceries") == "Groceries"`, and `entry_title(None, "Groceries") == "Groceries"`.
  - **Section `migration`** (DB at head in a `finally`):
    - `t.current_revision` is `d4f8b2a6c9e1`.
    - `t.alembic("downgrade", "c3e7a1f5b9d2")` succeeds and `book_deletions` is gone from `t.table_names`.
    - `upgrade head` brings back the table and both indexes.
- [ ] **Step 2: Run** `test_family_deletions.py schema migration`. Expected: BUG lines (no table).
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.** Run `& $S\restart_stub.ps1 -Fresh`, then `test_family_deletions.py schema migration`. Expected: all PASS. Then run `test_plan_history.py` and `test_goal_history.py`, which migrate through the chain. Expected: 0 new BUG.
- [ ] **Step 5: Commit** `feat(server): book_deletions table and record_deletion helper`.

### Task 2: Entry and family-wallet move deletes are recorded

**Files:**
- Modify: `backend/transaction_routes.py`.
  - Add `async _entry_snapshot(book: Book, entry: dict, *, payment_removed: bool) -> Dict[str, Any]`. It builds the entry snapshot (Global Constraints):
    - `item` is `_transaction_response(entry, await _entry_people(book, [entry])).model_dump(mode="json", exclude={"paid_from_account_id"})`;
    - `for_whom_names` takes names from the same `EntryPeople` (former members keep their names);
    - `account_name` comes from `accounts_db.get_account(entry["account_id"])`.
  - Change `delete_transaction` (`:1040-1047`). Inside `_money_locks`:
    - re-read `fresh = await transactions_db.get_transaction(transaction_id, book.id)`;
    - when `book.is_family and fresh`, build the snapshot with `payment_removed = payment is not None`, before the delete;
    - after `deleted` (and the payment drop), when `deleted and snapshot is not None`, call `record_deletion(book.id, book.member["id"], "entry", transaction_id, entry_title(fresh.get("description"), fresh["sub_category"]), fresh["amount"], fresh["currency"], snapshot)`.

    Everything else (the guard, the 500 on `deleted == 0`, the background task) is unchanged.
- Modify: `backend/moves.py`.
  - Add `_move_snapshot(book: Book, move_id: str, family_leg: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]`, returning `(title, snapshot)`.
    - `direction` is `"into_family"` when `family_leg["type"] == "inflow"`, else `"out_of_family"`.
    - `member_id` and `member_name` come from `book.member`.
    - `date` is the leg's wall-clock ISO string.
    - `family_transaction_id` is the leg's `_id`; `wallet_account_id` is its `account_id`.
  - In `undo_move`, inside the locks after `delete_move` (`:228`): when `move["kind"] == "family_wallet"`, take the leg whose `book_id == book.id` from the re-read `legs`, and call `record_deletion(book.id, book.member["id"], "move", move_id, title, leg["amount"], leg["currency"], snapshot)`.
- Test: `e2e/test_family_deletions.py`, sections `entries` and `moves`.
  - A shared `_setup(c, tag, made)` returns:
    - **Mum**: owner, plus;
    - **Aunt**: admin (Mum PATCHes her role);
    - **Dad**: member;
    - **Kid**: placeholder;
    - **Loner**: plus, no family;
    - **Oscar**: plus, owner of a second family;
    - with headers, member ids and both family book ids.
  - Build families as `test_family.py:1800-1813` does. Each section calls `_setup` with its own tag and cleans up with `tf._cleanup_people(made)` in a `finally`. Records are read with `db.sql("SELECT * FROM book_deletions WHERE book_id = %s ...")`.

**Interfaces:**
- Consumes: Task 1 `record_deletion`, `entry_title`.
- Produces: `transaction_routes._entry_snapshot(book, entry, *, payment_removed) -> Dict[str, Any]` and `moves._move_snapshot(book, move_id, family_leg) -> Tuple[str, Dict[str, Any]]`.

- [ ] **Step 1: Write the failing checks.**
  - **`entries`:**
    - **Plain entry.**
      - Dad adds a family outflow: 25,000 MMK, description " Rice ", for Kid.
      - Mum reads it with `GET /api/transactions/{id}` (X-Book family) and saves the JSON.
      - Dad deletes it: 200. Exactly one record for that `item_id`, with:
        - `book_id` = the family book;
        - `item_type 'entry'`, `title 'Rice'`, `amount 25000`, `currency 'mmk'`;
        - `deleted_by_member_id` = Dad's member id;
        - `deleted_at` within 10 s of now.
      - The snapshot has:
        - `version == 1`;
        - `item` == Mum's saved JSON without `paid_from_account_id` (also absent as a key);
        - `for_whom_names == [{"member_id": kid, "display_name": "Kid"}]`;
        - `account_name` == the MMK wallet's name from `GET /api/accounts` `family_wallet`;
        - `paid_by is None` and `payment_removed is False`.
    - **No description.** An entry without one gives `title` = its `sub_category`.
    - **Personal book.** Mum's personal entry delete, her own-accounts move undo, and a personal goal and budget delete add no row anywhere (count of all rows unchanged).
    - **Payer deletes.**
      - Dad makes a personal account named `f"Secret {tag}"` with opening balance 123456.78 and records a family bill of 300 paid from it (`_fpost` pattern).
      - Dad deletes the bill. The record has `paid_by == {"member_id": dad}`, `payment_removed is True`, and the payment move row is gone.
    - **Admin deletes.**
      - A second bill paid by Dad is deleted by Mum (admin). The record has `paid_by == {"member_id": dad}` and `payment_removed is False`.
      - The `money_moves` row and both legs still exist.
    - **Privacy.** For both bills, `json.dumps(snapshot)` contains neither the personal account id, nor `Secret {tag}`, nor `123456.78`.
    - **Forced failure.**
      - Create `e2e_fail_deletion(item_id text)` and a `BEFORE INSERT ON book_deletions` trigger that raises when `NEW.item_id` is in it. Drop both in a `finally`.
      - Insert a new entry's id, then delete that entry. The answer is 500, the entry is still listed, and there are 0 records for it.
    - **Review Focus 1.** Two threads DELETE one family entry at once (the `race` helper of `test_family.py:321-333`). One answer is 200 and the other is 404 or 500, and there is exactly one record. Run it 3 times.
    - **Review Focus 4.**
      - An entry whose `added_by_member_id` was set NULL by SQL is deleted by Aunt. It is recorded, with `snapshot.item.added_by is None`.
      - Another entry for Dad: Dad leaves, then Mum deletes it. `for_whom_names` holds Dad's name.
    - **Read-only.** After `set_plan_sql(mum, "free")`, Dad's delete is 403 `family_read_only` and adds no record. Restore Plus afterwards.
  - **`moves`:**
    - **Into the wallet.** Dad moves 5,000 MMK from his account into the family wallet, then undoes it. One record:
      - `item_type 'move'`, `title 'Moved to family wallet'`, `amount 5000`, `deleted_by` Dad;
      - snapshot `item.direction == "into_family"`, `item.kind == "family_wallet"`, `item.member_id == dad`;
      - `item.family_transaction_id` == the family leg's id.
    - **Out of the wallet.** gives `title 'Moved from family wallet'` and `direction "out_of_family"`.
    - **Privacy.** `json.dumps(snapshot)` holds no personal account id or name.
    - The undo works the same with X-Book personal or family.
    - **Forced failure.** With the move's id in `e2e_fail_deletion`, the undo is 500, both legs stay, and there is no record.
- [ ] **Step 2: Run** `test_family_deletions.py entries moves`. Expected: BUG lines (no records written).
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.**
  - `& $S\restart_stub.ps1`, then `test_family_deletions.py entries moves`. Expected: all PASS.
  - Then run `test_family.py`, `test_accounts.py` and `test_repeats.py`. Expected: 0 new BUG.
- [ ] **Step 5: Commit** `feat(server): family entry and wallet-move deletes leave a record`.

### Task 3: Goal and budget deletes are recorded, each in one transaction

**Files:**
- Modify: `backend/sql/goal_entries.py`. Add `all_entries(goal_id: str) -> List[Dict[str, Any]]`, in the same order as `list_entries`, with no limit.
- Modify: `backend/goal_routes.py`.
  - Extract `_goal_response(g: dict) -> GoalResponse` from `get_goal` (`:200-214`) and use it in the four inline copies (code map §3).
  - Extract `_history_entries(book: Book, entries: List[dict]) -> List[GoalEntryResponse]` from `get_goal_history` (`:231-244`), and use it there.
  - `delete_goal` runs under `async with get_book_money_lock(book.id):`.
    - Re-read the goal, with the same 404.
    - For a family book, build `{"item": _goal_response(goal).model_dump(mode="json"), "history": GoalHistoryResponse(entries=_history_entries(book, all), total=len(all)).model_dump(mode="json")}`.
    - Delete it, with the same 500 on 0.
    - Record `("goal", goal_id, goal["name"], goal["current_amount"], goal["currency"])`.
    - Mark the book stale.

    The response is unchanged.
- Modify: `backend/budget_routes.py`. In `delete_budget`, inside the existing `try`, wrap the read, the delete, the record and the stale flag in `async with db_transaction():` (import `transaction as db_transaction` from `sql.db`).
  - For a family book, the snapshot is `{"item": _budget_response(budget).model_dump(mode="json")}`.
  - The record is `("budget", budget_id, budget["name"], budget["total_budget"], budget["currency"])`.
- Test: `e2e/test_family_deletions.py`, section `goals_budgets`, with Task 2's `_setup`.

**Interfaces:**
- Consumes: Task 1 `record_deletion`; Task 2 `_setup` (e2e).
- Produces: `goal_entries_db.all_entries(goal_id)`, `goal_routes._goal_response(g)`, `goal_routes._history_entries(book, entries)`.

- [ ] **Step 1: Write the failing checks** (`goals_budgets`).
  - **Goal.**
    - Family income of 1,000,000 MMK. Mum creates a goal "Bike" (target 500,000, initial 10,000). Dad adds 2,000, and Mum withdraws 1,000.
    - Mum saves `GET /api/goals/{id}` and `GET /api/goals/{id}/history?limit=50`.
    - Dad's delete is 403 `not_allowed` with no record.
    - Mum deletes it: 200, and `returned_amount` is unchanged from today's shape. One record:
      - `item_type 'goal'`, `title 'Bike'`, `amount 11000`;
      - `snapshot.item` == the saved goal JSON;
      - `snapshot.history.entries` == the saved history entries (3, newest first, each with `added_by`), and `snapshot.history.total == 3`.
  - **Review Focus 3.** A goal with 60 Adds of 1 (as Mum) is deleted. `len(snapshot.history.entries) == 60 == snapshot.history.total`, and `record.amount == 60`.
  - **Review Focus 2.** Twice:
    - race Dad's Add of 500 against Mum's delete of a goal holding 5,000;
    - in each case exactly one record exists, and `record.amount == item.current_amount == sum(e["amount"] for e in history.entries)`.
  - **Review Focus 1.**
    - Two simultaneous goal deletes: statuses `{200, 404}`, one record.
    - Two simultaneous budget deletes: one 200 and one 404 or 500, one record.
  - **Budget.**
    - Mum creates "Food" (monthly, MMK, total 300,000, one Food & Daily Living line of 200,000) and saves `GET /api/budgets/{id}`.
    - She deletes it. One record: `item_type 'budget'`, `title 'Food'`, `amount 300000`, and `snapshot.item` == the saved JSON (lines included).
  - **Forced failure** (the Task 2 trigger):
    - a goal delete gives 500, the goal and its history are still readable, and there is no record;
    - a budget delete gives 500, the budget is still readable, and there is no record.
  - **Personal books.** Mum's personal goal and budget deletes still answer 200 with the same bodies, and add no record.
- [ ] **Step 2: Run** `test_family_deletions.py goals_budgets`. Expected: BUG lines.
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.**
  - `& $S\restart_stub.ps1`, then `test_family_deletions.py goals_budgets`. Expected: all PASS.
  - Then run `test_goal_history.py`, `test_budget_figures.py`, `test_budget_categories.py` and `test_family.py`. Expected: 0 new BUG.
- [ ] **Step 5: Commit** `feat(server): family goal and budget deletes leave a record, in one transaction`.

### Task 4: `GET /api/family/deletions` and the recent count

**Files:**
- Modify: `backend/families/deletions.py`.
  - Add `async page(book_id: str, limit: int, before: Optional[str]) -> Dict[str, Any]`. It raises `LookupError` when `before` is given and `cursor_of` finds nothing in this book. It returns the body described in Global Constraints.
  - Add `async recent_count(book_id: str, now: datetime) -> int`, which is `count_since(book_id, now - timedelta(days=RECENT_DAYS))`.
- Modify: `backend/family_routes.py`. After `/spending/person`, add `@router.get("/deletions")`:
  - parameters: `limit: int = Query(deletions.PAGE_SIZE, ge=1, le=100)`, `before: Optional[str] = Query(None, min_length=1, max_length=64)`, `book: Book = Depends(get_book)`;
  - the family comes from the `/breakdown` pattern, and the book id is `book.id` for a family book, else `books_db.family_book_id(family["id"])`;
  - `LookupError` becomes `refuse(book.person, 404, "not_found")`.
- Modify: `backend/families/service.py` `overview`. Add `"deletions_recent": await deletions.recent_count(<family book id>, now)` to the in-family answer.
- Test: `e2e/test_family_deletions.py`, sections `list` and `lifecycle`.

**Interfaces:**
- Consumes: Task 1 `sql.book_deletions`; records made through Tasks 2-3's routes.
- Produces: `GET /api/family/deletions`; `GET /api/family`'s `deletions_recent`; `families.deletions.page`, `recent_count`.

- [ ] **Step 1: Write the failing checks.**
  - **`list`:** make 5 family records through the routes (entries by Dad and Mum, a move, a goal, a budget).
    - **Who can read.**
      - Mum, Aunt and Dad each get 200, with X-Book family, X-Book personal and no header alike, and the same 5 items newest first.
      - Each item has exactly the Global Constraints keys, and `deleted_by.display_name` is the deleter's name.
      - Loner gets 409 `no_family`.
      - Oscar's family has its own record and sees only it. Mum never sees Oscar's.
      - The text of every answer holds no id from the other family.
    - **Read-only.** With `set_plan_sql(mum, "free")`, Dad still gets 200 with 5 items. Restore Plus.
    - **Paging.**
      - `limit=2` gives 2 items and `next_before` = item 2's id.
      - `before=` that id gives the next 2; the next call gives 1 and `next_before: null`.
      - The union is the 5 ids, each once.
      - `limit=0` and `limit=101` give 422.
    - **Review Focus 5.**
      - Set two records' `deleted_at` equal by SQL. Paging with `limit=1` over all records still yields every id exactly once, in `(deleted_at, id)` descending order.
      - `before=<Oscar's record id>` and `before=<unknown>` give 404 `not_found`, and the body holds neither Oscar's title nor amount.
    - **Overview.**
      - `GET /api/family` `deletions_recent` equals the family's record count.
      - After one record's `deleted_at` is set to now-31d by SQL, it is one less.
      - Loner's `{"family": null}` is unchanged.
  - **`lifecycle`:**
    - Dad deletes an entry, then leaves. Mum's list still has the record, with `deleted_by.display_name == "Dad"`. Dad gets 409 `no_family`.
    - Mum renames Dad's former row "Dad (old)". The record shows "Dad (old)".
    - Dad deletes his account (`DELETE /api/auth/delete-account`). The record is still listed, with "Dad (old)".
    - Mum deletes the family. `SELECT count(*) FROM book_deletions WHERE book_id = <old book>` is 0.
- [ ] **Step 2: Run** `test_family_deletions.py list lifecycle`. Expected: BUG lines (404 route).
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.**
  - `& $S\restart_stub.ps1`, then the whole `test_family_deletions.py`. Expected: all PASS.
  - Then the full suite, `run_backend_suite.py`. Expected: the Step 0 baseline counts, plus the new checks.
- [ ] **Step 5: Commit** `feat(server): GET /api/family/deletions and the recent deletions count`.

### Task 5: The app's Deleted items list and detail sheet

**Files:**
- Create: `frontend/lib/models/book_deletion.dart`.
  - `BookDeletion` with:
    - `id`, `itemType`, `title`;
    - `double? amount`, `Currency? currency`, `DateTime deletedAt` (`parseInstantOrNull`);
    - `FamilyMemberRef deletedBy`, `Map<String, dynamic> snapshot`;
    - constants `entry`, `move`, `goal`, `budget`;
    - `factory fromJson`.
  - Typed views return null unless `snapshot['version'] == 1` and the parse succeeds:
    - `Transaction? get entryItem`;
    - `Goal? get goalItem`;
    - `List<GoalEntry> get goalHistory`;
    - `Budget? get budgetItem`;
    - `bool get moveIntoFamily`;
    - `List<String> get forWhomNames`.
  - `BookDeletionPage { List<BookDeletion> items; String? nextBefore; factory fromJson }`.
- Modify: `frontend/lib/services/api_service.dart`. After `getFamilyPersonSpending`, add `static Future<BookDeletionPage> getFamilyDeletions({int limit = 30, String? before})`. It sends `GET /api/family/deletions` with `limit` and, when set, `before`. Errors go through `apiError(response, 'Failed to get the deleted items')`.
- Modify: `frontend/lib/models/family.dart` `FamilyOverview`: add `final int deletionsRecent` (default 0, from `deletions_recent`). Modify `frontend/lib/providers/family_provider.dart`: add `int get deletionsRecent`.
- Create: `frontend/lib/screens/family/family_deletions_screen.dart`.
  - `typedef FamilyDeletionsLoader = Future<BookDeletionPage> Function({int limit, String? before});`
  - `FamilyDeletionsScreen({super.key, this.loader})`, defaulting to `ApiService.getFamilyDeletions`. Keys: `FamilyDeletionsScreen.loadMoreKey`, `rowKey(id)`.
  - It loads page 1 on open.
  - One row per record: an icon by type (entry `Icons.receipt_long_rounded`, move `Icons.swap_horiz_rounded`, goal `Icons.flag_rounded`, budget `Icons.pie_chart_rounded`), the title, `formatMoney(amount, currency)`, and `l.familyDeletedBy(memberRefName(l, deletedBy, family), AppDates.full(context, deletedAt))`.
  - **Display title:**
    - move: `transferToFamily` / `transferFromFamily` by `moveIntoFamily`;
    - entry with an empty description: `categoryName(sub_category, sub_category_my, lang)` from the snapshot;
    - otherwise: `title`.
  - A "Show more" button (`familyDeletedLoadMore`) shows while `nextBefore != null`. It loads with `before: nextBefore` and appends.
  - The empty state is `familyDeletedNone` as plain text, with no mascot. An error shows `familyDeletedLoadFailed` with a Retry button (`tryAgain`).
  - A tap opens `FamilyDeletionSheet.show(context, record)`.
- Create: `frontend/lib/screens/family/family_deletion_sheet.dart`, a read-only `showAppBottomSheet` with these fields:
  - **header:** the type title (`familyDeletedEntry` / `Goal` / `Budget` / `Move`), the display title and the amount;
  - **entry:** category (`categoryName`), date, note, `addedByName`, and for whom (`forWhomNames` joined, or `wholeFamily`);
  - **goal:** target, saved, then a `GoalEntryTile(showName: true)` per history entry;
  - **budget:** period, total, then one line per `category_budgets` line (name and allocated amount);
  - **move:** amount, direction label, `addedByName(member_name)`;
  - **footer:** the "Deleted by … · date" line.

  When the typed view is null (unknown version or a parse failure), only the header and footer show.
- Modify: `frontend/lib/screens/family/family_screen.dart`.
  - Add `static const Key deletedKey = ValueKey('family-deleted')`.
  - After the former-members card, add a Card with an `AppListRow`: icon `Icons.delete_sweep_rounded`, title `familyDeletedItems`, subtitle `familyDeletedRecent(n)` only when `family.deletionsRecent > 0`, a chevron, and a tap that pushes `FamilyDeletionsScreen`. Every member sees it.
  - `initState` refreshes the family on every open (`if (!family.isLoading) unawaited(family.refresh())`).
- Modify: `frontend/lib/services/localization_service.dart`. Add the EN values, the MY values and the getters:

  | Key | EN | MY (`// needs native review`) |
  |---|---|---|
  | `familyDeletedItems` | `Deleted items` | `ဖျက်ထားသောအရာများ` |
  | `familyDeletedRecent` | `{n} in the last 30 days` | `ပြီးခဲ့သော ရက် ၃၀ အတွင်း {n} ခု` |
  | `familyDeletedNone` | `Nothing has been deleted from the family book.` | `မိသားစုစာရင်းမှ ဘာမှ မဖျက်ရသေးပါ။` |
  | `familyDeletedBy` | `Deleted by {name} · {date}` | `{name} ဖျက်ခဲ့သည် · {date}` |
  | `familyDeletedLoadMore` | `Show more` | `နောက်ထပ် ပြရန်` |
  | `familyDeletedLoadFailed` | `Couldn't load the deleted items` | `ဖျက်ထားသောအရာများကို ဖွင့်၍မရပါ` |
  | `familyDeletedEntry` | `Deleted entry` | `ဖျက်ထားသော စာရင်း` |
  | `familyDeletedGoal` | `Deleted goal` | `ဖျက်ထားသော ရည်မှန်းချက်` |
  | `familyDeletedBudget` | `Deleted budget` | `ဖျက်ထားသော ဘတ်ဂျက်` |
  | `familyDeletedMove` | `Undone move` | `ပြန်ဖျက်ထားသော ငွေရွှေ့မှု` |

  The getters are `familyDeletedRecent(int n)` and `familyDeletedBy(String name, String date)`.
- Test: create `frontend/test/family_deletions_test.dart`. Use the `_Loader` + injected `loader` pattern of `family_spending_test.dart:58-92`, a `MockClient` for the API group (`family_api_test.dart:14-23`), and `_FakeFamily` + `_pump` of `family_screen_test.dart` for the Family screen row (add to that file if simpler).

**Interfaces:**
- Consumes: Task 4's response shape and `deletions_recent`.
- Produces:
  - `BookDeletion`, `BookDeletionPage`;
  - `ApiService.getFamilyDeletions({int limit, String? before})`;
  - `FamilyDeletionsScreen`, `FamilyDeletionSheet.show(BuildContext, BookDeletion)`;
  - `FamilyProvider.deletionsRecent`;
  - the new string getters.

- [ ] **Step 1: Write the failing tests.**
  - **models:**
    - One JSON record of each type parses. `entryItem.amount`, `goalItem.name` with `goalHistory.length == 3`, `budgetItem.categoryBudgets.length` and `moveIntoFamily` match the JSON.
    - `{"version": 2, ...}` and `{"version": 1, "item": "junk"}` give null typed views, with no throw.
    - `BookDeletionPage.fromJson` reads `next_before`, and null.
  - **api:** `getFamilyDeletions(limit: 30, before: 'abc')` requests `/api/family/deletions?limit=30&before=abc`. Without `before`, there is no `before` parameter. A 409 `no_family` throws `ApiException` with code `no_family`.
  - **list screen:**
    - Four rows render with their type icons, amounts and `Deleted by Dad · <date>`.
    - The move row reads `Moved to family wallet`. An entry with an empty description shows its category name.
    - With `nextBefore: 'r2'`, "Show more" calls the loader with `before: 'r2'` and appends rows. With `nextBefore: null` the button is absent.
    - An empty page shows `familyDeletedNone` and no `Mascot` widget.
    - A throwing loader shows `familyDeletedLoadFailed`, and Retry calls it again.
  - **detail sheet:**
    - entry: category, note, "Added by Mum", "Kid";
    - goal: target, saved, three `GoalEntryTile`s;
    - budget: the line names and amounts;
    - move: the direction label and "Added by Dad";
    - a version-2 record shows only its title and footer.
  - **Myanmar:** the list and an entry sheet render under `Locale('my')` with the MY strings, and the entry title uses `sub_category_my`.
  - **Family screen:**
    - with `deletionsRecent: 3` the row shows `3 in the last 30 days`;
    - with 0 the row shows and has no subtitle;
    - a tap pushes `FamilyDeletionsScreen`;
    - a member (not admin) and a read-only family also see the row.
- [ ] **Step 2: Run** `flutter test test\family_deletions_test.dart`. Expected: compile errors or failures.
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.** Run `flutter test test\family_deletions_test.dart test\family_screen_test.dart test\family_api_test.dart test\family_provider_test.dart`. Expected: PASS. Then `flutter analyze`. Expected: no new issues.
- [ ] **Step 5: Commit** `feat(app): Deleted items list for the family book`.

### Task 6: Delete confirmations in a family book say where the record goes

**Files:**
- Modify: `frontend/lib/services/localization_service.dart`. Add `familyDeletedListedNote`:
  - EN: `It will be listed under Deleted items for the family.`
  - MY: `မိသားစု၏ "ဖျက်ထားသောအရာများ" တွင် ပြပါမယ်။` with `// needs native review`.
  - Add the getter.
- Modify, adding one more line of text after the existing message, in the message's style, keyed `ValueKey('family-deleted-note')`:
  - `frontend/lib/screens/transactions/edit_transaction_screen.dart` `_showDeleteSheet`, after `:1262`, when `showsFamilyBook(context)`;
  - `frontend/lib/screens/goals/goal_detail_screen.dart` `_showDeleteDialog` (`:562`): the content becomes a `Column` of the old text plus the note, when `showsFamilyBook(context)`;
  - `frontend/lib/screens/budgets/budget_detail_screen.dart`, after the `deleteBudgetAlert` text (`:89-97`), when `showsFamilyBook(context)`;
  - `frontend/lib/screens/transactions/move_detail_view.dart` `_confirmUndo`, when `widget.transaction.moveKind == 'family_wallet'` (whichever book the leg was opened from). The message is `'${l.undoTransferConfirm} ${l.familyDeletedListedNote}'`, since `FamilyConfirmSheet` takes one message.
- Test: add to `frontend/test/family_entry_test.dart` (entry sheet, move undo) and `frontend/test/family_budgets_goals_test.dart` (goal dialog, budget sheet), using their existing pump helpers.

**Interfaces:**
- Consumes: Task 5's localization block.
- Produces: `AppLocalizations.familyDeletedListedNote`.

- [ ] **Step 1: Write the failing tests.**
  - **Family book:** the entry delete sheet, the goal delete dialog (admin) and the budget delete sheet (admin) each show the note.
  - **Personal book:** the same three never show it.
  - **Move undo:** the confirmation shows the note for a `family_wallet` leg (personal and family book), and not for an `own_accounts` leg.
- [ ] **Step 2: Run** `flutter test test\family_entry_test.dart test\family_budgets_goals_test.dart`. Expected: the new tests fail.
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.**
  - Run the two files. Expected: PASS.
  - Then the full `flutter test`. Expected: the previous count plus the new tests, all passing.
  - Then `flutter analyze`. Expected: no new issues.
- [ ] **Step 5: Commit** `feat(app): family delete confirmations mention Deleted items`.

## Planner's calls

1. **`no_family` is 409, not the spec's 404.** In this codebase the code has one status (`families/service.py:50-62`), and `/breakdown` and `/spending`, which the spec says to copy, answer 409 (`e2e/test_family.py:1286`, `:1478`).
2. **The cursor `before` is the id of the last record seen.** The body is `{"items", "next_before"}`, and an unknown or foreign id is 404 `not_found`. One opaque string is the simplest cursor that pages by `(deleted_at, id)` without exposing timestamps as parameters, and the 404 reuses an existing family code.
3. **Page size 30 (the spec's suggestion), at most 100.** It matches the house limits on lists.
4. **The 30-day count is a field of `GET /api/family`** (`deletions_recent`), not a second request. The Family screen already loads the overview.
5. **The Family screen refreshes the overview on every open.** Otherwise the count stays stale after a delete made elsewhere in the app. `refresh()` keeps what is shown, so nothing flickers.
6. **`paid_by.member_id` is the bill's `added_by_member_id`.** The payer is always the recorder (`create_family_payment`, `attach_family_payment`, `repeat_payer`), so no personal row is read. `paid_by` and `payment_removed` are always present (null / false for a wallet-paid bill), so the shape is fixed.
7. **The move snapshot's keys are explicit**, including the family leg's description and ids for a later restore. There is nothing from the personal side, not even its account id. `moves.py` cannot import `transaction_routes` (a cycle), so the move has no `TransactionResponse`.
8. **Stored titles are English and spec-verbatim; the app localizes on display.** For a move it uses the direction label. For an entry without a note it uses the category's Myanmar name. Stored text cannot follow each reader's language.
9. **`record_deletion` raises outside a transaction** (the new `sql.db.in_transaction()`). This turns the spec's anti-goal "a delete that succeeds while its record fails" into a check the code cannot skip.
10. **Two schema extras:** an index on `deleted_by_member_id` (house style for member FKs: deleting a placeholder row would otherwise scan) and an `amount` finite CHECK (house style against NaN/Infinity in NUMERIC).
11. **The goal's money lock and the budget's transaction also wrap personal-book deletes.** One code path, harmless, and a personal goal delete also stops racing an Add.
12. **A concurrent second entry or budget delete keeps today's answer** (404, or 500 when its read came first) and writes nothing. The spec changes no answers.
13. **No mascot on the empty Deleted items list.** An empty list is good news rather than missing data to add, and the Family screen is mascot-free.
14. **Paging uses a "Show more" button, not endless scroll.** It is simple to test and needs no scroll controller. The goal history uses the same style ("Show all").
15. **The move-undo confirmation names Deleted items for any `family_wallet` leg**, even from the personal book, because the record lands in the family book either way.
16. **The forced-failure e2e uses a temporary `BEFORE INSERT` trigger** on `book_deletions`, keyed by item id. It is the only way to make the record's insert fail through the real routes against the stub.
