import 'package:frontend/models/transaction.dart';
import 'package:frontend/widgets/category_sheet.dart';

/// Tiles of an entry form while the person has few entries: English names of
/// sub categories, the likely ones first.
const Map<TransactionType, List<String>> defaultTiles = {
  TransactionType.outflow: [
    'Groceries', 'Restaurants', 'Taxi', 'Mobile Phone', 'Coffee & Snacks', 'Electricity', 'Fuel', 'Rent', //
  ],
  TransactionType.inflow: [
    'Salary', 'Bonus', 'Freelance Income', 'Business Income', 'Gifts Received', 'Family Support', //
    'Interest Income', 'Other Income',
  ],
};

/// The [count] categories that an entry form offers as tiles: those of
/// [recent]'s entries of [type], the most used first, then the newest; then
/// [defaultTiles]; then the first of each group. Only ones in [categories],
/// which are those of [type].
List<CategoryPick> usualCategories({
  required List<Category> categories,
  required TransactionType type,
  Iterable<Transaction> recent = const [],
  int count = 7,
}) {
  final all = [
    for (final main in categories)
      for (final (name, id) in main.subChoices)
        CategoryPick(
          main: main.mainCategory,
          sub: name,
          id: id,
          mainMy: main.nameMy,
          subMy: main.subById(id)?.nameMy,
          icon: main.icon,
        ),
  ];
  final uses = <CategoryPick, int>{};
  final newest = <CategoryPick, DateTime>{};
  for (final entry in recent) {
    if (entry.type != type || entry.isMove) continue;
    final used = CategoryPick(main: entry.mainCategory, sub: entry.subCategory, id: entry.categoryId);
    final pick = all.where(used.isSame).firstOrNull;
    if (pick == null) continue;
    uses[pick] = (uses[pick] ?? 0) + 1;
    final last = newest[pick];
    if (last == null || entry.date.isAfter(last)) newest[pick] = entry.date;
  }
  final mostUsed = uses.keys.toList()
    ..sort((a, b) {
      final byUse = uses[b]!.compareTo(uses[a]!);
      return byUse != 0 ? byUse : newest[b]!.compareTo(newest[a]!);
    });
  final tiles = <CategoryPick>[];
  void add(CategoryPick? pick) {
    if (pick != null && tiles.length < count && !tiles.contains(pick)) tiles.add(pick);
  }

  mostUsed.forEach(add);
  for (final name in defaultTiles[type]!) {
    add(all.where((pick) => pick.sub == name).firstOrNull);
  }
  for (final main in categories) {
    add(all.where((pick) => pick.main == main.mainCategory).firstOrNull);
  }
  return tiles;
}

/// The tiles that have [room]: the first of [usual]. A [chosen] one that is not
/// among them takes the last place; the others stay where they are.
List<CategoryPick> shownTiles(List<CategoryPick> usual, CategoryPick? chosen, int room) {
  final shown = usual.take(room).toList();
  if (chosen == null || shown.any(chosen.isSame)) return shown;
  if (shown.length == room) shown.removeLast();
  return [...shown, chosen];
}
