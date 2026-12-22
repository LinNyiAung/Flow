# Owner Answers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the owner's answers of 2026-12-22 to the ten questions left by the small-leftovers work.

**Architecture:** Four independent changes on one branch: the kyat sign and display rounding, a daily clean-up of old records, three fixes to family repeats, and a date limit on voice moves. Server changes only add response fields, so released apps keep working.

**Tech Stack:** FastAPI, SQLAlchemy Core, Postgres, Alembic (`backend/`); Flutter, English and Myanmar (`frontend/`); static landing page (`landing/`); Python e2e suites (`e2e/`).

**Spec:** the table below. It is the owner's answers, so it is the authority.

| # | Decision |
|---|---|
| 1 | The kyat sign is "Ks" everywhere. The app keeps the sign in front: "Ks10,000". The admin panel already says "10,000 Ks" and doesn't change. |
| 2 | The server shows an exact half rounded up, as the app does. Display only. |
| 3 | Budgets in a switched-off currency keep renewing. No work. |
| 4 | Notifications are deleted after 6 months, failed admin sign-in rows after 1 year. |
| 5 | A repeat whose paying account is archived says so, and says the family wallet pays now. |
| 6 | The payer can change such a repeat's currency in one save. |
| 7 | Every family member sees "Paid by (name)" on a repeat. The account itself stays private to the payer. |
| 8 | A voice move can't be dated after today, like Move money. |
| 9 | "Clear all filters" stays in the filter row. No work. |

## Global Constraints

- No stored amount changes. `currency_list.round_amount` (stored budget amounts) is not touched.
- Who may change or stop a repeat, and when a copy is paid from a member's account, do not change (`moves.repeat_payer`, `repeat_routes._account_fields`, `_can_change`, `_can_stop`).
- Other members never receive the payer's account id, name or balance.
- Exactly one new Alembic migration, on `c8d2e5f1a7b3`; it leaves one head.
- Every new visible text exists in English and Myanmar. List new Myanmar texts in the task report for the owner's check.
- Existing assertions change only where the sign "K" becomes "Ks". Never weaken one.
- Never open `.env` files. Local stub only: no real AI, email, push or Telegram.

## Review Focus

- A notice that stops a message being sent twice is deleted, and the message goes out again. Expected: it never does. (Task 2)
- An admin already changed the kyat sign by hand. Expected: the migration leaves their sign alone. (Task 1)
- The paying account was archived and the payer changes only the amount. Expected: nothing about the payment is sent or changed. (Task 3)
- A repeat paid from an own account changes to a currency the payer has no account in. Expected: the wallet is selected, visibly, and one save works. (Task 3)
- A person says "move 50,000 tomorrow". Expected: the card shows today before saving. (Task 4)

---

### Task 1: The kyat sign is "Ks", and halves round up when shown

**Files:**
- Create: one migration in `backend/alembic/versions/` (revises `c8d2e5f1a7b3`)
- Modify: `backend/currency_list.py` (`BUILT_IN`, `format_amount`, docstrings), hand-written kyat amounts in `backend/persona_try.py` and `backend/ai_chatbot.py`
- Modify: `frontend/lib/models/user.dart` (`Currency.mmk`), `frontend/lib/screens/**/subscription_screen.dart` (`formatPlanPrice`), the example amounts in `ai_chat_screen.dart`, comments that quote "K15,000"
- Modify: `landing/main.js` (`formatPrice`) and any hand-written kyat amount in `landing/index.html`
- Test: `e2e/test_currencies.py`, plus every suite and widget test that asserts a kyat text

**Interfaces:**
- Produces: `currency_list.format_amount(1000, "mmk") == "Ks1,000"`; `formatPlanPrice(15000) == 'Ks15,000'`.

- [ ] **Step 1: Write the failing tests** in `test_currencies.py`: `format_amount(1000, "mmk") == "Ks1,000"`; `(-1000, "mmk")` is `"-Ks1,000"`; `(1000.5, "mmk")` is `"Ks1,001"`; `(1001.5, "mmk")` is `"Ks1,002"`; `(0.4, "mmk")` is `"Ks0"` and `(-0.4, "mmk")` is `"Ks0"`; `(12.5, "usd")` is `"$12.50"`. Migration: from the previous head with symbol `K`, upgrade gives `Ks`; with symbol `MMK` it stays `MMK`; downgrade turns `Ks` back into `K`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** The migration updates `currencies.symbol` to `Ks` only where `code = 'mmk' AND symbol = 'K'`. `format_amount` rounds with `decimal` (`Decimal(str(abs(amount)))`, `ROUND_HALF_UP`) and keeps its sign rule. The aliases already contain "k" and "ks": leave them, so typed or spoken "K" still means kyat.
- [ ] **Step 4: Update the expected texts** in the other suites and widget tests from "K…" to "Ks…". Check that fixed-width layouts still fit the longer sign at 360 dp (analytics tiles, plan prices).
- [ ] **Step 5: Verify:** test_currencies, test_ai_correctness, test_ko_toe_pwar, test_family, test_accounts, test_budget_figures, test_ai_providers, test_plans; `flutter analyze` (166 is the baseline); full `flutter test`. Commit.

### Task 2: Old notifications and failed sign-ins are deleted

**Files:**
- Modify: `backend/tidy.py` (the daily `tidy_records` job, 03:25), `backend/sql/notifications.py`
- Test: `e2e/test_admin_ops.py`, next to the existing tidy checks

**Interfaces:**
- Produces: `KEEP_NOTIFICATIONS = timedelta(days=183)`, `KEEP_FAILED_SIGN_INS = timedelta(days=365)` in `tidy.py`; `async def prune(before: datetime) -> int` in `sql/notifications.py`.

- [ ] **Step 1: List every read that uses a stored notice to decide whether to send** (`sql.notifications.exists`, `approaching_reminder_exists`, and any other), with how far back each looks. Put the list in the report.
- [ ] **Step 2: Write the failing tests.** Notifications 184 days old are deleted, read or not, and ones 182 days old stay. A notice of each type whose check has no time limit, or one longer than 183 days, stays while the thing it is about still exists; after the tidy, the job that sends it does not send again. `admin_login_failed` rows 366 days old are deleted and 364 days old stay; every other action in `admin_action_logs` stays at any age. A second run deletes 0.
- [ ] **Step 3: Run them and see them fail.**
- [ ] **Step 4: Implement.** Keep the protected types in one named constant beside `prune`, with a comment saying why. Update the module docstring of `tidy.py`, which today says nothing about a person is touched, and the job's description on the admin Jobs page if it lists what the job deletes.
- [ ] **Step 5: Verify:** test_admin_ops, test_jobs, test_jobs2, test_calendar_dates, test_goal_history. Commit.

### Task 3: Family repeats say who pays, and from what

**Files:**
- Modify: `backend/repeat_models.py`, `backend/repeat_routes.py` (`_response`)
- Modify: the `Repeat` model, `frontend/lib/screens/repeats/repeat_screen.dart`, `frontend/lib/services/localization_service.dart`
- Test: `e2e/test_repeats.py` (family section), `frontend/test/repeats_screen_test.dart`

**Interfaces:**
- Produces, on `RepeatResponse`:
  - `paid_by: Optional[AddedBy] = None`: the member whose own account pays the next copies, for every member of the family. None when nobody does right now (`moves.repeat_payer` returns None) and in a personal book.
  - `paid_from_archived: bool = False`: true only for the payer, when `pay_from_account_id` names an account that is archived.

- [ ] **Step 1: Write the failing server tests.** The payer and another member both see `paid_by` with the payer's display name; the other member's body contains neither the account id nor its name. With the account archived: `paid_by` is null for everyone, `paid_from_archived` is true for the payer and false for the other member, and the next copy has no payment (as today). After unarchiving, both are back. A repeat paid from the wallet, and one in a personal book, have null and false.
- [ ] **Step 2: Run them, see them fail, implement, see them pass.** Read `repeat_payer` once per repeat: `_is_payer_blocked` needs the same answer. Keep the list to no more queries per repeat than today, plus at most one for the archived check.
- [ ] **Step 3: Write the failing widget tests, in English and Myanmar.**
  - Another member sees "Paid by Aye Aye" under the "set up by" line; the payer sees no such line for themselves, since the account picker already says it.
  - `paid_from_archived`: the payer sees "{account} is archived, so this is now paid from the Family wallet." next to the account picker, using the account's name from `AccountProvider`, or "The account" when it isn't there. The picker shows the Family wallet as what pays now. Saving only a new amount sends exactly `{'amount': …}`. Picking another own account sends it.
  - Currency: on a repeat paid from the payer's own account the currency row can be tapped. Picking a currency selects their own account in it by the same default rule the personal entry form uses, and the PATCH body is exactly `{'currency': 'mmk', 'account_id': '<that account>'}`. With no own account in it, the Family wallet is selected and the body is `{'currency': 'mmk', 'account_id': 'family_wallet'}`. Going back to the original currency restores the original account and sends nothing.
  - An older server without the new fields: the screen looks as it does today.
- [ ] **Step 4: Run them, see them fail, implement, see them pass.** Reuse the existing "Paid by" text if the entry screens have one.
- [ ] **Step 5: Verify:** test_repeats, test_family, test_accounts; `flutter analyze`; full `flutter test`. Commit.

### Task 4: A voice move can't be dated in the future

**Files:**
- Modify: `frontend/lib/screens/transactions/voice_input_screen.dart` (`_pickMoveDate`, and where extracted items are taken in)
- Test: `frontend/test/voice_accounts_test.dart`

- [ ] **Step 1: Write the failing tests.** The move's date picker has today as its last date. A move extracted with tomorrow's date shows today on its card and is saved with today's date. A move dated yesterday, and an ordinary entry dated tomorrow, are unchanged.
- [ ] **Step 2: Run them, see them fail, implement, see them pass.** "Today" is the same day `move_money_screen.dart:173` uses.
- [ ] **Step 3: Verify:** `flutter analyze`; full `flutter test`. Commit.
