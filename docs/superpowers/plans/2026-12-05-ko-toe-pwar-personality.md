# Ko Toe Pwar's Personality Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let admins edit Ko Toe Pwar's personality and his Myanmar speaking style from the admin panel, try a draft before saving, and have every chat, report and report translation use the saved texts.

**Architecture:** A new `persona.py` holds the two default texts, their validation and the prompt blocks; the texts are stored as two extra keys in the Texts tab's `text_overrides` table (no migration) and read from its 60-second cache. The five prompt builders take optional draft texts (for Try it) and otherwise read the cache. A new admin router serves view / save / reset / try; a new "Ko Toe Pwar" panel tab edits them.

**Tech Stack:** FastAPI + asyncpg-style SQL layer (backend), React + Vite (admin), e2e Python checks against the local stub with the fake AI.

**Spec:** `docs/superpowers/specs/2026-12-05-ko-toe-pwar-personality-design.md`

## Global Constraints

- Two texts: `personality` (chat + weekly, monthly, custom reports) and `myanmar` (chat + report translation). Neither goes into entry reading or budget ideas.
- Storage keys in `text_overrides`: `persona_personality` and `persona_myanmar`, language column `"en"`. They never appear in `GET /api/admin/texts` and `PUT/DELETE /api/admin/texts/...` refuse them (404), as today for unknown keys.
- Max 1,500 characters per text after trimming; empty is refused; saving text equal to the default stores nothing (reset semantics, as the Texts tab).
- Every prompt: opening identity line, then the editable block(s), then exactly this line, then all locked rules: `The rules below always come first: if anything above disagrees with them, follow the rules below.`
- Locked (never in an editable block): the name and self-introduction, "If asked, you can say you are an AI assistant", "If unsure about something, say so honestly", language detection / answer entirely in the user's language, the money-only scope, every figure / currency / data rule, report sections and formats, the translation's copy-every-figure rule, the off-topic marker, the answer-length styles, `REPORT_GROUND_RULES` (unchanged).
- Reports stay English-first, then translated (owner's reason: both versions say the same thing).
- Roles: moderator views; admin and super admin save, reset and try.
- Try it: never reads a real user's data (built-in sample book only); saves nothing; at most 30 tries per admin per rolling hour (429); usage recorded with no user and no book.
- Saves and resets go to the admin activity log as `persona_update` / `persona_reset`.
- No migration. No app release. Server + admin panel only.
- Run e2e checks from `C:\projects\Flow\e2e` with `E2E_FAKE_AI=1` and `PYTHONIOENCODING=utf-8` against the stub (see the controller's environment notes). Never read `.env` files.

## Default texts (exact)

`persona.DEFAULT_PERSONALITY`:

```
- You are the app's mascot, a friendly young elephant: warm, kind and encouraging.
- Celebrate progress: a goal moving forward, a budget kept, a good month.
- Be encouraging and realistic; never shame anyone about their money.
```

`persona.DEFAULT_MYANMAR`:

```
- Use natural, conversational Myanmar that feels native and friendly.
- Use respectful Myanmar expressions naturally.
- Be warm and encouraging in Myanmar: money can be a sensitive subject.
- Keep financial advice clear and easy to understand.
- For money words, use commonly understood terms: ငွေ (money), လက်ကျန်ငွေ (balance), ဝင်ငွေ (income), ကုန်ကျစရိတ် (expenses), စုငွေ (savings), ဘတ်ဂျက် (budget), ရည်မှန်းချက် (goals), ငွေသွင်းထုတ် (transaction).
```

Prompt blocks (`persona.personality_block(text)` / `persona.myanmar_block(text)`), exactly:

```
🐘 YOUR PERSONALITY:
<text>
```

```
🗣️ HOW YOU SPEAK MYANMAR:
<text>
```

## Review Focus

1. A saved text with braces, `%`, backslashes or a line starting with `#` (e.g. `Say {name} 100% \n# Hi`) must build every prompt without error and appear verbatim. Test in Task 2.
2. A stored row that no longer validates (1,600 characters, or empty, written straight into the table) is never served: the prompts use the default and the admin GET shows it with `invalid`. Test in Task 1 (cache) and Task 3 (GET).
3. Two admins editing at once: the second save with a stale version gets 409 `text_conflict`, nothing overwritten. Test in Task 3.
4. Myanmar text round-trips byte-for-byte (save via API, read via GET and via `persona.myanmar_style()` after a cache load). Test in Task 3.
5. Try it when every provider fails: 502 with code `ai_unavailable`, no 500, nothing saved. Test in Task 4.

---

### Task 1: The two texts and their storage

**Files:**
- Create: `backend/persona.py`
- Modify: `backend/text_overrides.py` (validate / save / reset / load / rows accept the two persona keys; `defaults()` unchanged)
- Test: `e2e/test_ko_toe_pwar.py` (new; model it on `e2e/test_texts.py`), register in `e2e/run_backend_suite.py`

**Interfaces:**
- Produces (in `persona.py`):
  - `KEYS = {"personality": "persona_personality", "myanmar": "persona_myanmar"}`; `LANG = "en"`; `MAX_CHARS = 1500`
  - `DEFAULT_PERSONALITY: str`, `DEFAULT_MYANMAR: str` (exact text above)
  - `PRIORITY_LINE: str` (the exact Global Constraints line)
  - `default(which: str) -> str`
  - `validate(text) -> str` — trimmed text; `ValueError` with one readable message: not a string, empty ("The text cannot be empty"), longer than 1,500 ("The text is longer than 1500 characters")
  - `personality() -> str`, `myanmar_style() -> str` — the cached override via `text_overrides.get(key, "en")`, else the default; never touch the database
  - `personality_block(text: str | None = None) -> str`, `myanmar_block(text: str | None = None) -> str` — the exact blocks; `None` means the current text
- Produces (in `text_overrides.py`): `validate`, `save`, `reset`, `load`, `rows` work for the two persona keys (persona keys use `persona.validate`, no placeholder or brace rules); `defaults()` still returns only the notification/email keys. Import `persona` inside functions (as `notification_service` is), to avoid import cycles.

- [ ] **Step 1: Write the failing checks** in `e2e/test_ko_toe_pwar.py`, in-process (import `persona`, `text_overrides` from `backend`):
  - `persona.personality() == persona.DEFAULT_PERSONALITY` and `persona.myanmar_style() == persona.DEFAULT_MYANMAR` with an empty cache.
  - `persona.validate("  hi  ") == "hi"`; `validate("")`, `validate("x" * 1501)`, `validate(5)` raise `ValueError`; `validate("x" * 1500)` passes; `validate("Say {name} 100%")` passes.
  - `personality_block("abc") == "🐘 YOUR PERSONALITY:\nabc"`; `myanmar_block("abc") == "🗣️ HOW YOU SPEAK MYANMAR:\nabc"`.
  - After `await text_overrides.save("persona_personality", "en", "Be cheerful.", None, "t@example.com")`, `persona.personality() == "Be cheerful."`; after `reset` at the returned version, the default is back.
  - `"persona_personality" not in text_overrides.defaults()`.
  - Review Focus 2: insert a `persona_myanmar` row of 1,600 characters straight into `text_overrides` (SQL), `await text_overrides.load()`, then `persona.myanmar_style() == persona.DEFAULT_MYANMAR` and `rows()[("persona_myanmar", "en")]["invalid"]` is set. Clean up the row.

- [ ] **Step 2: Run them, expect failures** (`ModuleNotFoundError: persona`):
  `python test_ko_toe_pwar.py`

- [ ] **Step 3: Implement `persona.py` and the `text_overrides.py` changes** to the interfaces above. `rows()` computes `default_changed` against `persona.default(...)` for persona keys.

- [ ] **Step 4: Run them, expect all PASS;** also run `python test_texts.py` (all PASS, count unchanged).

- [ ] **Step 5: Commit**
  `git add backend/persona.py backend/text_overrides.py e2e/test_ko_toe_pwar.py e2e/run_backend_suite.py`
  `git commit -m "feat(persona): Ko Toe Pwar's personality and Myanmar texts, stored with the text overrides"`

---

### Task 2: Every prompt uses the texts

**Files:**
- Modify: `backend/ai_chatbot.py` (`_build_system_prompt`, `_base_system_prompt`, ~1123-1290)
- Modify: `backend/insights_service.py` (`_build_weekly_system_prompt` ~592, `_build_monthly_system_prompt` ~1311, `_TRANSLATION_SYSTEM_PROMPT` ~897 → function, `_translation_call` ~962)
- Modify: `backend/custom_insights_service.py` (`CUSTOM_SYSTEM_PROMPT` ~190 → function, its use ~405)
- Modify existing checks that read the old constants: `e2e/test_ai_correctness.py` (~542, ~577), `e2e/plans_custom_insight_checks.py` (~599, ~657), `e2e/test_ai_providers.py` (~3725-3740)
- Test: `e2e/test_ko_toe_pwar.py`

**Interfaces:**
- Consumes: `persona.personality_block`, `persona.myanmar_block`, `persona.PRIORITY_LINE` (Task 1).
- Produces:
  - `FinancialChatbot._build_system_prompt(today, response_style="normal", family=False, *, personality: str | None = None, myanmar: str | None = None) -> str` (same for `_base_system_prompt`)
  - `insights_service._build_weekly_system_prompt(personality: str | None = None) -> str`, `_build_monthly_system_prompt(personality: str | None = None) -> str`
  - `insights_service.translation_system_prompt(myanmar: str | None = None) -> str` (replaces `_TRANSLATION_SYSTEM_PROMPT`)
  - `insights_service._translation_call(english_content: str, myanmar: str | None = None)`
  - `custom_insights_service.custom_system_prompt(personality: str | None = None) -> str` (replaces `CUSTOM_SYSTEM_PROMPT`)
  - `None` everywhere means "the current saved text".

Where each piece moves (nothing else in these prompts changes):
- Chat: right after the opening line, `personality_block`, a blank line, `myanmar_block`, a blank line, `PRIORITY_LINE`, then today's prompt from "WHO YOU ARE" on. Remove from the locked part only the lines now in the defaults: "(the app's mascot, a friendly young elephant)" becomes "(the app's mascot)"; the LANGUAGE CAPABILITY lines "Use natural, conversational Myanmar…" and "For financial terms in Myanmar…"; GOALS "Celebrate progress and provide encouragement"; BUDGET-SPECIFIC "Celebrate staying within budget limits"; MYANMAR LANGUAGE SPECIFICS "Use respectful Myanmar expressions naturally", "Keep financial advice clear and easy to understand", "Be warm and encouraging in Myanmar…". "If asked, you can say you are an AI assistant" and "If unsure about something, say so honestly" stay where they are.
- Weekly, monthly, custom: after the opening sentence(s) that end at "...REPORT PERIOD." / "...range they picked.", `personality_block`, blank line, `PRIORITY_LINE`, then the rest unchanged.
- Translation: after "Translate the following financial insights from English to Myanmar (Burmese) language.", `myanmar_block`, blank line, `PRIORITY_LINE`, then CRITICAL RULES with rule 4 ("Use natural, conversational Myanmar…") removed and renumbered, the "For financial terms:" list removed, and the last line becoming "Translate naturally."

- [ ] **Step 1: Write the failing checks** (in-process):
  - For each of chat (personal and `family=True`), weekly, monthly, custom: with `personality="PX-MARK"`, the prompt contains `"🐘 YOUR PERSONALITY:\nPX-MARK"`, and its index is lower than the index of `PRIORITY_LINE`, which is lower than the index of a locked marker (chat: `"WHO YOU ARE"`; weekly/monthly: `"SECTIONS"`; custom: `"SCOPE:"`).
  - Chat and translation with `myanmar="MY-MARK"` contain `"🗣️ HOW YOU SPEAK MYANMAR:\nMY-MARK"` before `PRIORITY_LINE`; weekly, monthly and custom prompts do not contain `"HOW YOU SPEAK MYANMAR"`; the translation prompt does not contain `"YOUR PERSONALITY"`.
  - With no arguments and an empty cache, each prompt contains its default text(s).
  - The chat prompt still contains "If asked, you can say you are an AI assistant" and "say so honestly", and no longer contains "friendly young elephant" outside the personality block.
  - Translation prompt still contains "Copy every number" and "Output ONLY the translation".
  - Review Focus 1: `personality='Say {name} 100% \\n# Hi'` builds all four persona prompts without error and each contains it verbatim; same for `myanmar` in chat and translation.

- [ ] **Step 2: Run, expect failures** (`TypeError: unexpected keyword argument 'personality'`).

- [ ] **Step 3: Implement** the signatures and moves above; update the existing checks listed under Files to call the new functions (their assertions keep their meaning; the persona-line check in `test_ai_providers.py` still requires each prompt to start with `"You are Ko Toe Pwar (ကိုတိုးပွား), the friendly money helper of the Toe Pwar app: "`).

- [ ] **Step 4: Run, expect PASS:** `python test_ko_toe_pwar.py`, `python test_ai_correctness.py`, `python test_ai_providers.py`, and the custom-insight checks via `python test_plans.py`.

- [ ] **Step 5: Commit** — `feat(persona): chat, reports and their translation use Ko Toe Pwar's saved texts`

---

### Task 3: Admin API to view, save and reset

**Files:**
- Create: `backend/persona_admin_routes.py` (router prefix `/api/admin/persona`; mirror `backend/text_admin_routes.py`)
- Modify: `backend/main.py` (include the router next to the texts router)
- Test: `e2e/test_ko_toe_pwar.py` (HTTP against the stub)

**Interfaces:**
- Consumes: `persona.KEYS`, `persona.default`, `persona.validate`, `persona.MAX_CHARS`, `text_overrides.save/reset/rows/TextConflict` (Task 1).
- Produces:
  - `GET /api/admin/persona` (moderator+) → `{"max": 1500, "texts": {"personality": {"default": str, "override": null | {"text", "version", "default_changed", "updated_by", "updated_at", "invalid"?}}, "myanmar": {...}}}`
  - `PUT /api/admin/persona/{which}` (admin+), body `{"text": str, "version": int | null}` (extra fields forbidden) → the override object, or `null` when the text equals the default (with a version: resets it, logged as `persona_reset`; without: stores nothing, 409 if an override exists). 422 with the validate message; 409 `{"code": "text_conflict", ...}` on a stale version; 404 for an unknown `which`.
  - `DELETE /api/admin/persona/{which}?version=N` (admin+) → `{"reset": true}`; 404 when there is no override; 409 on a stale version.
  - Log actions `persona_update` (details `"<which>: <before> -> <after>"`, cut to 2,000 chars) and `persona_reset`.

- [ ] **Step 1: Write the failing checks:**
  - GET as moderator: 200, both defaults equal `persona.DEFAULT_*`, overrides null, `max == 1500`.
  - PUT as moderator: 403. PUT `personality` as admin with version null: 200, override text set; GET shows it; an `admin_action_logs` row with action `persona_update`.
  - Review Focus 3: a second PUT with `version: null` (stale): 409, code `text_conflict`; the stored text unchanged.
  - PUT with `"   "`: 422 "The text cannot be empty"; 1,501 chars: 422; 1,500 chars: 200.
  - PUT text equal to the default with the current version: answer null, override gone, log `persona_reset`.
  - DELETE with the current version: `{"reset": true}`; again: 404.
  - PUT to `/api/admin/persona/tone`: 404. `PUT /api/admin/texts/persona_personality/en`: 404. `GET /api/admin/texts` lists no key starting with `persona_`.
  - Review Focus 4: PUT `myanmar` with `"ကိုတိုးပွား က ယဉ်ကျေးစွာ ပြောပါ။"`; GET returns it identical.
  - Review Focus 2: a `persona_personality` row of 1,600 chars written via SQL, then (after the stub's cache reloads, or an in-process `load()` + GET) the override shows `invalid`; reset it at its version works.

- [ ] **Step 2: Run, expect failures** (404 on the new routes).

- [ ] **Step 3: Implement** the router and register it.

- [ ] **Step 4: Run, expect PASS** (`python test_ko_toe_pwar.py`, then `python test_texts.py`).

- [ ] **Step 5: Commit** — `feat(admin): view, save and reset Ko Toe Pwar's texts`

---

### Task 4: Try it

**Files:**
- Modify: `backend/ai_providers/runner.py` (`run(..., unowned: bool = False)`)
- Create: `backend/persona_try.py` (sample book contexts and the two try functions)
- Modify: `backend/persona_admin_routes.py` (`POST /api/admin/persona/try`)
- Test: `e2e/test_ko_toe_pwar.py`

**Interfaces:**
- Consumes: the Task 2 builders, `_runner.run`, `_runner.default_call`, `insights_service._feature_prompt_call`, `INSIGHT_MAX_TOKENS`, `INSIGHT_TEMPERATURE`, `_whole_report`, `_translation_call`, `_checked_translation`, `ai_chatbot.financial_chatbot`, `CHAT_MAX_TOKENS`, `CHAT_TEMPERATURES`.
- Produces:
  - `runner.run(..., unowned=False)`: with `unowned=True` and neither `user_id` nor `book_id`, every usage row (used, rejected) is written with `user_id` and `book_id` NULL. Default behaviour unchanged.
  - `persona_try.SAMPLE_CHAT_CONTEXT: str`, `persona_try.SAMPLE_WEEKLY_CONTEXT: str` — fixed, made-up, MMK: income K1,200,000; spending K845,000; a "Food" budget K300,000 with K262,500 spent (87%); a goal "New phone" K600,000 saved of K1,500,000 (40%); for the week, a comparison with the week before and top categories. Shaped with the same headings as the real contexts (read `FinancialChatbot._build_user_prompt` and `_build_weekly_context`).
  - `async persona_try.try_chat(question: str, personality: str, myanmar: str) -> str` — the chat system prompt (`response_style="normal"`, `family=False`, today in Asia/Yangon formatted `"%A, %B %d, %Y"`) with the drafts, user prompt = sample context + the question, `run("chat", user_id=None, unowned=True, call=default_call(prompt, "chat"))`; returns the text.
  - `async persona_try.try_report(personality: str, myanmar: str) -> dict` — `run("insight_weekly", ..., parse=_whole_report)` with `_build_weekly_system_prompt(personality)` and the sample week, then `run("insight_translation", ..., call=_translation_call(english, myanmar), parse=_checked_translation(english))`; returns `{"english": str, "myanmar": str}`.
  - `POST /api/admin/persona/try` (admin+), body `{"kind": "chat" | "report", "question": str | null, "personality": str, "myanmar": str}` (extra forbidden). Both drafts pass `persona.validate` (422). For `chat`, `question` is required, trimmed, 1-500 chars (422). Answers `{"answer": str}` or `{"english": str, "myanmar": str}`. More than 30 tries by this admin in the last 60 minutes (in-process, per admin id): 429 `{"code": "try_limit", "message": "That's 30 tries in the last hour. Try again later."}`. `AllProvidersFailed`: 502 `{"code": "ai_unavailable", "message": "Ko Toe Pwar couldn't answer just now. Try again in a moment."}`. Nothing is stored in `text_overrides`.

- [ ] **Step 1: Write the failing checks:**
  - In-process: `SAMPLE_CHAT_CONTEXT` contains "K845,000" and "New phone"; no test user's email or name appears in it.
  - In-process: with a fake runner recording its arguments (monkeypatch `persona_try._runner.run`), `try_chat("How am I doing?", "PX", "MY")` passes a prompt whose system contains `"🐘 YOUR PERSONALITY:\nPX"` and `"🗣️ HOW YOU SPEAK MYANMAR:\nMY"`, whose user part contains "How am I doing?" and "K845,000", with `user_id=None`, `unowned=True`.
  - HTTP: moderator → 403. Admin chat try → 200 with a non-empty `answer`; `text_overrides` unchanged (GET persona overrides still null); a new `ai_usage` row with `user_id IS NULL` and `book_id IS NULL` after the call.
  - HTTP: report try → 200 with non-empty `english` and `myanmar`.
  - HTTP: chat try without a question → 422; empty personality draft → 422.
  - Review Focus 5: `set_fake_ai(...)` so every provider raises (see how `test_ai_providers.py` does it) → 502 code `ai_unavailable`; then `clear_fake_ai()`.
  - HTTP: the 31st try within the hour by one admin → 429 `try_limit` (reset the limiter between runs, e.g. a fresh admin account per run).

- [ ] **Step 2: Run, expect failures.**

- [ ] **Step 3: Implement** the runner flag, `persona_try.py` and the route.

- [ ] **Step 4: Run, expect PASS** (`python test_ko_toe_pwar.py`, plus `python test_ai_providers.py` for the runner).

- [ ] **Step 5: Commit** — `feat(admin): try Ko Toe Pwar's texts on a sample book before saving`

---

### Task 5: The "Ko Toe Pwar" panel tab

**Files:**
- Create: `admin/src/KoToePwar.jsx`
- Modify: `admin/src/api.js` (`getPersona`, `savePersona`, `resetPersona`, `tryPersona`), `admin/src/App.jsx` (the tab, visible to moderators and above, placed after "Texts")

**Interfaces:**
- Consumes: the Task 3 and 4 endpoints; `useConfirm` / `askConfirm` and `useNotify` from `admin/src/ui.jsx`; the Texts tab (`Texts.jsx`, `TextRow.jsx`) as the pattern for versions, conflicts and invalid rows.
- Produces: the tab.

Behaviour:
- Two cards, "Personality" and "How he speaks Myanmar", each: a short line on where it is used ("Chat and every report" / "Chat and the Myanmar version of every report"), a large textarea (current override or default), `n / 1500` count, a "Changed from the original" badge when an override exists, an `invalid` warning when the stored row is invalid, **Save** (askConfirm: title "Save Ko Toe Pwar's personality?" / "Save how he speaks Myanmar?", message "It applies to every chat and report within a minute.") and **Reset to original** (askConfirm, only when an override exists). Save is disabled when unchanged, empty or over 1,500. A 409 shows the conflict message from the server and reloads.
- Moderators see the texts read-only, with no Save, Reset or Try it.
- **Try it** card: Chat / Weekly report choice; for Chat a question input (placeholder "How am I doing this month?"); a **Try it** button, disabled while running; the hint "Uses the texts in the boxes above, saved or not. Each try costs a fraction of a cent." Chat shows the answer; Weekly report shows English and Myanmar side by side (stacked below 700px). Errors (422, 429, 502) show the server's message.
- Works at 390px width with no horizontal scroll.

- [ ] **Step 1: Implement** the API helpers, the component and the tab.
- [ ] **Step 2: Run** `npm run lint` (0 problems) and `npm run build` (OK) in `admin/`.
- [ ] **Step 3: Commit** — `feat(admin): Ko Toe Pwar tab to edit and try his personality`

The browser check (moderator and admin views, save / conflict / reset, chat and report tries, 390px) and the before/after report examples with real AI (cents, owner's OK first) are the controller's, after the task review.
