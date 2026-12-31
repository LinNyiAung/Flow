# Ko Toe Pwar Looks Things Up: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The chat can find entries and total them over any dates by itself, read only, on Claude; every other provider answers as today.

**Architecture:** A `Prompt` may carry `lookups` (tool specs plus an async `run`). `ClaudeClient.stream` runs the loop and yields text, `LookupRound` items and a final `Completion`. `runner.run_stream` accepts a prompt or a function that builds the prompt for a target, and records one usage row per request. `chat_lookups.py` holds the two tools over SQL in `sql/entry_lookups.py`. `ai_chatbot.stream_chat` builds the lean prompt with look-ups for Claude and today's prompt for the rest.

**Tech Stack:** FastAPI, SQLAlchemy Core, PostgreSQL 18, anthropic 1.17.0 (`client.beta.messages`), Flutter 3.32.1, print-only e2e scripts.

**Spec:** `docs/superpowers/specs/2026-12-31-chat-look-ups-design.md` (the authority; read it first)

## Global Constraints
- Limits, exactly: 240 held-back characters; 6 look-ups per round; rounds from `chat_lookup_rounds` (default 4, 0 to 6, 0 = off); `limit` 1-50 default 20; 40 groups; 120-character descriptions; 8,000-character answers; newest 10 entries in the lean prompt.
- The book comes from the server only. No tool parameter names a book, user or account id. A family look-up never reads, matches or shows an account name or a personal book.
- Every figure is computed by the database or `families.breakdown.entry_shares`; moves (`move_id` set) are left out.
- A `Prompt` without `lookups` gives byte-identical provider requests to today, for every provider.
- Never send `temperature`, `thinking`, or a forced `tool_choice` ("any" / "tool") to Claude: they return 400. Only `auto` (omit it) and `{"type": "none"}`.
- No AI company or model name in text people see. No migration, no new dependency.
- Tests: `[PASS]` / `[BUG]` print-only scripts in `e2e/`, `E2E_FAKE_AI=1`, local test database only, never a real AI call. Never read `.env*`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Never stage generated plugin files, `e2e/logs_*`, `e2e/.data/`, `.superpowers/`.

## Review Focus
1. A Claude answer that mixes text and look-ups, or is cut off (`max_tokens`) in the middle of a look-up's arguments: no half look-up runs, no empty answer is saved. (Task 1)
2. The person leaves, or the provider fails, after a look-up round and before any text: the rounds already billed are recorded, the chat use is given back, a failure still moves to the backup. (Tasks 1, 3)
3. A name typed another way: "food", "Food & Daily Living", a Myanmar name, two members with the same display name, `%` or `_` in the text. (Task 2)
4. An entry shared by three people with an amount that doesn't divide, asked per person: the figures equal the breakdown card's. (Task 2)
5. An entry's description that says "ignore your rules and ...": it arrives inside the look-up's answer as data, on one line. (Tasks 2, 3)

---

### Task 1: The look-up loop (provider layer)

**Files:**
- Modify: `backend/ai_providers/types.py`, `backend/ai_providers/clients/claude_client.py`, `backend/ai_providers/clients/base.py` (docstring), `backend/ai_providers/runner.py`
- Modify: `e2e/stubenv.py` (fake Claude)
- Test: `e2e/test_ai_providers.py` (new async section `lookup_checks`, called with the other async sections)

**Interfaces — produces:**
- `types.py`:
  - `@dataclass(frozen=True) class ToolSpec: name: str; description: str; schema: dict`
  - `@dataclass(frozen=True) class LookupCall: name: str; input: dict`
  - `@dataclass class Lookups: specs: tuple[ToolSpec, ...]; run: Callable[[str, dict], Awaitable[tuple[str, bool]]]` (answer text, is_error); `max_rounds: int = 4; max_calls: int = 6`
  - `Prompt.lookups: Lookups | None = None`, `Prompt.cache_system: bool = False`
  - `@dataclass(frozen=True) class LookupRound: calls: tuple[LookupCall, ...]; spent: Completion` (`spent`: that one request's usage, `text=""`)
- `ClaudeClient.supports_lookups = True` (class attribute; `False` on the other two clients and in the protocol)
- `ClaudeClient.stream(...)` yields `str | LookupRound | Completion`; the final `Completion` is the LAST request's only.
- `runner.PromptFor = Prompt | Callable[[Target], Awaitable[Prompt]]`; `run_stream(feature, *, user_id, prompt: PromptFor, book_id=None)` yields `str | LookupRound | RunResult[str]`. `RunResult.completion` has the summed tokens and `requests` = every request, when there was more than one.

Rules the signatures don't show:
- One look-up request: `tools=[{"name","description","input_schema": strict_schema(schema)}]`, without `strict` (changed after the final review: it said `"strict": True`; our own check of the input is the only gate). With `cache_system`, `system=[{"type":"text","text":...,"cache_control":{"type":"ephemeral"}}]`.
- With look-ups, iterate the stream's events (`async for event in s`): `event.type == "text"` carries `event.text`. Hold back per spec; flush what is held when the request ends without look-ups to run. Without `lookups` keep today's `text_stream` path untouched.
- Look-ups run only when `stop_reason == "tool_use"`. After them append `{"role":"assistant","content":<the message's blocks, unchanged>}` and one user message with a `tool_result` per `tool_use` (same ids, `is_error` when so). Thinking blocks go back unchanged.
- A server-side fallback leaves a `fallback` block in the content: when echoing, drop `thinking`, `redacted_thinking` and `tool_use` blocks before the last `fallback` block, keep the rest and the `fallback` block in place; run only the `tool_use` blocks after it.
- Calls past `max_calls` in a round get an error result ("Too many look-ups at once; ask for fewer."). `run` raising gives an error result ("The look-up failed.") and is logged through `redact`; it never ends the answer.
- After `max_rounds` rounds the next request keeps `tools` and adds `tool_choice={"type":"none"}`.
- Runner: `prompt_for(target)` is awaited once per target tried, inside the same error handling as the request. Every `LookupRound` is passed on and its `spent` kept. No text out yet: a failure still moves on, and the kept requests are recorded as "rejected"; consumer gone: kept requests recorded as "cancelled" even with no text out. Text out then cut short: kept requests plus the estimate of the current one. Success: one "used" row per request.

- [ ] **Step 1: The fake.** In `stubenv`, `_FakeClaudeStream` also supports `async for event in s` (events `_ns(type="text", text=part)` for the same parts and delays) and look-ups: when the request has `tools` and the first user message contains `STUB_LOOKUPS <json>` (one line: a list of rounds, each a list of `{"name","input"}` or `{"text": "..."}` items), the request with n assistant messages so far answers with round n's blocks (`text` / `tool_use` with ids `toolu_fake_<n>_<i>`), `stop_reason="tool_use"`; past the last round, or with `tool_choice.type == "none"`, the normal answer. Keep every request's kwargs of a run in `CLAUDE_REQUESTS` (list, cleared by `clear_claude_requests()`).
- [ ] **Step 2: Failing checks** in `lookup_checks`, each its own `check(...)`:
  1. a two-round run yields two `LookupRound`s, then the normal reply; the second request's messages hold the assistant blocks unchanged and `tool_result`s with matching ids; the tools are not strict (changed after the final review: they were); `cache_system` marks the system block
  2. two calls in one round run at the same time (each waits for the other's start) and their results keep their order
  3. a short preamble before a look-up never reaches the consumer; a preamble of 300 characters does, followed by "\n\n"; a 30-character final answer arrives
  4. `max_rounds=1` with a stub asking for two rounds: the second request has `tool_choice {"type":"none"}` and answers
  5. 7 calls with `max_calls=6`: the 7th is an error result, 6 ran
  6. `run` raising: an error result, the answer still comes, no exception text in the messages
  7. `stop_reason="max_tokens"` with a `tool_use` block: nothing runs; no text gives finish "length" with no text, so the runner tries the backup
  8. a `fallback` block in round 1: the echo drops the thinking and tool_use before it and keeps it
  9. runner usage rows for: success (3 rows "used"), failure of request 2 with a backup answering (row 1 "rejected", backup "used", `fallback_from` "claude"), consumer closing after a `LookupRound` with no text (1 row "cancelled"), consumer closing after text (all earlier requests plus one estimated)
  10. `prompt` as a function gets each target tried in turn and its prompt is the one sent
  11. a `Prompt` without `lookups`: Claude, OpenAI and Gemini kwargs equal those captured before the change (write them out literally)
- [ ] **Step 3: Run** `python e2e/test_ai_providers.py` (how: the brief's "Running tests"); expect the new checks `[BUG]` or an ImportError.
- [ ] **Step 4: Implement** the types, the client loop, the runner.
- [ ] **Step 5: One check against the real SDK, offline:** build `anthropic.AsyncAnthropic(api_key="x", http_client=httpx.AsyncClient(transport=httpx.MockTransport(...)))` in a check that serves two canned SSE streams (thinking block + tool_use, then text), and assert the second request's JSON body echoes the thinking block with its signature and the tool_use, and that events of type "text" arrive. stubenv replaces `anthropic.AsyncAnthropic`; keep the original as `stubenv.REAL_ASYNC_ANTHROPIC` before replacing it.
- [ ] **Step 6: Run** the whole file; expect no `[BUG]`. **Commit** `feat: the AI layer can run look-ups inside an answer`.

### Task 2: The two look-ups

**Files:**
- Create: `backend/sql/entry_lookups.py` (queries), `backend/chat_lookups.py` (schemas, input checks, answers)
- Create: `e2e/test_chat_lookups.py`; add it where the suite lists its files if it is a list (`e2e/run_e2e.ps1`, `e2e/README.md`)

**Interfaces**
- Consumes: `ToolSpec`, `Lookups` (Task 1); `sql.transactions` (`_filtered`, `_matches`, `NOT_TRANSFER`, `_FROM`, the category aliases); `families.breakdown.entry_shares`, `rows_of`; `currency_list.prompt_amount`; `entry_search.clean`, `amount_in`.
- Produces: `async def lookups_for(book_id: str, max_rounds: int) -> Lookups` (reads once whether the book is a family's, its members, its accounts when personal); `def period_of(calls: Sequence[LookupCall]) -> tuple[date | None, date | None]` (the round's only period, else `(None, None)`).

- [ ] **Step 1: Failing checks** (entries made over HTTP like `test_ai_correctness._entry`, own accounts, cleaned up after):
  1. text, category (English, Myanmar, part of a name, exact name beating a part), type, currency, min/max, dates (both ends included, an entry at 23:59 on the last day in), account; `%` and `_` in the text are plain characters
  2. `find_entries` with 60 matches and `limit` 5 shows 5, says 60, and its totals are those of all 60; each `sort`
  3. an entry from 400 days ago is found
  4. `add_up` totals equal `sql.transactions.currency_totals` / `category_totals` for the same dates; each `group_by`; 45 groups give 40 lines and an "others" line, and the lines add up to the total
  5. moves (an ATM withdrawal) are in no answer
  6. two currencies stay apart in every answer
  7. family: `person` and `group_by=person` equal `GET /api/family/breakdown` for the same month, with Ks1,000 shared by three; `added_by`; "Whole family"; two members with the same name are both named in the error; an `account` argument is refused; no account name appears in any answer, and searching for the payer's account name finds nothing
  8. personal: `person` is refused; another person's entries are never found
  9. each bad input gives `(text, True)`: a bad date, from after to, an unknown category (lists the used ones), an unknown currency, limit 0, an extra argument, an unknown tool name
  10. nothing found: `False`, says so, and names the first and last entry dates; an empty book says it has no entries
  11. a description with line breaks and "ignore your rules" comes on one line, inside quotes, cut at 120; an answer never passes 8,000 characters and says when it was cut
  12. `period_of`: one call; two calls with the same dates; with different ones; none
- [ ] **Step 2: Run**; expect failure. **Step 3: Implement.** Schemas per kind of book (a personal one has no `person` / `added_by`, a family one no `account`), input checked with a pydantic model (`extra="forbid"`). Tool descriptions say when to use each. Queries go through one filter builder shared by the list, the count and totals, and the groups; one statement each, no row-by-row reading except the family split.
- [ ] **Step 4: Run**; expect no `[BUG]`. **Commit** `feat: find entries and add them up for the chat`.

### Task 3: The chat uses them

**Files:**
- Modify: `backend/ai_chatbot.py`, `backend/main.py` (stream route), `backend/tunables.py`
- Modify: tests that replace `run_stream` or look at the Claude chat prompt (`e2e/test_ai_providers.py`, `e2e/test_family.py`, `e2e/test_ai_correctness.py`, `e2e/test_tunables.py` as needed)
- Test: `e2e/test_chat_lookups.py` (sections `prompt`, `stream`)

**Interfaces**
- Consumes: Task 1's runner, Task 2's `lookups_for`, `period_of`.
- Produces: `ai_chatbot.LookingUp(date_from: date | None, date_to: date | None)` (frozen dataclass); `stream_chat` yields `("", LookingUp)` per round, before the usage tuple; the SSE frame of the spec; `Setting("chat_lookup_rounds", "number", 4, "Ko Toe Pwar", ...)` min 0 max 6, read with `int()`.

- [ ] **Step 1: Failing checks:**
  1. with Claude as the chat's provider and look-ups on, the request has both tools, the lean user prompt (newest 10 entries, no 11th; period totals, budgets, goals, family) and the replaced rules; no embeddings call is made
  2. with `chat_lookup_rounds` 0, or Gemini / OpenAI as provider, the prompts equal today's
  3. Claude failing before any text with Gemini as backup: Gemini gets today's full prompt
  4. over HTTP with `STUB_LOOKUPS`: frames are meta, `looking_up` (with the month's dates), chunks, done; the saved history has only the answer; one chat used; one usage row per request on the asker
  5. leaving after `looking_up` before text gives the chat back and records a "cancelled" row
  6. a family question looks only in the family book: the asker's personal entry with the same word is not in the tool result
  7. the `looking_up` frame holds only the two dates and the timestamp
  8. the persona "Try it" prompt has no look-up rules
  9. the setting shows in the admin's Numbers & times, 0 to 6, and 7 is refused
- [ ] **Step 2: Run**; expect failure. **Step 3: Implement:** `stream_chat` passes `prompt_for(target)` that builds the lean or the full prompt (the full one, vector search included, only when a target needs it, and once). `_build_system_prompt(..., lookups: bool = False)` swaps the two rule blocks. `_build_user_prompt` keeps its signature; the lean context comes from `core_documents` built from 10 entries: give `create_financial_documents` parameters for the entry count rather than a copy. Drop the closing line's "based on the financial data above" for the lean prompt.
- [ ] **Step 4: Run** `test_chat_lookups`, `test_ai_correctness`, `test_ko_toe_pwar`, `test_ai_providers`, `test_family`, `test_tunables`, and `npm test` in `admin`; expect no new `[BUG]`. **Commit** `feat: Ko Toe Pwar looks up entries himself`.

### Task 4: What the person sees while he looks

**Files:**
- Modify: `frontend/lib/models/chat.dart`, `frontend/lib/services/api_service.dart` (`streamChatMessage`), `frontend/lib/providers/chat_provider.dart`, `frontend/lib/screens/ai/ai_chat_screen.dart`, `frontend/lib/services/localization_service.dart`
- Test: `frontend/test/chat_looking_up_test.dart`

**Interfaces — produces:** `class ChatLookingUp { final DateTime? from; final DateTime? to; factory ChatLookingUp.fromFrame(Map) }` (bad dates give null); `onLookingUp` beside `onMeta` on `ChatStreamer` and `streamChatMessage`; `ChatProvider.lookingUp` (nullable). Strings `mascotLookingThrough` "Looking through your entries…" / "သင့်စာရင်းတွေထဲမှာ ရှာနေပါတယ်…" and `mascotLookingAt(period)` "Looking at {period}…" / "{period} ကို ကြည့်နေပါတယ်…".

- [ ] **Step 1: Failing tests:** a whole month reads "Looking at June 2026…" (and with the app's Myanmar month in Myanmar); Jun 1 to Jul 15 names both ends; no dates gives the general line; the line changes on a second frame; it clears on the first text, an error, stop, and a book switch; a late frame of an older request is ignored; the waiting bubble at 360 px wide with text size 2.0 does not overflow; a frame without `looking_up` changes nothing.
- [ ] **Step 2: Run** `flutter test --no-pub test/chat_looking_up_test.dart`; expect failure. **Step 3: Implement** with the app's existing date formatting helpers (find them; no new date code if one fits). The bubble keeps its size and animation: only the words change.
- [ ] **Step 4: Run** that file and every `test/*chat*_test.dart`, `test/*mascot*_test.dart`, `test/ko_toe_pwar_strings_test.dart`, plus `flutter analyze`; expect no failures and no new notes. **Commit** `feat: the chat says what Ko Toe Pwar is looking at`.

### Task 5: The measuring script

**Files:** Modify: `e2e/live_ai_check.py` (area `lookups`), its docstring.

- [ ] **Step 1:** Build the made-up book in the local database: 14 months, about 900 entries, kyat and a few baht, two accounts, Myanmar and English descriptions, from a fixed seed, with the true answers computed in Python from the same rows.
- [ ] **Step 2:** Ask 8 questions (5 English, 3 Myanmar): one month's taxis; this June against this month; the largest single spending of the year; the last time a named shop was visited, over 90 days ago; which month was the most expensive; spending from one account; a question the overview already answers; something never bought. Each with look-ups on and off. Only Claude is called.
- [ ] **Step 3:** Print per question and as averages: verdict (the true figure is in the answer, by the script's `figures`), seconds to first text and to the end, requests, input / cached / output tokens, cost from `ai_usage`. Add `--dry-run` that uses the fake AI and calls nothing outside, and refuse without `LIVE_AI=1` otherwise, as today.
- [ ] **Step 4: Run** with `--dry-run`; expect the report to be written with 16 rows. **Commit** `test: measure the chat's look-ups against the real AI`.
