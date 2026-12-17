# Sign-in Codes Off `users`, and the Family-Bill Payment Race Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Two fixes.
- **B.** An entry's payment link can no longer change unnoticed while a delete or an edit waits for the money lock.
- **A.** The in-flight sign-in secrets move off `users` and `admins` into two purpose tables, with the verification token stored hashed.

**Architecture:**
- **B, delete.** `delete_transaction` works out the payment again from the entry as it reads it under the locks. When that payment needs the personal book's lock and the delete does not hold it, the delete lets go of its locks and tries again with the right ones. It tries at most 3 times, then answers 409 `entry_changed`.
- **B, edit.** `update_transaction` re-reads the entry first thing under the locks. If `paid_by_move_id` or `account_id` changed, it answers 409 `entry_changed` and writes nothing.
- **B, app.** The edit screen closes on `entry_changed` and its caller reloads the list. The server's message shows as it does for other refusals.
- **B, tests.** A stub-only pause point (`e2e/stubenv.py`, the way `E2E_FAKE_AI` works) holds a request between its read and its lock, so each race can be replayed exactly. The 3-try limit is pinned in-process with a faked `payer_move`.
- **A, tables.** `email_verifications` (one row per person) and `password_resets` (one row per person or admin). One module, `sql/auth_codes.py`, holds every read and write of both. Using a code is one `DELETE ... RETURNING` plus the account update, in one transaction. Counting an attempt stays one `UPDATE ... RETURNING`.
- **A, migration.** One Alembic revision. Task 3 writes its verification half and Task 4 adds its reset half, so no commit keeps two sources of truth for any flow.

**Tech Stack:**
- FastAPI, SQLAlchemy Core on asyncpg, Alembic, PostgreSQL 18.
- Flutter (EN and MY).
- The e2e checks are print-only Python scripts in `e2e/` that run against the local stub.

**Spec:** `docs/superpowers/specs/2026-12-17-auth-codes-and-bill-race-design.md` (binding).

**Deploy:** one migration with the server restart. The app change (Task 2) ships with the next app release. An older app shows the server's 409 message, as it does for any refusal (`ApiService.apiError` reads `detail.message`), and keeps the screen open.

## Global Constraints

**B, the race**
- **Delete.**
  - Under the locks, the payment is worked out again from the entry as re-read there.
  - When it now needs a lock the delete does not hold (the personal book's), the delete lets go and starts over with the right locks.
  - After 3 tries it answers **409 `entry_changed`**.
  - The payment dropped, and the `payment_removed` / `paid_by` in the deletion record, come from the re-read entry.
  - Nothing else about delete changes.
- **Edit.**
  - Under the locks, the entry is re-read first.
  - If its `paid_by_move_id` or its `account_id` differs from what the request's checks were based on, nothing is written and the answer is **409 `entry_changed`**.
- **Message.**
  - The key is `family_entry_changed_msg` in `backend/notification_service.py` (`refuse(book.person, 409, "entry_changed")`).
  - EN: `This entry was changed meanwhile. Reload it and try again.`
  - MY: `ဤစာရင်းကို ဤအတောအတွင်း ပြောင်းလဲထားပါသည်။ ပြန်လည်ဖွင့်ပြီး ထပ်ကြိုးစားပါ။` followed by `# needs native review`.
- **No change to who may edit or delete what.** Other routes' pre-lock reads are out of scope.
- **Test switches live only in `e2e/stubenv.py`.** Production never imports it. Nothing test-only is added under `backend/`.

**A, the tables**
- **`users` goes from 27 to 18 columns.** It loses:
  - `verification_token`, `verification_token_expires_at`;
  - `password_reset_otp`, `password_reset_otp_expiry`;
  - `password_reset_attempts`, `password_reset_attempts_since`, `password_reset_locked_until`;
  - `password_reset_token`, `password_reset_token_expiry`.
- **`admins` loses its five `password_reset_*` columns.**
- **What stays on `users`:** `is_verified`, `verified_at`, `verified_via`, and the suspension columns.
- **`email_verifications`:** `user_id` (PK, FK users ON DELETE CASCADE), `token_hash` (NOT NULL), `expires_at` (NOT NULL), `created_at`.
- **`password_resets`:**
  - Columns: `id` (PK), `user_id` (FK users ON DELETE CASCADE, unique, nullable), `admin_id` (FK admins ON DELETE CASCADE, unique, nullable), `otp_hash`, `otp_expires_at`, `attempts` (NOT NULL, default 0), `attempts_since`, `locked_until`, `token_hash`, `token_expires_at`.
  - CHECKs:
    - exactly one owner;
    - `otp_hash`/`otp_expires_at` both set or both NULL;
    - the same for `token_hash`/`token_expires_at`;
    - an admin row never has a token;
    - `attempts >= 0`.
- **Hashing.**
  - The verification token is stored hashed: sha256, lowercase hex, like the reset token.
  - The migration hashes with `encode(sha256(convert_to(token,'UTF8')),'hex')`.
  - A NULL legacy expiry becomes `now() + 48 hours`.
  - The OTP stays HMAC (`auth_routes._hash_otp`).
- **Every flow behaves exactly as today, seen from outside:**
  - the same answers and messages (`GENERIC_OTP_ERROR`, `GENERIC_RESET_ERROR`, `GENERIC_VERIFY_ERROR` and the success texts, unchanged);
  - code 10 minutes, reset token 10 minutes, verification link 48 hours;
  - 5 wrong codes give a 30-minute lockout that survives new code requests;
  - request limits of 1/minute and 5/hour;
  - the same single-use guarantees;
  - the same "no account enumeration" answers.
- **Atomic attempt.** "Consume one attempt only if a live code exists, the budget isn't spent and no lockout runs" stays one statement.
- **Finished flows leave no row.** Verification deletes the `email_verifications` row, and a successful password reset deletes the `password_resets` row. There is no cleanup job and no history of past codes.
- **No API field changes. No change to the app or admin panel for A.** No change to e-mail sending, SMTP, limits, TTLs or messages.

**Migration**
- One revision: `backend/alembic/versions/20261217_a8c4e2f6d1b9_auth_codes.py`, with `revision = 'a8c4e2f6d1b9'` and `down_revision = 'd4f8b2a6c9e1'`.
- Frozen SQL and `op` calls only; never import app code. Write it in the style of `20261215_c3e7a1f5b9d2_plan_history.py`.
- Downgrade re-adds the columns and copies back. Verification tokens cannot be un-hashed, so their rows are dropped and people re-request a link. The docstring says so.
- Upgrade prints one line of counts (the deploy log shows it).

**Commands and environment** (PowerShell only; Git Bash crashes)
- `$S = 'C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad'`
- The stub runs at `127.0.0.1:8765` and Postgres at `127.0.0.1:54329`, database `flow_e2e`.
  - Restart the stub after any backend or `e2e/stubenv.py` edit with `& $S\restart_stub.ps1`.
  - `-Fresh` drops the database and migrates it to head. It is needed after any edit to the revision file.
- Run one suite: `Set-Location C:\projects\Flow\e2e; $env:E2E_FAKE_AI = '1'; $env:PYTHONIOENCODING = 'utf-8'; & $S\venv\Scripts\python.exe -u <file>.py [section ...]`. Allow up to 10 minutes.
- `test_api.py`, then `test_regressions_all.py`, then `test_regressions2.py` assume a `-Fresh` database, in that order.
- The full suite is `run_backend_suite.py`, about 2h20m. Run it once, in Task 4, in the background, and wait for its notification.
- App:
  - `Set-Location C:\projects\Flow\frontend; flutter test <file>`;
  - `flutter analyze` (no new issues);
  - the full `flutter test` takes more than 10 minutes, so run it in the background.
- Never read or print `.env*` files.

**Git**
- Never stage `.claude/`, `docs/category-list-proposal.md` or the `frontend/{linux,macos,windows}` generated plugin files.
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Nothing is pushed.

**Changed expectations**
- Any existing e2e or Flutter expectation that changes is a ruling. List it in the task report with file:line, the old and new expectation, and why.
- Expected: the reads of the moved columns in:
  - `test_api.py` (`register_verified`, `t_auth` :128-131);
  - `test_regressions2.py:54-61`;
  - `test_regressions_all.py:86-95`;
  - `test_user_admin.py:192-193, 500, 507`;
  - `test_admin_accounts.py:179-183, 211-214, 230, 238, 251-253, 265-278, 367`;
  - `test_family_deletions.py:888` (head is no longer `d4f8b2a6c9e1`).

## Review Focus

1. **A delete by someone other than the payer (an admin), while the payer switches the bill to their own account.**
   - The delete answers 200, with no retry and no 409.
   - The bill goes. The payment move and its two legs stay.
   - The record says `payment_removed: false` and `paid_by: {"member_id": <payer>}`.

   This is today's rule for an admin's delete. Test: Task 1, `delete`.
2. **Links and codes issued before the deploy still work after the migration:**
   - a real `secrets.token_urlsafe(32)` verification link verifies;
   - a link with no expiry gets 48 hours;
   - a pending reset code verifies;
   - an outstanding reset token resets;
   - a running lockout still refuses.

   Test: Task 3, `migration` (links); Task 4, `migration` (resets).
3. **Wrong codes racing at the limit.**
   - 8 simultaneous wrong codes count exactly 5 attempts and start the lockout.
   - The right code afterwards is 400.
   - A new code request during the lockout sends nothing and leaves the row as it was.

   Test: Task 4, `resets`.
4. **One reset token sent twice at once.** Exactly one answer is 200 and the other is 400 `GENERIC_RESET_ERROR`. `password_version` goes up by exactly 1. Test: Task 4, `resets` (the admin code's twin race is already pinned in `test_admin_accounts.py:345-348`).
5. **A Myanmar-language person meets `entry_changed`.**
   - The 409 carries the Myanmar message.
   - The app shows it, closes the stale edit screen, and the list reloads.

   Test: Task 1, `edit` (server); Task 2 (app).

---

### Task 1: Delete and edit re-check the payment under the lock (server)

**Files:**
- Modify: `backend/transaction_routes.py`.
  - Next to `_money_locks` (`:697`), add `_ENTRY_LOCK_TRIES = 3` with a one-line comment.
  - **`delete_transaction` (`:1040-1090`).** The guard, the 404, `_not_a_move_leg` and `require_change_entry` stay before the loop, unchanged. Then:

    ```python
    entry = transaction
    for _ in range(_ENTRY_LOCK_TRIES):
        payment = await family_payments.payer_move(book, entry)
        async with _money_locks(book, payment):
            fresh = await transactions_db.get_transaction(transaction_id, book.id)
            paying = await family_payments.payer_move(book, fresh) if fresh else None
            if paying and not payment:  # it needs the personal book's lock, which isn't held
                entry = fresh
                continue                # nothing written; the block lets go of every lock
            ...  # the existing body, with the changes below
        break
    else:
        refuse(book.person, 409, "entry_changed")
    ```

    Changes to the body:
    - The goal guard is `_ensure_goal_allocations_covered(book.id, fresh or transaction, None)`.
    - `payment_removed = paying is not None`.
    - The drop is `drop_family_payment(book, paying["_id"])` when `paying and deleted`.
    - The budget-alert currency after the block is `(fresh or transaction)`'s.

    Snapshot, record, stale flag and the 500 on `deleted == 0` are unchanged.
  - **`update_transaction` (`:1006`).** The first lines inside `async with _money_locks(...)`:
    - re-read `fresh = await transactions_db.get_transaction(transaction_id, book.id)`;
    - `None` raises the existing 404 "Transaction not found";
    - `fresh.get("paid_by_move_id") != transaction.get("paid_by_move_id") or fresh.get("account_id") != transaction.get("account_id")` gives `refuse(book.person, 409, "entry_changed")`.

    Everything after that is unchanged.
- Modify: `backend/notification_service.py`. Add `family_entry_changed_msg` (Global Constraints) after `family_move_currency_mismatch_msg` in both the EN and MY maps.
- Modify: `e2e/stubenv.py`. Add a **pause point**:
  - `PAUSE_CONTROL = <e2e>/.data/pause.json`, holding `{"entry_id": str, "state": "armed"|"paused"|"released"}`. Write it as `_write_control` does (atomic replace, Windows retries).
  - `arm_pause(entry_id: str) -> None`.
  - `wait_paused(entry_id: str, timeout: float = 10.0) -> bool`.
  - `release_pause() -> None`.
  - `clear_pause() -> None`.
  - `PAUSE_MAX_S = 15.0`.
  - `patch_loaded_modules()` wraps `moves.payer_move` once (mark the wrapper `_e2e_pause = True`). After the real call, if the control file is `armed` for `entry["_id"]`:
    - it writes `paused`;
    - it `await asyncio.sleep(0.05)`-polls until the state is no longer `paused` or `PAUSE_MAX_S` passes;
    - then it returns the real result.

    The module docstring gets one paragraph on it. `run_server.py` already calls `patch_loaded_modules()`.
- Modify: `e2e/run_backend_suite.py`.
  - Remove `PAUSE_CONTROL` at start, like `FAKE_CONTROL`.
  - Append `"test_entry_races"` to `SUITES` and to `PRINT_ONLY`.
- Create: `e2e/test_entry_races.py`.
  - Module docstring and `check`/`failures` as `test_family_deletions.py:1-41`.
  - `SECTIONS` + `main()` as `test_family_deletions.py:903-927`.
  - Sections: `delete`, `edit`, `retry_limit`, `stress`.
  - Reuse `import test_family_deletions as fd` (`_setup`, `_account`, `_entry`, `_fam`, `_records`, `_race`) and `tf = fd.tf`.
  - Helpers:
    - `_paused(method, path, headers, body=None) -> Future`. It starts the request on a one-thread `ThreadPoolExecutor`.
    - `_orphans(user_id) -> list`: `family_payment` moves `created_by` that user that no `transactions.paid_by_move_id` points at.
    - `_legs(move_id) -> int`.
  - Every section calls `stubenv.clear_pause()` in its `finally`.

**Interfaces:**
- Produces:
  - `transaction_routes._ENTRY_LOCK_TRIES = 3`;
  - the refusal `409 {"code": "entry_changed", "message": ...}` from `PUT` and `DELETE /api/transactions/{id}`;
  - the `stubenv.arm_pause`, `wait_paused`, `release_pause`, `clear_pause` and `PAUSE_CONTROL` above.

- [ ] **Step 0: Baseline.** Copy `C:\projects\Flow\e2e\logs_*.txt` (the full run of 2026-12-16, at the family-deletions tip) to `$S\baseline-auth-race\`. Task 4 compares against these. Do not run `run_backend_suite.py` before Task 4.
- [ ] **Step 1: Write the failing checks.** Each scenario uses Dad's MMK wallet-paid bill of 300 (`fd._entry(c, dad, amount=300)`) and Dad's own MMK accounts A and B (`fd._account`). A "pause" is: `arm_pause(bill)`, start the first request with `_paused`, `check(wait_paused(bill))`, send the second request, `release_pause()`, then read the first request's answer.
  - **`delete`:**
    - **Switched to own meanwhile.**
      - Dad's DELETE pauses. Dad's PUT `{"account_id": A}` gives 200 with `paid_by_move_id` M.
      - The DELETE answers 200. The bill is gone, `money_moves` M is gone, and no transaction has `move_id` M.
      - `SELECT count(*) FROM transactions WHERE account_id = A AND move_id IS NOT NULL` is 0.
      - The record has `snapshot.payment_removed is True` and `paid_by == {"member_id": dad}`.
      - `_orphans(dad) == []`.
    - **Switched to the wallet meanwhile.**
      - A bill paid from A (M1). Dad's DELETE pauses. Dad's PUT `{"account_id": "family_wallet"}` gives 200.
      - The DELETE answers 200. No `money_moves` row M1 remains.
      - The record has `payment_removed is False` and `paid_by is None`.
    - **Review Focus 1.**
      - A wallet-paid bill. Mum's (admin) DELETE pauses. Dad's PUT `{"account_id": A}` gives 200 (M).
      - Mum's DELETE answers 200, the bill is gone, and M remains with `_legs(M) == 2`.
      - The record has `payment_removed is False` and `paid_by == {"member_id": dad}`.
  - **`edit`:**
    - **Edit vs edit.**
      - Dad's PUT `{"account_id": A}` pauses. Dad's PUT `{"account_id": B}` gives 200 (M2).
      - The first answers 409 with `detail == {"code": "entry_changed", "message": "This entry was changed meanwhile. Reload it and try again."}`.
      - The bill's `paid_by_move_id == M2`. The only `family_payment` move for the bill is M2, its out-leg is on B, and A has no legs.
      - `_orphans(dad) == []`.
    - **Sync vs switch to the wallet (Review Focus 5, server).**
      - Dad's language is `my` (`PUT /api/auth/language`). A bill paid from A (M1).
      - Dad's PUT `{"amount": 999}` pauses. Dad's PUT `{"account_id": "family_wallet"}` gives 200.
      - The first answers 409 `entry_changed`, with the message equal to the MY string.
      - The bill's amount is 300, `paid_by_move_id` is None, and M1 is gone. Set the language back to `en`.
    - **Account changed (currency).** Dad's PUT `{"amount": 999}` pauses. Dad's PUT `{"currency": "usd"}` gives 200. The first answers 409. The bill is USD with amount 300, on the USD wallet.
    - **Personal book.**
      - Mum's personal entry is on her account P1.
      - Her PUT `{"amount": 5}` pauses. Her PUT `{"account_id": P2}` gives 200.
      - The first answers 409. The entry keeps its amount and is on P2.
    - **Nothing changed meanwhile.** Dad's plain PUT `{"amount": 301}` on a wallet-paid bill gives 200 with amount 301.
  - **`retry_limit`** (in-process, `tf._backend_async`).
    - Replace `moves.payer_move` with a fake (restore it in `finally`). Calls 1, 3 and 5 return `None`; calls 2, 4 and 6 return `{"_id": "fake-move", "created_by": dad_id}`.
    - Call `transaction_routes.delete_transaction(background_tasks=BackgroundTasks(), transaction_id=bill, book=await get_book(await tf._person_with_book(dad_id), "family"))` on a wallet-paid bill. It raises `HTTPException` with status 409 and `detail["code"] == "entry_changed"`.
    - The fake was called exactly 6 times. The bill still exists, with no record for it.
  - **`stress`:**
    - **5 rounds of delete vs switch.** Each round makes a new wallet-paid bill and runs `fd._race` of Dad's DELETE against Dad's PUT `{"account_id": A}`. The DELETE is 200 and the PUT is 200 or 404. Afterwards `_orphans(dad) == []`.
    - **5 rounds of switch vs switch.** Each round races PUT `{"account_id": A}` against PUT `{"account_id": B}`.
      - The statuses are a subset of `{200, 409}`, with at least one 200.
      - The bill has exactly one `family_payment` move, the one its `paid_by_move_id` names, with `_legs == 2`.
      - `_orphans(dad) == []`.
  - In-process, `translate("family_entry_changed_msg", "en")` and `translate("family_entry_changed_msg", "my")` equal the Global Constraints strings.
- [ ] **Step 2: Run** `& $S\restart_stub.ps1`, then `test_entry_races.py`. Expected: BUG lines in `delete` (orphaned move), `edit` (200 where 409 is due) and `retry_limit`.
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.**
  - `& $S\restart_stub.ps1`, then `test_entry_races.py`. Expected: all PASS.
  - Then `test_family_deletions.py entries moves`, `test_family.py`, `test_accounts.py` and `test_repeats.py`. Expected: no BUG line that is not in their `$S\baseline-auth-race` logs.
- [ ] **Step 5: Commit** `fix(server): a delete or edit re-checks the bill's payment under the money lock`.

### Task 2: The app closes a stale edit screen on `entry_changed`

**Files:**
- Modify: `frontend/lib/providers/transaction_provider.dart`. Add `String? get writeErrorCode`.
  - It is set in `updateTransaction`'s and `deleteTransaction`'s `catch` to `e is ApiException ? e.code : null`.
  - It is cleared wherever `writeError` is cleared.
- Modify: `frontend/lib/screens/transactions/edit_transaction_screen.dart`.
  - Add `static const String changedResult = 'entry_changed';`.
  - In `_updateTransaction`'s failure branch, when `transactionProvider.writeErrorCode == 'entry_changed'`: `_showError(<the provider's writeError>)`, then `Navigator.pop(context, EditTransactionScreen.changedResult)`.
  - In the delete button handler (`:1281-1289`), when `_deleteTransaction()` is false with that code: close the sheet, `_showError(...)`, and pop the screen with `changedResult`.
  - Every other failure is unchanged.
- Modify: `frontend/lib/screens/home/home_screen.dart` `_navigateToEditTransaction` (`:1836-1847`). On `EditTransactionScreen.changedResult`, call `_refreshData()` with no success snackbar.
- Modify: `frontend/lib/screens/transactions/transactions_list_screen.dart:883`. Add `|| result == EditTransactionScreen.changedResult` to the refresh condition.
- Test: `frontend/test/family_entry_test.dart`.
  - Give `_server` two more optional answers, `put` and `del` (for `PUT` and `DELETE /api/transactions/*`).
  - Add a group "an entry changed meanwhile" that uses `_pump(..., onResult:)` as the move-undo tests at `:1193-1214` do.

**Interfaces:**
- Consumes: Task 1's 409 `{"code": "entry_changed", "message"}`.
- Produces: `EditTransactionScreen.changedResult` and `TransactionProvider.writeErrorCode`.

- [ ] **Step 1: Write the failing tests.**
  - **Save.**
    - The PUT answers `_refusal(409, 'entry_changed')`.
    - After Save, `find.text('server says entry_changed')` finds one widget, and the result is `EditTransactionScreen.changedResult`.
  - **Delete.**
    - The DELETE answers `_refusal(409, 'entry_changed')`.
    - After Delete and confirm, the message shows, the sheet is gone, and the result is `changedResult`.
  - **Other refusals unchanged.**
    - A PUT answering `_refusal(403, 'not_allowed')` shows `server says not_allowed`.
    - The screen stays open: the result is still the initial value and the Save button is still found.
- [ ] **Step 2: Run** `flutter test test\family_entry_test.dart`. Expected: the new tests fail.
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.**
  - `flutter test test\family_entry_test.dart test\move_money_test.dart`. Expected: PASS.
  - `flutter analyze`. Expected: no new issues.
  - Then the full `flutter test`, in the background. Expected: the previous count plus 3, all passing.
- [ ] **Step 5: Commit** `feat(app): an entry changed meanwhile closes the edit screen and reloads the list`.

### Task 3: `email_verifications`, with the token stored hashed

**Files:**
- Modify: `backend/sql/tables.py`.
  - Remove `verification_token` and `verification_token_expires_at` from `users`.
  - After `admins` (`:749`), add:

    ```python
    # A verification link out (sign-up or "resend"): the sha256 of the token the e-mail carries, never the token itself.
    # Deleted when the link is used; working state, not a log.
    email_verifications = Table(
        "email_verifications", metadata,
        Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        Column("token_hash", Text, nullable=False),
        Column("expires_at", TS, nullable=False),
        Column("created_at", TS, nullable=False, server_default=func.now()),  # when this link was made
    )
    ```
- Create: `backend/alembic/versions/20261217_a8c4e2f6d1b9_auth_codes.py` (its verification half).
  - **Upgrade:**
    - `op.create_table('email_verifications', ...)` with `op.f('pk_email_verifications')` and `op.f('fk_email_verifications_user_id_users')` (ondelete CASCADE);
    - then the copy below;
    - then `op.drop_column('users', 'verification_token')` and `op.drop_column('users', 'verification_token_expires_at')`;
    - then `print(f"auth_codes: {n} verification links moved")`.

    ```sql
    INSERT INTO email_verifications (user_id, token_hash, expires_at, created_at)
    SELECT id, encode(sha256(convert_to(verification_token, 'UTF8')), 'hex'),
           COALESCE(verification_token_expires_at, now() + interval '48 hours'), now()
    FROM users
    WHERE verification_token IS NOT NULL AND verification_token <> '' AND NOT is_verified
    ```
  - **Downgrade:** add both columns back (Text, timestamptz, nullable), then `op.drop_table('email_verifications')`. The links are lost and people re-request one; the docstring says this.
- Create: `backend/sql/auth_codes.py`.
  - Module docstring: the in-flight sign-in secrets (verification links, reset codes, lockouts). Only hashes are stored. Using one is a single-use `DELETE ... RETURNING` plus the account update in one `transaction()`.
  - Plain Core, rows as dicts.
- Modify: `backend/sql/users.py`. Remove `mark_verified`.
- Modify: `backend/auth_routes.py`.
  - Add `_hash_token(token: str) -> str` (sha256 hex). It replaces the inline `hashlib.sha256(...)` at `:419` and `:449` too.
  - **`register`:** drop the two fields from `new_user`. Call `set_verification(user_id, _hash_token(token), now + VERIFICATION_TOKEN_TTL)` inside the existing `transaction()`, after `create_personal_book`.
  - **`verify_email`:**
    - Already verified: the same message.
    - `row = get_verification(id)`.
    - Missing row or hash mismatch: re-read the person. If they are verified now, give the "already verified" message, else 400 `GENERIC_VERIFY_ERROR`.
    - `now > row["expires_at"]`: 400.
    - Otherwise `use_verification(...)`, then the same success message whatever it returns (as today).
  - **`resend_verification_email`:** `set_verification(...)` in place of `update_user`.
- Create: `e2e/test_auth_codes.py`.
  - Docstring, `check` and `main()` as `test_family_deletions.py`. `migration` always runs last.
  - Sections: `schema`, `verification`, `migration`. Task 4 adds `resets` and `admin_tools`.
  - Imports: `test_plans as t`, `test_family as tf` (`_columns`, `_expect_cols`, `_violates`, `_backend_async`, `_registrar`, `_race` via `test_family_deletions`), and `test_api as tapi` (`latest_verify_token`, `latest_otp`; its suite runs only under `__main__`).
  - Addresses are `f"ac-{name}-{tag}@example.com"` (the API's e-mail validator refuses `.test`).
  - `REVISION = "a8c4e2f6d1b9"`, `BEFORE = "d4f8b2a6c9e1"`.
- Modify: `e2e/run_backend_suite.py`. Append `"test_auth_codes"` to `SUITES` and `PRINT_ONLY`.
- Modify (changed expectations):
  - `e2e/test_api.py`: `register_verified` and `t_auth:128-131` take the token from `latest_verify_token(email)`. Remove `verify_field`.
  - `e2e/test_regressions2.py:54-61` and `e2e/test_regressions_all.py:86-95` compare `SELECT token_hash FROM email_verifications WHERE user_id = (SELECT id FROM users WHERE email = %s)` before and after the resend.
  - `e2e/test_user_admin.py:192` selects only `password_reset_otp`.
  - `e2e/test_family_deletions.py:888` checks `at_head not in (None, BEFORE)` ("at or past the book_deletions revision").

**Interfaces:**
- Produces:
  - `sql.tables.email_verifications`; revision `a8c4e2f6d1b9`.
  - `sql.auth_codes`:
    - `async set_verification(user_id: str, token_hash: str, expires_at: datetime) -> None`. This is `INSERT ... ON CONFLICT (user_id) DO UPDATE` of `token_hash`, `expires_at` and `created_at = now()`.
    - `async get_verification(user_id: str) -> Optional[Dict[str, Any]]`.
    - `async use_verification(user_id: str, token_hash: str, now: datetime) -> bool`. Inside `transaction()`: `DELETE FROM email_verifications WHERE user_id = :u AND token_hash = :h RETURNING user_id`. Only when a row came back: `UPDATE users SET is_verified = true, verified_at = :now`. Returns whether it verified.
  - `auth_routes._hash_token(token: str) -> str`.

- [ ] **Step 1: Write the failing checks.**
  - **`schema`:**
    - `email_verifications` has `user_id`, `token_hash`, `expires_at` and `created_at`, all NOT NULL; `created_at` defaults.
    - `users` has neither moved column and still has `is_verified`, `verified_at` and `verified_via`.
    - `_violates` refuses: a second row for one person, a NULL `token_hash`, a NULL `expires_at`, an unknown `user_id`.
    - Deleting the person removes their row.
  - **`verification`:**
    - **Register.** Register P through the API and take `tok` from the outbox link.
      - The row's `token_hash == sha256(tok)` and `!= tok`.
      - `tok` appears in no column of P's `users` row.
      - `expires_at - created_at` is 48 h ± 60 s.
    - **Wrong and right tokens.**
      - `token=wrong` gives 400 with `detail == "Invalid or expired verification link. Please request a new one."`.
      - `tok` gives 200 with `{"message": "Email verified successfully! Your account is now active."}`. The row is gone, `is_verified` is true and `verified_at` is within 10 s.
      - `tok` again gives 200 with `"Email is already verified. You can log in."`.
    - **Expired link.** Q's row is set to `expires_at = now() - interval '1 minute'` by SQL. The link gives 400, and Q stays unverified with the row kept.
    - **Resend.**
      - Q's resend gives the generic 200 and a new outbox token `tok2`, whose hash replaces the old one.
      - The old token gives 400 and `tok2` verifies.
      - A resend for verified P creates no row. A resend for an unknown address gives the generic 200.
    - **One link clicked twice at once.** R's link is sent twice through `fd._race`. Both answers are 200, R is verified, and there is no row.
  - **`migration`** (the database is at head in a `finally`, and the seeded people are deleted):
    - **At head.**
      - `t.current_revision == REVISION`.
      - `downgrade BEFORE` succeeds, the table is gone and the two columns are back.
    - **Seed** at `BEFORE`, by SQL (`id, name, email, password` plus the columns):
      - V1: unverified, `T1 = secrets.token_urlsafe(32)`, expiry now+10 h;
      - V2: unverified, `T2`, NULL expiry;
      - V3: verified, with a token;
      - V4: unverified, `T4`, expiry now−1 h.
    - **Review Focus 2 (links).** Upgrade to head.
      - V1's row has `token_hash == sha256(T1)` and the seeded expiry. V2's `expires_at` is now+48 h ± 60 s. V3 has no row.
      - Through the API, V1's link with `T1` and V2's link with `T2` both give 200 and verify them. V4's link gives 400.
    - **Down again.** A second downgrade leaves `verification_token` NULL for V4 and drops the table. Upgrade head succeeds.
- [ ] **Step 2: Run** `& $S\restart_stub.ps1`, then `test_auth_codes.py`. Expected: BUG lines (no table).
- [ ] **Step 3: Implement** the Files above.
- [ ] **Step 4: Verify.**
  - `& $S\restart_stub.ps1 -Fresh`, then, in order:
    - `test_api.py`, `test_regressions_all.py`, `test_regressions2.py`;
    - `test_auth_codes.py`;
    - `test_user_admin.py`;
    - `test_family_deletions.py migration`;
    - `test_plan_history.py migration`.
  - Expected: `test_auth_codes` all PASS. The others show no BUG/FAIL line absent from their `$S\baseline-auth-race` logs.
- [ ] **Step 5: Commit** `feat(server): verification links in email_verifications, stored hashed`.

### Task 4: `password_resets` for people and admins, and the full run

**Files:**
- Modify: `backend/sql/tables.py`.
  - Remove the seven `password_reset_*` columns from `users` and the five from `admins`.
  - After `email_verifications`, add:

    ```python
    # A password reset in flight, or a lockout still running, for one person OR one admin. The code is an HMAC and the
    # reset token a sha256, never the values themselves. The lockout lives here because it must outlive the code it
    # locked; a row kept only for an ended lockout is harmless (the next request starts a fresh window).
    password_resets = Table(
        "password_resets", metadata,
        Column("id", Text, primary_key=True),
        Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE")),
        Column("admin_id", Text, ForeignKey("admins.id", ondelete="CASCADE")),
        Column("otp_hash", Text),
        Column("otp_expires_at", TS),
        Column("attempts", Integer, nullable=False, server_default="0"),
        Column("attempts_since", TS),
        Column("locked_until", TS),
        Column("token_hash", Text),
        Column("token_expires_at", TS),
        UniqueConstraint("user_id"),
        UniqueConstraint("admin_id"),
        CheckConstraint("(user_id IS NULL) <> (admin_id IS NULL)", name="one_owner"),
        CheckConstraint("(otp_hash IS NULL) = (otp_expires_at IS NULL)", name="otp_pair"),
        CheckConstraint("(token_hash IS NULL) = (token_expires_at IS NULL)", name="token_pair"),
        CheckConstraint("admin_id IS NULL OR token_hash IS NULL", name="admin_no_token"),  # an admin's code sets the password
        CheckConstraint("attempts >= 0", name="attempts_nonnegative"),
    )
    ```

    The names follow the convention: `pk_password_resets`, `uq_password_resets_user_id`, `uq_password_resets_admin_id`, `fk_password_resets_user_id_users`, `fk_password_resets_admin_id_admins`, and `ck_password_resets_{one_owner,otp_pair,token_pair,admin_no_token,attempts_nonnegative}`.
- Modify: `backend/alembic/versions/20261217_a8c4e2f6d1b9_auth_codes.py` (add the reset half; update the docstring).
  - **Upgrade, after the verification half:**
    - `op.create_table('password_resets', ...)` with every name above via `op.f`;
    - then the copy for users below;
    - then the same copy for admins: `admin_id`, no token columns, `FROM admins`, the same `WHERE` without the token columns;
    - then drop the 7 + 5 columns;
    - the print line gains the two reset counts.

    ```sql
    INSERT INTO password_resets (id, user_id, otp_hash, otp_expires_at, attempts, attempts_since, locked_until,
                                 token_hash, token_expires_at)
    SELECT gen_random_uuid()::text, id,
           CASE WHEN password_reset_otp_expiry IS NOT NULL THEN password_reset_otp END,
           CASE WHEN password_reset_otp IS NOT NULL THEN password_reset_otp_expiry END,
           GREATEST(COALESCE(password_reset_attempts, 0), 0), password_reset_attempts_since, password_reset_locked_until,
           CASE WHEN password_reset_token_expiry IS NOT NULL THEN password_reset_token END,
           CASE WHEN password_reset_token IS NOT NULL THEN password_reset_token_expiry END
    FROM users
    WHERE password_reset_otp IS NOT NULL OR password_reset_otp_expiry IS NOT NULL OR password_reset_attempts IS NOT NULL
       OR password_reset_attempts_since IS NOT NULL OR password_reset_locked_until IS NOT NULL
       OR password_reset_token IS NOT NULL OR password_reset_token_expiry IS NOT NULL
    ```
  - **Downgrade, before the verification half:**
    - re-add the 12 columns (Text / timestamptz / Integer, nullable);
    - `UPDATE users u SET password_reset_otp = r.otp_hash, ... FROM password_resets r WHERE r.user_id = u.id`, with all seven;
    - the same for `admins` (five, `r.admin_id = a.id`);
    - `op.drop_table('password_resets')`.
- Modify: `backend/sql/auth_codes.py`. Add the reset functions (Interfaces).
- Modify: `backend/sql/users.py`. Remove `consume_reset_attempt` and `reset_password_with_token`.
- Modify: `backend/sql/admins.py`.
  - Remove `set_reset_code`, `consume_reset_attempt` and `reset_password_with_code`.
  - `change_password`'s "keep in step" note now names `auth_codes.set_admin_password_with_code`.
- Modify: `backend/auth_routes.py`.
  - **`issue_reset_code`:** reads `row = get_reset("user", id)` for `locked_until` and `attempts_since`. It then calls `store_code("user", id, hmac, now + OTP_TTL, new_window_at=now if <today's fresh-window rule> else None)`.
  - **`verify_password_reset_otp`:**
    - `consume_attempt("user", id, now, OTP_MAX_ATTEMPTS)`;
    - compare `row["otp_hash"]`;
    - on the 5th wrong code (`row["attempts"] >= OTP_MAX_ATTEMPTS`), `lock_resets("user", id, now + OTP_LOCKOUT)`;
    - on success, `store_reset_token(id, _hash_token(rt), now + RESET_TOKEN_TTL)`.
  - **`reset_password`:** reads `get_reset("user", id)` for `token_hash` and `token_expires_at`, then `set_password_with_token(...)`.

  Every answer and message is unchanged.
- Modify: `backend/admin_reset.py`. Do the same with `who="admin"`. The final step is `set_admin_password_with_code(admin_id, stored_hash, password_hash)`.
- Modify: `backend/user_admin_routes.py:221-229`. Use `async with transaction():` around `users_db.update_user(user_id, email=new)` and `auth_codes.forget_codes(user_id)`. The `except IntegrityError` stays outside.
- Test: `e2e/test_auth_codes.py`. Extend `schema` and `migration`, and add `resets` and `admin_tools`.
- Modify (changed expectations):
  - **`e2e/test_admin_accounts.py`:**
    - Add `_reset_row(aid)`: the admin's `password_resets` row, or `{}`.
    - Rename the keys to `otp_hash`, `otp_expires_at`, `attempts`, `attempts_since`, `locked_until`.
    - `:211-214` becomes "the admin has no `password_resets` row afterwards".
    - `:238` becomes `UPDATE password_resets SET otp_expires_at = ... WHERE admin_id = %s`.
    - `:252` becomes `not row["attempts"]`.
    - `:265-278` compares the admin's and the person's rows.
    - `:367` becomes `INSERT ... ON CONFLICT (admin_id) DO UPDATE SET locked_until`.
  - **`e2e/test_user_admin.py`:**
    - `:192-193` becomes "no `password_resets` row with an `otp_hash` for the person".
    - `:500` and `:507` set and clear `locked_until` through an upsert on `user_id`.

**Interfaces:**
- Consumes: Task 3's `sql.auth_codes` and `auth_routes._hash_token`.
- Produces: `sql.tables.password_resets` and `sql.auth_codes`:
  - `Who = Literal["user", "admin"]`. `_owner(who)` gives `password_resets.c.user_id` or `.c.admin_id`.
  - `async get_reset(who: Who, owner_id: str) -> Optional[Dict[str, Any]]`.
  - `async store_code(who: Who, owner_id: str, otp_hash: str, otp_expires_at: datetime, new_window_at: Optional[datetime]) -> None`.
    - It runs `INSERT (id=str(uuid4()), owner, otp_hash, otp_expires_at, attempts=0, attempts_since=new_window_at) ON CONFLICT (owner) DO UPDATE SET otp_hash, otp_expires_at`.
    - When `new_window_at` is not None, the update also sets `attempts = 0`, `attempts_since = new_window_at` and `locked_until = NULL`.
    - It never touches the token.
  - `async consume_attempt(who: Who, owner_id: str, now: datetime, max_attempts: int) -> Optional[Dict[str, Any]]`. This is exactly one statement:

    ```sql
    UPDATE password_resets SET attempts = attempts + 1
    WHERE <owner> = :owner_id AND otp_hash IS NOT NULL AND otp_expires_at > :now
      AND attempts < :max_attempts AND (locked_until IS NULL OR locked_until <= :now)
    RETURNING *
    ```
  - `async lock_resets(who: Who, owner_id: str, until: datetime) -> None`. It sets `locked_until = until` and `otp_hash = otp_expires_at = NULL`.
  - `async store_reset_token(user_id: str, token_hash: str, expires_at: datetime) -> None`. It sets the token and clears `otp_hash`, `otp_expires_at`, `attempts_since` and `locked_until`, with `attempts = 0`.
  - `async set_password_with_token(user_id: str, token_hash: str, password_hash: str, changed_at: datetime) -> bool`. Inside `transaction()`:
    - `DELETE FROM password_resets WHERE user_id = :u AND token_hash = :h RETURNING id`;
    - only when a row came back, today's `users` update (`password`, `password_changed_at`, `password_version + 1`, `is_verified = true`, `verified_at = COALESCE(verified_at, changed_at)`) and `DELETE FROM email_verifications WHERE user_id = :u`.
  - `async set_admin_password_with_code(admin_id: str, otp_hash: str, password_hash: str) -> Optional[Dict[str, Any]]`. Inside `transaction()`:
    - `DELETE FROM password_resets WHERE admin_id = :a AND otp_hash = :h RETURNING id`;
    - only then `UPDATE admins SET password, password_changed_at = now (UTC), password_version + 1 RETURNING *`, as a `row_to_doc`.
  - `async forget_codes(user_id: str) -> None`. It sets `otp_hash`, `otp_expires_at`, `token_hash`, `token_expires_at` and `attempts_since` to NULL and `attempts = 0`, and keeps `locked_until`.

- [ ] **Step 1: Write the failing checks.** `_hmac(owner_id, code)` is `hmac.new(os.environ["SECRET_KEY"].encode(), f"{owner_id}:{code}".encode(), hashlib.sha256).hexdigest()`. Stubenv sets the key the stub uses.
  - **`schema` additions:**
    - **Columns.** `password_resets` nullability is as in the Interfaces table; `attempts` defaults to 0.
    - **Gone from `users` and `admins`.** `users` has exactly 18 columns and none of the nine. `admins` has none of the five.
    - **Constraints.** `pg_constraint` holds the five CHECK names and both unique names.
    - **Refused by `_violates`:**
      - both owners set;
      - neither owner set;
      - `otp_hash` without `otp_expires_at`, and the reverse;
      - `token_hash` without `token_expires_at`, and the reverse;
      - an admin row with a token;
      - `attempts = -1`;
      - a second row for one person, and for one admin;
      - an unknown person, and an unknown admin.
    - **Accepted.** A person's row with a token, and an admin's row with a code.
    - **Cascades.** Deleting the person, and the admin, removes the row.
  - **`resets`:**
    - **Request.** For P (via `tf._registrar`), request-otp gives the generic 200 and the outbox code `code`. P's row has:
      - `otp_hash == _hmac(P, code) != code`;
      - `otp_expires_at` 540-601 s ahead;
      - `attempts == 0`, `attempts_since` within 10 s;
      - `locked_until` and `token_hash` NULL.
    - **Verify and reset.**
      - A wrong code gives 400 with `{"detail": "Invalid or expired OTP. Please request a new one."}` and `attempts == 1`.
      - The right code gives 200 and `rt`. The row now has `token_hash == sha256(rt)`, the token expiring 540-601 s ahead, and `otp_hash`, `attempts_since` and `locked_until` NULL with `attempts == 0`.
      - reset-password with `rt` gives 200. The row is gone and sign-in works with the new password.
      - `rt` again gives 400 with `"Invalid or expired reset session. Please start over."`.
    - **A new code while a token is out (as today).** For S, after verify-otp gave `rt`, an in-process `issue_reset_code` (fresh limiter) sends a code. `rt` then still resets: 200.
    - **The window survives a new request.** P2 makes 3 wrong tries. An in-process `issue_reset_code` gives `attempts == 3` and the same `attempts_since`.
    - **Review Focus 3.** For Q:
      - request; `fd._race` of 8 verify-otp with a wrong code gives eight 400s;
      - `attempts == 5`, `locked_until` 29-30 min ahead, `otp_hash` NULL;
      - the right code gives 400;
      - a new request-otp gives the generic 200, no new mail, and an unchanged row;
      - in-process `issue_reset_code` gives `("locked", locked_until)`;
      - after `locked_until = now() - interval '1 second'` by SQL, in-process `issue_reset_code` sends, with `attempts == 0` and `locked_until` NULL.
    - **Review Focus 4.**
      - For R: request, then verify gives `rt`.
      - `fd._race` of two reset-passwords with `rt` and different passwords gives sorted statuses `[200, 400]`.
      - `password_version` is up by exactly 1, and the row is gone.
    - **An unverified person's reset verifies them.** Their reset completes, they become verified, and their `email_verifications` row is gone.
  - **`admin_tools`:**
    - **Rows.**
      - An admin's request (`POST /api/admin/forgot-password/request`) makes a row with `admin_id` set and `user_id` NULL.
      - After a full admin reset the row is gone.
      - An admin and a person sharing one address have two separate rows.
    - **E-mail change.** E gets a code, then a token (verify), then `locked_until` is set 20 min ahead by SQL. The root super admin (`root-admin@example.com`, `e2e-root-admin-pass`) PUTs E's e-mail. Then:
      - the row keeps `locked_until`;
      - `otp_hash` and `token_hash` are NULL, `attempts == 0`, `attempts_since` NULL;
      - reset-password for the new address with the old token gives 400.
    - **No row.** An e-mail change for a person with no row gives 200 and still no row.
  - **`migration` additions.** Seed at `BEFORE` (people as in Task 3; admins by `INSERT INTO admins (id, name, email, password, role)`):
    - R1: `otp = _hmac(R1, "123456")`, expiry now+5 min, attempts 2, since now−1 min;
    - R2: `locked_until` now+20 min, attempts 5, since now−5 min;
    - R3: `token = sha256(T)`, expiry now+5 min;
    - R4: an otp with a NULL expiry;
    - A1 (admin): `otp = _hmac(A1, "654321")`, expiry now+5 min, attempts 1, since now;
    - A2 (admin): `locked_until` now+20 min.

    Then:
    - **Upgrade.** Rows match the seeds:
      - R2: attempts 5, `otp_hash` NULL;
      - R4: both otp columns NULL;
      - A1 and A2: `user_id` NULL.
    - **Down again.** A downgrade puts the same values back in the columns: R1's otp and attempts, R2's `locked_until`, R3's token, A1's otp, A2's lock. Upgrade head again.
    - **Review Focus 2 (resets):**
      - R1's verify-otp with `123456` gives 200 and then reset-password gives 200;
      - R3's reset-password with `T` gives 200;
      - in-process `issue_reset_code(R2)` gives `locked` with R2's `locked_until`;
      - A1's admin reset with `654321` gives 200 and the row is gone (body as `test_admin_accounts._reset`).
- [ ] **Step 2: Run** `& $S\restart_stub.ps1 -Fresh` (the revision file changes in this task), then `test_auth_codes.py`. Expected: BUG lines (no `password_resets`).
- [ ] **Step 3: Implement** the Files above. Then `Get-ChildItem C:\projects\Flow\backend -Recurse -Include *.py | Select-String -Pattern 'password_reset_|verification_token'` finds, outside `backend\alembic\versions\`, only local variable and parameter names (no column read or write).
- [ ] **Step 4: Verify.**
  - `& $S\restart_stub.ps1 -Fresh`, then, in order:
    - `test_api.py`, `test_regressions_all.py`, `test_regressions2.py`;
    - `test_auth_codes.py`;
    - `test_user_admin.py`, `test_admin_accounts.py`;
    - `test_family_deletions.py migration`, `test_plan_history.py migration`.
  - Expected: `test_auth_codes` all PASS, and no BUG/FAIL line absent from the baseline logs.
  - Then `& $S\restart_stub.ps1 -Fresh` and the **full suite** `run_backend_suite.py`, in the background, once.
  - Compare per file: for every `e2e\logs_<suite>.txt`, count `[PASS]`, `[INFO]`, `[BUG]` and `[FAIL]` against `$S\baseline-auth-race\logs_<suite>.txt`, and list every BUG/FAIL line that is not in the baseline. Expected: none, apart from the rulings listed in the reports. The new suites, `test_entry_races` and `test_auth_codes`, are all PASS. There are no crashes.
- [ ] **Step 5: Commit** `feat(server): password resets and lockouts in password_resets, off users and admins`.

## Planner's calls

1. **One SQL module, `backend/sql/auth_codes.py`, for both tables.** It also holds the cross-table "use a code" writes (account update plus row delete). `sql/users.py` and `sql/admins.py` lose their reset and verify helpers, so no second place writes this state.
2. **Upserts use `ON CONFLICT` on the owner column.** Its unique constraint, or the PK for `email_verifications`, makes them work. `password_resets.id` is `str(uuid4())` Text (house style); the migration uses `gen_random_uuid()::text`, as plan history does.
3. **Single use is `DELETE ... RETURNING`, then the account update, in one transaction.** A second request with the same token or code waits on the row lock, finds nothing, and changes nothing. The attempt count stays one `UPDATE ... RETURNING` on `password_resets`.
4. **A finished reset also deletes the person's `email_verifications` row.** The reset verifies the account (as today), so the link is dead weight; the verify route answers "already verified" before ever reading it.
5. **`verify_email` re-reads the person when the row is missing or does not match.** If the person is verified by then, it answers "already verified". Two reads (person, then row) would otherwise let a double-clicked link answer 400 where today it answers 200.
6. **The migration copies only unverified people's tokens.** A verified person's leftover token was never in flight.
   - An OTP or reset token without its expiry is dropped: it never worked, because both routes require the expiry.
   - A reset row is copied when any of the seven fields is set. The attempt window and lockout matter without a code.
7. **The revision is written over two commits.** Task 3 writes the verification half and Task 4 adds the reset half. Each commit has one source of truth per flow and passing tests. The revision is unpushed and undeployed, and the e2e database is rebuilt with `-Fresh`.
8. **The delete's retry is a `for ... else` loop over `_ENTRY_LOCK_TRIES`.** It works out `payer_move` before and under the lock. Leaving the `async with` by `continue` commits an empty transaction and releases every lock before the next try, so it never holds one lock while waiting for another.
   - The locks a payment needs are always the book's plus the caller's own personal book. Once both are held nothing can need more. So the loop retries at most once through real requests.
   - The 3-try 409 is a guard that only a faked `payer_move` can reach; Task 1 pins it that way.
9. **The delete's goal guard and budget-alert currency use the re-read entry** (`fresh or transaction`). It is the same answer when nothing changed, and the right one when an edit landed while the delete waited.
10. **The edit's re-check applies to every book**, the personal book included. The spec ties it to the two fields the edit's checks depend on, which exist in both books.
11. **The deterministic race technique is a pause point on `moves.payer_move`, installed by `stubenv.patch_loaded_modules()`.**
    - It is steered through a control file, like `FAKE_CONTROL`. `payer_move` runs in both routes after the read and before the lock.
    - `stubenv` is imported only by the e2e server and tests, so production has no hook at all.
    - The hold ends by itself after 15 s, so a broken test cannot hang the stub.
12. **The message key is `family_entry_changed_msg`**, because `refuse` prefixes `family_`, as `_not_a_move_leg` already does for personal books. It shows up in the admin Texts tab's family area by itself.
13. **The app closes the stale edit screen with `EditTransactionScreen.changedResult`, and its callers reload.** Reloading in place would also drop what was typed, and the message tells the person to reload. Home shows no "updated" snackbar for it. An older app keeps the screen open and shows the server's message; a repeated Save is re-checked against the fresh entry.
14. **A non-payer's delete is never retried.** `payer_move` is None for anyone but the payer. An admin's delete keeps today's rule (the payment stays; `payment_removed: false`), and Review Focus 1 pins it.
15. **The e-mail correction clears codes in the same transaction as the e-mail update.** Today that is one `UPDATE`. `attempts` becomes 0 where it was NULL; the code reads both the same way.
16. **The two new suites go in `PRINT_ONLY` too**, so their lines count in the suite's TOTAL.
