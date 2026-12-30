# Ko Toe Pwar in motion: handoff

Ko Toe Pwar is the AI in the Toe Pwar app. Today he is a set of still pictures, and while the AI works people see
spinners, progress bars and dots. This design makes him move and speak in those moments instead.

The live design is at https://claude.ai/artifact/QtA8s6yk8GD514mjmybj4M (private to the owner). This folder is a copy, so
it can be read while building. Nothing here has been built yet.

## The files

- `preview/*.png`: pictures of all 23 screens, one per row of the canvas. Look at these first.
- `screens/*.dc.html`: one file per screen, plain HTML with inline styles. Read them for layout, words, sizes and
  colours. They only open fully on the canvas (they need its `support.js`). `motion/x.svg` in them is `lottie/...x.json`
  here; `motion/face.svg` is the app's `assets/mascot/face.svg`.
- `screens/Main.dc.html` is the working chat: its script shows the order welcome, thinking, answering, done.
- `lottie/*.json`: the 20 motions used, 400 x 500, 30 fps, transparent, about 680 KB together. They come from the
  mascot pack in `Claude outputs/`, which git ignores.

## The rules

1. **Big while he works, small while he talks.** Full body during a wait; his round face beside a reply.
2. **One moving mascot on screen at a time.** Finished replies and the chat's top bar keep the still face.
3. **Waits loop. Everything else plays once and stops:** both waves, thumbs up, light bulb, confetti, trophy.
   The canvas loops them all only so they can be seen.
4. **He replaces the spinner or bar** on the screens below; don't show both.
5. **He never claims more than is true.** See "Be careful with".
6. **Animations off** (`MediaQuery.disableAnimationsOf(context)`): show him still. The words carry the meaning.
7. **Tiny spinners stay:** the pending row in the custom insights list, the မြန်မာ toggle, and buttons.
8. **Empty pages keep the still picture** (goals, transactions, budgets, notifications, no custom insights), except
   "No insights yet".

## Screen by screen

All paths are under `frontend/lib/`. "Size" is his height in logical pixels; width is 4/5 of it.

| Screen file | Where in the app | Replaces | Motion | Plays | Size |
|---|---|---|---|---|---|
| `Main` (welcome) | `screens/ai/ai_chat_screen.dart` `_buildEmptyState` | still `aibuddyHappy` | `mingalaba` | once | 180 |
| `ChatThinking`, `ChatDark` | same file, `_buildMessageBubble` when `showBusy` | `_busyDots` | `thinking` | loop | 140 |
| `ChatAnswering` | same file, the streaming reply | still face, 26 | `nod`, cropped to his face | loop | 36 |
| `ChatOpening` | same file, `chatProvider.isLoading` | spinner | `search` | loop | 260 |
| `HomeCard` | `screens/home/home_screen.dart` `_buildChatTeaser` | still face, 32 | `wave` | once | 140 |
| `PhotoReading` | `screens/transactions/image_input_screen.dart` `_buildScanningPlaceholder` | icon and bar | `scan` | loop | 220 |
| `PhotoDone` | same file, `_buildExtractedResult` | nothing | `like` | once | 130 |
| `VoiceListening` | `screens/transactions/voice_input_screen.dart` `_buildRecordingArea`, `_isRecording` | big pulsing button | `earflap` | loop | 260 |
| `VoiceWriting` | same, `_isProcessing` | icon and spinner | `checklist` | loop | 260 |
| `BudgetIdeas` | `screens/budgets/ai_budget_suggestion_screen.dart` `_buildLoadingState` | icon and bar | `calculate` | loop | 260 |
| `BudgetReady` | same, `_buildSuggestionContent` | nothing | `idea` | once | 140 |
| `InsightsWriting` | `screens/insights/insights_screen.dart` `_buildLoading` | spinner | `chart` | loop | 260 |
| `NoInsights` | same, `_buildEmpty` | still `ideaHappy` | `idea` | once | 240 |
| `CustomReport` | `screens/insights/custom_insight_report_screen.dart`, `report.isPending` | `_statusCard` spinner | `laptop` | loop | 240 |
| `ReportReady` | same, when a report becomes ready | nothing | `celebrate` | once | 140 |
| `NoConnection` | everywhere `MascotPose.forError` gives `offlineSad` | still picture | `shrug` | loop | 240 |
| `SomethingWrong` | everywhere it gives `oopsSad` | still picture | `oops` | loop | 240 |
| `LimitReached` | `widgets/plan_limit_sheet.dart`, limit reached | hourglass icon | `sleepy` | loop | 200 |
| `WelcomeHello` | `screens/welcome/welcome_guide_screen.dart`, hello | still `aibuddyHappy`, 180 | `mingalaba` | once | 320 |
| `WelcomeReminder` | same, reminder | still `mailHappy`, 120 | `reminder` | once | 240 |
| `WelcomeReady` | same, ready | still `quickaddJoy`, 180 | `quickadd` | once | 320 |
| `GoalDone` | `screens/goals/goal_detail_screen.dart` `_buildHeader`, achieved | still `trophyJoy`, 110 | `trophy` | once | 240 |

Moments with no screen of their own:
- Voice entry finished: like `PhotoDone`.
- Weekly or monthly insights ready: like `ReportReady`, only when they were just written, not when stored ones open.
- "Ask Ko Toe Pwar for a budget" card on Create Budget: his still face in place of the sparkle icon.

Drawn simply, so keep the app's own version: the Home card stays where it is on Home; photo, budget and goal screens keep
all their rows and buttons; the chat keeps its book chip, mode switch and usage line; the limit sheet keeps its feature name.

## His words

New English lines, for `services/localization_service.dart`. **The Myanmar versions are not written: ask the owner, or
draft them and mark each `// needs native review`, as the file already does.** Until then a Myanmar user must never see
an English line.

| Where | New line |
|---|---|
| Chat, thinking | Let me check your entries… |
| Chat, opening | Let me find where we left off… |
| Photo, reading | I'm reading your photo… |
| Photo and voice, under it | You can check everything before it's saved. |
| Photo, done | Done! Please check it before you save. |
| Voice, listening | I'm all ears… |
| Voice, writing | Let me write that down… |
| Budget, working | I'm working out a budget that fits you… / Looking at your {currency} spending from the last {n} months |
| Budget, ready | I have an idea! Here's a budget for you. |
| Insights, working | I'm going through your week… (monthly: your month…) |
| Custom report, working | I'm writing your report… / You can leave this page. I'll keep writing. |
| Custom report, ready | Your report is ready! Here's what I found. |
| No insights yet | I don't have any insights for you yet / Add transactions and goals, and I'll have something to tell you. |
| No connection | I can't get online |
| Budget failed | Sorry, I couldn't finish your budget ideas |
| Goal finished | You did it! |

Everything else in the designs is text the app already has. `ChatDark` uses the existing Myanmar `aiIsResponding`; use it
for Myanmar until "Let me check your entries…" has its own. Don't change `aiIsResponding`, `helloAi` or `aiMoneyHelper`:
`test/ko_toe_pwar_strings_test.dart` pins them. All amounts, dates, receipts, goals and report text are made up.

## Look

Use the theme (`theme/app_theme.dart`), light and dark; don't copy hex values. His speech bubble is the chat's reply bubble
(18 radius, 6 at the bottom left) filled with `AppTheme.trackFor(context)`. Reply bubbles in the chat get that fill too, so
they read as his speech. Beside the bubble he stands at the left, with the bubble level with his body.

## Building it

- `flutter pub add lottie`. Copy the files to `frontend/assets/mascot/motions/` and list that folder in `pubspec.yaml`
  (`assets/mascot/` does not include subfolders).
- `flutter_svg` shows SVGs as still pictures: use the Lottie files.
- Suggested shape: give the existing `Mascot` widget (`widgets/mascot.dart`) an optional motion and a play-once flag, and
  keep its `pose`. The pose is then what shows if a motion can't load, and the tests that look for
  `Mascot` with a pose keep working.
- The moving face: clip a circle from the `nod` file, the square x 68, y 44, 264 x 264 of its 400 x 500, on mint
  `#BFE6D3`. That matches `assets/mascot/face.svg`.
- Reserve his box before the file loads, so nothing jumps.
- On short screens and with large text, shrink him before anything is cut off; the pages must still scroll.
- Mark waiting text as a live region for screen readers. He himself is decorative.
- Fast answers: wait about 300 ms before showing him, so he doesn't flash.

## Be careful with

- **Photo done is not saved.** Don't use the pack's `saved` motion there: its green tick would say the entry is stored.
- **Photo done, but the amount is missing** (`needsAmount`) or nothing was read: no thumbs up and no "Done!". Keep today's
  screen.
- **Budget from the rules** (`usedAi` is false): it isn't his idea. No light bulb, no "I have an idea!".
- **"Your report is ready!"** only the first time a report that was pending is seen ready, not on every opening.
- **Limit sheet:** `sleepy` is for "limit reached". When the feature isn't in the plan, or the cost cap is hit, keep the
  app's title and text; don't suggest he only needs a rest.
- **Voice:** the recording must still stop with one tap, and the button keeps its label.

## Tests

- A looping animation makes `pumpAndSettle` time out. `mascot_errors_test.dart` and other tests use it on screens that will
  now loop. Turn animations off there (`disableAnimations`), or pump fixed times.
- These check the still pictures or their sizes and will need changes: `mascot_chat_test.dart` (welcome height 110 to 130),
  `mascot_dashboard_test.dart` (the face in the chat card), `mascot_upgrade_goal_test.dart` (trophy height 100 to 140),
  `mascot_errors_test.dart`.
- `mascot_states_test.dart` covers the empty pages, which don't change.
- Add tests for: animations off, play once stops, `usedAi` false, `needsAmount`, and no overflow at 360 px in English and
  Myanmar, light and dark.

## Suggested order

1. The widget, the files and its tests.
2. The chat (thinking, answering, opening, welcome).
3. Photo and voice.
4. Budget ideas, insights, custom reports.
5. Errors and the limit sheet.
6. Home card, welcome guide, goal finished.
