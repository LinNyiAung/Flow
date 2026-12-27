# Everyday features: search, reminder, welcome guide, Excel, split, payment screenshots, several at once

Asked for by the owner on 2026-12-27. The owner opted out of design questions ("choose what is proper and best for long
term"); the decisions below are marked **Ruling** and are reported to the owner.

## Rules for all seven

- An older app must keep working with the new server, and the new app with the old server: new request fields are
  optional, a missing response field means "the old behaviour". Phones update later than the server.
- No feature changes a figure: balance, budgets, analytics and reports come out the same as if the entries had been typed
  one at a time.
- Money is written in one all-or-nothing transaction, under the book's money lock, with `Idempotency-Key` (save_once) on
  every new write that creates something.
- A family book never shows the personal account a member paid from, or its name, to anybody else.
- A read-only family book refuses every write (`require_writable`), and its screens hide the buttons.
- Every new text exists in English and Myanmar. Myanmar texts are listed in the report for a native check.
- Screens fit 320 wide, Myanmar, and text x2. Everything that can be tapped has a screen reader name.
- Tests come first and use no real AI, push, email or Telegram.

## 1. Search in entries

`GET /api/transactions?search=<text>`: optional, trimmed, at most 100 characters (422 above); blank = no search. It adds
to the other filters and to paging. An entry matches when any of these is true, ignoring case:

- the text is in its description, its category or its main category (English or Myanmar name);
- in a personal book, the text is in the name of its account;
- the text is an amount (after taking away spaces, thousands commas and a currency sign or code; Myanmar digits count as
  digits) and equals the entry's amount.

`%`, `_` and `\` are ordinary characters. **Ruling:** the whole text is looked for as one phrase, not word by word.

App: a search field above the filters on the entries list. It searches 400 ms after the last key, a late answer to an older
text is dropped, a cross clears it, and it works together with the filters. With no match it says so and offers to clear
the search.

## 2. Daily reminder

Stored on the person: `daily_reminder_time` ("HH:MM" on their own clock, or null = off). **Ruling:** off until the person
turns it on (Settings > Notifications, or the welcome guide); 20:00 is suggested. No unasked-for notices.

- `GET /api/notifications/preferences` also returns `daily_reminder_time`; `PUT` takes it (absent = unchanged, null = off,
  a bad time = 422).
- Server job on the existing 15-minute tick, once per local day at most, from the person's time on: a notice "Did you spend
  anything today?" in their language that opens the new entry screen. It is not sent when the person added any entry to any
  book today (their day, by when it was added), nor to a suspended or deleted person.
- Turning it on, or moving it to a time that has already passed today, starts tomorrow.
- It goes through the existing notification service (the bell and phone push). It is not in the admin's reminder times.

## 3. Welcome guide

`GET /api/auth/me` returns `welcome_done` (bool). New people start with false; the migration marks everybody who exists as
done; the app treats a missing field as done. `POST /api/auth/welcome-done` marks it (safe to repeat).

App: after signing in, a person with `welcome_done == false` sees the guide once, full screen: (1) hello and what the app
does, one short page; (2) their main currency; (3) their accounts: how much is in cash, in the bank, in KBZPay or WavePay
now, each optional; (4) the daily reminder, off or a time; (5) ready: add the first entry, or go to Home. Skip is on every
page and also marks it done. Going back never adds an account twice. What a page needs is saved when it is left, with the
existing calls (currency, accounts, preferences). A failed save says so and can be tried again; it never traps the person in
the guide. **Ruling:** it can be opened again from Settings ("Welcome guide"), where it skips the accounts page if the
person already has accounts. The mascot (Ko Toe Pwar) may appear here (never on sign-in or register).

## 4. Excel export

`GET /api/reports/export.xlsx?start_date=&end_date=&currency=` in the request's book. One sheet, one row per entry, oldest
first: Date, Type (Inflow, Outflow, Move), Main category, Category, Description, Amount (a real number), Currency, then
Account in a personal book, or Added by and For in a family book. Header row bold and frozen, with filters; real dates;
column titles in the person's language. A text cell is always text, never a formula, whatever it starts with. At most
10,000 rows; more is refused with a clear message to choose a shorter period, never cut silently. The family payment legs
are left out as in the list. **Ruling:** the same plan rule and permission as the PDF report. Library: openpyxl, in
write-only mode, off the event loop.

App: "Excel" next to the PDF button on the reports screen, for the period and currency chosen there; it saves or shares the
file the way the PDF does (web download, phone share).

## 5. Split one entry

**Ruling:** a split makes ordinary separate entries (2 to 10 parts) that share the date, account, currency, type and "for
whom"; each part has its own amount, category and note. There is no link between them afterwards, so every figure, filter and
budget works as today. The parts must add up to the total exactly.

- New entry: the app sends the parts through the existing `POST /api/transactions/batch-create`.
- Existing entry: `POST /api/transactions/{id}/split` with `{"parts": [{"amount", "category_id", "description"}]}` in one
  transaction: the entry itself becomes the first part (it keeps its id, and its repeat if it has one), the others are added
  (without a repeat, with the entry's `created_by`, account, date and for whom). Refused, with a code and a clear message:
  parts that don't add up (422 `split_total`), fewer than 2 or more than 10, a leg of a move or a bill paid from a member's
  own account (422 `split_not_possible`), an entry the person may not change (as for edit), an entry changed meanwhile (the
  same guard as edit has).
- App: "Split" on the new entry form and on the edit form. A part list with the amount left over shown live; the last part
  can take what is left with one tap; Save is off until nothing is left over. Hidden where the server would refuse it, and
  while Repeat is on in a new entry.

## 6. KPay and WavePay screenshots

The photo route (`transaction_image`) also reads a payment app's screenshot of a finished transfer or payment (KBZPay,
WavePay, AYA Pay, CB Pay, UAB Pay, bank apps, in English or Myanmar). Changes to the prompt and what is done with the answer:

- Money sent or paid is "outflow", money received is "inflow". The amount is what left or reached the account: the total
  with the fee when the screen shows one, never the balance.
- The date is the transaction's. The description is the other person's or shop's name and the note, never a phone number,
  account number or transaction id.
- The account is the one matching the app the screenshot is from, if the person has one in that currency.
- A failed, pending, cancelled or requested payment, a balance screen or a history list gives amount 0, with the reason said.
- A receipt still gives what it gave before.

The app's texts for the photo screen say "receipt or payment screenshot". **Ruling:** no new plan rule; it is one use, as a
receipt. Only the stub is used in tests: how well the real AI reads such screenshots is checked when there is AI credit.

## 7. Several entries at once

*Replaced on 2026-12-28: this separate page is gone; several entries are now added on the manual, voice and photo screens.*

A screen "Add several entries", opened from where voice and photo are offered. On top, shared by all: spent or received, the
date, the currency, the account (personal book). Below, one row per entry: amount, category, note. A new empty row is there as
soon as the last one is used; rows can be removed; the number of entries and the total are shown. Save sends the used rows
through `POST /api/transactions/batch-create` (at most 50) with one save key. A row with something missing is pointed out and
nothing is saved until it is right; an empty row is ignored. Leaving with something typed asks first. No AI, every plan.
