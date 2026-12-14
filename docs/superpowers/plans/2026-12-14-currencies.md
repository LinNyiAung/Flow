# One Currency List Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `currencies` table becomes the one currency list. The database, the server, the admin panel and the app all read it. `notifications.goal_name` splits into `category_id` and `label`.

**Architecture:**
- **One migration per data change.** The first adds `currencies` and swaps the six `IN (...)` rules for foreign keys. The second splits `notifications.goal_name`.
- **Server.** A small module, `currency_list.py`, caches the list in memory. It loads at startup, reloads every 60 s, and has the three currencies built in until the first load. Every currency `if` chain and every Pydantic `Currency` field goes through it.
- **Admin, then app.** The admin panel and the app follow. The app replaces its `Currency` enum with a class that reads the list, keeps a saved copy, and falls back to the three built-in currencies.

**Tech Stack:** FastAPI, SQLAlchemy Core, Alembic, PostgreSQL 18; Flutter app; React admin. The e2e checks are plain Python scripts in `e2e/`, run against the stub server.

**Spec:** `docs/superpowers/specs/2026-12-14-currencies-design.md`
**Code map:** `docs/superpowers/plans/2026-12-14-currencies-codemap.md` lists every place this touches, with file:line. Each task names the sections it needs.

## Global Constraints

- **The list.** Table `currencies`:
  - `code` text PK (lowercase), `symbol` text NOT NULL, `name` text NOT NULL, `name_my` text, `decimals` smallint NOT NULL, `position` smallint NOT NULL, `active` boolean NOT NULL default true, `aliases` text[] NOT NULL default `'{}'`.
  - Check: `decimals BETWEEN 0 AND 4`.
  - Seed rows, exactly:
    - `mmk`, `K`, `Myanmar Kyat`, `မြန်မာကျပ်`, decimals 0, position 1, aliases `{k,ks,kyat,kyats,ကျပ်}`
    - `usd`, `$`, `US Dollar`, `အမေရိကန်ဒေါ်လာ`, decimals 2, position 2, aliases `{$,us$,dollar,dollars}`
    - `thb`, `฿`, `Thai Baht`, `ထိုင်းဘတ်`, decimals 2, position 3, aliases `{฿,baht,บาท}`
  - Rows are never deleted. FKs to `currencies.code` use the default (NO ACTION) on delete.
- **Foreign keys** replace the checks `ck_users_default_currency`, `ck_transactions_currency`, `ck_accounts_currency`, `ck_repeats_currency`, `ck_goals_currency` and `ck_budgets_currency`.
  - The FK names follow the metadata convention: `fk_users_default_currency_currencies`, `fk_transactions_currency_currencies` and so on.
  - `notifications.currency` also gets `fk_notifications_currency_currencies` (nullable).
  - `bills.currency` keeps `('usd','mmk')` and is not touched.
- **Refusal.** `422 {"code": "currency_not_available", "message": <currency_not_available_msg in the person's language>}`. It is added to `NOTIFICATION_TRANSLATIONS` beside the `account_*_msg` keys:
  - en: "This currency is no longer available for new items."
  - my: "ဤငွေကြေးကို အသစ်ထည့်ရန် မရနိုင်တော့ပါ။" (draft, for the native check)
- **What a switched-off currency allows:** spec "Server" section, verbatim. Needs active:
  - a user's default currency;
  - creating an account, budget, goal or repeat;
  - changing a thing's currency to a different one;
  - any account created on demand (`default_account`, `family_wallet`).

  Everything else in an existing off currency works.
- **One amount format.** Symbol, then the number with thousands commas and the currency's decimals: `K1,000`, `$12.50`, `฿300.00`. A negative is `-K1,000`. An unknown code has no symbol and 2 decimals: `1,000.00`. With the code: `K1,000 (MMK)`.
- **API.**
  - `GET /api/currencies`, no sign-in, returns `{"items": [{"code", "symbol", "name", "name_my", "decimals", "position", "active"}]}`. It lists every row, switched-off ones included, in `position` order. `aliases` is not sent.
  - `goal_name` is removed from `NotificationResponse` and the push data. `label` and `category_id` replace it.
- **App text.** Every new string goes in both the `en` and `my` maps of `frontend/lib/services/localization_service.dart`, with a getter. Myanmar strings are drafts for the owner; list the new keys in the report.
- **Commands and environment.**
  - Use local throwaway databases and the e2e stub only. Never read `.env*` files.
  - Run backend checks from `C:\projects\Flow\e2e` with `E2E_FAKE_AI=1` and `PYTHONIOENCODING=utf-8`, using the scratchpad venv Python (S = `C:\Users\LINNYI~1\AppData\Local\Temp\claude\a7cc00feca928b7c\938d0811-a495-420c-bbcc-bd71682630d4\scratchpad`, `& $S\venv\Scripts\python.exe`). Restart the stub after backend edits with `& $S\restart_stub.ps1` (`-Fresh` for an empty DB).
  - PG18 is at 127.0.0.1:54329, db `flow_e2e`; the stub is on :8765.
  - The full suite is `e2e/run_backend_suite.py` (about 90 min). Baseline at main a8f3aad: 6255 PASS, 21 INFO, 1 BUG. That BUG is a pre-existing `test_category_ids` "readers: the chatbot's period totals" check, which exits non-zero. Known flakes: T6-E1, and the calendar_dates tick race.
  - Flutter: `C:\flutter\bin\flutter.bat test` from `frontend` (baseline 1199 pass). Then `C:\flutter\bin\flutter.bat analyze --no-pub *> <file>`; read the file. Afterwards run `git checkout -- frontend/linux frontend/macos frontend/windows`.
  - Use PowerShell or the Grep tool. Git Bash has no grep.
  - Leave alone: `backend/families/service.py` has the owner's uncommitted change, so stage only your own hunks there (`git add -p`); `.claude/`; `docs/category-list-proposal.md`.
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Nothing is pushed.

## Review Focus

1. **The list can't be loaded at startup** (an empty or old DB). The server still formats and validates with the three built-in currencies. Test: Task 1.
2. **A personal book with no baht account, after baht is switched off.** Saving a baht entry is refused with `currency_not_available`; no "Cash" account is created. With a baht account, it saves. Test: Task 2.
3. **A repeat in a switched-off currency whose account was deleted.** The 06:00 job skips that copy, logs it, and keeps the repeat active. Other repeats still run. Test: Task 2.
4. **The app is offline on first launch.** It shows `K1,000` for kyat and never `$`. A code it doesn't know shows as its uppercase code. Test: Task 6.
5. **An old `payment_reminder` whose stored value is a description that happens to equal a category id.** It moves to `category_id` only when the type is category-keyed. A goal named like a category id stays in `label`. Test: Task 4.

---

### Task 1: The currencies table, the server list, and `GET /api/currencies`

**Files:**
- Modify: `backend/sql/tables.py`. Add the `currencies` table near `categories`. Replace each `CheckConstraint(f"... IN {CURRENCIES}")` with `ForeignKey("currencies.code")` on the column, add the FK on `notifications.currency`, and remove `CURRENCIES`. Code map §1.
- Create: `backend/alembic/versions/20261214_<12hex>_currencies.py`, with `down_revision = 'd7f1b3a5e9c2'`.
  - Upgrade: create the table, insert the three rows (frozen SQL), drop the six checks, create the seven FKs.
  - Downgrade: drop the FKs, re-create the six checks with `op.create_check_constraint(op.f('ck_<t>_currency'), '<t>', "<col> IN ('usd','mmk','thb')")`, then drop the table.
  - Code map §1 "Migration patterns".
- Create: `backend/sql/currencies.py` with `async def all_rows() -> List[Dict[str, Any]]` (every row, ordered by `position, code`).
- Create: `backend/currency_list.py`.
- Create: `backend/currency_routes.py` (public router), registered in `main.py` beside `app_control_routes.public_router`.
- Modify: `backend/main.py` startup block (code map §4). Add `currency_list.load()` in try/except, printing "Could not load currencies at startup; will retry", and `currency_list.start_refresh_loop(60)`.
- Test: create `e2e/test_currencies.py`, `check(ok, name, detail="")` style (`e2e/test_accounts.py:65`). Add `"test_currencies"` to `SUITES` in `e2e/run_backend_suite.py`.

**Interfaces:**
- Produces, all in `backend/currency_list.py`:
  - `@dataclass(frozen=True) class CurrencyInfo: code: str; symbol: str; name: str; name_my: Optional[str]; decimals: int; position: int; active: bool; aliases: Tuple[str, ...]`
  - `BUILT_IN: Tuple[CurrencyInfo, ...]`: the three seed rows, used until the first successful load.
  - `async def load() -> None`: replaces the cache from `sql.currencies.all_rows()`. On failure it keeps what it had.
  - `def start_refresh_loop(seconds: int = 60) -> None`
  - `def all() -> List[CurrencyInfo]`: position order. `def get(code: Optional[str]) -> Optional[CurrencyInfo]`: case-insensitive. `def codes() -> Tuple[str, ...]`. `def is_active(code) -> bool`.
  - `def symbol(code) -> str`: `""` when unknown. `def display_code(code) -> str`: uppercase. `def decimals(code) -> int`: 2 when unknown. `def name(code, language: str = "en") -> str`: `name_my` for `"my"` when set, else `name`, else the display code.
  - `def round_amount(amount: float, code) -> float`: rounded to the currency's decimals.
  - `def format_amount(amount: float, code, *, with_code: bool = False) -> str`: exactly the Global Constraints format.
  - `def alias_map() -> Dict[str, str]`: every alias and every code, lowercase, mapped to its code. Inactive currencies are included.
  - `def prompt_list() -> str`: `'"mmk" (K), "usd" ($), "thb" (฿)'` in position order. Every currency is listed, switched off or not.
  - `class CurrencyNotAvailable(Exception)` with attribute `code`.
- Produces: `GET /api/currencies` as in Global Constraints. It is served from the cache.

- [ ] **Step 1: Write the failing e2e checks in `e2e/test_currencies.py`** (section "list"):
  - **Migration.** Downgrade to `d7f1b3a5e9c2`, then: `currencies` table absent; `ck_transactions_currency` present. Upgrade to head, then: three rows equal to the seed (every column); the six `ck_*_currency` gone; the seven FKs present (from `pg_constraint`); inserting a transaction with currency `'xyz'` raises a foreign-key violation. Leave the DB at head.
  - **Downgrade with data.** Seed one entry, account, budget, goal and repeat in each of the three currencies. Downgrade, then upgrade: every row is still there with its currency unchanged.
  - **Endpoint.** `GET /api/currencies` with no Authorization returns 200 and items with codes `["mmk","usd","thb"]`, `decimals` `[0,2,2]` and `active` all true. No item has an `aliases` key.
  - **Reload.** Insert `('xts','X','Test Currency',NULL,2,9,false,'{}')`. Poll `GET /api/currencies` for up to 75 s until `xts` appears with `active: false`. Delete the row at the end of the suite, after removing anything that uses it.
- [ ] **Step 2: Run** `& $S\venv\Scripts\python.exe -u test_currencies.py`. Expected: BUG lines (no table, no route).
- [ ] **Step 3: Implement** the table, migration, `sql/currencies.py`, `currency_list.py`, route and startup wiring. Add unit-level checks to the suite that import `currency_list` directly (the e2e scripts import backend modules as `test_category_ids.py` does):
  - `format_amount(1000,"mmk") == "K1,000"`
  - `format_amount(12.5,"usd") == "$12.50"`
  - `format_amount(-1000,"mmk") == "-K1,000"`
  - `format_amount(300,"thb",with_code=True) == "฿300.00 (THB)"`
  - `format_amount(1000,"zzz") == "1,000.00"`
  - `round_amount(1000.6,"mmk") == 1001.0`
  - `alias_map()["ks"] == "mmk"` and `alias_map()["บาท"] == "thb"`
  - **Built-ins before the first load** (Review Focus 1): reset the module cache to built-ins and check that `get("thb").symbol == "฿"`.
- [ ] **Step 4: Restart the stub and run** `test_currencies.py`. Expected: all PASS. Also run `test_accounts.py` and `test_repeats.py`, which downgrade through this revision: 0 BUG.
- [ ] **Step 5: Commit** `feat(server): currencies table and the server currency list`.

### Task 2: Validation by the list, the switched-off rules, Numbers & times amounts

**Files:**
- Modify: `backend/models.py`. Replace `class Currency(str, Enum)` with `CurrencyCode = Annotated[str, BeforeValidator(_currency_code)]`. `_currency_code` strips and lowercases, and raises `ValueError("unknown currency")` when the code is not in `currency_list.codes()`. Defaults that were `Currency.USD` become `"usd"`.
- Modify: every model and route in code map §2 "Pydantic models / routes using `Currency`". Use `CurrencyCode` for fields and query params; replace `Currency(x)` builders and `.value` with the plain string. `family_routes.py:125-126,139-140` stop falling back to USD, and the query type refuses unknown codes with 422.
- Modify: `backend/currency_list.py`. Add `def require_active(code: str, user: Mapping[str, Any]) -> None`. It raises `HTTPException(422, {"code": "currency_not_available", "message": translate("currency_not_available_msg", user_language(user))})` when the code is not active.
- Modify: `backend/sql/accounts.py` `family_wallet` and `default_account`. Before inserting a new account, raise `currency_list.CurrencyNotAvailable(currency)` when `not currency_list.is_active(currency)`. Finding an existing account is unchanged.
- Modify: `backend/main.py`. Add an exception handler for `CurrencyNotAvailable`: 422 with the refusal body, in the signed-in user's language (read the bearer the way `app_control_routes._signed_in_user` does), else English.
- Modify the "needs active" call sites in code map §3 (last bullet):
  - `auth_routes.py:518` and `user_admin_routes.py:150` (default currency);
  - `accounts/service.py:119` and the currency change at `:143`;
  - `budget_routes.py:187`, and `:401` when the currency changes;
  - `goal_routes.py:43`, and `:247` when the currency changes;
  - `repeat_routes.py:173` (currency change);
  - `transaction_routes.py:926` (an entry's currency changed to a different one);
  - entry create and batch create when `recurrence.enabled` (creating a repeat), checked before anything is written.
- Modify: `backend/recurring_transaction_service.py`. A copy whose save raises `CurrencyNotAvailable` (or its 422) is skipped and logged with the repeat id; the repeat stays active and the run goes on.
- Modify: `backend/notification_service.py`. Add the `currency_not_available_msg` en/my texts.
- Modify: `backend/tunables.py`.
  - `CURRENCIES` is removed.
  - `_check` kind `amounts` accepts a partial map: keys in `currency_list.codes()`, each `0 < v <= cap`, where the cap is `_AMOUNT_CAP.get(code)`; no cap means only `> 0`.
  - `_parse_stored` merges a stored amounts map over the default per currency.
  - `amount_for(key, currency) -> Optional[float]` returns None when neither the stored map nor the default has the currency.
  - `catalogue()` sends `currencies`: every list code in position order, each with its `max` (or null).
- Modify: `backend/notification_service.py:918,1007`. When `amount_for` is None, skip that currency's check.
- Modify: `backend/budget_service.py:676`. With no default amounts for the currency, add no default suggestion lines.
- Test: `e2e/test_currencies.py` section "rules". Update `e2e/test_tunables.py` (code map §8: the `eur` fallback assertion becomes None; exact-three-keys becomes partial) and `e2e/test_user_admin.py:292` (`gbp` stays 422).

**Interfaces:**
- Consumes: Task 1 `currency_list`.
- Produces: `models.CurrencyCode`, `currency_list.require_active(code, user)`, `currency_list.CurrencyNotAvailable`, and `tunables.amount_for -> Optional[float]`.

- [ ] **Step 1: Write the failing checks** in `test_currencies.py` "rules". Set up with SQL: insert `xts` (active **true**, decimals 2); make a personal-book user and a family book (Plus) as `test_repeats.py:458 _person` does; create through the API a `xts` account, budget, goal and repeat (an entry with `recurrence`); then `UPDATE currencies SET active=false WHERE code='xts'` and poll `GET /api/currencies` until it shows off. Then:
  - Refused with 422 `currency_not_available`:
    - `PUT /api/auth/currency {"default_currency":"xts"}`;
    - `POST /api/accounts` in xts;
    - `POST /api/budgets` in xts;
    - `POST /api/goals` in xts;
    - an entry with `recurrence.enabled` in xts;
    - changing an mmk entry to xts;
    - `PATCH /api/repeats/{mmk repeat}` to xts.
  - Allowed (2xx):
    - editing the xts budget's name and the xts goal's name;
    - a new xts entry in the personal book that has the xts account;
    - the xts repeat firing (run the job as `test_repeats.py` does; one copy appears);
    - a move between two xts accounts;
    - `GET /api/budgets?currency=xts`.
  - Review Focus 2: a second personal user with no xts account. `POST /api/transactions` in xts gives 422 `currency_not_available`, and `SELECT count(*) FROM accounts WHERE book_id=<theirs> AND currency='xts'` is 0. The same in a family book with no xts wallet: 422 and no wallet created.
  - Review Focus 3: delete the xts repeat's account (and every other xts account in that book), run the job: no copy, no crash, `repeats.status` still `active`, and an mmk repeat in the same run still makes its copy.
  - Unknown code `zzz` on `POST /api/transactions` and `GET /api/goals?currency=zzz`: 422 (validation error).
  - Myanmar message: a user with language `my` gets the `my` text in `message`.
  - Tunables: PUT `large_expense_min` `{"mmk": 200000}` saves, and reading it back gives `{"mmk":200000,"usd":100,"thb":2000}`. `{"zzz": 5}` gives 422 `settings_invalid`. `{"xts": 999999999}` saves (no cap). `amount_for("large_expense_min","xts")` is 999999999. After removing that setting, `amount_for("large_expense_min","xts") is None`, and an xts large expense makes no `large_expense` notice.
  - Cleanup removes every xts row, then the `currencies` row.
- [ ] **Step 2: Run it.** Expected: BUG lines.
- [ ] **Step 3: Implement** everything in Files above.
- [ ] **Step 4: Restart the stub and run** `test_currencies.py`, `test_tunables.py`, `test_user_admin.py`, `test_accounts.py`, `test_repeats.py`, `test_family.py`, `test_api.py` and `test_goals_summary.py`. Expected: 0 BUG, and every changed assertion is explained in the report.
- [ ] **Step 5: Commit** `feat(server): currencies checked against the list; switched-off currencies retired, not removed`.

### Task 3: Server text and amounts from the list

**Files:**
- Modify: every chain in code map §2 "Symbol / display code / decimals chains": `ai_chatbot.py`, `insights_service.py` (`currency_label` becomes `(currency_list.symbol(code), currency_list.display_code(code))`), `custom_insights_service.py:226` (currency decimals), `budget_service.py:42,270,728,1070,1096,1156-1157`, `notification_service.py:375-382` (`format_currency_amount` becomes `currency_list.format_amount`), `recurring_transaction_service.py:326-336`, `pdf_generator.py:45-46` and its `{amount:,.2f}` uses, and `families/breakdown.py:24-28` (`_quantum` from `decimals`).
- Modify: AI prompt text naming the currencies (code map §2 `ai_chatbot.py:1235-1238,1279-1282,1311,1318`, `insights_service.py:591,918`, `budget_service.py:270,1096`). Build it from `currency_list.prompt_list()`, and say "no decimals" for any currency with `decimals == 0` instead of naming kyat.
- Modify: `transaction_routes.py:96-117,296-307`. `_CURRENCY_ALIASES` is removed and `_named_currency` uses `currency_list.alias_map()`. The prompt sentence "The app records only ..." is built from `prompt_list()`. The receipt hint at `:412` ("Myanmar text or Ks prices suggest mmk, Thai text suggests thb") stays as written: it is reading advice, not a list.
- Keep as is: the `notification_service.py:686` milestone numbers (fallback 1,000 for other codes), `budget_service.py:52-57` amounts, `tunables._AMOUNT_CAP`.
- Test: add a guard check to `test_currencies.py` (section "guard"). It reads every `backend/*.py` and `backend/*/*.py` except `currency_list.py`, `generate_mock_data.py`, `alembic/`, and the business-money files in code map §2 (`money_*.py`, `plans/`, `admin_routes.py`, `sql/money.py`, `sql/plans.py`). It reports a BUG for any line containing `"฿"`, `'฿'`, `== "mmk"`, `== 'mmk'`, `"K" if`, or `"USD" if`.
- Update: the e2e assertions on notice and PDF text that change shape (`1,000 K` becomes `K1,000`; kyat in the PDF and the repeat "created" notice drops `.00`). List each changed assertion in the report.

**Interfaces:**
- Consumes: Task 1 `currency_list` helpers.

- [ ] **Step 1: Write the failing checks.**
  - The guard check.
  - A large-expense notice in mmk whose message contains `K150,000` and not `150,000 K`.
  - A repeat "created" notice for an mmk repeat that shows `K5,000`.
  - `_named_currency("Ks") == "mmk"` and `_named_currency("SGD") is None`.
  - A family breakdown in xts (inserted active with decimals 3, removed after) rounding to 3 places.
- [ ] **Step 2: Run** `test_currencies.py`. Expected: guard BUG lines.
- [ ] **Step 3: Implement** the replacements.
- [ ] **Step 4: Restart the stub and run** `test_currencies.py`, `test_ai_correctness.py`, `test_api.py`, `test_family.py`, `test_ko_toe_pwar.py`, `test_budget_figures.py` and `test_repeats.py`. Expected: 0 BUG.
- [ ] **Step 5: Commit** `refactor(server): currency symbols, names, decimals and AI wording come from the list`.

### Task 4: `notifications.goal_name` becomes `category_id` and `label`

**Files:**
- Modify: `backend/sql/tables.py:409`. Drop `goal_name`; add `Column("label", Text)` and `Column("category_id", Text, ForeignKey("categories.id"))` (plain FK; it is not a subject link and not in `one_subject`).
- Create: `backend/alembic/versions/20261214_<12hex>_notification_label.py`, with `down_revision` = Task 1's revision.
  - Upgrade: add both columns, then fill them with frozen SQL. `category_id = goal_name` where `type IN ('unusual_spending','payment_reminder') AND goal_name IN (SELECT id FROM categories)`. Otherwise `label = goal_name`. Then drop `goal_name`. Print the counts moved, as `b5d8f1a3c7e2` does.
  - Downgrade: add `goal_name`, set it to `coalesce(category_id, label)`, and drop both columns.
- Modify: `backend/sql/notifications.py`. `_COLUMNS`/`_row`, and `exists(...)`: the `goal_name` param becomes `category_id: Optional[str] = None, label: Optional[str] = None`.
- Modify: `backend/notification_service.py`:
  - `create_notification(..., label=None, category_id=None, ...)` replaces `goal_name`.
  - Category-keyed notices pass `category_id`. `payment_reminder` passes `category_id` when its key is a category id (blank description), else `label`.
  - The push data sends `label` (for a notice with `category_id`, the category's current English name) and `category_id`. There is no `goal_name` key.
  - `shown_goal_name` becomes `shown_label(index, notice) -> Optional[str]`.
  - The `{goal_name}` placeholders in message templates stay. They are template variables, and admin text overrides use them.
- Modify every writer in code map §5 "Writers": `goal_routes.py:401,408`, `recurring_transaction_service.py:344,357,424`, `families/service.py:296` (stage only this hunk), `broadcast_service.py:70` and `user_admin_routes.py:169` (drop the `goal_name` key).
- Modify: `backend/notification_models.py:94`. `goal_name` becomes `label: Optional[str]` and `category_id: Optional[str]`. Update `main.py:1295-1330` to match.
- Test: `test_currencies.py` section "notices". Update `e2e/test_category_ids.py:1132-1189`, `e2e/test_family.py:2303,2309,2533,2544` and `e2e/test_books.py:1269` to the new names.

**Interfaces:**
- Consumes: Task 1's revision id as `down_revision`.
- Produces: the API notice fields `label` and `category_id`, and push data keys `label` and `category_id`.

- [ ] **Step 1: Write the failing checks.**
  - **Migration seed.** Downgrade to Task 1's revision and insert notices with `goal_name`:
    - (a) `unusual_spending` = a real category id;
    - (b) `payment_reminder` = a real category id;
    - (c) `payment_reminder` = `"rent"`;
    - (d) `goal_progress` = a real category id (Review Focus 5);
    - (e) `family_invite` = `"Home"`;
    - (f) NULL.
  - **After upgrade:**
    - (a) and (b) have `category_id` set and `label` NULL;
    - (c), (d) and (e) have `label` set and `category_id` NULL;
    - (f) both NULL;
    - no `goal_name` column.
  - **Round trip.** Downgrade gives `goal_name` back equal to the original values for (a) to (f). Upgrade again.
  - **API.** `GET /api/notifications` for (a) shows `label` = the category's current English name and `category_id` = its id; no item has a `goal_name` key.
  - **Dedupe.** Two unusual-spending runs on the same main category and week make one notice.
- [ ] **Step 2: Run.** Expected: BUG lines.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Restart the stub and run** `test_currencies.py`, `test_category_ids.py` (only the pre-existing chatbot BUG may remain), `test_family.py`, `test_books.py`, `test_goal_history.py` and `test_repeats.py`. Expected: 0 new BUG.
- [ ] **Step 5: Commit** `feat(server): notifications store label and category_id instead of goal_name`.

### Task 5: Admin panel reads the list

**Files:**
- Modify: `admin/src/api.js`. Add `getCurrencies = () => apiRequest('/api/currencies', { auth: false })` and update the `default_currency` doc comment at `:328`.
- Modify: `admin/src/UserActions.jsx:10,213-214`. The picker shows the **active** currencies from `getCurrencies()`, labelled `CODE — name`. The user's current currency is still shown when it is off.
- Modify: `admin/src/tunablesShared.js` and `TunableField.jsx`.
  - Currencies come from the setting's `currencies` (Task 2 `catalogue()`), not a constant.
  - A blank field means "not set": `parseDraft` leaves that key out, and `toDraft` shows `""` for a missing key.
  - `allowedText` says "Above 0" for a currency with no cap.
  - The label's `htmlFor` uses the first listed currency.
- Test: the admin has no unit-test runner. Run `npm run build` in `admin` (expected: success). Then open the admin dev server in the browser preview against the stub:
  - Numbers & times shows MMK, USD and THB fields.
  - Clearing THB on "Large expense: minimum" and saving succeeds, and reading back shows THB back at its default (merge over defaults).
  - The user detail picker lists three currencies.

  Attach a screenshot to the report.

**Interfaces:**
- Consumes: `GET /api/currencies` and the tunables `catalogue()` `currencies` field from Task 2.

- [ ] **Step 1: Implement** the changes above.
- [ ] **Step 2: Build and check in the browser** as described.
- [ ] **Step 3: Commit** `feat(admin): currency pickers and per-currency amounts follow the server list`.

### Task 6: App currency model, saved list, formatting and notice label

**Files:**
- Modify: `frontend/lib/models/user.dart:19-52`. `enum Currency` becomes `class Currency`:
  - fields `code`, `symbol`, `name`, `nameMy`, `decimals`, `position`, `active`;
  - `==`/`hashCode` by `code`.
  - `static const Currency mmk, usd, thb` are the built-ins, kept for defaults only. Logic must not branch on them.
  - `static Currency fromString(String code)`: the list entry, else `Currency.unknown(code)` (symbol `''`, name = code uppercase, decimals 2, active false). It is never usd.
  - `String nameFor(String languageCode)`: `nameMy` when `'my'` and set, else `name`.
  - `String get displayCode` (uppercase).
  - `displayName` is removed.
- Create: `frontend/lib/services/currency_directory.dart` (`CurrencyDirectory`), static like `CategoryIconDirectory`:
  - `static List<Currency> get all` (position order) and `static List<Currency> get active`;
  - `static Currency? byCode(String code)`;
  - `static Future<void> loadSaved()`: SharedPreferences key `currency_list_v1`, JSON of the API items;
  - `static Future<void> refresh()`: `ApiService.getCurrencies()`; on success it saves and notifies, and a failure keeps what is known;
  - `static ValueNotifier<int> changes`;
  - `@visibleForTesting static void reset()` and a `loader` override.

  Built-ins (the three seed rows) apply until something loads.
- Modify: `frontend/lib/services/api_service.dart`. Add `getCurrencies()` (no auth header, like `getPublicPlan`). Every `currency.name` written to a request becomes `currency.code` (code map §6 `api_service.dart` lines).
- Modify: `frontend/lib/main.dart:100-125`. Call `await CurrencyDirectory.loadSaved()` before `runApp`, then `unawaited(CurrencyDirectory.refresh())`. On resume, also `refresh()`, beside the `AppControlProvider` refresh.
- Modify: `frontend/lib/utils/money.dart:41`. `_formatFor` uses `currency.decimals` (0 gives `#,##0`, otherwise `#,##0.` plus that many zeros).
- Modify every `.name`, `fromString`, `== Currency.mmk` decimals rule and symbol chain in code map §6:
  - `move_money_screen.dart:161,198,224,263-264` uses `decimals == 0`;
  - `models/notification.dart:209-216` `getCurrencySymbol` uses `Currency.fromString(code).symbol`;
  - `widgets/custom_insight_figures.dart:18` uses `Currency.fromString`.
- Modify: `frontend/lib/models/notification.dart`. `goalName` becomes `label`, plus `categoryId` (`json['label']`, `json['category_id']`). Update `notifications_screen.dart:270-271`.
- Test: new `frontend/test/currency_directory_test.dart`. Update the tests that construct `Currency` (code map §8 list); keep their assertions.

**Interfaces:**
- Consumes: `GET /api/currencies` (Task 1), notice `label` and `category_id` (Task 4).
- Produces: `class Currency` (above), `CurrencyDirectory.all/active/byCode/loadSaved/refresh/changes`, and `Currency.nameFor(lang)`. Task 7 uses these.

- [ ] **Step 1: Write the failing tests** in `currency_directory_test.dart`:
  - After `reset()`, `all` codes are `['mmk','usd','thb']` (built-ins, position order).
  - `formatMoney(1000, Currency.fromString('mmk')) == 'K1,000'` and `formatMoney(12.5, Currency.fromString('usd')) == '\$12.50'`.
  - **Unknown code** (Review Focus 4): `Currency.fromString('sgd')` has `displayCode == 'SGD'` and `symbol == ''`; `formatMoney(5, it) == '5.00'`; it is not equal to `Currency.usd`.
  - A `loader` returning four items (adding `xts`, decimals 3, active false, position 4): after `refresh()`, `all.length == 4`, `active` codes are `['mmk','usd','thb']`, `formatMoney(1.5, byCode('xts')!) == 'X1.500'`, and SharedPreferences `currency_list_v1` holds the four.
  - `loadSaved()` with that saved JSON and a loader that throws: `byCode('xts')` is still known.
  - `nameFor('my')` for mmk is `'မြန်မာကျပ်'`; for a currency with `nameMy` null it falls back to `name`.
  - `AppNotification.fromJson({'label':'Food','category_id':'c1', ...})` has `label == 'Food'` and `categoryId == 'c1'`.
- [ ] **Step 2: Run** `flutter test test/currency_directory_test.dart`. Expected: FAIL (no class).
- [ ] **Step 3: Implement**, then fix every compile error across `lib/` and `test/`.
- [ ] **Step 4: Run** the full `flutter test` (expected: all pass, at least 1199 plus the new tests) and `flutter analyze --no-pub` into a file (expected: no errors and no new warnings). Then restore `frontend/linux frontend/macos frontend/windows`.
- [ ] **Step 5: Commit** `feat(app): currencies come from the server list with a saved copy and built-in fallback`.

### Task 7: App pickers, Myanmar names and the device flows

**Files:**
- Modify every picker in code map §6 "Pickers": `currency_settings_screen.dart`, `account_edit_sheet.dart`, `create_budget_screen.dart`, `add_goal_screen.dart`, `repeat_screen.dart`, `add_transaction_screen.dart` (its `_kCurrencyOrder` is removed), `edit_transaction_screen.dart`, `move_money_screen.dart`, and `family_spending_screen.dart`.
  - A picker for a new thing lists `CurrencyDirectory.active`.
  - A picker on an existing thing lists `active`, plus the thing's own currency first when it is off.
  - Filters (`budgets_screen`, `goals_screen`, `transactions_list_screen`, `reports_screen`, the analytics screens) list `CurrencyDirectory.all`.
  - Each picker rebuilds on `CurrencyDirectory.changes`.
- Modify: every currency name shown uses `currency.nameFor(Localizations.localeOf(context).languageCode)`, formatted as `'<name> (<CODE>)'`: `currency_settings_screen.dart:31,138`, `settings_screen.dart:240`, `home_screen.dart:1481-1546`, `family_spending_screen.dart:195`.
- Modify: `frontend/integration_test/flows/analytics_report_flows.dart:42-48` and `home_flows.dart` for any changed labels (compile only; not run on a device).
- Test: new or extended widget tests in `frontend/test/currency_pickers_test.dart`.

**Interfaces:**
- Consumes: Task 6 `CurrencyDirectory` and `Currency.nameFor`.

- [ ] **Step 1: Write the failing widget tests.** Use a `CurrencyDirectory.loader` with mmk, usd, thb and `xts` (active false, position 4):
  - The settings currency screen shows three options in the order Myanmar Kyat, US Dollar, Thai Baht, and no xts.
  - In Myanmar, it shows `မြန်မာကျပ် (MMK)`.
  - The add-goal currency chips are MMK, USD, THB.
  - The edit-entry screen for an existing xts entry shows XTS selected, and its picker offers XTS, MMK, USD, THB.
  - The goals filter offers xts.
  - After the loader changes to add `sgd` (active) and `changes` fires, the add-goal chips include SGD.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full `flutter test` and analyze as in Task 6. Restore the platform folders.
- [ ] **Step 5: Commit** `feat(app): currency pickers follow the list; currency names in Myanmar`.
