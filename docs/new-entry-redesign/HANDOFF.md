# New entry redesign: handoff

A simpler New entry screen, and the screens that share its form: Edit transaction, "Edit details" (correcting what Ko Toe
Pwar read) and Split entry. The owner chose this layout. **Nothing here has been built yet.**

The live design is at https://claude.ai/artifact/1ttw5dWvTn99ntgnv9rP7N (private to the owner). This folder is a copy, so
it can be read while building.

## The files

- `preview/*.png`: pictures of all 35 screens. **Look at these first.** They were drawn with a stand-in font; the app
  keeps Manrope and Noto Sans Myanmar. `Before` is today's screen, for comparison.
- `screens/Main.dc.html`: the whole form, as one component with a script. It is the source for layout, sizes, colours,
  words and behaviour. The other files mostly show it in one state: `start="edit"` points to `START.edit` in its script.
- `screens/Split.dc.html`: the split screen.
- The `.dc.html` files only run on the canvas (they need its `support.js`). Read them; don't ship them.

Amounts, names and entries in the pictures are examples.

## Why it changes

Today about ten controls compete, in several styles, and the keypad starts below the note and repeat rows, far from the
amount it types. Save is at the top, away from the thumb.

## The layout, top to bottom

1. **Title bar:** close, "New entry", voice, scan. **Save leaves the title bar.**
2. **Outflow / Inflow**, full width.
3. **Family members only:** the "Adding to: ..." chip.
4. **Amount**, with one currency button before it. It replaces the currency chips and the convert icon.
5. **Category:** seven tiles and "More" (two rows of four).
6. **Details card:** Paid from | Date, then Note | Repeat.
7. **Bottom panel, always in sight:** keypad, then "Add another" and Save.

The amount takes the spare height. The keypad and Save never scroll away.

## Behaviour

**Category tiles**
- One tap picks. The picked tile is solid jade.
- **More** has four small icons and the word "More", no number (the owner asked for none). It opens the full list.
- A category picked in the full list takes the **last tile before More**; the other tiles stay where they are. See
  `FromMore`. Picking one of the usual tiles brings the replaced one back.
- Which tiles to show: the person's recent categories. `TransactionProvider.transactions` holds Home's recent, unfiltered
  entries: take the categories of the chosen type from it, the most used first, then the newest. Fill the rest with the
  defaults in `RECENT` in `Main`. That list is of the app's current book, so use only the defaults when the chip points to
  the other book. Decide the tiles once per form and type, so they don't move while someone is typing.
- Never call them "most used" on screen: it is only what is loaded.

**Full list (`CategorySheet`)**
- One step instead of two: a search field, then every group with its categories, each with its own icon. Search matches
  the English and Myanmar names, and the group's name.
- `showCategorySheet` is also used by other screens (Split's rows, for one). Check every caller before changing it, and
  keep its loading and "No categories" states.

**Currency button:** opens the currencies and "Convert Currency" (today's dialog). Picking another currency re-picks the
account and trims decimals, as now. **In Edit, today's form changes the currency only by converting: keep that, and offer
only Convert there.**

**Keypad:** a currency without decimals shows `000` where `.` is (today `.` does nothing for kyat). One with decimals
keeps `.`. `000` on an empty amount types nothing, and it follows the 12-digit limit.

**Date and Repeat are separate** (the owner asked for this). Date is Today, Yesterday or a picked date. Repeat opens its own
sheet (`Repeat`, `RepeatWeekly`): Off to Yearly, then the day of the week, the day of the month, or the month and day, then
the end date and the next five dates. It is a new look for `RecurrenceSettings`; what it saves stays the same. The cell shows
"Off" or the short name.

**Save**
- Pale until there is an amount and a category, then solid jade. **It can always be tapped:** early, it says what is
  missing. No amount: "Please enter an amount" under the amount. No category: "Choose a category" in red, right of the
  "Category" label. No snackbar for these two.
- With other entries added it reads "Save 3 entries" (the one in the form counts too).
- A failed save shows a red line above the keypad with "Try Again" (`Failed`), with the server's message when there is one.
  Let long messages wrap.

**Add another**
- Beside Save. Hidden while Repeat is on; Repeat is hidden once entries were added. Both are today's rules.
- Added entries show as a line above the keypad, "2 entries  -Ks7,000", which opens the list (`AddedList`). Keep what
  today's list has and the picture leaves out: remove, the account, and the sign for "may be saved already".

**Waiting and special cases**

| Screen | When | What shows |
|---|---|---|
| `Loading` | the categories are being read | grey tiles that can't be tapped; More still opens the list, with its spinner. If reading failed: only More, which tries again. Everything else works meanwhile. |
| `Search`, `NoMatch` | typing in the full list | only what matches, or "Nothing matches ..." |
| `Saving` | `showsSpinner` | a spinner in Save; it ignores taps |
| `NoAmount`, `Missing` | Save tapped too early | the message beside what is missing |
| `ReadOnly` | the entry would go to a read-only family | the reason above the keypad, Save pale, no Add another and no Repeat. The chip still switches to Personal. |
| `WalletOnly` | several family entries, after another account was picked | "Family wallet" in gold in the card; the account sheet says why. Replaces `WalletOnlyNote` on the form. |
| not drawn | an entry that may be saved already (`SentBeforeNote`, `isMarked`) | the same place and shape as `Failed`, without "Try Again"; keep today's words |

Only one line shows above the keypad at a time: a failed save first, then read-only, then the added entries.

**Family book:** the card has three lines (Paid from | Date, For whom | Repeat, Note), so there is one row of tiles: three
and More.

**No account yet:** the cell reads "Add account" in jade.

## The other screens

| Screen | What it is | Notes |
|---|---|---|
| `Edit`, `Delete` | `edit_transaction_screen.dart` | Same form. Back arrow, delete in the title bar, **Split** beside Save. An entry of a repeat has the line "Part of a repeat · Monthly". The delete sheet keeps today's words, with the family and repeat notes. |
| `CheckRead` | `AddTransactionScreen` with a `draft` | Title "Edit details", button "Update". No voice, scan, account, repeat or Add another. With `forReview` the button is "Add to list". |
| `Locked` | Edit, when `canChange` is false | Read only: no keypad, no Save, the category as a line in the card, and the reason below. Also for a read-only family. |
| `Split` | `split_entry_screen.dart` | A bar for how much is divided, one line per part, "Make this part ..." above the keypad. Each part has its own note. The keypad replaces the text fields. Save works only when nothing is left. |

## Sizes and colours

Logical pixels. Use the theme's own colours; the hex values in `Main` (`LIGHT`, `DARK`) are the same ones.

| Part | Size |
|---|---|
| Side margin | 16; bottom panel 12 |
| Title bar | 56, title 18 / w700 |
| Outflow / Inflow | 44 high, radius 14 |
| Amount | 54 / w800; 44 on fuller screens; 38 from 10 characters; 28 from 13 |
| Currency button | 44 high, radius 22 |
| Tile | 76 high (70 on fuller screens), radius 16, gap 8, icon 24, label 12 / w600, two lines at most |
| Details cell | 54 high, icon 20, label 11, value 14 |
| Bottom panel | radius 24 on top, padding 12 / 12 / 16 |
| Key | 48 high, radius 14, gap 8, 22 / w600 |
| Save, Add another | 52 high, radius 20 |

"Fuller" means: the family book, added entries, part of a repeat, or a failed save.

Two colours are new, for the keys on the white panel: `#EEF4F1` light, `#222C27` dark. Outflow amounts stay red and inflow
amounts jade.

**When there is less height** (`SmallPhone`, a 360 x 640 phone): one row of tiles (three and More), no "Category" label,
title bar 48, switch 36, tiles 64, cells 46, keys 42, Save 48. Choose by the height that is left, not by the device.
**With still less** (landscape, text x2) the part between the amount and the bottom panel scrolls, and in the smallest cases
everything does, as today. Large text was not drawn: test 320 wide, Myanmar and text x2, as the project asks.

## Icons

Every category gets its own icon, the same in the tiles and in the full list. All are Flutter's built-in `Icons`, so nothing
is added to the app. Put the map in `utils/category_icons.dart`, by the English sub-category name, and fall back to today's
`iconForCategory` (the main category's icon) for any category that is not here. Check that each name exists in the Flutter
version in use.

| Category | `Icons.` |
|---|---|
| Groceries | `shopping_cart_rounded` |
| Restaurants | `restaurant_rounded` |
| Fast Food | `fastfood_rounded` |
| Coffee & Snacks | `local_cafe_rounded` |
| Alcohol | `local_bar_rounded` |
| Rent | `home_rounded` |
| Mortgage | `real_estate_agent_rounded` |
| Electricity | `bolt_rounded` |
| Water | `water_drop_rounded` |
| Gas | `local_fire_department_rounded` |
| Internet | `wifi_rounded` |
| Mobile Phone | `smartphone_rounded` |
| Home Maintenance | `handyman_rounded` |
| Fuel | `local_gas_station_rounded` |
| Public Transport | `directions_bus_rounded` |
| Taxi | `local_taxi_rounded` |
| Vehicle Maintenance | `car_repair_rounded` |
| Vehicle Insurance | `car_crash_rounded` |
| Parking | `local_parking_rounded` |
| Toll Fees | `toll_rounded` |
| Clothing | `checkroom_rounded` |
| Footwear | `directions_walk_rounded` |
| Accessories | `watch_rounded` |
| Electronics | `devices_rounded` |
| Home Supplies | `cleaning_services_rounded` |
| Furniture | `chair_rounded` |
| Movies & Streaming | `movie_rounded` |
| Games | `sports_esports_rounded` |
| Music | `music_note_rounded` |
| Events & Concerts | `confirmation_number_rounded` |
| Hobbies | `palette_rounded` |
| Subscriptions | `subscriptions_rounded` |
| Doctor Visits | `medical_services_rounded` |
| Dental | `sentiment_very_satisfied_rounded` |
| Pharmacy | `medication_rounded` |
| Health Insurance | `health_and_safety_rounded` |
| Mental Health | `psychology_rounded` |
| Fitness & Gym | `fitness_center_rounded` |
| Tuition Fees | `school_rounded` |
| Online Courses | `computer_rounded` |
| Books | `menu_book_rounded` |
| Professional Development | `workspace_premium_rounded` |
| Workshops | `groups_rounded` |
| Learning Subscriptions | `cast_for_education_rounded` |
| Flights | `flight_rounded` |
| Accommodation | `hotel_rounded` |
| Transport (Travel) | `commute_rounded` |
| Food (Travel) | `ramen_dining_rounded` |
| Activities | `hiking_rounded` |
| Travel Insurance | `beach_access_rounded` |
| Bank Fees | `account_balance_rounded` |
| Loan Repayment | `request_quote_rounded` |
| Credit Card Payment | `credit_card_rounded` |
| Interest Paid | `percent_rounded` |
| Taxes | `receipt_long_rounded` |
| Investment Fees | `candlestick_chart_rounded` |
| Software & Tools | `code_rounded` |
| Marketing & Ads | `campaign_rounded` |
| Office Supplies | `attach_file_rounded` |
| Hosting & Domains | `dns_rounded` |
| Business Travel | `business_center_rounded` |
| Contractor Payments | `engineering_rounded` |
| Currency Exchange Loss | `currency_exchange_rounded` |
| Correction / Adjustment | `tune_rounded` |
| Miscellaneous | `category_rounded` |
| Emergency Expenses | `emergency_rounded` |
| Other Expenses | `more_horiz_rounded` |
| Salary | `work_rounded` |
| Overtime Pay | `more_time_rounded` |
| Bonus | `payments_rounded` |
| Commission | `handshake_rounded` |
| Allowances | `account_balance_wallet_rounded` |
| Pension | `elderly_rounded` |
| Freelance Income | `laptop_mac_rounded` |
| Business Income | `store_rounded` |
| Side Hustle | `two_wheeler_rounded` |
| Royalties | `copyright_rounded` |
| Dividends | `pie_chart_rounded` |
| Interest Income | `trending_up_rounded` |
| Capital Gains | `show_chart_rounded` |
| Crypto Gains | `currency_bitcoin_rounded` |
| Rental Income | `apartment_rounded` |
| Gifts Received | `card_giftcard_rounded` |
| Family Support | `family_restroom_rounded` |
| Wedding / Events | `favorite_rounded` |
| Inheritance | `diamond_rounded` |
| Tax Refund | `receipt_rounded` |
| Expense Reimbursement | `assignment_return_rounded` |
| Purchase Refund | `replay_rounded` |
| Insurance Claim | `shield_rounded` |
| Cashback / Rewards | `savings_rounded` |
| Asset Sale | `sell_rounded` |
| Prize / Lottery | `emoji_events_rounded` |
| Other Income | `add_circle_rounded` |

"Correction / Adjustment" is in both types and uses the same icon.

## Words

Most exist already in `services/localization_service.dart`; `COPY` in `Main` has both languages. These are new. **Mark the
Myanmar ones `// needs native review`, as the file already does.**

| English | Myanmar |
|---|---|
| More | ပိုကြည့်ရန် |
| Add another | နောက်ထပ် |
| Note | မှတ်စု |
| Add a note | မှတ်စု ထည့်ရန် |
| Yesterday | မနေ့က |
| Pick a date | ရက်စွဲ ရွေးရန် |
| Search categories | အမျိုးအစား ရှာရန် |
| Save {n} entries | စာရင်း {n} ခု သိမ်းရန် |

Look for an existing string before adding one.

## Keep all of this

The redesign moves controls. It does not change what is saved. Keep:
- `SaveGuard`, `EntriesSave`, `FormGuard`: save once, "maybe stored", and asking before leaving.
- The book chip's rules (not for a draft, not once entries were added) and the wallet-only rule for several family entries.
- `AccountPickerField.resolve` / `idForSave`, the default account, and its loading and retry states.
- `PausedLook` on voice and scan, and `_goOnAfter`.
- Categories of the other type can't be picked while the new ones load.
- Correcting an added entry (`_correct`, `_before`), and the 50 limit.
- Screen reader names on everything that can be tapped; the picked tile announces that it is selected.
- Existing `ValueKey`s where the control still exists, because the tests find things by them.

## What else this touches

Checked in `frontend/lib` on 2026-12-31:
- **`screens/repeats/repeat_screen.dart`** uses `RecurrenceSettings`, so it gets the new Repeat panel too. There "Off" must
  not be offered: a repeat is stopped with its own button. Its other fields stay as they are.
- **`widgets/entry_rows.dart`** (Split) and both entry forms are the only users of `showCategorySheet`.
- **`EntryTypeToggle`** is used only by New entry and Edit. **`CurrencyPill`** only by New entry: remove it when unused.
- **`AppBarSaveButton`** is used on other screens too, so keep it; only the entry forms and Split stop using it.
- **Home and the budget screens** show main category icons through `iconForCategory...`. They are not part of this design.
  Leave them, or ask the owner whether they should use the new icons too.

Not redesigned, and used as they are: voice, photo and their review lists, the convert dialog, "Add account", the date
picker, "Discard Changes?", and moves (`MoveDetailView`).

## Building it

Suggested order, each step tested and usable by itself:
1. The icon map, and the full category list.
2. New entry, with family, several entries and drafts.
3. Edit transaction, sharing the same widgets instead of a second copy.
4. Split entry.

Tests that will need a look: `add_transaction_layout_test`, `transaction_top_bar_test`, `several_entries_test`,
`family_entry_test`, `account_field_test`, `split_entry_test`, `category_ids_test`, `category_names_test`,
`small_screen_fit_test`, `screen_reader_labels_test`, `currency_pickers_test`, `recurrence_settings_test`,
`save_guard_test`, `mascot_entry_test`, `read_entries_test`, `dark_accent_test`, and `integration_test/flows/transaction_flows.dart`.
A test that fails because a control moved should follow it. A test about what is saved should not need to change.

No server change is needed.
