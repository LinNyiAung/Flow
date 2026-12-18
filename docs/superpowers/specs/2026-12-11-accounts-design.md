# Accounts with balances — design

> Amended 2026-12-18: admins no longer change a bill an active member paid (only the payer, or an admin once the payer has left); see docs/superpowers/specs/2026-12-18-family-entry-rights-design.md.

Date: 2026-12-11. Status: draft for the owner's approval.

## Why

Most people in Myanmar keep their money in several places at once: cash, one or two mobile wallets (KBZPay, WavePay, AYA Pay, CB Pay and others) and sometimes a bank account. Toe Pwar shows one balance per book and currency: all income minus all spending, worked out from the entries (`utils.get_book_balance`).

That single number drifts away from reality, and nobody can see where the gap is. When people stop trusting the number, they stop recording.

Moving money between places has nowhere to go either. An ATM withdrawal or a wallet top-up has to be recorded as spending ("Cash Withdrawal"), which inflates spending.

Accounts fix both problems:
- people see what is in each place;
- they can bring the app back in line with reality in one step;
- moving money between their own accounts is never income or spending.

## Goals

- A person can add their accounts, each with a name, a type and one currency, plus the balance it holds today.
- They see each account's balance and the total per currency.
- Every entry in a personal book says which account it used. Most people never touch the field, because it is filled in with the account they used last in that book.
- A person can move money between their own accounts. A move is never income or spending.
- When an account's balance in the app is wrong, the person types the real balance. The difference is saved as a correction entry.
- The family book keeps its single family wallet. Members move money between their own accounts and the family wallet, choosing which account.
- A family entry is paid from the family wallet, unless the member recording it chooses one of their own accounts.
- Ko Toe Pwar knows each account's balance and can answer "how much is left in my KBZPay?".

## Non-goals

- **Gold.** Buying gold stays an ordinary spending entry.
- **Linking to banks or wallets.** Myanmar banks and wallets offer no way to connect.
- **Credit cards.**
- **Tracking who owes whom.** Lending and borrowing stay categories.
- **Accounts inside the family book.** The family has exactly one wallet.
- **Moving money straight from one member's account to another member's account.** Money given to the household goes into the family wallet. Money given to a person is recorded as an ordinary entry. *(My call. The owner settled the family model on the family wallet, and person-to-person moves were not part of it.)*
- **Changes to budgets.** They keep counting spending by category as today.

## Anti-goals (failure even if it works)

- **Recording an entry gets slower.** The account must be pre-filled. Choosing it must never be required.
- **A balance silently drifts.** Balances are always worked out from the entries and are never stored.
- **Family members can see each other's accounts.** A personal account's name or balance must never appear in a family book or to another member. The family book shows only the member: "Paid by Ko Aung", "From Ko Aung".

## Decisions made with the owner

1. **Family money model.** The family book keeps one family wallet with no accounts inside it. Moving money to and from the family wallet stays; the member picks which of their own accounts the money comes from or goes to.
2. **Paying a family entry.** A family entry is paid from the family wallet by default. The member recording it may instead choose one of their own accounts. Then their account goes down, the family sees family spending "paid by" that member, and the family wallet is unchanged.
3. **Privacy.** Personal accounts are private by construction (see the anti-goals).
4. **Gold is out.**
5. **Approach.** Option 1 below, with linked entries tied together by a proper "money move" record. The owner asked for the option that is best long term.
6. **Voice and chat record moves.** "Withdrew 100,000 from AYA to cash" and "topped up KPay 20,000" become moves in the review list, not spending. The "Cash Withdrawal" spending category is hidden. Receipt scanning does not produce moves.

### Calls I made that the owner accepted in the play-back

- One currency per account.
- The starting balance is typed when the account is added.
- The account is pre-filled with the one last used in that book.
- **Balances may go below zero.** The entry saves and the balance shows in red. This applies to moves too: today a family-wallet move is refused when the source lacks money (`transfer_insufficient`), and under this design that refusal goes away.
  - The goal rules are unchanged. You still can't set aside more than you have available.
- **A correction is an ordinary entry** in the "Correction / Adjustment" category, so totals stay honest. It counts as spending or income like any other entry.
- **Archiving.** An account no longer used can be archived. It leaves the pickers, and old entries keep it. An account with entries can't be deleted; an account with none can.
- **Repeating entries** remember their account.
- **Voice and receipt capture** use the last account, unless the person names one ("paid with KPay").
- **Goals work as today.** Goal money is set aside from the person's total, not from a particular account, and available = all accounts in that currency − goal money. Family goals stay with the family wallet.

## Approaches considered

1. **Every entry carries its account; balances are worked out from the entries.** *(Chosen.)* This is the app's existing pattern: balances are already live sums over indexed rows (`utils.get_book_balance`), and transfers are already linked pairs of entries (`families/transfers.py`). It cannot drift.
2. **Each account stores its balance and updates it on every write.** Rejected. Every add, edit, delete, undo, repeat and import must adjust the number correctly. This is the drift problem budgets have today and goals had before `goal_entries`.
3. **A separate double-entry ledger.** Rejected. It is the most rigorous, but it rewrites every entry, report, budget, AI read and family figure, for no difference a person would see.

## The design

### Accounts

A new `accounts` table holds one row per account:

| Field | Notes |
|---|---|
| `id` | |
| `book_id` | The personal book it belongs to, or the family book for the family wallet. |
| `kind` | One of `cash`, `mobile_wallet`, `bank`, `other`, plus `family_wallet` for the family book's wallet only. It picks the icon and keeps the wallet special. |
| `name` | "KBZPay", "AYA Bank savings". |
| `currency` | Same values as entries today. |
| `opening_balance` | |
| `position` | The display order. |
| `archived_at` | |
| `created_at` | |

- **Names.** Unique within a book among accounts that aren't archived, ignoring case.
- **Opening balance.**
  - It is a field on the account, not an entry, so it never shows as income.
  - Editing it is allowed. It changes the balance, but no figures.
- **Balance** = opening balance + money in − money out, over every entry whose account is this one. That includes entries in another book, such as a family entry paid from this account.
- **Totals.** A person's total per currency is the sum of their accounts' balances in that currency. Archived accounts still count: their money is still theirs until moved out. *(My call.)*
- **The family wallet.**
  - It is the family book's account(s), one per currency the family uses. The app shows them as the one "Family wallet", with a line per currency, as today.
  - Created on demand. Never archived, renamed or deleted by members.
- **Personal accounts.** Created, renamed, reordered, archived and deleted (only when unused) by their owner.
- **Kind.** It can be changed: it only affects the icon.
- **Currency.** It can't be changed once the account has entries.

### Entries

`transactions` gains `account_id` (required, foreign key to `accounts`, indexed with the date).

- **In a personal book:** one of that person's accounts.
- **In a family book:** always the family wallet in the entry's currency. A family entry never points at a personal account. "Paid from my own account" is built as described under *Paying a family entry from your own account* below.
- **The currency rule:** an entry's currency must equal its account's currency.
- **Editing an entry** may change its account, but only to another allowed account.
- **Repeating entries.** Each one created from a repeating entry inherits its account.

**"Last used" account**
- Applies to personal books only. In a family book, "Family wallet" is always pre-filled, and choosing your own account is a per-entry choice that is never remembered. *(My call, following owner decision 2: the family wallet is the default.)*
- Remembered per person, separately for each currency.
- *My call:* it lives on the server, so it follows the person between devices.
- When the remembered account is archived, or the person has none in that currency, the app suggests their first account in that currency. With no account in that currency at all, the app asks them to add one before saving. It never invents one.

### Moves (transfers)

**The move record.** A new `money_moves` table holds one row per move:

| Field | Notes |
|---|---|
| `id` | |
| `kind` | `own_accounts`, `family_wallet` or `family_payment`. |
| `created_by` | The person who made it. |
| `created_at` | |

Each leg (an entry) points to its move through a foreign key. The existing `transfer_id` column becomes that foreign key, renamed `move_id`.

A move has two legs today: an outflow and an inflow, saved and removed together under both books' money locks. Each leg carries its account. *(Long-term call: a move record that any number of entries can belong to leaves room for later multi-part movements, such as a currency exchange with a fee, one bill paid from two accounts, or a loan repayment split into capital and interest, without restructuring. None of those are built now.)*

- **Between your own accounts:** both legs are in your personal book.
  - Same currency only. *My call:* exchanging currency is out of scope; record it as two entries.
- **Your account ↔ family wallet:** one leg in each book, as today, now naming your account.
- **Never income or spending.**
  - Reports, budgets, analytics and Ko Toe Pwar already leave rows with a `transfer_id` out.
  - The built-in "Transfer" category stays. It gains a sub for moves between your own accounts, beside "Family wallet".
- **Undo:**
  - Works as today: by the person who made it, both legs or neither.
  - The `transfer_insufficient` refusal is removed from creating and undoing moves, because balances may go below zero.
  - The `transfer_gone` and `not_allowed` rules stay.
- **Archived accounts:** a move can take money out of an archived account (to empty it), but not into one.

### Paying a family entry from your own account

*(My call after the builder check: how decision 2 is built.)*

When a member records a family entry and chooses one of their own accounts, the server saves two things together, in one database transaction under both books' money locks:
1. **A move** of the same amount, currency and date from that account into the family wallet (the existing linked pair). Its note is the entry's description.
2. **The family entry itself**, on the family wallet, linked to that move by `paid_by_move_id`. The move's `kind` is `family_payment`. Only the two legs carry `move_id`, so "a row with `move_id` is never income or spending" stays true and the entry still counts as family spending. *(Planning amendment.)*

**What each person sees**
- **The family wallet** gains money and spends it straight away, so its balance is unchanged, as the owner decided.
- **The member's account** goes down by the amount. The move shows in their own account history ("To family: Electricity"), even after they leave the family.
- **The family list** shows the entry as "Paid by Ko Aung". The move's family leg is hidden from family lists and totals, because it is part of the payment.

**Why it is built this way.** A family entry never refers to a personal account. That removes every question about what happens to a personal account's money when the member leaves, the member is deleted, or the family is deleted: those cases already have rules for moves.
- **Family deleted:** the person's move leg stays in their history. The money left with the family, as for any move today (R13).
- **Member deleted:** the family keeps the entry and its leg into the wallet.

**Changes afterwards**
- **The member who paid edits the amount, date or currency:** the move is updated to match, in the same transaction. Switching to "Family wallet" removes the move, and choosing a different account moves it.
- **An admin edits or deletes the entry** (admins may change any family entry today): only the family side changes. The member's move is theirs and stays. If an admin deletes the entry, the moved money stays in the family wallet. The admin's screen shows "Paid by Ko Aung" and never the account.
- **The paying member deletes the entry:** the move goes with it.

**Repeating family entries:**
- A repeating family entry paid from the member's own account creates the move with each repeat.
- When the member leaves the family, or is removed, their repeating family entries switch to the family wallet. *(My call: the family's bills continue; the former member is never charged.)*
- **How the switch works** *(planning amendment)*: nothing is rewritten when someone leaves. Each repeat decides at creation time: it is paid from the member's account only while all of these hold:
  - the member who set it up (the move's `created_by`) is still an active member;
  - that account is not archived;
  - the account's currency matches the entry's.

  Otherwise the repeat comes from the family wallet alone.

### Account history

Tapping an account opens its history: every entry and move on that account, newest first, with a running balance. *(My call: needed for the trust goal, so a person can always see why a balance is what it is.)*

### Corrections

"Set real balance" on an account takes the real figure. If it differs from the app's balance, it saves one entry:
- in the account's book, on that account, dated now;
- an outflow under Other & Adjustments → Correction / Adjustment when the app shows too much;
- an inflow under a new protected inflow sub, Other Income → Correction / Adjustment, when it shows too little;
- with the description "Balance correction".

The family wallet can be corrected by any member who can write to the family book.

### Goals

Unchanged in behaviour.
- **Available to spend** = the total of the book's accounts in that currency − money set aside for goals. That is today's figure for a book, now that a personal book's balance is the sum of its accounts.
- **The family wallet** is the family book's balance, as today.
- **A family entry paid from a personal account** lowers that person's total, and so their available figure. The family wallet is unchanged.

### What existing data becomes

There are no real users, but the owner's test data and the migration must be exact.

- Every personal book gets one **"Cash"** account (kind `cash`) per currency its entries use, plus one in the person's default currency, with an opening balance of 0.
- Every family book gets a family-wallet account per currency its entries use.
- Every existing entry gets the matching account for its book and currency.
- Existing family-wallet transfers keep their legs: the personal leg gets the person's Cash account in that currency, the family leg the family wallet.
  - Each transfer gets a `money_moves` row of kind `family_wallet`. Its id is the old `transfer_id`.
  - `created_by` is the person whose personal leg it is.
- **Result:** every book's balance per currency is unchanged by the migration.
- The migration has a downgrade that drops the column and the table.

### The app

**Accounts screen**
- Reached from the Home balance.
- Lists accounts with their balances and the total per currency.
- Actions: add, edit, reorder, archive and "Set real balance". Archived accounts sit in a collapsed section.

**Add and edit entry**
- A "Paid from" (spending) or "Received into" (income) field, pre-filled as above.
- In a family book the choices are "Family wallet" plus the member's own accounts.

**Move money**
- One screen for both kinds of move.
- Choose a from-account, a to-account (your accounts, plus the family wallet when you're in a family), an amount, a date and an optional note.

**Elsewhere**
- **Entry lists:** show the account on each entry. In a family book, show the member, never the account.
- **Home:** the balance is the person's total available, as today. Tapping it opens Accounts.
- **Voice and receipt review lists:** show the account, so it can be changed before saving.
- **Language:** English and Myanmar, with the Myanmar strings drafted for native review as usual.

### Ko Toe Pwar

- The chat context gets the person's accounts and balances. The family wallet appears in family chats; personal accounts never do.
- Voice and receipt extraction can name an account. It is matched against the person's account names, ignoring case. When there's no match, the last used account is used.
- **Ko Toe Pwar's chat is read-only today:** it can't record any entry, so it can't record moves either. Decision 6 is therefore built for voice and typed-text capture (the same extraction). Chat answers balance questions only. *(Planning amendment, to be confirmed with the owner.)*
- **Capture in a family book never produces moves**, and never sees personal account names.
- **Voice and typed capture recognise moves** (owner decision 6). "Withdrew 100,000 from AYA to cash" and "topped up KPay 20,000" come back as a move, with from-account, to-account, amount and date, and show as a move in the review list. Saving it creates a normal move.
  - When an account can't be matched, the person picks it in the review list.
  - Receipt scanning does not produce moves.
- **"Cash Withdrawal" is hidden** in the categories, so it is no longer offered as spending.

### Old app versions

None to support: the owner's phone is updated together with the server, as in earlier schema projects.
- The app always sends an account and ships with the server.
- *(Planning amendment)* For API clients and tests, the server fills a missing personal `account_id` itself:
  1. the last used account in that currency;
  2. else the first account in that currency;
  3. else a new "Cash" account in that currency, created the same way the migration does.

  A missing family `account_id` means the family wallet.
- `/api/transfers` is replaced by `/api/moves`.

## Left to the builder

- Screen layouts in the app's existing style.
- Icons per account kind.
- The exact API shapes and error codes, following the existing `{"detail": {"code", "message"}}` pattern.
- How "last used" is stored.
- Indexes.
- How the migration is split.
- Test structure.
