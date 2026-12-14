# One currency list (schema review item: currencies) — design

Date: 2026-12-14. Status: approach and outline agreed by the owner in conversation ("ok, go with the server list", "ok" to the
playback); this written design awaits the owner's review.

## Why

The schema review found that the app's currencies (US dollar, Myanmar kyat, Thai baht) are typed out separately in many
places that can drift apart:

- 6 user tables each have their own `currency IN ('usd','mmk','thb')` rule (users.default_currency, transactions,
  budgets, goals, accounts, repeats; `sql/tables.py` builds them from `CURRENCIES = "('usd','mmk','thb')"`).
- About 30 places in the server pick the symbol, the name or the decimal places with chains like
  `"$" if currency == "usd" else ("K" if currency == "mmk" else "฿")` (ai_chatbot.py, insights_service.py,
  budget_service.py, recurring_transaction_service.py, notification_service.py, pdf_generator.py, families/breakdown.py…).
  "Kyat has no decimals" is repeated in about 8 places.
- The receipt/voice reader has its own list of words for each currency (`transaction_routes._CURRENCY_ALIASES` and the
  prompt text "The app records only usd, mmk and thb").
- Numbers & times (`tunables.py`) has its own `CURRENCIES` and per-currency caps and defaults; the admin panel has two
  more copies (`tunablesShared.js`, `UserActions.jsx`).
- The app has a fixed `Currency` enum (`frontend/lib/models/user.dart`) that turns any code it doesn't know into US
  dollars.

The owner wants the long-term structure: **one currency list, kept by the server, that the database, the server, the app
and the admin panel all read.** Adding a currency later should be one change, and no copy can disagree with another.

The same project folds in a smaller review finding: `notifications.goal_name` holds different things by notice type
(a goal name, a family name, a repeat label, or a category id).

## Goals

1. A `currencies` table is the one list. Every user table's currency points at it.
2. The server reads symbol, names, decimal places and the words people use for a currency from the list; no
   currency-specific `if` chains are left in the server (except deliberate per-currency numbers, see below).
3. The app gets the list from the server, keeps a saved copy, and has the three current currencies built in as a fallback
   (offline, first launch). A code it doesn't know shows as the code itself, never as `$`.
4. Currency names show in Myanmar when the app is in Myanmar.
5. A currency can be switched off: it disappears from pickers for new things; everything already in it still shows and
   still works.
6. `notifications.goal_name` is replaced by a `category_id` link (for category notices) and a plain `label` text.

## Non-goals

- An admin screen to add or edit currencies. Owner's choice: a developer changes the list for now; the screen can come
  later and is small once the list is in the database.
- Adding any new currency now. The list starts with exactly usd, mmk, thb.
- Converting between currencies. Each currency stays on its own, as today.
- The admin Money tab's bills, payments and exchange rates. They are the business's own money, kyat and dollars only by an
  earlier owner decision (money-and-trends spec, non-goals). `bills.currency` keeps its own `('usd','mmk')` rule.
- Mock-data rates in `generate_mock_data.py` (a developer tool).

## Anti-goals

- A currency's entries changing amount, rounding or symbol after the move. Every amount the app shows must look
  exactly as before (the two server outputs that disagreed with the app are aligned to it, see "Builder's calls").
- The app breaking or showing `$` for kyat when it can't reach the server.
- A switched-off currency making old entries, budgets, goals, accounts or repeats fail to load, edit or delete.

## Approaches considered

1. **Developer-only lists in code** (one list in the server, one in the app, released together). Smallest job now, but
   the app keeps its own copy, each new currency needs an app release, and the copies can drift again.
2. **Server-owned list the app reads (chosen).** One table; the server and admin read it; the app fetches it. A new
   currency needs no app release; an admin editor is a small later add-on. Costs more now: every currency `if` chain and
   the app's fixed enum are replaced by lookups, and the app needs a saved copy and a fallback.
3. **Admin-editable list now.** Same as 2 plus an admin screen. Rejected for now (YAGNI): currencies rarely change.

The owner asked which is better long term and chose 2.

## Design

### The list (database)

New table `currencies`:

| column | meaning |
|---|---|
| `code` | text primary key, lowercase (`usd`, `mmk`, `thb`); permanent |
| `symbol` | `$`, `K`, `฿` |
| `name` | English name: `US Dollar`, `Myanmar Kyat`, `Thai Baht` |
| `name_my` | Myanmar name (draft, needs a native check): `အမေရိကန်ဒေါ်လာ`, `မြန်မာကျပ်`, `ထိုင်းဘတ်` |
| `decimals` | decimal places shown and kept: usd 2, mmk 0, thb 2 |
| `position` | order in pickers and lists: mmk 1, usd 2, thb 3 (my call: kyat first for a Myanmar app; today's app order is usd, mmk, thb — see "Builder's calls") |
| `active` | on/off switch, default true |
| `aliases` | words people and the AI use for it, lowercase: mmk `k, ks, kyat, kyats, ကျပ်`; usd `$, us$, dollar, dollars`; thb `฿, baht, บาท` (today's `_CURRENCY_ALIASES`) |

Rows are never deleted, only switched off.

The currency columns of `users.default_currency`, `transactions`, `budgets`, `goals`, `accounts`, `repeats` and
`notifications.currency` become foreign keys to `currencies.code`, replacing the six `IN (...)` rules (notifications had
none). The migration creates and fills the table, then swaps the rules for the foreign keys; downgrade puts the rules
back. Existing data needs no change: every stored code is already one of the three.

### Server

- One small module loads the list (cached in memory; it changes only by a developer change plus restart) and answers:
  symbol, display code (`USD`), name in a language, decimals, rounding an amount, the aliases, and the active codes.
- Every currency `if` chain listed under "Why" goes through it. AI prompt text that names the currencies ("USD, MMK,
  THB", "The app records only usd, mmk and thb", "whole kyat, no decimals") is built from the list. Kyat's "no decimals"
  becomes "decimals = 0" generally.
- The `Currency` enum in `models.py` is replaced by a currency type that checks a code against the list. Any code not
  in the list is refused (422, the request's usual validation error). A switched-off currency is **retired, not
  removed**: nobody can start something new in it, but everything already in it keeps working. Exactly:
  - **Needs an active currency** (else 422 with code `currency_not_available`): setting a user's default currency;
    creating an account, budget, goal or repeat; changing the currency of an existing account, budget, goal, repeat or
    entry to a different currency.
  - **Allowed in a switched-off currency:** editing any other field of something already in it (its currency stays);
    adding an entry whose currency is off when the book already has a not-archived account in that currency (the entry
    goes on such an account, as the account rules already decide); a repeat in it firing and making its entries; moving
    money between existing accounts in it; family-wallet accounts in it; budget, goal, report, insight and chat figures in
    it.
  - An entry in a switched-off currency in a book with no account in it is refused with `currency_not_available`.
  - Reading a receipt or voice note still recognises every currency in the list (switched off or not), so the right
    currency is read; saving then follows the rules above.
- New endpoint `GET /api/currencies` returns `{"items": [{code, symbol, name, name_my, decimals, position, active}]}` in
  `position` order, including switched-off ones (so old entries show their names). No sign-in needed: it holds nothing
  private and the app may need it before sign-in.
- Deliberate per-currency numbers stay in code, keyed by currency, with a defined fallback for a currency that has none:
  - Suggested starting budget amounts (`budget_service`): a currency with no amounts gets no default suggestion lines
    (the AI suggestion still works).
  - Numbers & times amounts (`large_expense_min`, `unusual_week_min_diff`) and their caps (`tunables._AMOUNT_CAP`):
    - A per-currency amount map may be **partial**. Saving no longer demands exactly mmk/usd/thb: each key must be a
      currency in the list, each value above 0 and within that currency's cap (no cap: only "above 0"). A currency left
      blank in the admin field is simply not in the map.
    - Reading merges the stored map over the code defaults per currency; a currency with neither skips that check (no
      large-expense or unusual-week notice in it) until the admin sets a value. Adding a currency to the list therefore
      never makes a saved setting invalid.
    - "Reset to default" restores the code defaults (today's three values).
    - Switched-off currencies keep their values and their checks keep running (their old data still works).
  - The goal milestone step (`notification_service`, 1,000,000 for kyat else 1,000) keeps its numbers; a new currency
    uses 1,000.

### Admin panel

- The default-currency picker (UserActions) and the per-currency amount fields (tunablesShared / TunableField) take
  their currencies from `GET /api/currencies` (active ones for the picker; every listed one for the amount fields).
- The Money tab is untouched.

### App

- The fixed `Currency` enum becomes a currency value read from the list: code, symbol, names, decimals, position, active.
  Equality by code.
- At start the app fetches `GET /api/currencies` and saves it (same storage pattern the app already uses for cached
  data). Until that arrives, and when offline, it uses the saved copy, else the three built-in currencies.
- A code the app doesn't know shows as its uppercase code with no symbol and 2 decimals. It is never treated as US
  dollars.
- Every currency picker (settings default currency, add/edit entry, budget, goal, account, move money, repeat) lists the
  active currencies in `position` order. An existing item in a switched-off currency shows that currency as its current
  value.
- Names show in Myanmar when the app language is Myanmar (`name_my`, falling back to `name`).
- Money formatting (`utils/money.dart` and the places that check `Currency.mmk` for decimals) uses `decimals` from the
  list.

### Notifications field

- `notifications.goal_name` is replaced by:
  - `category_id` — a link to `categories.id` (categories are never deleted, only hidden), set for category notices
    (`CATEGORY_KEYED_TYPES`: unusual_spending, payment_reminder) where a category id is stored today;
  - `label` — the plain text shown for everything else (goal name, family name, repeat label, old English category
    names stored before category ids existed).
- The migration moves each row: when the notice's `type` is in `CATEGORY_KEYED_TYPES` **and** the value equals a
  `categories.id`, it goes to `category_id`; everything else (including old English category names) goes to `label`
  unchanged. The same migration drops `goal_name`; downgrade re-creates it as `coalesce(category_id, label)`.
- The API and the push payload send `label` (for category notices, the category's current English name, as
  `shown_goal_name` does today) and `category_id`. `goal_name` is removed from the API and the push payload with no
  transition alias: there are no real users yet and the app ships with the server. The app reads `label`. The
  duplicate checks that matched on `goal_name` match on `category_id` or `label`.

## Release

Server and app ship together (as in the last projects):

1. One database update (new `currencies` table, foreign keys, the notifications columns) runs with the server.
2. Restart the server.
3. Release the admin panel and the app.

## Builder's calls (decided by me, not the owner)

- Kyat first in the list order. Today's app order is usd, mmk, thb; Numbers & times already uses mmk, usd, thb.
- Error code `currency_not_available` (422).
- `GET /api/currencies` open without sign-in.
- Myanmar names are drafts and go on the native-check list.
- Fallbacks for per-currency numbers as listed above, including partial Numbers & times amount maps.
- "Switched off" means retired, not removed, with the exact allowed/refused list above. Nothing switches a currency off
  in this project; the rule is there so a later switch-off is safe.
- Where Myanmar currency names show: the app (and the admin panel shows English). Server-written text keeps what it
  does today: AI prompts and replies use the codes (USD, MMK, THB) and symbols; notices and PDFs use symbols and codes.
- The notification migration tests type and category id together; `goal_name` is dropped with no API alias.
- One way to write an amount, server and app alike: symbol first, then the number with the currency's decimals
  (`K1,000`, `$12.50`, `฿300.00`). Stored amounts never change. Two server outputs change shape to match: the
  PDF report and the repeat "created" notice showed kyat with 2 decimals (`K1,000.00`), and notices wrote kyat as
  `1,000 K`; both now show `K1,000` like the app.
- The server's list cache reloads every 60 seconds (the Numbers & times pattern), so a developer change needs no
  restart; the spec's "plus restart" is not required.
- The app fetches the list once per start with a plain GET (no version or ETag). A developer switch-off reaches a phone
  at its next start; the server refuses anything not allowed in the meantime.
- Also left to the builder: where the server module lives, how the app stores its saved copy, the migration's
  constraint names, and test layout (e2e scripts in `e2e/`, listed in `run_backend_suite.py`; Flutter tests).
