# Analysis per account — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development.

**Goal:** show income, spending, moves and balances per account in the app, the reports and Ko Toe Pwar's insights.

**Spec:** [../specs/2026-12-24-account-analysis-design.md](../specs/2026-12-24-account-analysis-design.md). It is the authority; read it whole before any task.

**Tech stack:** FastAPI, SQLAlchemy Core, Postgres, reportlab; Flutter, provider, fl_chart.

## Global constraints

- No migration, no new package, no change to `.env` files; never read or print them.
- Tests: throwaway local database and stub server only, `E2E_FAKE_AI=1`, no real AI, email or push.
- No personal account name, id or balance in a family answer or prompt.
- Every new test is seen failing first. Commit only the files of the task. Never stage `.claude/`, `.superpowers/`, `progress.md`, `docs/category-list-proposal.md`, generated plugin files or e2e output.
- Commit messages end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review focus

1. A move or a family bill counted as spending, or twice.
2. A personal account's name reaching a family report, PDF or prompt.
3. Window edges: an entry at 23:59 on the last day, one at 00:00 on the first, a future-dated entry, the person's zone against UTC.
4. An account name with Myanmar letters, markup (`<b>`, `&`) or a newline, in the PDF and in the prompt.
5. A stored custom insight or an older server without the new fields.

## Tracks

Tasks 1–2 (server) and 3–4 (app) touch different folders and only share the shapes in the spec, so the tracks run at the same time, each in its own worktree and branch. Within a track the tasks run in order, each reviewed before the next.

### Task 1: figures, the analysis route, reports and PDF (server)

**Files:** `backend/sql/accounts.py`, `backend/sql/transactions.py` (an `account_id` filter on `category_totals`), `backend/accounts/service.py`, `backend/accounts/errors.py`, `backend/account_routes.py`, `backend/report_models.py`, `backend/report_routes.py`, `backend/pdf_generator.py`; test: new `e2e/test_account_analysis.py`, added to `SUITES` and `PRINT_ONLY` in `e2e/run_backend_suite.py`.

**Produces:** `sql.accounts.period_figures(book_id, start, end) -> Dict[str, Dict[str, Any]]` keyed by account id, with the names in the spec; `AccountBreakdown` in `report_models.py`.

- [ ] Tests first: the sum identity over a mix of income, spending, own-account moves, family-wallet moves, a family bill from an own account and a correction; totals over accounts equal the report's; window edges; default month in a zone far from UTC; 404 for another person's account and for the family wallet; 422 cases; archived account; daily and monthly points, points stopping at today, a future-dated entry; family report has `[]` and no personal name anywhere in the JSON or the PDF; PDF with two accounts, one account, a Myanmar name, a 40-character name and a name with markup.
- [ ] Implement, run the new file plus `test_accounts`, `test_api`, `test_family`, `test_currencies`, `test_calendar_dates`.
- [ ] Commit.

### Task 2: insights (server)

**Files:** `backend/insights_service.py`, `backend/custom_insights_service.py`; tests in `e2e/test_account_analysis.py`.

**Consumes:** `sql.accounts.period_figures`.

- [ ] Tests first, on the prompt the fake AI receives: weekly, monthly and custom contexts carry the section with exact amounts and shares; week-to-date and month-to-date use their own window; absent with one account, in a family book, and when reading the figures fails (the insight is still made); 9 accounts give 8 lines and the count; a name with a newline and `<<<`/`===` stays on its line; a stored custom report without `accounts` still opens and builds its context.
- [ ] Implement, run the new file plus `test_ai_correctness`, `test_ko_toe_pwar`, `test_plans`, `test_jobs`, `test_jobs2`.
- [ ] Commit.

### Task 3: Accounts screen and account page (app)

**Files:** `frontend/lib/models/account.dart`, `frontend/lib/services/api_service.dart`, `frontend/lib/services/localization_service.dart`, `frontend/lib/screens/accounts/accounts_screen.dart`, `account_history_screen.dart`, new `frontend/lib/screens/accounts/account_analysis_card.dart`; tests: new `frontend/test/account_shares_test.dart`, `frontend/test/account_analysis_card_test.dart`.

**Produces:** a pure function giving the shares per account, reused by Task 4 for its lists.

- [ ] Tests first: shares (two currencies, negative, zero, archived, one account, under 1%); the card's figures, hidden zero rows, period arrows and their stop at the current period, year view, an empty period, failure and "Try again" with the entries still there, a slow older answer; both languages at 320 dp with text x2.0.
- [ ] Implement, commit.

### Task 4: charts and reports (app)

**Files:** `frontend/lib/screens/charts/inflow_analytics_screen.dart`, `outflow_analytics_screen.dart`, new `frontend/lib/widgets/account_filter.dart` and `frontend/lib/widgets/by_account_card.dart`, `frontend/lib/models/report.dart`, `frontend/lib/screens/report/reports_screen.dart`, `localization_service.dart`; tests: new `frontend/test/chart_account_filter_test.dart`, `frontend/test/report_by_account_test.dart`.

- [ ] Tests first: the filter narrows total, count, average, categories and bars with no new download; the list adds up to the total; tapping a row chooses the account; a currency change resets it; "Other"; nothing with one account or in the family book; the report card on both report kinds, absent with one row or without the field; both languages at 320 dp with text x2.0.
- [ ] Implement, commit.

### Finish

Merge the app track into `account-analysis`; whole-branch review; the full e2e suite in three parts and the full `flutter test` at the same time; pictures of each screen for the owner; then ask the owner before merging into main.
