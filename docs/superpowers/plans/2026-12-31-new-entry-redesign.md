# New entry redesign: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Tasks 2, 3 and 5 share no files
> and may be built at the same time, each in its own worktree.

**Goal:** New entry, "Edit details", Edit transaction and Split entry get the simpler form the owner chose: the keypad and
Save always in sight, categories as tiles, everything else in one small card.

**Spec:** `docs/new-entry-redesign/HANDOFF.md`; pictures in `docs/new-entry-redesign/preview`; layout, words and behaviour in
`screens/Main.dc.html` and `screens/Split.dc.html`. Changed by "Owner's changes".

**Tech stack:** Flutter 3.32.1, Provider. No server change.

## Owner's changes to the hand-off (these win)

1. **The existing icons stay.** The section "Icons" and its map are dropped. Tiles and the full list show
   `iconForCategory(main's icon key, main's name)`.
2. **A middle size**, so that phones with about 720 to 750 px keep both rows of tiles. Built into `EntryFormPage`.
3. **A computer's keyboard types the amount** on all these screens (`AmountKeyboard`, built into `EntryFormPage`; Split
   wraps its own page in it).
4. **Voice and scan keep their round tonal backgrounds** in the title bar.
5. **A locked entry looks locked:** no Outflow/Inflow switch and no currency arrow (`EntryFormPage.locked`).

## Rulings

- In Edit the currency can only be converted, so its currency button opens the convert dialog at once: no panel with a
  single choice.
- "Pick a date" opens the usual date picker. Tapping the amount does nothing any more: the keypad is in sight.
- `saveEntriesButton`, `offLabel`, `todayLabel`, `doneLabel`, `yearly`, `tryAgain`, `searchNoMatch` ... exist: use them.
  The new texts are already in `localization_service.dart`: `moreLabel`, `addAnotherShort`, `noteLabel`, `addNoteHint`,
  `yesterdayLabel`, `pickDateLabel`, `searchCategories`.
- A server message that says what is wrong with an entry stays in the line above the keypad until the entry is changed or
  saved; it is not also shown as a snackbar.

## Global constraints

- Work only in your own worktree and in your task's files. If you need a change in another task's file, say so in your report.
- Theme colours only (`theme/app_theme.dart`), light and dark. Plain comments, like the code around them.
- **What is saved does not change.** Keep everything under "Keep all of this" in the hand-off. A test about what is saved
  should not need to change; one that fails because a control moved should follow it. Never weaken a test to pass.
- Keep the existing `ValueKey`s where the control still exists.
- Nothing overflows at 320 x 568, 360 x 640, 360 x 740 and 390 x 844, in English and Myanmar, with text at 1.0, 1.3 and 2.0.
- Everything that can be tapped has a screen reader name; what is chosen is announced as selected.
- Remove what is no longer used (code, strings in both languages, and tests of removed helpers).
- Never commit `generated_plugin*` / `GeneratedPluginRegistrant.swift` or `test/zz_*`. Never read `.env*`. Never push.
  Commit with `git commit -F <file>` and the trailer `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`; stage files
  by name.
- Run only the tests of your screens (`flutter test --no-pub <files> -j 2`), and `flutter analyze` on what you changed.

## Interfaces (Task 1)

- `utils/amount_typing.dart`: `deleteKey`, `lastKeypadRow(decimals)`, `typeAmount(text, key, {decimals})`, `shownAmount`,
  `typedAmount`, `amountAsTyped(amount, currency)`, `trimAmountTo(text, currency)`. (`formatStoredAmount` in `utils/money.dart`
  is today's `_formatReadAmount`.)
- `utils/usual_categories.dart`: `usualCategories({categories, type, recent, count = 7})`, `shownTiles`.
- `widgets/entry_form.dart`: `EntryFormPage(...)`, `EntryFormPage.locked(...)`, `EntryCell({icon, label, value, valueColor,
  trailing, onTap})`, `EntryNotice({key, kind, icon, text, value, onTap, actionLabel, onAction})`, `EntrySideButton`,
  `EntryDock` (with `above`), `EntrySizes`, `AmountKeypad`, `AmountKeyboard({decimals, onKey, onEnter, child})`,
  `CurrencyButton`; keys `EntryFormPage.saveKey` / `currencyKey` / `moreKey` / `tileKey(pick)`, `keypad-<label>`,
  `amount-display`.
- `widgets/entry_sheet.dart`: `showEntrySheet<T>(context, {title, builder, scrolls = true, heightFactor})`, `SheetOptions`,
  `SheetOption({icon, label, selected, onTap})`, `SheetDoneButton`. Every panel of these screens uses them.
- `AccountPickerField(asCell: true, whyWallet: ...)`: the account as a cell of the card, with its loading and retry states.
- `AppTheme.keyFor(context)`.

## Task 1: the shared parts (built by the lead)

`utils/amount_typing.dart`, `utils/usual_categories.dart`, `widgets/entry_form.dart`, `widgets/entry_sheet.dart`, the switch in
`widgets/entry_form_parts.dart`, `AccountPickerField.asCell`, the texts, `test/entry_form_test.dart`.

## Task 2: the panels (category list, date, repeat, note)

**Files:** `lib/widgets/category_sheet.dart`, `lib/widgets/recurrence_settings.dart`, new `lib/widgets/date_sheet.dart`,
`lib/widgets/note_dialog.dart`, `lib/screens/repeats/repeat_screen.dart` (only `_editSchedule`, and its category panel if it can
use `showCategorySheet` without losing anything); tests `category_sheet_test.dart` (new), `recurrence_settings_test.dart`,
`category_names_test.dart`, `category_ids_test.dart`, `repeats_screen_test.dart`.

**Produces:**
- `showCategorySheet` with today's signature and answers, but one step (hand-off "Full list", pictures `CategorySheet`,
  `Search`, `NoMatch`): search field, then every group with its categories as chips of at least 44, each with the group's icon;
  the chosen one solid. The search takes the English and Myanmar names and the group's name, without regard to case and to
  blanks at the ends. Loading (spinner), "No categories" and "Nothing matches ..." stay or come. The search field does not take the
  focus when the panel opens (no keyboard over the list on a phone), and the panel stays usable with the keyboard open.
- `showDateSheet(context, {required DateTime date}) -> Future<DateTime?>`: Today, Yesterday (ticked when it is that day), and
  "Pick a date" (ticked with the date when it is another day) which opens the usual picker with today's bounds. Answers go through
  `pickedDay`, so the day that is there keeps its time.
- `showRepeatSheet(context, {TransactionRecurrence? initial, required DateTime date, bool canBeOff = true, required
  ValueChanged<TransactionRecurrence?> onChanged})`: the new look of `RecurrenceSettings` (pictures `Repeat`, `RepeatWeekly`,
  design script `isRepeat`): chips Off, Daily, Weekly, Monthly, Yearly; day of the week, day of the month, or month and day as
  chips; end date (can be taken away again); the next five dates; Done. What it gives to `onChanged` is what
  `RecurrenceSettings` gives today for the same choices. `canBeOff: false` for the repeat screen: no Off.
- `showNoteDialog` becomes a panel with the same answers and limit, titled `noteLabel` with `addNoteHint`. It is above the
  keyboard, and Save is still needed to take the text over; leaving it without Save changes nothing.

## Task 3: New entry and "Edit details"

**Files:** `lib/screens/transactions/add_transaction_screen.dart`, `lib/widgets/added_entries.dart`,
`lib/widgets/for_whom_picker.dart` (a cell), `lib/widgets/entry_form_parts.dart` (`CurrencyPill` goes when unused), and the
tests that build the screen.

- The page is `EntryFormPage`; the pictures `Filled`, `FromMore`, `Family`, `Several`, `Loading`, `Saving`, `NoAmount`,
  `Missing`, `Failed`, `ReadOnly`, `WalletOnly`, `FirstTime`, `CheckRead` and the hand-off's "Behaviour" are the requirement.
- Tiles: `usualCategories` with `TransactionProvider.transactions`, only when the entry goes to the app's current book; decided once per type
  when the categories arrive, and again when the chip moves to the other book. A failed read: only More, which reads again.
- The line above the keypad, the first that applies: failed save ("Try Again"), an entry that was sent before (`SentBeforeNote`'s
  words, no button), read-only family, the entries that were added (key `added-entries`, total, opens the list). When some
  added entry `isMarked`, the line shows it as today's bar does.
- Save: pale until there is an amount and a category; early it says what is missing beside it, without a snackbar; both
  messages go when the thing is filled in. Label: `Save`, `Save {n} entries` (`saveEntriesButton`, the form counts when it is used),
  `Update`, `Add to list`. Add another has key `add-another-entry`.
- "Clear this entry" (`add-clear`) has no place in the design. Keep the function: a small button in the title bar where voice and
  scan were (they are hidden once entries were added), only then, with its name for screen readers and as a tooltip.
- Currency panel: `CurrencyDirectory.choices(own: _ownCurrency)` inside a `CurrencyListBuilder`, then "Convert Currency" with today's checks.
- Details: Paid from | Date; Note | Repeat; family: Paid from | Date, For whom | Repeat, Note (no Repeat: For whom | Note). A draft
  has no account and no repeat: Date; Note (family: Date; For whom | Note). Date reads Today / Yesterday / `AppDates.full`.
  Repeat reads Off or the short name.
- Several entries of a family with another account picked: `AccountPickerField(asCell, walletOnly: true, whyWallet:
  severalFromWallet(name))`; `WalletOnlyNote` leaves the form.

## Task 4: Edit transaction (after Tasks 2 and 3)

**Files:** `lib/screens/transactions/edit_transaction_screen.dart` and its tests.

- Pictures `Edit`, `EditDark`, `Delete`, `Locked`. The same page: back arrow, delete in the title bar, `Split` (key `entry-split`)
  beside Save, "Part of a repeat · Monthly" (key `entry-part-of-repeat`) as the line above the keypad unless a save failed.
- All of today's rules for the account (`PaidByLine`, `WalletLine`, picker), who may change what, the converting, the hidden
  category, and what the delete panel says. The lines that can't be changed are cells without a tap.
- Locked: `EntryFormPage.locked`, the category as the first line of the card, "added by" and the reason under it.

## Task 5: Split entry

**Files:** `lib/screens/transactions/split_entry_screen.dart`, `lib/widgets/entry_rows.dart`, `test/split_entry_test.dart`,
`test/support/entry_rows_support.dart`.

- Picture `Split`, `screens/Split.dc.html`. The total and what is left (`splitLeft`, `splitOver`, `splitDone`), a bar with one
  part of colour per line, a line per part (category; note; amount), "Add a part" (key `split-add-part`), and an `EntryDock` with
  "Make this part ..." (key `split-take-rest`) in `above`. The chosen part has a jade edge; its amount is what the keypad types.
- A part can still be removed while there are more than two (its key stays), which the picture leaves out.
- Only a kyat entry that already has cents may type them (`allowsHundredths`): then the keypad shows the dot.
- Save is solid only when nothing is left and every part has a category and an amount; early it marks what is missing.
- `AmountKeyboard` round the page; text fields go. Short pages and large text scroll like the entry form.
- Remove from `entry_rows.dart` what only Split used and no longer needs.

## Task 6: whole-branch check (lead)

All app tests in two halves, analyze, the web build, the pictures at 320, 360 x 640, 360 x 740, 390 x 844 and a wide window, light and
dark, English and Myanmar, text 1.3 and 2.0; `integration_test/flows` follow the moved controls; the final review.
