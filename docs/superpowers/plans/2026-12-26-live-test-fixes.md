# Live-test fixes: plan

> **For agentic workers:** one implementer per part (server, app tasks in order), test first, then a whole-branch review.

**Goal:** fix the problems found by using the live app on 2026-12-26 (the owner: "yes, fix them all"). Numbers are the
owner's list. 3 (AI credit) and 5 (prices, contacts) are the owner's own.

## Global constraints
- Texts: every new or changed text in English and Myanmar, in the app's `localization_service.dart` (or the server's
  template table). New Myanmar wording is a draft for a native check: list the keys in the report.
- Installed phone apps can't be updated at the same time: no response field or status an old app relies on goes away.
- No migration. No new dependency. Conventions of the file you are in. No comments that retell history.
- Never read `.env*`. Local throwaway databases and the e2e stub only.
- Each fix has a test that fails without it, except pure colour or wording changes (one test on the shared helper is enough).

## Part S: server (branch live-test-fixes)
- **S1 (7):** when no AI company can answer (credit, rate limit, down), the insights, translation and custom-insight
  routes answer 503 with the "temporarily unavailable" text, never 429. 429 stays for the person's own allowance and
  request throttling only. Chat, receipt, text and voice routes: check they already keep to this.
- **S2 (12):** `currency_list.SIGNUP_CURRENCY = "mmk"`: new accounts start in kyat; existing people keep theirs. The
  fallback for a missing value on `/auth/me` follows it. Leave the column's server default. The admin editor's lock
  follows (mmk locked, usd may be switched off). Suites that rely on a new person being in USD set it themselves,
  through one shared helper or an explicit currency, not by weakening checks.
- **S3 (21):** `/docs`, `/redoc` and `/openapi.json` are 404 unless `API_DOCS=1` is set in the environment (the e2e stub
  sets it; `test_sweep.py` reads the schema). A check that they are 404 without it.
- **S4 (22):** every API answer carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: strict-origin-when-cross-origin` and `Strict-Transport-Security: max-age=31536000`, streamed answers
  included and not buffered (pure ASGI middleware, not BaseHTTPMiddleware). The three sites are served by Caddy from a
  file on the server: `docs/hosting-zcom-move.md` gets the same headers as a snippet imported by each site, plus a short
  "Update 2026-12-26" with the exact steps for the live sslip.io file. No Content-Security-Policy (the web app loads
  CanvasKit and fonts; a wrong one breaks it).
- **S5 (19):** the "budget started" notice reads "Your 'X' monthly budget has started." per period (weekly, monthly,
  yearly, custom: "Your 'X' budget has started."), Myanmar to match.

## Part A: app (branch live-test-fixes-app)
- **A1 (1, 2):** New entry, Edit entry, Repeat, receipt and voice review: Save is locked from the first tap (a flag set
  before the first await, released on every way out: cancelled account choice, error), and nothing on the form can be
  tapped or opened while it saves. The form closes ITS OWN route when the save ends, whatever is on top. Check the other
  save forms (move money, goal, goal funds, budget, edit budget, account sheet, family) and give them the same guard
  where it is missing. Tests: two taps in one frame make one request; a sheet opened during a slow save does not stay
  behind and the form closes.
- **A2 (23):** leaving Edit entry with unsaved changes (back arrow, system back, browser back) asks "Discard changes?"
  (Keep editing / Discard). Nothing changed: no question. New entry the same once an amount, category or note is in.
- **A3 (6):** Manage funds, Add: 25/50/100% are of what the goal still needs, never more than the available money;
  Withdraw unchanged. Amounts are written at the currency's decimals (no "1587000.00" in kyat).
- **A4 (8, 9, 10, 13, 14, 19, 20, 7):** the edit-budget note is removed (spending is kept); budget and goal amount boxes show the
  budget's currency sign, not a dollar icon; the milestone setting reads "Every Ks1,000,000 saved, or 1,000 in other
  currencies"; the language page's restart note goes; Convert with no currency or rate says what is missing, at the
  field; "1 Goal" / "2 Goals"; Myanmar short dates use full month names ("၂၆ ဒီဇင်ဘာ") and the family comparison reads as a
  sentence (new: "နိုဝင်ဘာလမှာ မရှိသေးပါ" style, builder's draft); an insights 429 or a provider message never says the person
  generated too many: it says Ko Toe Pwar can't do it right now.
- **A5 (11):** Home's Recent keeps the server's order (date, newest first) when an entry is added or its date changes.
- **A6 (15, 16):** messages on an error background use the scheme's onError text colour in both themes, through one shared helper
  used by every such snackbar; the Convert hint, the selected Add/Withdraw tab and "Let's go!" reach 4.5:1 in both themes
  (a test computes the ratio for the colour pairs).
- **A7 (17):** no app-bar title is clipped at 320 and 360 dp in Myanmar with the book pill showing (all screens with the pill):
  one or two lines, broken between syllables, or the pill shortens. Widget test over those screens.
- **A8 (18):** every icon-only button has a name for screen readers (tooltip), both languages: menu, notifications (with
  the unread count), back/close, show/hide password, keypad delete, currency convert, avatar, stars, edit/delete on
  budgets and goals. A test walks the main screens and fails on a tappable node without a label.
- **A9 (24, 25):** Move money warns, and lets the person go on, when the amount is more than the account holds ("KBZPay
  holds Ks245,000. Move anyway?"). Rows in an account's history open the entry (the edit page, or the move's page) and the
  history and balances refresh on return; a row the person may not change opens as it does from Transactions.
- **A10 (26, 27):** in chat on the web and desktop, Enter sends and Shift+Enter adds a line; phones unchanged; Enter that
  ends an input-method composition does not send. A receipt or voice reading that failed offers "Try again" with the same
  photo or recording.
- **A11 (4):** the privacy pop-up and the full policy (sections 5 and 6) say that using an AI feature sends the records it needs to
  the AI companies we use (Google, OpenAI, Anthropic), and only then; the "never shared without consent" line goes; the
  date reads Dec 2026. Only claims this change makes true are touched; other doubtful claims are listed in the report.
