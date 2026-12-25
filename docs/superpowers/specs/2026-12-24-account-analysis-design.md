# Analysis per account — design

Date: 2026-12-24. Status: approved in chat (three parts proposed, the owner added reports/PDF and Ko Toe Pwar's written insights).
Builds on [2026-12-11-accounts-design.md](2026-12-11-accounts-design.md).

## Why

Every entry already says which account it is on, but the app only shows each account's balance and its list of entries. Nobody can see "how much did I spend from KBZPay this month?" or "where is my money?". Charts, reports and insights ignore accounts.

## What is built

1. **Accounts screen:** each account's share of the money.
2. **An account's own page:** its figures for a month or a year, its balance over time, and what it was spent on.
3. **Money in / Money out charts:** choose an account, and a list by account.
4. **Reports, on screen and as PDF:** a "By account" section.
5. **Ko Toe Pwar's weekly, monthly and custom insights:** the same figures in the data the report is written from.

## Rules that hold everywhere

- **Moves are never income or spending.** They are shown apart, as moved in / moved out. A family bill paid from the person's own account (a move of kind `family_payment`) is shown apart again, as "Paid for family".
- **The figures add up:** `start_balance + income + moved_in − spending − moved_out − paid_for_family = end_balance`, to the cent.
- **Income and spending match the existing totals:** summed over a currency's accounts they equal the report's and the charts' totals for the same period (the charts, as before, end today: an entry dated in the future reaches them on its day). A balance correction therefore counts as income or spending, as it does today.
- **Currencies are never added up or converted.**
- **Privacy.** Personal accounts only, and only for their owner. In the family book there is no account figure of any kind: not on charts, reports, the PDF or insights, and no personal account name, id or balance may reach a family answer or a family AI prompt. The family wallet has no analysis.
- **One account says nothing new.** By-account lists, the filter, the report section and the insight data appear only when the currency has at least two accounts to compare. An account's own page always has its analysis.
- **Archived accounts** keep counting, as in the totals. Their names are shown as they are.
- **Balances below zero** are allowed and shown in the error colour.

## Server

### Figures per account (`sql/accounts.py`)

One grouped query per call, for a book and an inclusive naive date-time window (`tz_utils.day_bounds`), giving for every account of the book: `start_balance`, `income`, `spending`, `moved_in`, `moved_out`, `paid_for_family`, `end_balance`, `income_count`, `spending_count`. Sums stay `Decimal` until the edge.

- `start_balance` = opening balance + every entry dated before the window.
- `end_balance` = opening balance + every entry dated up to the end of the window (a future-dated entry inside the window counts).

### `GET /api/accounts/{account_id}/analysis?start_date&end_date`

- Calendar dates, both inclusive. Both missing: the current month in the person's zone (`user_zones.user_zone`). Only one given, end before start, or more than 366 days: 422 `account_period_invalid`.
- The caller's own personal account, archived or not. Anything else, the family wallet included: 404 `account_not_found`.
- Not gated by plan, like balances and history.

```json
{
  "account_id": "…", "currency": "mmk", "start_date": "2026-12-01", "end_date": "2026-12-31",
  "start_balance": 0.0, "income": 0.0, "spending": 0.0, "moved_in": 0.0, "moved_out": 0.0,
  "paid_for_family": 0.0, "end_balance": 0.0, "income_count": 0, "spending_count": 0,
  "spending_by_category": [], "income_by_category": [],
  "balance_points": [{"date": "2026-12-01", "balance": 0.0}]
}
```

- `*_by_category`: at most 5, largest first, in the report's `CategoryBreakdown` shape. `percentage` is of that account's income or spending in the window.
- `balance_points`: the balance at the end of the day. A window of up to 31 days has one point per day; a longer one has one per calendar month, dated its last day (or the window's end). Points stop at the later of today and the last entry in the window, never after `end_date`. When that point falls inside a month, the last point is dated that day. A window wholly in the future with no entries has none.

### Reports

`FinancialReport` and `CurrencyReport` gain `by_account: List[AccountBreakdown] = []`, each `{account_id, name, kind, archived, income, spending, moved_in, moved_out, paid_for_family, end_balance, income_count, spending_count}`.

- Accounts in the report's currency with any movement in the period or an end balance other than zero, in the person's own order.
- Always `[]` for a family book. Also filled in on the "no income or spending" path, where there may still be moves.

### PDF

A "By Account" table after the expense breakdown, when `by_account` has at least two rows: Account, Money in, Spent, Moved in, Moved out, End balance.

- Moved out includes what was paid for the family. A line under the table says so when there was any, and says that moving money is not income or spending when there were moves.
- The PDF's font has no Myanmar letters. A name it cannot show is printed as its kind ("Cash", "Mobile wallet", "Bank account", "Other account"), numbered when that is needed to tell two apart.
- A 40-character name wraps inside its cell.

### Insights

- One helper builds the section for the weekly, monthly and custom context: per currency with at least two accounts to compare, one line per account with its end balance, income, spending with its share of the currency's spending, and moves and family bills when there are any. Amounts through `currency_list.format_amount`. At most 8 accounts per currency, those with the most spending first, then the largest balance; the rest are counted in one line.
- Account names are the person's own text: they go through the same cleaning as the custom instruction, so a name cannot start a section or give an order.
- The system prompts gain one optional section, "By account", used only when the data has the ACCOUNTS section: which accounts the spending came from and where the money was at the end of the period. Moves are not income or spending. A custom insight uses the figures only where they help answer what was asked.
- Custom insights store the figures they were written from: each currency item gains `accounts`, a list in the same shape (`[]` for a family book; no key when the figures could not be read). An unchanged report is reused; its accounts are compared only when both sides have the key. Reports stored before this have no such key and still open, translate and retry.
- A failure to read the account figures never stops an insight: it is logged and the section is left out.
- Chat is unchanged.

## App

- **Accounts screen.** A share bar and percentage on each account with a balance above zero, when at least two accounts in its currency have one. The base is the currency's balances above zero, archived ones included. Under 1% reads "<1%". An account at or below zero has no bar.
- **Account page.** Above the entries: Month / Year buttons, arrows to the period before and after (not past the current one), the figures (money in, spent, moved in, moved out, paid for family; the last three only when not zero), start and end balance, a line chart of the balance, and "Most spent on". The entries list works as before, and a failed analysis has its own "Try again" and never hides the list. A slow older answer never replaces a newer one.
- **Money in / Money out.** An account button beside the currency one, "All accounts" by default. Choosing one narrows every figure and chart on the page without a new download. Changing the currency goes back to "All accounts". With "All accounts", a card lists the accounts by amount with their share; tapping one chooses it. Titles: "Paid from" and "Received into". An entry whose account is not in the person's list counts under "Other". None of it in the family book.
- **Reports.** A "By account" card on the single-currency and the all-currencies report when `by_account` has at least two rows.
- **Both languages**, 320–400 dp wide, text size 1.0–2.0, light and dark, amounts through `formatMoney`, a spoken label where a bar or chart carries meaning.
- An older server without the new fields: the report card is simply absent.

## Not built

- Accounts in chat answers, budgets or goals per account, comparing two periods of one account, any database change.

## Known limits, told to the owner

- Entries from before accounts existed are all on "Cash", so older months look cash-heavy.
- The analysis is as good as the account people pick; the app fills in the last one used.

## Release

Server and web app by the usual push, no migration. Phones with the next app release; older apps ignore the new fields.
