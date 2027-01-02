import 'package:frontend/models/transaction.dart';
import 'package:frontend/widgets/category_sheet.dart';

/// Tiles of an entry form while the person has few entries, the likely ones
/// first: the permanent key of a sub category, which stays when an admin
/// renames it, and its first English name, for a server that sends no keys.
const Map<TransactionType, List<(String, String)>> defaultTiles = {
  TransactionType.outflow: [
    ('outflow:food_daily_living/groceries', 'Groceries'),
    ('outflow:food_daily_living/restaurants', 'Restaurants'),
    ('outflow:transportation/taxi', 'Taxi'),
    ('outflow:housing_utilities/mobile_phone', 'Mobile Phone'),
    ('outflow:food_daily_living/coffee_snacks', 'Coffee & Snacks'),
    ('outflow:housing_utilities/electricity', 'Electricity'),
    ('outflow:transportation/fuel', 'Fuel'),
    ('outflow:housing_utilities/rent', 'Rent'),
  ],
  TransactionType.inflow: [
    ('inflow:employment_income/salary', 'Salary'),
    ('inflow:employment_income/bonus', 'Bonus'),
    ('inflow:self_employment_business/freelance_income', 'Freelance Income'),
    ('inflow:self_employment_business/business_income', 'Business Income'),
    ('inflow:gifts_support/gifts_received', 'Gifts Received'),
    ('inflow:gifts_support/family_support', 'Family Support'),
    ('inflow:investment_income/interest_income', 'Interest Income'),
    ('inflow:other_income/other_income', 'Other Income'),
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
  final idOfKey = {
    for (final main in categories)
      for (final sub in main.subs)
        if (sub.key != null) sub.key!: sub.id,
  };
  for (final (key, name) in defaultTiles[type]!) {
    final id = idOfKey[key];
    add(all.where((pick) => id != null ? pick.id == id : pick.sub == name).firstOrNull);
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
