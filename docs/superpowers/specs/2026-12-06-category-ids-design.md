# Category IDs, category editor and Myanmar category names

Date: 2026-12-06. The owner chose to switch to category IDs before launch, then option 2 (IDs plus an admin category
editor with Myanmar names), "draft them" (I draft Myanmar names for every category), and approach 1 (one clean switch
in two stages on one branch).

## Why

Every entry and budget line stores its category as English text ("Food & Daily Living" / "Groceries"). So:

- renaming a category would split history: old entries keep the old name, and budgets, reports and Ko Toe Pwar's
  comparisons see two different categories;
- category names can't be shown in Myanmar;
- an admin category editor or personal categories would be risky to build.

There are no real users yet, so changing how every entry is stored is cheap now and expensive after launch. Success:
renaming a category can never change past figures, the Myanmar app shows Myanmar category names, and the owner manages
the list from the admin panel without an app release.

## Today (from a full code map)

- `categories` table: 95 leaf rows, natural key (type, main_category, sub_category), positions; no id, no row for a
  main category on its own. Seeded from a Python tree in `backend/database.py` (`initialize_categories`) on startup
  when the table is empty. Inflow: 6 mains, 27 subs. Outflow: 11 mains, 68 subs. Sub names are unique within a type.
- Names are stored in `transactions.main_category/sub_category` (recurring entries are the same table) and
  `budget_allocations.main_category/sub_category` (sub NULL = a main-only line).
- Family transfer legs are saved as "Transfer" / "Family wallet", which is not in the list (they are recognised by
  `transfer_id`, not by name).
- Code that matches on names: budget spend matching and rollover (tuple of names), Ko Toe Pwar's keyword hints and
  catch-all fallback (`category_matching.py`), default budgets for new users (keyed by main name), unusual-spending
  notices (grouped and de-duplicated by main name), report and insight labels ("Main > Sub"), the app's icons (guessed
  from words in the name), app analytics grouping, budget screens matching lines by name.
- Ko Toe Pwar receives the list as English names and answers with names; the server snaps the answer to a real
  category (`snap_category`) or the "Other" catch-all.
- Installed apps send and expect names only. The admin panel has no category screens.
- Names are also copied into text that is kept as written: notification messages, custom-insight snapshots, AI report
  text.

## Goals

1. Every category (main and sub) has a permanent ID. Entries and budget lines store the ID; the copied name columns
   are removed. Renaming a category changes nothing about past figures.
2. An admin "Categories" page: rename, add, reorder, hide/unhide, Myanmar name, icon (main categories). Changes reach
   the app and Ko Toe Pwar within seconds.
3. The app shows the Myanmar name when the app is in Myanmar and one is set; otherwise the English name.
4. Draft Myanmar names for all 95 categories ship with the change, marked for native review.
5. Older installed apps keep working unchanged.

## Non-goals

- Personal (per-user) categories. The design must not block them, but they are not built.
- Moving a sub-category to another main category, merging categories, deleting categories.
- Myanmar names in Ko Toe Pwar's prompts or in its Myanmar reports (reports keep translating as today). A later step
  can give the translation the official Myanmar names.
- Rewriting stored text: old notification messages, insight text and custom-insight snapshots keep the names they
  were written with.
- CSV export.

## Anti-goals (a failure even if it works)

- Any past figure changes because of the switch: every entry keeps exactly the category it had, and every budget's
  spent, percentage and alerts are the same before and after the migration.
- An older installed app breaks or shows wrong categories.
- A rename or hide changes past totals, budget spend, or which category an old entry shows.
- A hidden category disappears from an old entry or a budget that uses it.

## Approaches (owner chose 1)

1. **Chosen: one clean switch, two stages on one branch.** Stage 1 moves storage, server and app to IDs with no visible
   change. Stage 2 adds the editor, the Myanmar names and their display. Each stage is tested and checked before the
   next. One end state, no duplicate data. Cost: stage 1 is a large, careful change; done now, with no real users and
   the full test suite.
2. **Names and IDs side by side for a while.** Smaller steps, but every rename must update both copies during the
   transition, which is the problem being removed, and the cleanup tends never to happen.
3. **Editor first, IDs later.** Visible sooner but repeats work and allows no safe renames until the IDs exist.

## Design

### The category list

One table holds main and sub categories:

- `id` (permanent, never reused), `type` (inflow/outflow), `parent_id` (NULL for a main category; a sub's main),
  `name` (English), `name_my` (Myanmar, optional), `position` (order within its parent), `hidden` (bool),
  `icon` (main categories; one of the app's existing category icons), `key` (see below).
- **`key`:** a fixed code word for the categories the code relies on, set when seeded and never shown or edited, e.g.
  the "Other" catch-alls, the family-transfer category, the six mains with default budgets, and the sub-categories
  Ko Toe Pwar's keyword hints point at. Code refers to keys or IDs, never to names. Categories added in the editor
  have no key.
- **The family-transfer category** ("Transfer" / "Family wallet") becomes a built-in category with a key. It never
  appears in the app's pickers, in Ko Toe Pwar's list or in the editor.
- **Protected categories:** those with a key that the code depends on (the catch-alls and the transfer category)
  can't be hidden. The catch-alls can be renamed.
- **Uniqueness:** English names are unique per type among main categories, and sub-category names are unique per type
  across all mains (Ko Toe Pwar picks a sub by name). My call (builder check): a new or renamed name also can't equal
  a name at the other level within the type, except that a sub may share its own main's name (as "Other Income" does
  today). Myanmar names, when set, follow the same rules. Names can't contain " - " or " > " (used as separators in
  labels). Length 1-60.
- **Hiding:** each category has its own hidden flag. Hiding a main also keeps its subs out of pickers; a sub hidden on
  its own stays hidden when its main is unhidden (my call).
- The transfer category exists once per type (transfer legs are both inflow and outflow).
- The seed tree in `backend/database.py` becomes the initial content of the new table (with keys, icons and draft
  Myanmar names), loaded by the migration; startup seeding stops overwriting anything an admin changed.

### Entries and budget lines

- `transactions` stores `category_id` (a sub-category). `budget_allocations` stores `category_id` (a main for a
  main-only line, or a sub). Both NOT NULL with a foreign key. The name columns are dropped at the end of stage 1.
- **Migration:** creates the new list from the old rows (keeping the 95 categories' order), then fills
  `category_id` by matching type, main and sub names. Any name that matches no category (older or renamed names,
  e.g. from testing) gets a **hidden category with that exact name** under a matching or new hidden main, so history
  is kept exactly. Transfer legs map to the built-in transfer category. The migration counts entries, totals per
  category and budget spend before and after and stops if they differ. A downgrade restores the name columns.

### Server

- Everything that grouped or matched by name now uses IDs: budget spend and rollover, default budgets (by key),
  unusual-spending notices (grouped and de-duplicated by category ID; the message still shows the name in the
  person's language, Myanmar name when set), reports, insights, the chatbot's context, family spending, recurring
  entries.
- **Labels:** wherever a text label is built ("Main > Sub", "Main - Sub"), it is built from the current names, so a
  rename shows everywhere at once. Labels for Ko Toe Pwar stay English.
- **Ko Toe Pwar:** prompts list English names of visible categories only, as today. Its answers are snapped to a
  category as today (exact, keyword hints by key, fuzzy, catch-all by key), and the server stores the ID. Budget AI
  answers ("Main" or "Main - Sub") are mapped to IDs the same way.
- **Changes take effect within seconds** on every server worker (today's 5-minute cache must not delay an edit).
- **API, backward compatible:**
  - The category list endpoint keeps its current fields and adds, per main and sub, `id`, `name_my` and `icon`
    (main). Hidden categories are left out.
  - Entries, budgets, extraction answers, reports and family spending keep returning the English name fields and add
    `category_id` plus the Myanmar names.
  - Requests accept `category_id`, or names as today (older apps); names are resolved to IDs. Choosing a hidden
    category for a new entry or a new budget line is refused; an entry or budget that already has one keeps it
    when edited.
  - My call (builder check): no record of former names. A name that matches no current category is refused with a
    clear error. Older apps load the list fresh each time a picker opens, so this only bites if a rename lands
    while an old app has a picker open. Acceptable before launch.

### Admin panel: Categories page

Spending and Income tabs; each main category opens to its sub-categories:

```
Spending | Income
───────────────────────────────────────────────
▸ Food & Daily Living     <Myanmar name>      icon  [Edit] [Hide]
    Groceries             <Myanmar name>            [Edit] [Hide]
    Eating out            (no Myanmar name)         [Edit] [Hide]
    + Add sub-category
▸ Housing & Utilities ...
+ Add main category                     [drag to reorder]
```

- Edit: English name, Myanmar name, icon (main only). Add main or sub. Reorder mains and subs within their main.
  Hide/unhide (not for protected categories). Hidden categories stay listed, greyed, with "hidden" shown.
- Hiding a main hides it and its subs from pickers; unhiding brings them back.
- Who can change: the panel's existing write roles; read-only roles see the page. Every change goes to the admin
  activity log.
- Clear errors for duplicate names, separators, length, and protected categories.

### App

- Uses IDs to choose, compare and group categories (pickers, quick chips, budget screens, analytics, reports).
- Shows `name_my` when the app is in Myanmar and it is set; otherwise the English name. This covers pickers, entry
  lists, budgets, analytics, reports and family spending.
- Icons come from the category's `icon`; today's name-word matching stays as the fallback for older servers or a
  missing icon.
- An older installed app keeps working through the name fields.

### Myanmar names

- I draft Myanmar names for all 95 categories (and the built-in transfer category) as part of the migration's initial
  content. They are listed in a review file for a native speaker; corrections are made in the editor, no release
  needed.

## Stages

1. **Stage 1, IDs underneath (no visible change):** the new table, migration and backfill with before/after checks,
   server moved to IDs, API additions, app moved to IDs, old name columns removed, startup seeding fixed. The full
   backend suite and Flutter tests green; a browser check that entries, budgets, reports and Ko Toe Pwar's entry
   extraction behave exactly as before.
2. **Stage 2, editor and Myanmar names:** admin Categories page and its endpoints, draft Myanmar names, app display of
   Myanmar names and icons from the list, instant changes. A browser check of rename, hide, add, reorder and the
   Myanmar display.

## Tests

- Migration on a database with: normal entries, recurring entries, transfer legs, main-only and sub budget lines, and
  an entry with a name not in the list. After: same counts, same totals per category, same budget spent figures; the
  unknown name kept as a hidden category; downgrade works.
- Rename a category: past entries, budget spend, reports and notices show the new name with unchanged figures.
- Hide: gone from the category list endpoint and Ko Toe Pwar's prompt; old entries and budgets keep it; a new entry
  with it is refused; unhide restores it.
- Old-app requests with names still create and edit entries and budgets correctly; new-app requests with IDs too.
- Ko Toe Pwar extraction and budget answers map to IDs, including the catch-all and keyword hints.
- Editor rules: uniqueness, separators, length, protected categories, roles, activity log.
- App: Myanmar names shown when set, English otherwise; grouping by ID; icons from the list.

## Deploy

- One migration (new table, backfill, column changes), then the server, the admin panel, and an app release.
- Order: server (with the migration) first. Older apps keep working with it; the new app needs the new server.
- Back up the database before the migration (the VPS has no automatic backups).

## Left to the builder

- ID format (follow the project's existing ID style).
- Exact key names and which sub-categories get keys (at least everything the code references today).
- Table and column names, and whether the new table replaces `categories` in place or is created beside it and
  swapped.
- How instant changes reach every worker (no cache, a short cache with a version check, etc.).
- The admin page's exact layout within the panel's conventions; drag versus up/down buttons for reordering.
- Field names of the API additions, within "keep every existing field".
