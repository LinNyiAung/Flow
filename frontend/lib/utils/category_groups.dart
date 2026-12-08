import 'package:frontend/models/budget.dart';
import 'package:frontend/models/transaction.dart';

/// One main category's share of a list of entries.
class MainCategoryTotal {
  /// The main's id (its name from an older server that sends no ids).
  final String key;

  /// The main's name, as the first entry of the group carries it.
  final String label;

  /// The main's Myanmar name, as the first entry of the group carries it.
  final String? labelMy;
  final double amount;
  final int count;

  const MainCategoryTotal({
    required this.key,
    required this.label,
    this.labelMy,
    required this.amount,
    required this.count,
  });
}

/// Groups [transactions] by main category: by id, falling back to the name
/// when an entry has no id (older server). Groups keep first-seen order.
List<MainCategoryTotal> groupByMainCategory(Iterable<Transaction> transactions) {
  final order = <String>[];
  final labels = <String, String>{};
  final labelsMy = <String, String?>{};
  final amounts = <String, double>{};
  final counts = <String, int>{};
  for (final t in transactions) {
    final key = t.mainCategoryId ?? t.mainCategory;
    if (!labels.containsKey(key)) {
      order.add(key);
      labels[key] = t.mainCategory;
      labelsMy[key] = t.mainCategoryMy;
    }
    amounts[key] = (amounts[key] ?? 0) + t.amount;
    counts[key] = (counts[key] ?? 0) + 1;
  }
  return [
    for (final k in order)
      MainCategoryTotal(key: k, label: labels[k]!, labelMy: labelsMy[k], amount: amounts[k]!, count: counts[k]!),
  ];
}

/// Whether two budget lines are the same category: by id when both have one,
/// else (an older server) by the names.
bool sameBudgetLine(CategoryBudget a, CategoryBudget b) {
  if (a.categoryId != null && b.categoryId != null) return a.categoryId == b.categoryId;
  return a.mainCategory == b.mainCategory && a.subCategory == b.subCategory;
}

/// Sum of the caps, counting a sub line's cap only when its main has no cap of
/// its own (the backend's rule for a total computed from categories). A sub is
/// paired with its main by the main's id (the names from an older server).
double sumOfCaps(List<CategoryBudget> lines) {
  String mainKey(CategoryBudget c) => c.mainCategoryId ?? c.mainCategory;
  final capped = {for (final c in lines) if (c.subCategory == null) mainKey(c)};
  var total = 0.0;
  for (final c in lines) {
    if (c.subCategory == null || !capped.contains(mainKey(c))) total += c.allocatedAmount;
  }
  return total;
}

/// Where a budget line sits in the category list: its main, and the sub for a
/// sub line ([subName] is null for a main-only line).
class BudgetLineMatch {
  final Category main;
  final String? subName;
  final String? subId;
  const BudgetLineMatch(this.main, {this.subName, this.subId});
}

/// Finds [line] in [categories]: by id when the line has one (so a renamed
/// category is still found, under its current name; null when it is no longer
/// in the list, e.g. hidden), else by the names (an older server).
BudgetLineMatch? matchBudgetLine(List<Category> categories, CategoryBudget line) {
  final id = line.categoryId;
  if (id != null) {
    for (final cat in categories) {
      if (line.subCategory == null) {
        if (cat.id == id) return BudgetLineMatch(cat);
      } else {
        final sub = cat.subById(id);
        if (sub != null) return BudgetLineMatch(cat, subName: sub.name, subId: sub.id);
      }
    }
    return null;
  }
  for (final cat in categories) {
    if (cat.mainCategory != line.mainCategory) continue;
    final sub = line.subCategory;
    if (sub != null && cat.subCategories.contains(sub)) {
      return BudgetLineMatch(cat, subName: sub, subId: cat.subIdFor(sub));
    }
    return BudgetLineMatch(cat);
  }
  return null;
}
