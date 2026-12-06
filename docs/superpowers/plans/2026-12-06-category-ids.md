# Category IDs, Category Editor and Myanmar Category Names Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entries and budget lines store a permanent category ID instead of copied English names. The admin panel
gets a Categories editor. The app shows Myanmar category names.

**Architecture:**
- Stage 1 (Tasks 1-6), nothing looks different:
  - `categories` becomes a list of main and sub categories with IDs. `transactions.category_id` and
    `budget_allocations.category_id` replace the name columns.
  - The SQL layer joins the current names back in on every read, so labels always show today's name.
  - Writes resolve names (older apps, Ko Toe Pwar) or IDs (new app) through one `CategoryIndex`.
  - Logic that keyed on names now keys on IDs or fixed `key`s.
- Stage 2 (Tasks 7-9): the admin API and page, the Myanmar drafts, and the app showing Myanmar names and list icons.

**Tech Stack:** FastAPI, SQLAlchemy Core and Alembic on PostgreSQL, Python e2e checks against the local stub, Flutter
(Provider, `MockClient` tests), React admin panel (Vite).

**Spec:** docs/superpowers/specs/2026-12-06-category-ids-design.md

## Global Constraints

- Every existing request and response field stays, with the same meaning. Older installed apps send and read English
  names only and must keep working. New fields are only added.
- Code never matches on a category's name for logic. It uses `id` or `key`. Names are for display labels and Ko Toe
  Pwar's prompts (English, visible categories only).
- **Name rules** (create and rename; English and Myanmar alike):
  - length 1-60 after trimming;
  - no " - " or " > ";
  - main names are unique per type among mains, and sub names are unique per type across all mains (case-insensitive);
  - a name may not equal a name at the other level within the type, except a sub sharing its own main's name.
- **Hidden:**
  - A hidden category, or a sub whose main is hidden, is left out of the app's category list and Ko Toe Pwar's list.
  - It is refused for a NEW entry or budget line (422 `category_hidden`), but kept when an existing entry or budget is
    edited without changing its category.
  - A sub's own hidden flag is independent of its main's.
- **Built-in transfer categories:** "Transfer" / "Family wallet", one per type. They are never in the app's list, Ko Toe
  Pwar's list or the admin editor.
- **Protected categories:** the transfer categories and the "Other" catch-alls with their mains (`PROTECTED_KEYS`).
  They can't be hidden. The catch-alls can be renamed.
- **Key format:**
  - main `"{type}:{main_slug}"`, sub `"{type}:{main_slug}/{sub_slug}"`;
  - slugs are lowercase ASCII words joined by `_`, made from the seeded English names;
  - every seeded category gets a key; editor-added categories have none; keys are never shown or changed.
- **Icon keys** (main categories), matching the app's current icons: `restaurant`, `home`, `bus`, `shopping_bag`,
  `movie`, `favorite`, `school`, `flight`, `account_balance`, `work`, `trending_up`, `card_giftcard`, `replay`,
  `category`.
- **No cache:** category reads are not cached across requests (about 100 rows, one query), so admin changes take
  effect at once on every worker. The 5-minute cache in `transaction_routes.py` goes.
- **Commands and environment:**
  - Use local throwaway DBs and the e2e stub only. Never read `.env*` files.
  - Backend checks run from `C:\projects\Flow\e2e` with `E2E_FAKE_AI=1`, `PYTHONIOENCODING=utf-8` and the scratchpad
    venv Python; restart the stub after backend edits.
  - Flutter: `C:\flutter\bin\flutter.bat test` / `analyze` from `C:\projects\Flow\frontend`. Analyze stays at 166
    issues. Revert the generated plugin registrants before committing.
  - Admin: `npm run lint` and `npm run build` in `admin/`; lint stays at its baseline (1 known error).

## Review Focus

1. **An entry that migrated into a hidden legacy category is edited** (amount only): saved, keeps its category, not
   refused. Test: Task 2.
2. **A budget with a main-only line, whose spend comes from that main's subs:** the same spent and percentage before
   and after the migration, and after renaming the main. Test: Tasks 1 and 3.
3. **An older app sends a name that no longer exists** (renamed meanwhile): 422 `unknown_category`, never a 500 or a
   silent catch-all. Test: Task 2.
4. **Family transfer legs:** never counted as spending or income, still labelled "Transfer / Family wallet", and
   both types work. Test: Tasks 1 and 2.
5. **A recurring entry whose category is hidden later** keeps creating occurrences in that category. Test: Task 2.

---

## Stage 1: IDs underneath, no visible change

### Task 1: The new category list and the backfill migration

**Files:**
- Create:
  - `backend/category_defaults.py`: the default tree, moved out of `backend/database.py` `initialize_categories()`,
    with keys, icons and `PROTECTED_KEYS` / `FALLBACK_KEYS` / `TRANSFER_KEYS`;
  - `backend/alembic/versions/20261206_<rev>_category_ids.py` (down_revision `a6c2e8f4b1d9`).
- Modify:
  - `backend/sql/tables.py`: `categories`, `transactions` (~116), `budget_allocations` (~305);
  - `backend/sql/categories.py`: seeding, and `get_categories_doc` reads the new table into today's exact doc shape,
    so every current caller keeps working until Task 2;
  - `backend/sql/docs.py`: `categories_docs`, `category_rows`;
  - `backend/database.py`: `initialize_categories` uses `category_defaults`;
  - `e2e/pgcompat.py`: wherever it writes the `categories` table.
- Test: `e2e/test_category_ids.py` (new; add `"test_category_ids"` to `SUITES` in `e2e/run_backend_suite.py`).

**Interfaces:**
- Produces, the new `categories` table:
  - columns: `id` Text PK (uuid4 str), `type` ('inflow'/'outflow'), `parent_id` Text NULL FK to `categories.id`,
    `name` Text, `name_my` Text NULL, `position` SmallInteger, `hidden` Boolean default false, `icon` Text NULL,
    `key` Text NULL UNIQUE;
  - partial unique indexes on `(type, lower(name))`, one for mains (`parent_id IS NULL`) and one for subs.
- Produces, the entry and budget columns: `transactions.category_id` and `budget_allocations.category_id`, Text NULL FK
  to `categories.id`, both filled by the backfill. They stay nullable and the name columns stay (nullable) until
  Task 5.
- Produces, in `category_defaults.py`:
  - `DEFAULT_TREE: Dict[str, List[dict]]`: type to mains `{name, key, icon, subs: [{name, key}]}`, today's 95
    categories in today's order;
  - `FALLBACK_KEYS = {"outflow": "outflow:other_adjustments/other_expenses", "inflow": "inflow:other_income/other_income"}`;
  - `TRANSFER_KEYS = {"inflow": "inflow:transfer/family_wallet", "outflow": "outflow:transfer/family_wallet"}`;
  - `PROTECTED_KEYS`: the four keys above plus their mains' keys.
- Produces `sql/categories.seed_default_categories()`. It inserts `DEFAULT_TREE` plus the transfer categories only
  when the table is empty, and never changes existing rows.

- [ ] **Step 1: Write the failing checks** in `test_category_ids.py`, section `migration`. Follow the
  downgrade/upgrade pattern in `e2e/test_budget_categories.py`.
  - First, downgrade to `a6c2e8f4b1d9` and insert fixtures through SQL:
    - ordinary entries in two books;
    - a recurring parent and a child;
    - a transfer pair with `main_category='Transfer'`, `sub_category='Family wallet'`;
    - an entry with an unknown name, `('outflow','Old Main','Old Sub')`;
    - an entry with a known main and an unknown sub;
    - a budget with a main-only line `('Food & Daily Living', NULL)`, a sub line, and an unknown-main line.
  - Record per-book totals per `(type, main, sub)` and per budget line, then upgrade to head. Checks:
    - `migration: every entry and budget line has a category_id`;
    - `migration: totals per (type, main, sub) by joined names are unchanged`;
    - `migration: transfer legs point at the transfer category of their type`;
    - `migration: an unknown name became a hidden category with the same name` (main and sub hidden; the known-main
      case got a hidden sub under the existing visible main);
    - `migration: categories keep today's order and get keys and icons` (e.g. the key
      `outflow:food_daily_living/groceries` exists and `outflow:food_daily_living` has icon `restaurant`);
    - `migration: downgrade restores the name columns with the same values`, then upgrade again;
    - `seed: an empty table gets the default tree; a changed name is not overwritten on restart`.
- [ ] **Step 2: Run them and see them fail.** Restart the stub, then run `python test_category_ids.py`.
- [ ] **Step 3: Implement** the table changes, `category_defaults.py` and the migration.
  - The migration keeps a frozen copy of the key and icon data; it does not import `category_defaults`.
  - It builds mains and subs from the old rows by `(type, main_position, sub_position)`.
  - It gives keys and icons by matching today's names, and adds the two transfer categories.
  - It backfills `category_id` by case-sensitive exact `(type, main, sub)` (a budget line with NULL sub gets the
    main's id) and creates hidden categories for unknown names.
  - Inside the migration it compares the before/after totals and raises if they differ.
  - The downgrade restores the old `categories` rows (leaf rows only, transfer excluded) and the names.
- [ ] **Step 4: Run them and see them pass.** Then run the full backend suite. It stays green: the code still writes
  names in this task, and new rows get a NULL `category_id` until Task 2.
- [ ] **Step 5: Commit:** `feat(server): categories get permanent IDs; entries and budgets backfilled`

### Task 2: CategoryIndex, and entries stored by ID

**Files:**
- Create: `backend/category_index.py`
- Modify:
  - `backend/sql/categories.py`, `backend/sql/docs.py` (transaction rows and docs, `categories_docs`) and
    `backend/sql/transactions.py`: reads join the names in; writes take `category_id`; `category_totals` groups by
    `category_id`;
  - `backend/transaction_routes.py`: `_validate_categories` (86-101), create (~671), update (922-930), batch
    (1256-1263), extraction (1146-1151, 1194-1199, 1402-1409) and the cache (63-82);
  - `backend/category_matching.py`: fallback and hints by key;
  - `backend/models.py` (142-206) for the request and response fields;
  - `backend/main.py:296-308` for the category list endpoint;
  - `backend/families/transfers.py:30-31,79-80`, `backend/recurring_transaction_service.py:282-283`,
    `backend/generate_mock_data.py`.
- Test: `e2e/test_category_ids.py`, sections `entries` and `extraction`.

**Interfaces:**
- Consumes the Task 1 table and `category_defaults` keys.
- Produces in `category_index.py`:
  - `@dataclass(frozen=True) class Category` with `id, type, parent_id, name, name_my, position, hidden, icon, key`;
  - `class CategoryIndex`, built with `CategoryIndex(rows: Iterable[Mapping])`, pure and testable without a DB:
    - `get(category_id: str) -> Optional[Category]`;
    - `by_key(key: str) -> Category` (KeyError if missing);
    - `main_of(category_id: str) -> Category` (a main returns itself);
    - `resolve(type_: str, main: str, sub: Optional[str]) -> Optional[Category]`: case-insensitive exact names; sub
      None gives the main; includes hidden ones;
    - `selectable(category_id: str) -> bool`: not hidden, main not hidden, not a transfer category;
    - `visible_tree(type_: str) -> Dict[str, List[str]]`: ordered `{main name: [sub names]}` of selectable
      categories;
    - `tree(type_: str, include_hidden: bool) -> List[Category]` (mains in order);
    - `label(category_id: str, sep: str = " > ") -> str`: "Main > Sub", or "Main" for a main.
- Produces in `sql/categories.py`:
  - `async def load_index() -> CategoryIndex` (one query, no cache);
  - `get_categories_doc(tx_type)` keeps its shape and adds `id`, `name_my` and `icon` per main, plus
    `subs: [{"id", "name", "name_my"}]` next to the existing `sub_categories: [str]`. Only selectable categories.
- Produces, the transaction doc and API fields: every read adds `category_id`, `main_category_id`, `main_category`,
  `sub_category` (current English names), `main_category_my` and `sub_category_my`.
- Produces, requests (create, update, batch items): optional `category_id`. When given, it wins over the names.
  Otherwise the names are resolved with `CategoryIndex.resolve`.
- Produces the errors, as 422 `{"detail": {"code": ..., "message": ...}}`:
  - `unknown_category` for an unresolvable id or name;
  - `category_hidden` when a hidden category is chosen for a new entry, or as a changed category on update.
  - A sub id is required for entries; a main id is `unknown_category`.
- Produces `category_matching.snap_category(tx_type, main, sub, index: CategoryIndex) -> Tuple[str, str, bool]`. It
  works on `index.visible_tree`; the fallback comes from `FALLBACK_KEYS`; `_SUB_HINTS` targets become sub keys. The
  extraction response adds `category_id`.

- [ ] **Step 1: Write the failing checks.**
  - Section `entries`:
    - `entries: create by names (old app) stores the id and returns names plus ids`;
    - `entries: create by category_id (new app) returns the names`;
    - `entries: an unknown name is 422 unknown_category`;
    - `entries: a renamed category shows the new name on old entries` (rename through SQL; totals unchanged);
    - `entries: a hidden category is refused for a new entry (422 category_hidden) but an old entry in it updates
      its amount` (use the hidden legacy category from the migration section);
    - `entries: the category list leaves out hidden and transfer categories and carries ids, name_my and icon`;
    - `entries: a transfer still creates both legs in the transfer categories, excluded from totals`;
    - `entries: a recurring child copies the parent's category_id, also after that category is hidden`;
    - `entries: batch-create with a mix of ids and names stores all ids`.
  - Section `extraction`:
    - `extraction: the fake AI's near-miss names snap and return a category_id`;
    - `extraction: an answer naming a hidden category snaps to a visible one`;
    - `extraction: the catch-all still works after the catch-all is renamed`.
  - A pure-Python check block for `CategoryIndex` (resolve case-insensitivity, `selectable`, `visible_tree` order and
    hiding, `label`).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - Transfers use `TRANSFER_KEYS`. Recurring children copy `category_id`. Mock data resolves names through the index.
  - Remove the 5-minute cache.
  - `category_totals` returns `category_id`, `main_category_id` and the joined names in both languages.
- [ ] **Step 4: Run them and see them pass,** then the full backend suite. Fix any suite expectation broken only by
  the added response fields; changed values are bugs, not expectations.
- [ ] **Step 5: Commit:** `feat(server): entries are stored by category id`

### Task 3: Budgets by ID

**Files:**
- Modify:
  - `backend/sql/budgets.py` and `backend/sql/docs.py`: allocations join names and take `category_id`;
  - `backend/budget_models.py:43-47,123`;
  - `backend/budget_categories.py`;
  - `backend/budget_routes.py:436-448`;
  - `backend/budget_service.py`: 54-61 (defaults by key), 112-152 (AI lines to ids), 306-376, 566-596, 642-665,
    908-958, 1008, 1194-1206, 1407-1423, 1483-1582, 1611.
- Test: `e2e/test_category_ids.py` section `budgets`, plus `e2e/test_budget_categories.py` where it asserts the old
  storage.

**Interfaces:**
- Consumes `CategoryIndex` and `load_index()` from Task 2.
- Produces, budget line doc and API fields: `category_id` (a main for a main-only line, else a sub),
  `main_category`, `sub_category` (None for main-only), `main_category_my` and `sub_category_my`. Requests accept
  `category_id` or names, with the same errors as Task 2.
- Produces `budget_categories.allocation_key(cat) -> str`, which now returns the line's `category_id`.
  `allocation_label` still returns "Main - Sub" from the joined names. `split_legacy_label` stays for AI answers.
- Produces spend matching by id: an entry counts for a sub line with its `category_id`, and for a main-only line with
  `main_category_id`. `include_categories` (AI budget request) is resolved to main ids.
- Produces `_DEFAULT_MONTHLY_BUDGETS` keyed by main key.

- [ ] **Step 1: Write the failing checks** (section `budgets`):
  - `budgets: create by names and by ids; responses carry both`;
  - `budgets: spent for a main-only line counts its subs' entries; a sub line counts only its sub`;
  - `budgets: renaming the main changes no spent or percentage` (Review Focus 2);
  - `budgets: a hidden category is refused for a new line; an existing budget with it still updates its amount`;
  - `budgets: the AI suggestion maps "Main" and "Main - Sub" answers to ids and drops unknown ones`;
  - `budgets: rollover copies line ids to the next budget`;
  - `budgets: defaults for a new user use the keyed mains after one is renamed`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them and see them pass,** then the full backend suite.
- [ ] **Step 5: Commit:** `feat(server): budgets are stored and matched by category id`

### Task 4: Notices, reports, insights and family spending by ID

**Files:**
- Modify:
  - `backend/notification_service.py`: 863-900, 945-988 and 1017-1030;
  - `backend/report_routes.py` and `backend/report_models.py`;
  - `backend/families/spending.py:98-146` and `backend/sql/families.py:217`;
  - `backend/insights_service.py`, `backend/custom_insights_service.py:164-180` and `backend/ai_chatbot.py`: labels
    from the joined names;
  - `backend/pdf_generator.py` if a field changes.
- Test: `e2e/test_category_ids.py` section `readers`.

**Interfaces:**
- Consumes the doc fields from Task 2 (`category_id`, `main_category_id` and the joined names).
- Produces, unusual-spending notices:
  - grouped by `main_category_id`;
  - de-duplicated by storing `main_category_id` in `notifications.goal_name` (only these notices use it, as a dedupe
    key);
  - the message shows the main name in the person's language (`name_my` when the language is "my" and set).
- Produces report by-category items (and family spending categories), which add `category_id` (sub),
  `main_category_id`, `main_category_my` and `sub_category_my`. Existing fields keep today's values.
- Custom-insight `figures` snapshots keep names (stored as written); the `partition(" > ")` parse at
  `custom_insights_service.py:176` is replaced by reading the ids carried next to the label.

- [ ] **Step 1: Write the failing checks** (section `readers`):
  - `readers: an unusual-spending notice is not repeated after its main is renamed`;
  - `readers: the report's by-category items carry ids and the current names`;
  - `readers: family spending groups by id and shows renamed names`;
  - `readers: the chatbot context and insight input use current names` (inspect the fake AI's captured prompt, as
    test_ko_toe_pwar does).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them and see them pass,** then the full backend suite.
- [ ] **Step 5: Commit:** `feat(server): notices, reports and family spending use category ids`

### Task 5: Close stage 1: drop the copied names

**Files:**
- Create: `backend/alembic/versions/20261206_<rev2>_category_ids_finish.py` (after Task 1's).
- Modify: `backend/sql/tables.py`, `e2e/pgcompat.py:28,84,237-247` (the shim still writes names) and any remaining
  reader of the dropped columns (`git grep -n "main_category\|sub_category" backend` must show only joined labels,
  models and API fields).
- Test: `e2e/test_category_ids.py` section `migration`.

**Interfaces:** `transactions.category_id` and `budget_allocations.category_id` become NOT NULL. The name columns and
the old leaf-row table are gone. The downgrade restores them, filled from the joined names.

- [ ] **Step 1: Extend the migration checks:**
  - `finish: category_id is NOT NULL and the name columns are gone`;
  - `finish: downgrade to Task 1's revision restores filled name columns`;
  - the Task 1 checks still pass when run through head.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full backend suite on a fresh DB** (`restart_stub.ps1 -Fresh`). Everything is
  green.
- [ ] **Step 5: Commit:** `feat(server): entries and budgets keep only the category id`

### Task 6: The app uses IDs

**Files:**
- Modify:
  - `frontend/lib/models/transaction.dart` (Transaction, Category at 172), `models/budget.dart`,
    `models/report.dart`, `models/family_spending.dart` and `models/voice_image_models.dart`;
  - `services/api_service.dart`: 1224 create, 1383 update, 1435 getCategories, 2255 batch;
  - screens: `add_transaction_screen.dart` (173-221, 395-470), `edit_transaction_screen.dart` (112, 282-348),
    `create_budget_screen.dart` (1010-1160), `edit_budget_screen.dart` (143, 780-801),
    `outflow_analytics_screen.dart:171-180`, `inflow_analytics_screen.dart` and the transactions provider.
- Test: `frontend/test/category_ids_test.dart` (new), plus existing tests that build these models.

**Interfaces:**
- Consumes the API fields from Tasks 2-4.
- Produces:
  - `Category` gains `id`, `nameMy` (String?), `icon` (String?) and `subs: List<SubCategory>`;
  - `class SubCategory { final String id; final String name; final String? nameMy; }`;
  - `Transaction` gains `categoryId`, `mainCategoryId`, `mainCategoryMy` and `subCategoryMy`;
  - `CategoryBudget` gains `categoryId`, `mainCategoryMy` and `subCategoryMy`.
  - All new fields are nullable when parsed, so an older server's answer still parses.
- Produces requests: `createTransaction`, `updateTransaction`, `batchCreateTransactions` and the budget calls send
  `category_id` when the app has one, and keep sending the names.
- Produces selection, comparison and grouping (pickers, quick chips, budget line matching, analytics) by id, falling
  back to names when the id is null (older server). Display text and icons stay as today in this task.

- [ ] **Step 1: Write the failing tests:**
  - `parses category ids and keeps working without them`;
  - `add entry sends category_id and the names`;
  - `budget screens match lines by id after a rename` (a fixture where the list's name differs from the stored line's
    old name but the ids match: the line is kept, not dropped);
  - `analytics groups two entries with the same id under one category`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them and see them pass,** then the full `flutter test` and `flutter analyze` (166).
- [ ] **Step 5: Commit:** `feat(app): categories chosen and grouped by id`

**After Task 6 (controller):** a browser check on the stub against a DB migrated from data made before the change.
Add, edit and delete entries; budgets with spent; reports; a voice/text extraction through the fake AI. Everything
looks and adds up as before. Then rename a category through SQL and check that old entries show the new name.

## Stage 2: The editor and Myanmar names

### Task 7: Admin category API and the Myanmar drafts

**Files:**
- Create:
  - `backend/category_admin_routes.py` (router `/api/admin/categories`, registered in `backend/main.py` ~123);
  - `backend/alembic/versions/20261206_<rev3>_category_names_my.py`: data only; sets `name_my` by key where it is
    NULL;
  - `docs/category-names-my-review.md`: the 97 drafts (95 plus the 2 transfer categories), English and Myanmar side
    by side, for native review.
- Modify:
  - `backend/category_defaults.py`: add `name_my` to the tree, so fresh DBs get the drafts;
  - `backend/sql/categories.py`: admin writes.
- Test: `e2e/test_category_editor.py` (new; add it to `SUITES`).

**Interfaces:**
- Consumes `CategoryIndex`, `PROTECTED_KEYS` and `TRANSFER_KEYS`.
- Produces the endpoints. Reading needs a moderator or above; writing needs an admin or a super admin. Each write
  logs through `log_admin_action`.
  - `GET /api/admin/categories` returns `{"inflow": [main], "outflow": [main]}` with every category except the
    transfer ones:
    - main: `{id, name, name_my, icon, hidden, protected, subs: [sub]}`;
    - sub: `{id, name, name_my, hidden, protected}`;
    - both in order.
  - `POST /api/admin/categories` with `{type, parent_id: null|id, name, name_my?: str, icon?: str}` returns 201 and
    the category. A sub's parent must be a main of the same type. `icon` is for mains only and must be one of the
    icon keys. Log action `category_created`.
  - `PATCH /api/admin/categories/{id}` with `{name?, name_my?, icon?, hidden?}`. An empty `name_my` clears it. Log
    actions `category_updated`, and `category_hidden` / `category_unhidden`.
  - `PUT /api/admin/categories/order` with `{type, parent_id: null|id, ids: [all sibling ids]}` returns 200. Log
    action `categories_reordered`.
- Produces errors as `{"detail": {"code", "message"}}`:
  - 404 `not_found`;
  - 409 `name_taken`;
  - 422 `bad_name`, `bad_icon`, `bad_parent` and `bad_order` (ids not exactly the siblings);
  - 409 `protected` (hiding a protected category).
  - Transfer categories are always 404.

- [ ] **Step 1: Write the failing checks:**
  - `editor: moderator reads, cannot write (403); admin writes`;
  - `editor: rename shows at once in the app's category list and on old entries`;
  - `editor: every name rule`: one check per rule from Global Constraints, including the "Other Income" main/sub
    exception and Myanmar names;
  - `editor: hide removes from the app list and the fake AI's prompt; unhide restores; a sub hidden alone stays
    hidden when its main is unhidden`;
  - `editor: protected categories can't be hidden; the catch-all can be renamed`;
  - `editor: add a main and a sub; reorder siblings; a bad order is 422`;
  - `editor: every write is in the admin log`;
  - `editor: transfer categories are 404 and not listed`;
  - `drafts: every seeded category has a name_my after migration, and an admin-set name_my is not overwritten`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Draft the Myanmar names with the app's existing Myanmar vocabulary in
  `frontend/lib/services/localization_service.dart` where it covers the same idea. Keep them short; they appear in
  pickers.
- [ ] **Step 4: Run them and see them pass,** then the full backend suite.
- [ ] **Step 5: Commit:** `feat(server): admin category editor API and draft Myanmar names`

### Task 8: Admin panel Categories page

**Files:**
- Create: `admin/src/Categories.jsx`
- Modify: `admin/src/App.jsx` (nav entry next to Texts, ~314), `admin/src/api.js` (the four calls).
- Test: `npm run lint` (baseline) and `npm run build`; the controller's browser check.

**Interfaces:**
- Consumes the Task 7 endpoints.
- Produces a page following the panel's conventions (`useConfirm`, `useNotify`, `canWrite`):
  - Spending and Income tabs. Each main opens to its subs, with Edit (English name, Myanmar name, icon for mains),
    Hide/Unhide (confirm) and Add sub. Add main is at the bottom.
  - Up/down buttons to reorder siblings.
  - Hidden rows are greyed and labelled "hidden". Protected rows have no Hide.
  - Server error messages are shown as given. Read-only roles see no edit controls.

- [ ] **Step 1: Build the page.**
- [ ] **Step 2: Run lint and build:** lint at baseline, build passes.
- [ ] **Step 3: Commit:** `feat(admin): Categories page`

### Task 9: The app shows Myanmar names and list icons

**Files:**
- Create: `frontend/lib/utils/category_names.dart`
- Modify:
  - `frontend/lib/utils/category_icons.dart`;
  - every place that displays a category name or icon (pickers, entry lists, home 735/1271,
    `transactions_list_screen.dart:813`, budgets, analytics, reports at 973/1209, family spending).
- Test: `frontend/test/category_names_test.dart` (new).

**Interfaces:**
- Consumes `nameMy`, `icon`, `mainCategoryMy` and `subCategoryMy` from Task 6.
- Produces:
  - `String categoryName(String english, String? myanmar, String languageCode)`: Myanmar when the language is "my"
    and `myanmar` is non-empty, else English;
  - `IconData iconForCategory(String? iconKey, String fallbackName)`: the icon key's icon, else today's
    `iconForCategoryName(fallbackName)`.
  - Labels that join main and sub ("Main > Sub", "Main - Sub") join the names in the chosen language.

- [ ] **Step 1: Write the failing tests:**
  - `Myanmar name shown in my, English in en, English when no Myanmar name`;
  - `icon from key, fallback by name for an unknown or missing key`;
  - `picker and entry list show Myanmar names at 360 px without overflow` (pump as `suspended_screen_test.dart`
    does).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them and see them pass,** then the full `flutter test` and `flutter analyze` (166).
- [ ] **Step 5: Commit:** `feat(app): Myanmar category names and icons from the category list`

## After the tasks (controller)

- Browser check against the stub:
  - in the admin panel, rename, hide/unhide, add and reorder a category, and edit a Myanmar name;
  - in the web app (EN and MY at 360 px), check pickers, entries, budgets, reports and analytics;
  - an entry saved before a rename shows the new name.
- Deploy notes for the owner:
  - back up the DB;
  - run three migrations;
  - deploy the server, the admin panel, then the app release. The server goes first; older apps keep working.
- `docs/category-names-my-review.md` goes on the owner's Myanmar review list.
