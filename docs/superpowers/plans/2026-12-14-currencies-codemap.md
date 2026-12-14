# One currency list - code map

Spec: `docs/superpowers/specs/2026-12-14-currencies-design.md`. Paths are under `backend/` unless noted (`e2e/`, `frontend/`,
`admin/` are repo-root). Line numbers are as of branch `currencies` (HEAD 29ad2e8; repeats already merged).
Alembic head: `d7f1b3a5e9c2` (`alembic/versions/20261213_d7f1b3a5e9c2_repeats_drop.py`, down `c6e9a2f4d8b1`), the only head.
Tool note: Windows, no `grep` in bash; searches here were done with ripgrep-style scans.

## 1. Database

| Where | What it does today |
|---|---|
| `sql/tables.py:31` `CURRENCIES = "('usd','mmk','thb')"` | The one string every user-table rule is built from (f-string `currency IN {CURRENCIES}`). Imported only inside tables.py. |
| `sql/tables.py:20-26` | `MetaData(naming_convention=...)`: `ix_%(table_name)s_%(column_0_N_name)s`, `uq_...`, `ck_%(table_name)s_%(constraint_name)s`, `fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s`, `pk_%(table_name)s`. So a `ForeignKey` on `repeats.currency` -> `currencies.code` is auto-named `fk_repeats_currency_currencies`. |
| `sql/tables.py:67,88` `users.default_currency` | Text NOT NULL server_default `usd`; check name `default_currency` -> DB name `ck_users_default_currency`. |
| `sql/tables.py:118,136` `transactions.currency` | Text NOT NULL default `usd`; `ck_transactions_currency`. Index `ix_transactions_book_currency` (140). |
| `sql/tables.py:155,162` `accounts.currency` | Text NOT NULL (no default); `ck_accounts_currency`. Unique indexes `uq_accounts_book_name` (167, includes currency, partial: not archived) and `uq_accounts_family_wallet` (169, book+currency, kind=family_wallet). |
| `sql/tables.py:268,287` `repeats.currency` | Text NOT NULL (no default); `ck_repeats_currency`. |
| `sql/tables.py:308,316` `goals.currency` | Text NOT NULL default `usd`; `ck_goals_currency`. Index `ix_goals_book_status_currency` (318). |
| `sql/tables.py:346,360` `budgets.currency` | Text NOT NULL default `usd`; `ck_budgets_currency`. Index `ix_budgets_book_window` (368). |
| `sql/tables.py:409,410` `notifications.goal_name`, `.currency` | Both plain nullable Text; no constraint on currency, no FK. Link columns 400-408 via `_notice_link` (FK SET NULL); check `one_subject` 415-416. |
| `sql/tables.py:854,859` `bills.currency` | Admin Money tab: `CheckConstraint("currency IN ('usd','mmk')")` - stays as is (spec non-goal). `amount_mmk` columns 608-609, 834 etc. are unrelated kyat prices. |
| Initial migration `20261016_799d29a14d00_initial_schema.py` | Created `ck_users_default_currency` (101), `ck_budgets_currency` (156), `ck_goals_currency` (215), `ck_transactions_currency` (301), each `sa.CheckConstraint("... IN ('usd','mmk','thb')", name=op.f('ck_<table>_currency'))`. |
| `20261211_f2b8d4a6c1e3_accounts.py:126` | Created `ck_accounts_currency` (inside `op.create_table`). |
| `20261213_c6e9a2f4d8b1_repeats.py:135` | Created `ck_repeats_currency`. |

So the six rules to drop: `ck_users_default_currency`, `ck_transactions_currency`, `ck_accounts_currency`, `ck_repeats_currency`,
`ck_goals_currency`, `ck_budgets_currency`. Downgrade must re-create each with `op.create_check_constraint(op.f('ck_<t>_currency'), '<t>', "currency IN ('usd','mmk','thb')")`
(`users`: column `default_currency`).

### Migration patterns to copy (`alembic/versions/`)
- Newest file names: `20261213_a4e7c2d9b1f6_budget_alerts.py`, `..._b5d8f1a3c7e2_budget_figures_drop.py`, `..._c6e9a2f4d8b1_repeats.py`, `..._d7f1b3a5e9c2_repeats_drop.py`. New file: `20261214_<12 hex>_currencies.py`, `down_revision = 'd7f1b3a5e9c2'`.
- Drop a check: `op.drop_constraint(op.f('ck_users_subscription_type'), 'users', type_='check')` (`20261102_c4e8b1a05d37_plans_and_quotas.py:55`; `...b5d8f1a3c7e2:85-87`; `...d7f1b3a5e9c2:29-30`). Re-create: `op.create_check_constraint(op.f('ck_...'), table, "expr")` (`20261029_a3f1c7d92b64:40-51`, `...c4e8b1a05d37:57,114`).
- Add a FK to an existing table: `op.create_foreign_key(op.f('fk_<table>_<col>_<ref>'), table, ref, [col], ['id'], ondelete=...)` (`20261211_f2b8d4a6c1e3:177-181`, `20261213_c6e9a2f4d8b1:165,169`, `20261113_f3a9c1d7b5e2:87`). Drop: `op.drop_constraint(op.f('fk_...'), table, type_='foreignkey')` (`...f2b8d4a6c1e3:227-229`, `...c6e9a2f4d8b1:188,192`). FK name for the new links: `fk_users_default_currency_currencies`, `fk_transactions_currency_currencies`, `fk_notifications_currency_currencies`, etc. (convention uses `column_0_name`).
- New table with constraints written out in the migration: `...a4e7c2d9b1f6_budget_alerts.py` (49 lines): `op.create_table(...)` with `sa.PrimaryKeyConstraint(..., name=op.f('pk_...'))`, `op.f('fk_...')`, then `op.execute(sa.text("INSERT ... ON CONFLICT DO NOTHING"))`.
- Drop+re-create a check that lists columns (the template for the notifications check if needed): `...c6e9a2f4d8b1:172-185` (`ck_notifications_one_subject`).
- Data move with frozen SQL constants, never imported code: `...b5d8f1a3c7e2_budget_figures_drop.py` (`_print_differences(conn)` prints counts, never fails; downgrade re-adds columns, refills with UPDATE ... FROM, then re-adds constraints). Same shape fits `goal_name` -> `category_id`/`label` (spec: type in CATEGORY_KEYED_TYPES AND value = categories.id).
- Every e2e that migrates down from head and so runs the new downgrade on its fixture data: `e2e/test_accounts.py:201,275`, `test_books.py:306,323,824`, `test_budget_categories.py:121,144`, `test_budget_figures.py:510,535`, `test_calendar_dates.py:437,455`, `test_category_editor.py:775`, `test_category_ids.py:154,288,300`, `test_devices.py:108,144`, `test_goal_history.py:300,319,339`, `test_plans.py:205,229`, `test_repeats.py:140,309,315,1235` (all call `t.alembic("downgrade", REV)` from `test_plans.py:44`). Each pins its own REV_BEFORE so none needs editing, but the new downgrade must not fail on rows in any state. A downgrade that re-adds `ck_*_currency` fails if a row holds a code outside the three (not possible today).

## 2. Server currency knowledge (grouped by file; excludes alembic, tests, `generate_mock_data.py`)

### `models.py`
- `16-19` `class Currency(str, Enum)` USD/MMK/THB = alias of the code list. Used as field type at: `38-39` `CurrencyUpdate.default_currency` (body of `PUT /api/auth/currency`), `62` `UserResponse.default_currency = Currency.USD`, `152` `TransactionCreate.currency = Currency.USD`, `168` `TransactionUpdate.currency: Optional`, `194` `TransactionResponse.currency`, `230` `TransactionExtraction.currency = Currency.USD` (what the AI readers return). `130` comment: amount cap "large enough for MMK".

### Pydantic models / routes using `Currency` (every one must change to the new currency type)
| File:line | Use |
|---|---|
| `account_routes.py:9,19,27` | `AccountCreate.currency`, `AccountUpdate.currency: Optional`. Routes `POST ""` 47 and `PATCH /{id}` 58. |
| `admin_models.py:6,69,112` | `UserListResponse.default_currency`, `UserDetailResponse.default_currency` (response only). Built in `admin_routes.py:707,772` with `Currency(user.get("default_currency","usd"))`. |
| `auth_routes.py:27-28,145,198,519-525` | `Currency(...)` in `UserResponse` build (145); register inserts literal `"default_currency": "usd"` (198); `PUT /api/auth/currency` (518) `update_default_currency` -> `users_db.update_user(default_currency=currency_data.default_currency.value)`. |
| `budget_models.py:6,73,112,123,134,157,164` | `BudgetCreate`, `BudgetResponse`, `BudgetSummary`, `AIBudgetRequest`, `AIBudgetSuggestion`, `CurrencyBudgetSummary`. Routes: `budget_routes.py:83` (`Currency(b.get("currency","usd"))`), `287` (list filter `Optional[Currency]`), `315` (summary Query), `321`, `350-353` (all-currencies grouping). |
| `goal_models.py:6,24,60,82,86` | `GoalCreate.currency = Currency.USD`, `GoalResponse`, `GoalsSummary.currency Optional`, `CurrencySummary`. `goal_routes.py:127,159` (list/summary filters), `147,208,299,423,484` (`Currency(...)` builders). |
| `repeat_models.py:6,18,34` | `RepeatUpdate.currency: Optional`, `RepeatResponse.currency`. (No create model: repeats are created from an entry's `recurrence`, see 3.) `repeat_routes.py:18,91` builder. |
| `report_models.py:6,21,41,74,80` | `ReportRequest.currency Optional`, `GoalProgress`, `FinancialReport`, `CurrencyReport`. `report_routes.py:15,153,329,347,395`. |
| `family_routes.py:13,119,130,145,153` | `Optional[Currency]` query on breakdown/spending routes; `125-126` and `139-140` fall back to `Currency.USD.value` when the code isn't in the enum. |
| `main.py:29,323` | `GET /api/dashboard/balance?currency=` `Optional[Currency]`. |
| `transaction_routes.py:32,815` | `Optional[Currency]` list filter; `111-117` `_extraction_currency`; `636` builder. |
| `user_admin_routes.py:23,58,150-153` | `ProfileBody.default_currency: Optional[Currency]` (`PUT /api/admin/users/{id}/profile`, route 141); logs `default_currency: usd -> thb`. |
| `pdf_generator.py:12,22,43` | See below. |
| `ai_chatbot.py:23,245` | `_CURRENCIES = tuple(c.value for c in Currency)`. |

### Symbol / display code / decimals chains
| File:line | Computes |
|---|---|
| `budget_service.py:42` `_CURRENCY_SYMBOLS = {usd:$, mmk:K, thb:฿}` | symbol; used 657, 730. |
| `budget_service.py:52-57` `_DEFAULT_MONTHLY_BUDGETS` (6 keys x {usd,mmk,thb}) | per-currency starting amounts; `676` `amounts.get(currency, amounts["usd"])` (falls back to USD today; spec: no lines for a currency without amounts). |
| `budget_service.py:270, 1096` | prompt text "(whole kyat, no decimals)" if code == "MMK". |
| `budget_service.py:728, 1070` | `places = 0 if mmk else 2` (decimals). |
| `budget_service.py:1156-1157` | `_round_amount`-style helper: `float(round(amount))` for mmk else `round(amount, 2)` (rounding). Docstring 223 mentions MMK example. |
| `ai_chatbot.py:245-246` | `_CURRENCIES` (list of codes) and `_SYMBOLS` (symbol). |
| `ai_chatbot.py:249-252` `_money` | symbol + `places = 0 if mmk else 2` + `(USD)` code. Also `497-498` (same, per-account balance line). `529` loops `_CURRENCIES`. |
| `ai_chatbot.py:577-578, 657-658, 728-729, 762-763, 821-822, 883-884, 996-997, 1007-1008, 1045-1046, 1386-1387, 1429` | the 3-way chain `"$" if usd else ("K" if mmk else "฿")` and `"USD"/"MMK"/"THB"` (symbol + display code). |
| `ai_chatbot.py:1235-1238, 1279-1282, 1311, 1318` | system-prompt text naming "USD, MMK, THB", symbols, "kyat without decimals". Also `1374` `(default_currency).upper()`. |
| `insights_service.py:670-672` `currency_label(code)` | (symbol, display code) chain; imported by `custom_insights_service.py:27`. |
| `insights_service.py:797-798, 830-831, 1401-1402, 1433-1434, 1457-1458, 1478-1479` | the same 3-way chain inline (symbol + code), besides `currency_label`. |
| `insights_service.py:591, 918` | prompt text "K150,000 (MMK) with no decimals", "currency sign or code unchanged (K, Ks, MMK, $, USD, ฿, THB)". `765,780,1370,1385` `DEFAULT CURRENCY: {code.upper()}`. |
| `custom_insights_service.py:226` `_money(sym, amount)` | always 2 decimals with a symbol passed in (no per-currency decimals; takes `currency_label`). |
| `notification_service.py:375-382` `format_currency_amount` | symbol + decimals: `"{:,.0f} K"` (symbol AFTER the number for kyat), `$` 2dp, else `฿` 2dp. Callers 696, 761, 869, 879, 934, 1023-1024, 1114. |
| `notification_service.py:686` | goal milestone step `1_000_000 if mmk else 1_000` (per-currency number; stays, fallback 1,000). |
| `notification_service.py:918, 1007` | `tunables.amount_for("large_expense_min" / "unusual_week_min_diff", currency)`. |
| `recurring_transaction_service.py:326-327` | `currency_map = {usd:$, mmk:K, thb:฿}` with `.get(..., "$")`, then `{amount:.2f}` (2dp even for kyat). |
| `pdf_generator.py:45-46` | `currency_symbol`, `currency_name` (display code) chains from `Currency` enum; `128-131, 159-160, 185, 218, 251-252` use `{amount:,.2f}` (2dp for kyat too). `22/30/43` signature `currency: Currency = None`. |
| `families/breakdown.py:24-28` | `_DECIMAL_PLACES = {"mmk": 0}` + `_quantum(currency)` (decimals, per-entry rounding; docstring 10). |
| `families/book.py:86`, `families/service.py:99-102`, `utils.py:189`, `accounts/entries.py:79`, `sql/transactions.py:79` | the default-code fallback `or "usd"` (alias/default). |
| `persona_try.py:21-99` | sample text containing "MMK" (the Try-it preview of Ko Toe Pwar); prose only. |
| `money_periods.py`, `money_routes.py:136`, `money_pricing.py`, `plans/*`, `admin_routes.py:795-903`, `sql/money.py`, `sql/plans.py` | kyat/USD of the BUSINESS money (prices, payments, bills, `Literal["usd","mmk"]`): out of scope. |

### `transaction_routes.py` (receipt / voice / text readers)
- `96-98` `_CURRENCY_ALIASES` (k, ks, kyat, kyats, ကျပ် -> mmk; $, us$, dollar, dollars -> usd; ฿, baht, บาท -> thb): the aliases list that moves to the table (`currencies.aliases`).
- `101-108` `_named_currency(value)`: "" when blank, `None` when not in `{c.value for c in Currency}`; `111-117` `_extraction_currency(value, default)` -> candidate order named, default, `Currency.USD`. `177-182` drops/flags an item whose currency isn't recorded; message "please enter the amount in {DEFAULT}". `189` caller.
- `296-298` `_amount_rules`: "K or Ks ... is the kyat sign" (prompt text tied to MMK). `301-307` `_currency_rules(default_currency)`: "The app records only "usd", "mmk" and "thb". Use "mmk" for K, Ks, Kyat, ကျပ် or MMK; ..." + "any other currency: return its code (SGD)". Used by `_text_prompt` 327, `_multi_prompt` 366, `_receipt_prompt` 412 (that one adds "Myanmar text or Ks prices suggest mmk, Thai text suggests thb"). Example JSON `342, 384, 427` carries `"currency": "mmk"`.
- `1144-1221, 1408-1467` pass `default_currency` (book_currency, `families/book.py:81`) into the prompts.

### `tunables.py` (Numbers & times)
- `22` `CURRENCIES = ("mmk","usd","thb")`; `37` `_AMOUNT_CAP = {mmk:100_000_000, usd:100_000, thb:2_000_000}`.
- `53` `large_expense_min` and `60` `unusual_week_min_diff`: `Setting(kind "amounts", default {"mmk":..,"usd":..,"thb":..}, min None, max _AMOUNT_CAP)`.
- `126-132` `_check` kind `amounts`: requires `set(value) == set(CURRENCIES)` ("Give an amount for each of mmk, usd and thb"); per currency `0 < v <= s.max[cur]`; returns a dict in CURRENCIES order. This is the validator to relax (partial maps; keys must be in the list; no cap = only > 0).
- `173-202` `_parse_stored`: runs `_check` on every stored value; a failing value is ignored with `_warn_once` (so a saved full map stays valid). `198` merges `out.get(key, default)` per SETTING (not per currency): the per-currency merge over defaults (spec) is new.
- `216-238` `validate`; `241-270` `save` (writes only values != default, `262`; version guard).
- `303-306` `amount_for(key, currency)`: `amounts.get(currency.lower(), amounts["usd"])` -> falls back to USD today; spec: no entry -> skip the check. Callers only `notification_service.py:918, 1007`.
- `318-322` `catalogue()` sends `default`, `min`, `max` (max is the `_AMOUNT_CAP` dict) to the admin panel.
- "Reset to default" is client-side only: `admin/src/Tunables.jsx:187` `onUseDefault` sets the draft to `s.default` (no server endpoint). `tunables_routes.py:54-74` GET/PUT only; PUT body `{values, version}`; 422 `{code:"settings_invalid", errors}`.

## 3. Where currency is validated on writes today

Pydantic does the only code check (enum -> 422 `type=enum`); the DB check is the backstop (it would 500 as IntegrityError).
| Write | Where | Currency handling |
|---|---|---|
| Entry create | `transaction_routes.py:730`, `742` `entry_accounts.for_create(book, account_id, currency, own_account=True)`; `761` stores `currency` | `TransactionCreate.currency` enum. Named account must match currency (`account_currency_mismatch`). No account named -> `sql.transactions._with_account` (`sql/transactions.py:74-84`) calls `sql/accounts.py:45 default_account(book, currency)` |
| Entry batch | `transaction_routes.py:1261` `batch-create`; `1286` `for_create` per item; `1315` | same; items carry `currency` from `TransactionExtraction`. `insert_many` `sql/transactions.py:93` caches `default_account` per (book, currency) |
| Entry edit | `transaction_routes.py:890`; `926` `new_currency`; `932` `resolve_wallet`; `947` `entry_accounts.for_update` | `TransactionUpdate.currency Optional`; `accounts/entries.py:69-85`: new currency in a personal book needs the entry's account to already be in it (else 422 `account_currency_mismatch`); family: moves to `family_wallet(book, new_currency)` |
| Receipt / voice / text | `1129` extract-from-text, `1180` extract-multiple, `1392` extract-from-image, `1051` transcribe-audio | Reader returns `TransactionExtraction` (currency enum); unrecognised currency: dropped (list) or amount blanked (single), 177-182. Saving then goes through the create routes. |
| Account create / edit | `account_routes.py:47,58` -> `accounts/service.py:119` `create` (currency string, `IntegrityError` -> 409 `account_name_taken` only), `130` `update`: currency change only when `has_entries` is False (409 `account_has_entries`), `143-146` | no list check besides the enum |
| Budget create / edit | `budget_routes.py:187` (`236` stores `budget_data.currency.value`, `249` alert check), `401` PUT, `122` ai-suggest (`AIBudgetRequest.currency`) | enum only |
| Goal create / edit | `goal_routes.py:43` (`68` `get_book_balance(book, currency)`, `91` stored, `116`), `247` PUT, `306` contribute | enum only |
| Repeats | created with an entry: `transaction_routes.py:580-588 _insert_repeat_for` (writes `repeat["account_id"]`, calls `default_account` when the entry has none), `1334` in batch; also `moves.py:277` (`repeats_db.insert_repeat` for a paid family repeat). Edit: `repeat_routes.py:153` PATCH; `173-184` currency change; `125-149 _account_fields` (needs an account in the new currency: `account_currency_mismatch`; wallet repeat moves to wallet in it) | `RepeatUpdate.currency Optional` |
| Repeat firing | `recurring_transaction_service.py` (copies use `repeat["account_id"]`, NULL -> default account via `_with_account`) | no validation; must keep working in an off currency |
| Money moves | `move_routes.py:25` -> `moves.py:98-99` `move_currency_mismatch` (both accounts' currency must match); `105` wallet in the other side's currency (`family_wallet` creates it); `257-259, 315, 323` family payment legs | currency comes from the accounts (no request field) |
| User default currency | `auth_routes.py:518` (`CurrencyUpdate`), `198` register -> `"usd"`, `user_admin_routes.py:141-153` (`ProfileBody`) | enum only |
| Reports / filters | `report_routes`, `budget_routes` list/summary, `goal_routes` list/summary, `family_routes`, `main.py:323` | enum in Query; unknown code = 422 today (`goal_routes.py:127` comment) |

### Where the "entry in an off currency needs an existing not-archived account in it" rule belongs
- Single choke point for "an entry with no account named": `sql/accounts.py:45-61 default_account` - **it creates a new "Cash" account (kind cash) in the currency when the person has none** (57-60), and `family_wallet` (31-42) creates the wallet when missing. Both would silently open an account in a switched-off currency. The check has to happen BEFORE these: callers `sql/transactions.py:82` (via `_with_account`, used by `insert_transaction` 87 and `insert_many` 93), `transaction_routes.py:586` (`_insert_repeat_for`), `moves.py:105, 259, 323`, `repeat_routes.py:139,146`, `accounts/entries.py:28, 81`.
- Natural place: `accounts/entries.py` `for_create` (52-58: returns None when no account named) and `for_update` (69-85), the shared guards for create, batch (`1286`) and edit; they already hold the `book` and currency. `_checked` (31-49) already refuses archived accounts (`account_archived`) and mismatches. The error helper is `accounts/errors.py` `refuse(person, status, code)` (used as `refuse(book.person, 422, "account_currency_mismatch")`); `refuse_account` alias in `transaction_routes.py`.
- "Switched off" is new data: a `currencies.active` lookup in the new server module; user-default and create-new rules go in `auth_routes.py:518`, `user_admin_routes.py:150`, `accounts/service.py:119/143`, `budget_routes.py:187/401`, `goal_routes.py:43/247`, `repeat_routes.py:173`, `transaction_routes.py:926` (currency change to a different currency).

## 4. Patterns to copy

- Categories on the server: `sql/categories.py:27-29 load_index()` = one query, `CategoryIndex(await fetch_all(select(categories)))`, "never cached across requests" (so an admin change shows at once); `category_index.py` holds the class. Startup `initialize_categories()` in `main.py:136`. Callers: `main.py:45` (`load_category_index`), `transaction_routes.py:68` comment, `notification_service.py:470, 542`. Currencies are meant to be cached in memory (spec): the in-process caches to copy are `tunables.py:153-159, 205-213, 273-292` (module cache + `load()` + `start_refresh_loop(60)`, called at `main.py:163-166` startup block, same blocks for `app_control` 156-159, `plan_store` 149-152, `text_overrides` 170-173; each wrapped in try/except printing "Could not load ... at startup; will retry").
- Public (no sign-in) GET routes: `app_control_routes.py:26` `public_router = APIRouter(prefix="/api/app")` and `163` `@public_router.get("/config")` (reads an optional bearer by hand, `_signed_in_user` 150-160); registered `main.py:124`. `plans_routes.py:68` `@router.get("/plan/public")` (no `Depends`). `main.py:304` `@app.get("/api/categories/{transaction_type}")` has no `Depends(get_current_user)` either (public). Router registration block `main.py:103-131`; no auth middleware that would block a new public route was seen (app_control "routes are never blocked" docstring `app_control_routes.py:5`). Response shape for the new one: `{"items": [...]}` (new; other list routes return bare lists).
- Table + sql module layout for a new `sql/currencies.py`: `sql/budget_alerts.py` (22 lines) / `sql/accounts.py`; table registered in `sql/tables.py` (after `accounts`, ~line 175, or near categories); `from sql.db import execute, fetch_all, fetch_one, fetch_value`.
- App, persisted data: **no server list is persisted in the app today.** `CategoryIconDirectory` (`frontend/lib/services/category_icon_directory.dart:12-47`) keeps category icons in memory only (static map + `ValueNotifier changes`, `refresh()` re-fetched whenever a screen opens, "a failed load keeps what is known", `loader` override for tests, `reset()`). `AppControlProvider` (`providers/app_control_provider.dart:29`) is the model for "fetch at start": constructor `unawaited(refresh())`, 10 s `startTimeout`, built in `main.dart:142`, `refresh()` also on resume (`257, 338`), fetcher injectable for tests. Persisted-local storage is `SharedPreferences` (`shared_preferences` package): language (`services/localization_service.dart:9-32`, key `selected_language`), theme (`providers/theme_provider.dart:12,23`), book mode (`book_mode_provider.dart:59,134`), chat (`chat_provider.dart:109,129`), insight language (`insight_provider.dart:154,165`), announcement seen (`widgets/announcement_banner.dart:7,56,72`), pending FCM unregister, token in `services/api_service.dart:650-682`. A saved currency list would be a JSON string in SharedPreferences, same try/catch-and-`debugPrint` style (`insight_provider.dart:150-170`).
- Plain GET with auth optional: `ApiService.getAppConfig` (`api_service.dart:774-788`), `getLatestAndroidDownload` (`~788`, "Public endpoint: sends no auth header"), `getPublicPlan` (`1146`, `$baseUrl/api/plan/public`), `getCategories` (`1442`).

## 5. `notifications.goal_name`

### Storage / API
- Column `sql/tables.py:409`. `sql/notifications.py:16 _COLUMNS`, `26-27 _row` keeps only doc keys that are columns (so a leftover `goal_name` key in a notice dict is **silently dropped** after the column goes, not an error). `91-100 list_for_user` selects the whole row (`select(n, ...)`), `n.get("goal_name")` readers see it. `129-152 exists(...)`: `goal_name: Optional[str]` param (133), condition `n.c.goal_name == goal_name` (146-147) - the dedupe filter to change to category_id/label.
- `notification_models.py:94` `NotificationResponse.goal_name: Optional[str]` (the response model); `36` comment on FAMILY_INVITE ("goal_name: the family name").
- `main.py:1295-1330` `GET /api/notifications`: loads the category index only if any returned notice is in `CATEGORY_KEYED_TYPES` (1305-1308), builds `NotificationResponse` with `goal_name=shown_goal_name(index, ...)` for category-keyed types else raw (1321-1322).
- `notification_service.py:464-472` `CATEGORY_KEYED_TYPES = ("unusual_spending", "payment_reminder")`, `shown_goal_name(index, goal_name)` (category's current English name when the stored value is an id).
- `notification_service.py:475-552` `create_notification(... goal_name=None, currency=None ...)`: `517` writes `"goal_name": goal_name` into the doc; `540-542` for category-keyed types maps to the English name for the push; `543-549` FCM data keys: `notification_id, type, subject_id, goal_name, currency` (+ `book` = "family"). That is the push key to rename (`label`; add `category_id`).
- `notification_service.py:594-645` `notify`/helper taking `goal_name` (may be a callable of language; `604-611`), template placeholder `{goal_name}` in the message strings `35-42` (en) and `207-214` (my) (`goal_achieved_msg`, `goal_progress_msg`, `goal_milestone_msg`, `goal_approaching_*`): these `{goal_name}` placeholders are template variables and can stay (or be renamed with care for admin text overrides in `text_overrides`).

### Writers (by function)
| Where | goal_name holds | Notice type(s) |
|---|---|---|
| `notification_service.py:657-676 check_goal_notifications` (kwarg 670, 676) | goal name | goal progress / achieved |
| `:680-695 check_milestone_amount` (695) | goal name | goal_milestone |
| `:752-761` (757 `goal["name"]`) | goal name | goal_approaching_date |
| `:770-779, 813-814, 865-890` (779, 813, 868, 878, 889) | budget name | budget_* (ending soon, exceeded, now active, auto created...) |
| `:946` `goal_name=f"Large {category} expense"` | descriptive text | large_expense |
| `:1016-1019, 1036` `goal_name=main_id` | **category id** (the main's id; dedupe via `exists(..., goal_name=main_id, currency=...)`) | unusual_spending |
| `:1072, 1108-1109, 1125` `key = description.lower().strip() or t["category_id"]` | usually the lowercased DESCRIPTION; a category id only when the description is blank | payment_reminder |
| `:1147-1161` (`goal_name_en`, `goal_name_my`, `1161` language lambda) | text in the person's language | a localized one-off notice (helper at 1147, args `goal_name_en`/`goal_name_my`; check which type before the migration) |
| `goal_routes.py:401, 408` | goal name | goal notices on contribute |
| `recurring_transaction_service.py:344, 357, 424` | repeat label (description or sub-category) | recurring_* (created, ended, disabled) |
| `families/service.py:283-296 _notify(... ref_name ...)` (296) | family name | family_* invite/join notices |
| `broadcast_service.py:70`, `user_admin_routes.py:169` | `None` (doc literals) | admin broadcast / admin message |
| `ai_chatbot.py:873` | not the notifications column (a goal's own "goal_name" key in chat context) | unrelated |

Only `unusual_spending` always stores a category id; `payment_reminder` stores a category id only as the blank-description fallback. Everything else is free text: matches spec (label = everything else).

### App side
- `frontend/lib/models/notification.dart:122-205 AppNotification`: `129 final String? goalName`, `145` ctor, `169` `fromJson` `json['goal_name']`, `185` copyWith, `201` `toJson` `'goal_name'`; `46` comment on family_invite; `getCurrencySymbol()` `209-216` (`'mmk'` -> `K`, `'thb'` -> `฿`, else `$`: a 4th currency symbol chain on the app side).
- `frontend/lib/screens/notifications/notifications_screen.dart:270-271` builds a subtitle from `goalName` and `getCurrencySymbol()`.
- Push: `frontend/lib/services/fcm_service.dart:171-204` (foreground), `204-232` (tap; reads `type`, `subject_id`, `book`; `data['goal_name']` is not read), `273-314` local notification display (`payload: pushTapPayload(type, subject_id, book)`). `utils/push_tap.dart`, `utils/custom_insight_push.dart`. No app code reads `goal_name` from the FCM payload.
- Flutter tests: none read `goal_name`/`goalName` (only `custom_insights_screen_test.dart:1060 AppNotification.fromJson({...})` builds one).

## 6. App currency

### `frontend/lib/models/user.dart:21-52` `enum Currency { usd, mmk, thb }`
`fromString` (24-29, unknown -> `Currency.usd`, case-insensitive), `symbol` (32-41), `displayName` (43-52: "US Dollar (USD)" etc, English only). **`.name` is used everywhere as the wire code** (and `.name.toUpperCase()` as display code), so a replacement class needs a `code` and every `.name` below must change. Defaults: `user.dart:87` (`this.defaultCurrency = Currency.usd`), `150` parse, `167` serialise. `providers/auth_provider.dart:94` `defaultCurrency ?? Currency.usd`. `utils/book_currency.dart:13-25` `bookCurrency(context)`.

### `Currency.fromString` (parsing; all with `?? 'usd'`)
`models/account.dart:49,68`; `models/budget.dart:194,275,326,358`; `models/family.dart:39,191`; `models/family_spending.dart:87,94 (.map(Currency.fromString)),265`; `models/goal.dart:55,116,152`; `models/repeat.dart:88`; `models/report.dart:123,172,206`; `models/transaction.dart:102,163,190` (190 = per-key balances map); `models/voice_image_models.dart:109`; `screens/accounts/account_history_screen.dart:69`; `screens/accounts/accounts_screen.dart:222`. Serialisers `.name`: `transaction.dart:127`, `voice_image_models.dart:169`, `user.dart:167`.

### Pickers / `Currency.values`
| File:line | Use |
|---|---|
| `screens/settings/currency_settings_screen.dart:62-63,31,124,138,145` | default-currency picker (list + names + symbols) |
| `screens/accounts/account_edit_sheet.dart:48,131` | account create/edit dropdown (`Currency.mmk` default, `.name.toUpperCase()`) |
| `screens/budgets/create_budget_screen.dart:69,550,558,696` | budget currency chips (`Currency.usd` default) |
| `screens/budgets/budgets_screen.dart:354,370` (filter, `[null, ...values]`), `323,273,516` |
| `screens/goals/add_goal_screen.dart:36,239-242` | goal chips (`Currency.usd` default) |
| `screens/goals/goals_screen.dart:42,222,388` | filter (default `Currency.usd`) |
| `screens/repeats/repeat_screen.dart:93,212-214,383` | repeat currency change (sends `'currency': _currency.name`) |
| `screens/transactions/add_transaction_screen.dart:34` `_kCurrencyOrder = [mmk, usd, thb]` (already kyat first), `138` default usd, `823,858,1153,1273,1290-1291,1303-1304` (picker, "convert" helper with `Currency.values.where(...)`) |
| `screens/transactions/edit_transaction_screen.dart:550,698,713,1029,1044-1045,1057-1058` | same, plus `defaultFor(currency.name)` account lookup |
| `screens/transactions/transactions_list_screen.dart:608,641,657` | filter `[null, ...Currency.values]` |
| `screens/report/reports_screen.dart:422,558,602,618,1070` | filter |
| `screens/charts/inflow_analytics_screen.dart:316,327,391,531,634-635,672-675`, `outflow_analytics_screen.dart:311,322,464,637-638,675-678` | filter + `?? Currency.usd` defaults for `formatMoney` |
| `screens/family/family_spending_screen.dart:120,133,195` | `options.add(Currency.mmk)`; names |
| `screens/accounts/move_money_screen.dart:161,198,224,263-264` | **decimals rules**: `currency == Currency.mmk` (reject `.`, `roundToDouble`, `whole`) |
| `screens/home/home_screen.dart:613,1481,1492,1546` | balance card: code, symbol, name |
| `screens/settings/settings_screen.dart:240` | `defaultCurrency.displayName` |
| `screens/budgets/ai_budget_suggestion_screen.dart:238,444`; `edit_budget_screen.dart:290`; `goals/goal_detail_screen.dart:271,825`; `transactions/image_input_screen.dart:586`; `transactions/voice_move_card.dart:27` (`a.currency == item.currency.name`) |
| `widgets/account_picker_field.dart:93,118,121`; `widgets/amount_entry_dialog.dart:140` (symbol prefix; `100-101` `toStringAsFixed(0/2)` by value, not by currency); `widgets/custom_insight_figures.dart:18` (`Currency.values.where((c)=>c.name==code).firstOrNull`: an unknown code ends up unmatched); `widgets/spending_pace_card.dart:117`; `utils/spending_pace.dart:22` (`Currency.values.where(_totals.containsKey)`) |
| `services/api_service.dart:1039,1268,1350,1414,1459,1638,1661,1686,1836,1855,2131,2167,2428,2479,2517,2540,2873,2887,2903` | every request writes `currency.name` (body or `?currency=`) |
| Other `toStringAsFixed(2)` on amounts: `add_transaction_screen.dart:392`, `edit_transaction_screen.dart:334` (`_formatAmountForField`, trims zeros), `goal_detail_screen.dart:286` | field text, not currency-specific |

### `frontend/lib/utils/money.dart` (formatting)
`formatMoney` 14-21 (sign + `currency.symbol` + number), `formatMoneyNumber` 25, `roundsToZero` 30, `isOverCap` 37, `_wholeFormat '#,##0'` / `_centsFormat '#,##0.00'` 39-40, `_formatFor(currency)` 41 = `currency == Currency.mmk ? whole : cents` (the decimals switch to replace with `decimals`). `models/budget.dart:226` `isOverIn` uses `isOverCap`. `models/notification.dart:209-216` own symbol chain.

### Start-up and language
- `frontend/lib/main.dart:100-125 main()`: reads language (`LocalizationService.getSelectedLanguage()` -> `ApiService.currentLanguage` 109), `ApiService.enableDeviceTimezone()` 111, Firebase/FCM init, `runApp`. `_MyAppState` (140+) creates providers (`142 AppControlProvider`, whose ctor fetches `/api/app/config`), `MultiProvider` list `392-410`, `initState 188`, lifecycle resume refresh `257, 338`. Natural hook for `GET /api/currencies`: a provider/service built here next to `_appControlProvider` (fetch in ctor, saved copy read first), or `ApiService` static like `CategoryIconDirectory`.
- Language: `services/localization_service.dart:81-90 class AppLocalizations { final Locale locale; ... static of(context) }`; Myanmar is `locale.languageCode == 'my'` (e.g. `screens/accounts/account_history_screen.dart:70`, `insights_screen.dart:151`); stored value `'en'|'my'` in SharedPreferences key `selected_language`; outside widgets: `ApiService.currentLanguage` (`api_service.dart:425`, updated `main.dart:109,335`) and `AppLocalizations(Locale(ApiService.currentLanguage))` (`api_service.dart:428`, `auth_provider.dart:634`, `family_provider.dart:250`). Insights use `'mm'` instead of `'my'` (`insight_provider.dart`), so `name_my` selection should test `'my'`.

## 7. Admin (React, `admin/src/`)
| File:line | What |
|---|---|
| `UserActions.jsx:10` `const CURRENCIES = ['usd','mmk','thb']` | default-currency picker options; used `213-214` (`<select ... aria-label="Default currency">`, option label `c.toUpperCase()`); state `49`; sends `default_currency` only when changed `116,124`. |
| `tunablesShared.js:4` `export const CURRENCIES = ['mmk','usd','thb']` | used `11` (`toDraft` for amounts: `String(value[c])` - throws/`undefined` text for a missing key), `40-44` (`parseDraft`: "Enter a number for MMK" when blank -> would need to skip blank), `55` (`formatValue`), `65` (`allowedText` uses `s.max[c]`: needs a guard for currencies with no cap). Header comment `2` mentions `{mmk, usd, thb}`. |
| `TunableField.jsx:3,15-21,47` | imports `CURRENCIES`; renders one `<input id="tunable-<key>-<c>" type=number>` per currency (`grid-cols-3`); label `htmlFor` for amounts is `${id}-mmk` (hard-coded). |
| `Tunables.jsx:50-56, 186-187` | drafts per setting; `changed={r.changed}`, `onUseDefault` -> `toDraft(r.s, r.s.default)`; save posts `{values, version}` via `api.js:199`. |
| `api.js:5` `API_BASE_URL`; `103` `apiRequest(path, { token, method, body, params, auth = true, signal })` | `auth: false` is how a public call is made (no `Authorization`). New helper e.g. `getCurrencies = () => apiRequest('/api/currencies', { auth: false })`. `196-199` tunables; `328` doc comment `default_currency? ('usd'|'mmk'|'thb')` (update text). |
| `UserDetail.jsx:344` | shows `String(user.default_currency).toUpperCase()` (fine). |
| Money tab (`Money*.jsx`, `moneyFormat.js`, `api.js:265-300`) | untouched: `usd|mmk` bills. `PlansSettings.jsx`, `AIUsageStats.jsx`: `_usd`/`_mmk` of the business; unrelated. |

## 8. Tests

### e2e harness (`e2e/`)
- Run: `run_backend_suite.py:20-23` `SUITES` list (current last entry `"test_repeats"`; add the new suite name there). Runs each as a subprocess with `E2E_IN_SUITE=1`, parses lines `[PASS|BUG|FAIL|INFO] ...` per suite (regex in the printed-checks loop), also reads `api_results.json` rows `(section, name, status, detail)`; non-zero exit = CRASH. Real DB: local PostgreSQL `flow_e2e` (port 54329), stubbed server on `127.0.0.1:8765` (`run_server.py`), AI faked (`E2E_FAKE_AI=1`, `stubenv.py`, import first), `pgcompat.get_db()` gives `db.sql("SELECT ...", args)` and pymongo-style helpers; `README.md`.
- Two result styles: (a) old `rec(name, status, detail)` + `ok(cond)` / `bug(cond_bug)` that append to `RESULTS` and print `[PASS]/[FAIL]/[BUG]` (`test_api.py:25-39`, also `test_jobs.py:41`, `test_jobs2.py:40`, `test_regressions_all.py:25-30`, `test_regressions2.py:18`, `test_load.py:21`, `test_sweep.py:25`, `test_round3.py:22`); (b) newer suites define `check(ok, name, detail="")` printing `[PASS] ` / `[BUG] ` and counting `failures` (e.g. `test_accounts.py:65`, `test_repeats.py:50`, `test_category_ids.py:49`, `test_tunables.py:33`, `test_user_admin.py:35`). `INFO` lines exist but new suites mostly use only PASS/BUG.
- Make users: API register + verify + login: `test_repeats.py:458 _person(c, tag, made)` (register, `UPDATE users SET is_verified=true, subscription_type='plus' ...`, login, returns `{id, h, book}`; `made` collects ids for cleanup); `test_regressions_all.py:34 new_user`; `test_plans.py:77 new_user(uid, sub, expires)`; `test_sweep.py:72 make_user`. Seed straight in SQL: `test_accounts.py:89 _seed_person(tag, default_currency)` (users + books rows), `test_category_ids.py:76`, `test_budget_categories.py:79`. Family books: built through the API in `test_family.py` / `test_repeats.py` (needs Plus).
- Migration test pattern: `test_repeats.py:125-140, 226-230, 309-355` (`import test_plans as t`; `t.alembic("downgrade", REV_BEFORE)`, seed old-shape rows with `_insert`/`_entry`, `t.alembic("upgrade","head")`, check shapes via `_columns/_tables`, always leave the DB at head).

### e2e that assert currency behaviour (will need edits)
| File | Checks |
|---|---|
| `test_tunables.py:111-112,252-270,664-710` | `amount_for("large_expense_min","thb"/"eur"/"mmk")` (the `eur` -> usd fallback assertion changes), validation of amounts: exactly-three-keys and per-currency caps (`252-255` expect 422s for `mmk: 0`, `usd: 100001`, `thb: 2000001`; `270` accepts the cap exact), large-expense / unusual-week decisions in thb/mmk (`664-674`, `681`, `710`). Needs new cases: partial maps, unknown key, no cap, merge over defaults. |
| `test_user_admin.py:292,313-317,1113` | `default_currency: "gbp"` must stay 422 (`292`); `thb` set (`313-317`, action-log text `default_currency: usd -> thb`); response keys. |
| `test_api.py:174-176, 447, 525-541, 611-618` | `PUT /api/auth/currency`, `all-currencies` summaries, THB goal/inflow, multi-currency report, PDF. |
| `test_ai_correctness.py:19-20, 112-140, 168, 448, 572` | K25-style unsupported currency; aliases `Ks`, `kyat`, `$`, `THB`, `""`, `None` -> codes (`448`: reads `_named_currency` outputs); chat context "THB SUMMARY"; prompt text "Never add up or convert amounts in different currencies". |
| `test_accounts.py:89-92,135-137,218-245,341-350` | per-currency Cash accounts, `default_account` auto-creates "Cash THB" (`347`); balances. The spec's "off currency without account refused" must not break these (active currencies). |
| `test_family.py:1147-1153,1327-1344,1392,1432,1463,1884-1885,2633-2634` | THB entries, breakdown rounding per currency (kyat whole), default currency changes, wallet per currency. |
| `test_goals_summary.py:60-66`, `test_goal_history.py`, `test_budget_figures.py`, `test_load.py`, `test_repeats.py`, `plans_custom_insight_checks.py`, `seed_rich.py`, `live_ai_check.py` | incidental `currency` fields. |
| `test_books.py:1269`, `test_category_ids.py:1132-1189`, `test_family.py:2303,2309,2533,2544` | `goal_name`: `test_books.py:1269` passes `goal_name=f"Raced {tag}"` to a service call; `test_category_ids.py:1132-1153` asserts the unusual-spending notice's API `goal_name == food["id"]`... shown as the main's current name (`1150` helper reads `x["goal_name"]` from `GET /api/notifications`), `1186-1189` `SELECT goal_name FROM notifications ... type = 'payment_reminder'` `== groc["id"]`; `test_family.py:2303` SELECT of `goal_name` column, `2309`, `2533` (recurring_ notices keyed by goal_name) `2544` (`goal_name == f"Bread {tag}"`). All need `label`/`category_id` equivalents. |

### Flutter tests that construct `Currency` or read currency (`frontend/test/`, hit counts of `Currency.`/`currency:`)
`money_format_test.dart` 23, `spending_pace_test.dart` 22, `family_spending_test.dart` 17, `family_entry_test.dart` 15, `family_currency_test.dart` 13, `transactions_net_total_test.dart` 13, `voice_selected_total_test.dart` 13, `account_field_test.dart` 7, `family_breakdown_test.dart` 7, `calendar_dates_test.dart` 6, `category_ids_test.dart` 6, `budget_over_state_test.dart` 5, `voice_accounts_test.dart` 5, `dashboard_myanmar_test.dart` 4, `family_api_test.dart` 4, and 1-3 each in `analytics_layout_test`, `api_fallback_messages_test`, `book_switch_test`, `goal_history_test`, `mascot_states_test`, `myanmar_budget_text_test`, `repeats_screen_test`, `goals_myanmar_test`, `family_budgets_goals_test`, `move_money_test` and about 15 more; `integration_test/flows/analytics_report_flows.dart:42-48` (switches currency in the drawer: "MMK"/"THB", expects `K`) and `home_flows.dart`. No Flutter test reads `goal_name`.

## Surprises vs the design doc
1. `default_account` (`sql/accounts.py:45-61`) and `family_wallet` (31-42) create an account on demand, so the "off currency needs an existing not-archived account" rule must run before them, in `accounts/entries.py` `for_create`/`for_update` and for repeat/move callers (not just in `_checked`).
2. Today's app order is NOT usd, mmk, thb everywhere: `add_transaction_screen.dart:34` already uses `[mmk, usd, thb]`; `Currency.values` (usd, mmk, thb) drives the other pickers.
3. `.name` of the Dart enum is the wire code in ~25 places (`api_service.dart` etc.), not just `fromString`; a class replacement needs a `code` and all of these changed. `Currency` also appears in a 4th symbol chain: `models/notification.dart:209-216 getCurrencySymbol` (and `notification_service.format_currency_amount` puts the kyat K AFTER the number: `"1,000 K"`, unlike the app's `K1,000`).
4. `payment_reminder` stores the lowercased DESCRIPTION in `goal_name` (category id only when the description is blank, `notification_service.py:1072`); only `unusual_spending` always stores a category id. The migration rule (type AND value = categories.id) handles this, but `category_id` will be set rarely for payment_reminder.
5. `sql/notifications._row` silently drops doc keys that are not columns, so a forgotten `goal_name=` writer would lose the text, not fail; `broadcast_service.py:70` and `user_admin_routes.py:169` also write a literal `"goal_name": None`.
6. Tunables "Reset to default" is client-only (`Tunables.jsx:187`); the server has no reset endpoint. `tunables._parse_stored` merges per setting, not per currency, and `amount_for` falls back to the USD amount today (the spec's "skip the check" changes `amount_for` semantics: callers `notification_service.py:918,1007` must handle "no amount").
7. `budget_service.py:676` falls back to USD amounts for a currency with no amounts; spec wants no default suggestion lines. `family_routes.py:125-126,139-140` silently falls back to USD for an unknown currency instead of 422.
8. `pdf_generator.py` and `recurring_transaction_service.py:330-336` show kyat with 2 decimals (`{amount:,.2f}`, `:.2f`), unlike elsewhere (0 decimals); moving to `decimals` from the list would change those PDF/notice outputs (anti-goal "every amount shows exactly as before" - decide whether to preserve).
9. The Dart `Currency.fromString` silently maps unknown codes to USD; `custom_insight_figures.dart:18` instead drops an unknown code (`firstOrNull`).
10. No grep in this machine's bash; use ripgrep via the Grep tool or Python.
