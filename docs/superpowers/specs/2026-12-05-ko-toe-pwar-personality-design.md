# Ko Toe Pwar's personality, editable from the admin panel (admin audit A5)

Date: 2026-12-05. Owner approved the approach in conversation ("ok"). Audit item: `docs/admin-audit-2026-11-25.md` A5.

## Why

How Ko Toe Pwar sounds, above all in Myanmar (register, polite forms, money words), is the part least likely to be
right first time. When a native speaker says "this sounds stiff", the owner should be able to fix it from the panel the
same day, without a code change and a deploy. His accuracy must not suffer for it.

## How it works today

There is no single personality text. It is spread over the AI instructions:

- **Chat** (`ai_chatbot.py`, the system prompt around line 1169): the identity line ("You are Ko Toe Pwar
  (ကိုတိုးပွား), the friendly money helper of the Toe Pwar app"), "a friendly young elephant", the fixed
  self-introduction, "If asked, you can say you are an AI", "Celebrate progress and provide encouragement",
  "Celebrate staying within budget limits", "If unsure about something, say so honestly"; Myanmar lines ("natural,
  conversational Myanmar that feels native and friendly", "respectful Myanmar expressions", "Be warm and encouraging
  in Myanmar - financial discussions can be sensitive") and a money-word list (ငွေ, စုငွေ, ရည်မှန်းချက်, ဘတ်ဂျက်).
  Each user's answer length (short / normal / detailed) has its own instructions.
- **Weekly and monthly reports** (`insights_service.py`): the identity line plus "a financial analyst";
  `REPORT_GROUND_RULES` has the only tone line: "No shaming: be encouraging and realistic."
- **Custom reports** (`custom_insights_service.py`): the identity line plus "a financial analyst"; no tone line.
- **Report translation** (`insights_service.py`, the translation prompt ending around line 921): reports are written
  in English once and then translated, so the English and Myanmar versions always say the same thing (the owner's
  reason; keep it). Its rules: copy every figure exactly, "natural, conversational Myanmar that feels native", its own
  word list (it says စုဆောင်းငွေ for savings where chat says စုငွေ), "Translate naturally while keeping the
  professional yet friendly tone."

## What gets built

Two texts the owner edits in the admin panel:

1. **Personality**: how he behaves in any language: warmth, encouragement, celebrating progress, no shaming.
   (Planning call: "say so honestly when unsure", "you may say you are an AI" and the kind money-only refusal stay
   locked, because they protect honesty and scope; the personality text cannot remove them.)
2. **How he speaks Myanmar**: register, polite forms, how he refers to himself, and the money words he uses.

Where each goes:

| Place | Personality | Myanmar |
|---|---|---|
| Chat | yes | yes |
| Weekly and monthly reports (English writing) | yes | no |
| Custom reports (English writing) | yes | no |
| Report translation | no | yes |
| Receipt / voice / text entry reading, budget ideas | no | no |

Chat writes one answer directly in the user's language, so it gets both.

## Guard rails

- **Day one is unchanged.** Both defaults are the current lines, gathered from the places above. One deliberate
  merge: the chat and translation word lists become one list in the Myanmar default; where they disagree (savings)
  the default keeps the chat word စုငွေ and the owner can change it. The reports gain the personality text they
  lacked, a small change in how they read; before/after examples are shown to the owner before merge (real AI calls,
  cents, with the owner's OK).
- **Locked in code, always after the editable text**, with a line saying the rules below win over anything above
  them: his name and self-introduction (the app, mascot and notifications use the name), language detection and
  "answer entirely in the user's language", the money-only scope, every accuracy and data rule (use only the figures
  given, name the currency, never invent entries, never recompute totals), the report sections and formats, the
  translation's copy-every-figure rule, the off-topic marker, and the users' answer-length styles.
- **Length cap** per text (1,500 characters; the Texts tab's 1,000 is too small for these). Empty is not allowed; to
  go back, reset.
- **Reset to the original** at any time; every save and reset is written to the admin activity log, like the Texts
  tab. "Someone else changed it" protection as in the Texts tab.
- **Who**: admins and the super admin edit and use Try it; moderators see the texts read-only, no Try it.

## Try it

Before saving, the owner can see the draft in action, without saving it:

- **Chat**: type a question (English or Myanmar) and see his answer. It answers from a built-in sample book (fixed
  made-up entries, a budget near its limit, a goal in progress), never a real user's data.
- **Report**: "Try a weekly report" writes the weekly report from the sample book's week with the draft personality,
  then translates it with the draft Myanmar text, and shows English and Myanmar side by side so the owner can check
  they still match.
- Each try is a real AI call (a report try is two), through the normal provider setup, logged as AI usage with no
  user. A modest cap per admin (for example 30 tries an hour) stops runaway cost.

## Panel

My call: its own tab, "Ko Toe Pwar", rather than rows in the Texts tab, because the two texts are long and Try it
needs room. Each text has a large box, its character count, "Changed from the original" when it differs, Save, Reset
to original, and the shared Try it area below. Saving asks for confirmation (the panel's usual confirm dialog).

## Storage

Reuse the Texts tab's storage (`text_overrides` table, `text_overrides.py`: the 60-second cache refresh, versioned
save and reset, the logging). No migration. The prompts read the cached text, falling back to the default, so they
never wait on the database. How the two keys are encoded there (key names, the language column, whether they are
listed in the Texts tab or kept out of it) is left to the builder; they must not show up as ordinary rows in the Texts
tab.

## Non-goals and anti-goals

- Not editable: the accuracy rules, report structure, entry reading, the notification texts (the Texts tab has those).
- No per-user or per-plan personalities. No preset tone picker.
- Anti-goal: a personality edit must never change a figure, a currency or a report's sections. Anti-goal: the English
  and Myanmar report versions saying different things.
- No app release; server and admin panel only.

## Tests (with the fake AI)

- The saved personality text appears in the chat, weekly, monthly and custom report instructions; the saved Myanmar
  text appears in chat and the translation instructions; neither appears where the table says no.
- The locked rules come after the editable text in every one of them.
- Reset brings the default back; the defaults reproduce today's lines (the merged word list aside).
- Length cap, empty text, version conflict, moderator refused for save and Try it.
- Try it uses the draft, saves nothing, uses only the sample book, and respects the cap.

## Deploy

Server and admin panel. No migration, no app release.

## Left to the builder

The exact default wording assembled from today's lines, the sample book's contents, the key encoding, the Try-it cap
value, and how the prompt builders receive the cached texts.
