# Ko Toe Pwar in motion: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Tasks 2, 3 and 4 share no files
> and are built at the same time, each in its own worktree.

**Goal:** Ko Toe Pwar moves and speaks where people wait for the AI today, and at a few other moments.

**Spec:** `docs/ko-toe-pwar-motion/HANDOFF.md` (screens in `docs/ko-toe-pwar-motion/preview`), changed by "Owner's changes".

**Tech stack:** Flutter 3.32.1, Provider, flutter_svg, lottie 3.3.1.

## Owner's changes to the hand-off (these win)

1. Photo and voice can give 1 to 30 entries: the words fit many (`mascotRead(n)`), and he is small above a list.
2. In the chat he is smaller while thinking (100, not 140).
3. Repeating motions pause each round. Built into `Mascot(loop: true)`.
4. Error and limit pictures play once, then stand still (the hand-off's table says loop: don't).
5. Home card: he waves only the first time each day, and only on the greeting. "Continue chatting" keeps the small face.
6. A motion that plays once stops where its prop is still visible. Built in (`MascotMotion.restAt`).

## Global constraints

- Work only in your own worktree and only in your task's files. Texts are already in `localization_service.dart`
  (`mascot…` keys): don't edit that file, `mascot.dart`, `pubspec.yaml` or another task's files. If you need a change
  there, say so in your report.
- Theme colours only (`theme/app_theme.dart`), light and dark. Plain comments, like the code around them.
- He replaces the spinner or bar; never show both. One moving mascot on screen at a time.
- He never claims more than is true: nothing says "saved" before it is; no thumbs up when an amount is missing
  (`needsAmount`) or nothing was read; no light bulb or "I have an idea" when `usedAi` is false.
- Everything the screens can do today stays: rows, buttons, keys, labels, cancel, retry.
- No overflow at 360 x 640 in English and Myanmar, with text at 1.3, light and dark; pages still scroll.
- A repeating motion never settles: in tests of a waiting screen use `pump(duration)`, not `pumpAndSettle`, or set
  `disableAnimations`. Change an existing test only where the design changes what it checks; never weaken one to pass.
- Never commit `generated_plugin*` / `GeneratedPluginRegistrant.swift`. Never read `.env*`. Never push. Commit with
  `git commit -F <file>` and the trailer `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- Run only the tests of your screens (`flutter test --no-pub <files> -j 2`), not the whole suite: three run at once.

## Interfaces (Task 1, in `lib/widgets/mascot.dart`)

- `Mascot(MascotPose pose, {double size, MascotMotion? motion, bool loop = false, String? semanticLabel})`
- `Mascot.face({size})` still; `Mascot.talkingFace({size = 36})` nodding
- `MascotWait({required pose, required motion, required String title, String? subtitle, double size = 240})`: a whole
  waiting block (repeats, comes up after about 300 ms, read out, gets smaller on short screens). No padding of its own.
- `MascotSays({required pose, required motion, required String text, bool loop = false, double size = 120})`: him with a
  speech bubble at his right; gets smaller on short screens.
- `mascotSizeFor(context, size)`: for a bare `Mascot` larger than 120.
- `AfterAMoment({child})`, `speechBubble` (corners), `loadOfflineMascot()`.
- `AppLocalizations`: `mascotChecking`, `mascotFindingChat`, `mascotReadingPhoto`, `mascotCheckBeforeSaving`,
  `mascotRead(int n)`, `mascotListening`, `mascotWritingDown`, `mascotBudgetWorking`,
  `mascotBudgetLooking(String currency, int months)`, `mascotBudgetIdea`, `mascotBudgetFailed`, `mascotWeekWorking`,
  `mascotMonthWorking`, `mascotInsightsReady`, `mascotNoInsightsTitle`, `mascotNoInsightsBody`, `mascotReportWriting`,
  `mascotReportLeave`, `mascotReportReady`, `mascotOffline`, `mascotGoalDone`.

## Task 1: the shared part (built by the lead)

`lib/widgets/mascot.dart`, `assets/mascot/motions/`, the texts, `test/mascot_motion_test.dart`.

## Task 2: chat, Home card, start-up error

**Files:** `lib/screens/ai/ai_chat_screen.dart`, `lib/screens/home/home_screen.dart`, `lib/main.dart`; tests
`mascot_chat_test.dart`, `mascot_dashboard_test.dart`, `mascot_errors_test.dart` (only its start-up error part) and
other chat / home tests that need it.

- Welcome (`_buildEmptyState`): `aibuddyHappy` + `mingalaba`, once, 180 through `mascotSizeFor`.
- Thinking (`showBusy`): `MascotSays(aibuddyHappy, thinking, loop, size 100, mascotChecking)` in place of the face, the
  bubble and the dots, wrapped in `AfterAMoment`; no time under it. Keep the key `chat-busy-dots` on it. Remove
  `_busyDots` and whatever only it used.
- Answering (the streaming reply with text): `Mascot.talkingFace(size: 36)`; finished replies keep the still 26 face. The
  bubble must not move sideways when the answer finishes: give both faces the same 36 wide place.
- Reply bubbles take `AppTheme.trackFor(context)`.
- Opening (`isLoading`): `MascotWait(aibuddyHappy, search, mascotFindingChat, size 260)`, centred, scrolls if short.
- Home card (`_buildChatTeaser`): with messages, or while it is not yet known whether there are any (history loading or
  not asked for yet), exactly today's card. Only when the history is known to be empty: the greeting, with him at the
  right, 120 through `mascotSizeFor`, and without the small face. He waves (`wave`, once) the first time this is seen on
  a calendar day (`SharedPreferences` key `mascot_waved_on`, value `yyyy-MM-dd` local), otherwise he is still
  (`aibuddyHappy`). A rebuild or coming back to Home doesn't wave again. If the history failed to load, today's card.
- Start-up error (`main.dart`, `sessionRestoreError`): `forError` pose with `shrug` for `offlineSad` and `oops` for
  `oopsSad`, once, 160 through `mascotSizeFor`; the page's own texts stay.
- `main.dart`: call `loadOfflineMascot()` once, unawaited, after the first frame.

## Task 3: photo and voice

**Files:** `lib/screens/transactions/image_input_screen.dart`, `voice_input_screen.dart` (and `read_entries.dart` only if
a shared piece belongs there); their tests.

- Reading a photo (`_buildScanningPlaceholder`): `MascotWait(aibuddyHappy, scan, mascotReadingPhoto,
  mascotCheckBeforeSaving, size 220)` in the same box, no icon, no bar. Inside `_buildAddAnother`: size 120.
- Read: one entry → `MascotSays(aibuddyHappy, like, mascotRead(1), size 110)` above the card. A list → the same, size 72,
  above the list, with `mascotRead(entries.length)`. Shown only when no entry has `needsAmount` and nothing is being read;
  it goes once an entry was changed, saved or marked as sent before. "Add another": it plays again only for a new
  reading, never on a rebuild. The Save button must be no further down than today by more than his height.
- Voice, listening (`_isRecording`): `Mascot(aibuddyHappy, earflap, loop, 260 through mascotSizeFor)`, `mascotListening`
  (18, w700) and the existing `canDescribeMultiple…`-type line if the app has one, above the same red stop button made
  smaller (88) and without its pulse; "Recording… Tap to stop" and the language choice stay. Inside "add another": 140.
  The stop button must be on screen without scrolling at 360 x 640.
- Voice, writing (`_isProcessing`): `MascotWait(aibuddyHappy, checklist, mascotWritingDown, mascotCheckBeforeSaving, size
  260; 140 inside "add another")` in place of the big button, the text under it and the spinner. The transcription card
  stays. The language choice is hidden while writing.
- Voice, read: like the photo.
- Before recording: today's screen, unchanged.

## Task 4: budget ideas, insights, reports, limit sheet, welcome guide, goal

**Files:** `lib/screens/budgets/ai_budget_suggestion_screen.dart`, `lib/screens/budgets/` create-budget screen (only the
"Ask Ko Toe Pwar" card's icon → `Mascot.face`), `lib/screens/insights/insights_screen.dart`,
`custom_insight_report_screen.dart`, `lib/widgets/plan_limit_sheet.dart`, `lib/screens/welcome/welcome_guide_screen.dart`,
`lib/screens/goals/goal_detail_screen.dart`; their tests (`mascot_upgrade_goal_test.dart`, the budget part of
`mascot_errors_test.dart`, `custom_insights_screen_test.dart`, welcome and plan-limit tests).

- Budget, working: `MascotWait(budgetpieHappy, calculate, mascotBudgetWorking, mascotBudgetLooking(currency, months asked
  for), size 260)`, scrolls if short.
- Budget, ready: `MascotSays(ideaHappy, idea, mascotBudgetIdea, size 120)` first in the content, only when `usedAi`.
- Budget, failed: `forError` pose with `shrug` / `oops` once, 200 through `mascotSizeFor`; title `mascotOffline` for a
  connection error, else `mascotBudgetFailed`; not in red; the error text and the button stay.
- Insights, working: `MascotWait(ideaHappy, chart, mascotWeekWorking / mascotMonthWorking, thisMayTakeFewSeconds, 260)`.
- Insights just written (a generation that finished while this screen was open, not stored ones being opened):
  `MascotSays(ideaHappy, celebrate, mascotInsightsReady, size 110)` above them, once.
- Insights, none yet: `ideaHappy` + `idea` once, 200 through `mascotSizeFor`, `mascotNoInsightsTitle` / `Body`. The buttons
  stay.
- Insights and report, failed: as in Budget; keep the report's own error text; `mascotOffline` as the title only for a
  connection error.
- Report, pending: `MascotWait(ideaHappy, laptop, mascotReportWriting, mascotReportLeave, size 220)` in its card.
- Report, ready: `MascotSays(ideaHappy, celebrate, mascotReportReady, size 110)` under the header card, only when this
  screen saw the report pending and then ready.
- Limit sheet: only for "limit reached" (not locked, not cost cap): `Mascot(aibuddyHappy, sleepy, once, 140 through
  mascotSizeFor)`, centred, in place of the hourglass circle. The other two keep their icons. Everything else stays.
- Welcome guide: hello `mingalaba` once, 260; reminder `reminder` once, 160; ready `quickadd` once, 260; all through
  `mascotSizeFor`; same poses as now. The accounts page is unchanged. The Next button stays on screen at 360 x 640.
- Goal reached (`_buildHeader`): `trophyJoy` + `trophy` once, 160 through `mascotSizeFor`, with `mascotGoalDone` (20, w700)
  under him.

## Review focus

- An answer or reading that comes back in under 300 ms: no flash of him, no jump of the page.
- Leaving a screen, or the app going to the background, while he moves: no error, no work left running.
- The keyboard open in the chat while he thinks: the question and his bubble are both visible at 360 x 640.
- 30 entries from one photo, one of them without an amount: no thumbs up, no "Done!".
- Animations off on the phone: every screen above still reads right.
