# Family entry rights Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In a family book, only the member who added an entry or repeat can change, delete or stop it. Admins can do
so only when the adder is no longer an active account member.

**Architecture:** One server rule in `families/book.py`, used by the entry routes and the repeat routes. The app mirrors
it in `canChangeEntry`, and repeats keep trusting the server's flags.

**Tech Stack:** FastAPI + SQLAlchemy Core (asyncpg), print-only e2e scripts, Flutter.

**Spec:** docs/superpowers/specs/2026-12-18-family-entry-rights-design.md
**Code map (read it; file:line for everything below):** docs/superpowers/plans/2026-12-18-family-entry-rights-codemap.md

## Global Constraints
- The rule: family entry/repeat changes are allowed when `added_by_member_id == caller's member id`. They are also
  allowed for an owner/admin when the adder is NOT an active account member of this family: status `former`, kind not
  `account`, `user_id` NULL, id unknown, or `added_by_member_id` NULL. Otherwise 403 `not_allowed`. Test status and kind,
  never role.
- Refusal: `refuse(book.person, 403, "not_allowed")`, with the existing text. No new server strings.
- Personal books are unchanged, plain members are unchanged, and the read-only family repair rule for stopping a repeat
  is unchanged.
- No "paid by someone else" guard (design D4). The behaviour for a former payer's paid bill stays as today.
- App lock text `entryNotYoursReason`: EN "Only the person who added this entry can change it."; MY
  "ဒီစာရင်းကို ထည့်ခဲ့သူသာ ပြင်နိုင်ပါတယ်။" with a `// needs native review` comment.

## Review Focus
1. An ex-admin who left: their row keeps role `admin`. They must not count as an active adder, and their entries become
   changeable by the current admins.
2. Two admins: admin A cannot change admin B's entry while B is active. Once B leaves, A can.
3. A repeat list with several setters must not run one member query per repeat.
4. A member who left and was re-invited (same member id, active again) gets their rights back, and admins lose them
   again.
5. A former payer's paid bill: an admin's delete is 200 and the payment move stays, as today.

---

### Task 1: Server rule, entry and repeat routes, e2e tests, spec amendments

**Files:**
- Modify: `backend/families/book.py` (`can_change_entry`, `require_change_entry`)
- Modify: `backend/transaction_routes.py` (PUT ~940, DELETE ~1077: await the new async check)
- Modify: `backend/repeat_routes.py` (`_can_change`, `_can_stop`, `_response`/`list_repeats` with one member fetch, PATCH
  ~161, stop ~222)
- Modify tests: `e2e/test_family.py`, `e2e/test_family_deletions.py`, `e2e/test_accounts.py`, `e2e/test_repeats.py`
  (code map §6 lists every check that flips)
- Modify docs: one dated amendment line in each spec listed in code map §7 (2026-11-13-family-book-design.md lines
  41/46 get the new rule; the others point to the new design)

**Interfaces:**
- Produces: `can_change_entry(book, entry, active_ids: Collection[str]) -> bool` (pure) and
  `async require_change_entry(book, entry) -> None` (looks up the adder; 403 `not_allowed`). A helper to get the set of
  active account member ids for a family from one query, e.g. `async active_account_ids(book) -> set[str]` (empty for a
  personal book).

- [ ] Step 1: Flip the e2e checks the code map lists to the new expectations, and add new checks:
  - an admin editing and deleting an active member's entry: 403 `not_allowed`;
  - after that member leaves (`fdb` leave route, or the SQL `status='former'` pattern at test_accounts.py:1649-1659):
    200 for edit and delete;
  - an ex-admin who left: the current admin may change their entry (Review Focus 1);
  - admin vs admin, before and after leaving (Review Focus 2);
  - re-invited member: admin 403 again (Review Focus 4, if the invite flow is cheap to drive in e2e; otherwise say so
    in the report);
  - a former payer's paid bill deleted by an admin: 200, and the payment move and legs stay (Review Focus 5);
  - repeats: an admin's GET of an active member's repeat has `can_change` and `can_stop` false, and PATCH/stop give
    403 `not_allowed`; after the setter leaves, both are true and PATCH/stop are 200;
  - rewrite test_family_deletions.py:393-397 (two admins deleting at once) as two deletes by the adder, or by admins
    after the adder left.
- [ ] Step 2: Run them on the old code and record the [BUG] lines.
- [ ] Step 3: Implement the rule (Interfaces) and wire every caller. Repeat lists fetch the active ids once.
- [ ] Step 4: Run, one at a time, on the shared stub: test_family, test_family_deletions, test_accounts, test_repeats,
  test_entry_races, test_texts, test_sweep, and test_api after a `-Fresh` restart. Expect no [BUG].
- [ ] Step 5: Add the spec amendments, then commit.

### Task 2: App mirrors the rule

**Files:**
- Modify: `frontend/lib/utils/family_entries.dart` (`canChangeEntry` and its doc comment)
- Modify: `frontend/lib/services/localization_service.dart` (`entryNotYoursReason` EN ~1419 and MY ~2800)
- Modify test: `frontend/test/family_entry_test.dart` (~1062-1080 table)

**Interfaces:**
- Consumes: the server rule from Task 1 (same truth table).

- [ ] Step 1: In the table test, change the row "an admin, someone else's entry" (active adder `_byMum`) to false. Add
  rows:
  - admin with a former adder (`_byUncle`): true;
  - member with a former adder: false;
  - owner with an active adder: false;
  - admin with an adder id not in members: true.

  Run it and see it fail.
- [ ] Step 2: Implement:
  - the adder is me → true;
  - no adder, or the adder is not found in `family.members`, or is found with `isFormer` / not an account → `isAdmin`;
  - otherwise false.

  Update the EN and MY lock text exactly as in the Global Constraints.
- [ ] Step 3: Run `flutter test` (whole app suite) and `flutter analyze` from `frontend/`. Both must be clean, apart
  from issues already on main; list those if any.
- [ ] Step 4: Commit.
