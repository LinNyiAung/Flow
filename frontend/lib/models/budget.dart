import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/models/user.dart';

enum BudgetPeriod { weekly, monthly, yearly, custom }

enum BudgetStatus { active, completed, exceeded, upcoming }


class CategoryBudget {
  /// A main's id for a main-only line, else the sub's id; null from an older
  /// server.
  final String? categoryId;

  /// The main's id, also on a sub line (pairs the sub with its main's own line);
  /// null from an older server.
  final String? mainCategoryId;
  final String mainCategory;
  final String? subCategory;
  final String? mainCategoryMy;
  final String? subCategoryMy;
  final double allocatedAmount;
  final double spentAmount;
  final double percentageUsed;
  final bool isExceeded;

  CategoryBudget({
    this.categoryId,
    this.mainCategoryId,
    required this.mainCategory,
    this.subCategory,
    this.mainCategoryMy,
    this.subCategoryMy,
    required this.allocatedAmount,
    required this.spentAmount,
    required this.percentageUsed,
    required this.isExceeded,
  });

  factory CategoryBudget.fromJson(Map<String, dynamic> json) {
    return CategoryBudget(
      categoryId: json['category_id'] as String?,
      mainCategoryId: json['main_category_id'] as String?,
      mainCategory: json['main_category'],
      subCategory: json['sub_category'],
      mainCategoryMy: json['main_category_my'] as String?,
      subCategoryMy: json['sub_category_my'] as String?,
      allocatedAmount: json['allocated_amount'].toDouble(),
      spentAmount: json['spent_amount'].toDouble(),
      percentageUsed: json['percentage_used'].toDouble(),
      isExceeded: json['is_exceeded'],
    );
  }

  /// The id of the line's main (a main-only line's own id), for its icon; null
  /// from an older server.
  String? get mainId => mainCategoryId ?? (subCategory == null ? categoryId : null);

  /// Display text: "Main - Sub" for a sub line, "Main" for a main-only line.
  String get label => subCategory == null ? mainCategory : '$mainCategory - $subCategory';

  /// [label] with the names in [languageCode] ("my" shows the Myanmar names
  /// where set). Display only.
  String labelIn(String languageCode) {
    final main = categoryName(mainCategory, mainCategoryMy, languageCode);
    final sub = subCategory;
    return sub == null ? main : '$main - ${categoryName(sub, subCategoryMy, languageCode)}';
  }

  Map<String, dynamic> toJson() {
    return {
      if (categoryId != null) 'category_id': categoryId,
      'main_category': mainCategory,
      'sub_category': subCategory,
      'allocated_amount': allocatedAmount,
      'spent_amount': spentAmount,
      'percentage_used': percentageUsed,
      'is_exceeded': isExceeded,
    };
  }
}

class Budget {
  final String id;
  final String bookId;
  final String name;
  final BudgetPeriod period;
  final DateTime startDate;
  final DateTime endDate;
  final List<CategoryBudget> categoryBudgets;
  final double totalBudget;
  final double totalSpent;
  final double remainingBudget;
  final double percentageUsed;
  final BudgetStatus status;
  final String? description;
  final bool isActive;
  final DateTime createdAt;
  final DateTime updatedAt;
  final bool autoCreateEnabled;
  final bool autoCreateWithAi;
  final String? parentBudgetId;
  final Currency currency;  // NEW

  Budget({
    required this.id,
    required this.bookId,
    required this.name,
    required this.period,
    required this.startDate,
    required this.endDate,
    required this.categoryBudgets,
    required this.totalBudget,
    required this.totalSpent,
    required this.remainingBudget,
    required this.percentageUsed,
    required this.status,
    this.description,
    required this.isActive,
    required this.createdAt,
    required this.updatedAt,
    this.autoCreateEnabled = false,
    this.autoCreateWithAi = false,
    this.parentBudgetId,
    required this.currency,  // NEW
  });

  /// [startDate] and [endDate] are calendar dates (local midnight of the
  /// first and the last day), so they are compared with the local now.
  bool get isUpcoming => DateTime.now().isBefore(startDate);

  /// Whether the budget runs today, within its limits or over them: the
  /// server says `exceeded` for a running budget that is over.
  bool get isRunning => isActive && (status == BudgetStatus.active || status == BudgetStatus.exceeded);

  /// The first moment after the budget: it runs through the whole of its
  /// last day, [endDate].
  DateTime get endsAt => DateTime(endDate.year, endDate.month, endDate.day + 1);

  /// Whether the budget's last day is over at [now].
  bool hasEndedAt(DateTime now) => !now.isBefore(endsAt);

  /// Whole days from [now]'s date to the last day: 0 on the last day ("ends
  /// today"), 1 the day before, negative once it has ended.
  int daysLeftOn(DateTime now) => calendarDaysBetween(now, endDate);

  /// Whether this budget feeds the insights health score at [now]: an
  /// enabled budget that is running (active), over its cap (exceeded), or
  /// whose window contains [now] (whatever status the server reported).
  /// Budgets whose window already ended never count.
  bool countsTowardHealthScore(DateTime now) {
    if (!isActive || hasEndedAt(now)) return false;
    return isRunning || !now.isBefore(startDate);
  }

  bool get isAutoCreated => parentBudgetId != null;

  // NEW: Display amount with currency symbol
  String get displayTotalBudget {
    return formatMoney(totalBudget, currency);
  }

  String get displayTotalSpent {
    return formatMoney(totalSpent, currency);
  }

  String get displayRemainingBudget {
    return formatMoney(remainingBudget, currency);
  }

  factory Budget.fromJson(Map<String, dynamic> json) {
    return Budget(
      id: json['id'],
      bookId: json['book_id'],
      name: json['name'],
      period: BudgetPeriod.values.firstWhere((e) => e.name == json['period']),
      startDate: parseCalendarDate(json['start_date']),
      endDate: parseCalendarDate(json['end_date']),
      categoryBudgets: (json['category_budgets'] as List)
          .map((cat) => CategoryBudget.fromJson(cat))
          .toList(),
      totalBudget: json['total_budget'].toDouble(),
      totalSpent: json['total_spent'].toDouble(),
      remainingBudget: json['remaining_budget'].toDouble(),
      percentageUsed: json['percentage_used'].toDouble(),
      status: BudgetStatus.values.firstWhere((e) => e.name == json['status']),
      description: json['description'],
      isActive: json['is_active'],
      createdAt: parseInstant(json['created_at']),
      updatedAt: parseInstant(json['updated_at']),
      autoCreateEnabled: json['auto_create_enabled'] ?? false,
      autoCreateWithAi: json['auto_create_with_ai'] ?? false,
      parentBudgetId: json['parent_budget_id'],
      currency: Currency.fromString(json['currency'] ?? 'usd'),  // NEW with fallback
    );
  }
}

/// Which cap a budget is over, for wording its status. The backend reports a
/// budget as `exceeded` both when its total is over and when only one of its
/// categories is; those read very differently ("16% used" yet "EXCEEDED").
///
/// "Over" here is at the currency's display precision ([isOverCap]): whole
/// kyat for MMK, cents otherwise. A kyat budget Ks0.40 over shows as within
/// cap ("Remaining Ks0"), never "Over by Ks0".
extension BudgetOverState on Budget {
  /// Total spent above the total budget by an amount that shows.
  bool get isTotalOver => isOverCap(totalSpent, totalBudget, currency);

  /// The categories over their own cap by an amount that shows.
  List<CategoryBudget> get categoriesOver =>
      categoryBudgets.where((c) => c.isOverIn(currency)).toList();

  /// Exceeded only because of its categories: the total is still within cap.
  bool get onlyCategoriesOver =>
      status == BudgetStatus.exceeded && !isTotalOver && categoriesOver.isNotEmpty;

  /// The status to show (badge, banner): `exceeded` reads as `active` when
  /// nothing is over by an amount that shows.
  BudgetStatus get displayStatus =>
      status == BudgetStatus.exceeded && !isTotalOver && categoriesOver.isEmpty ? BudgetStatus.active : status;
}

extension CategoryOverState on CategoryBudget {
  /// Spent above this category's cap by an amount that shows in [currency].
  bool isOverIn(Currency currency) => isOverCap(spentAmount, allocatedAmount, currency);
}

/// How well a budget is kept, 0 to 100: a part of the insights' Financial
/// Health.
extension BudgetHealth on Budget {
  /// The lower of the whole budget's points and the average of its lines', so a
  /// category over its limit shows although the budget as a whole is within.
  /// A sub-category whose main category has a line too is left out: the main's
  /// line already has that spending.
  double get healthScore {
    final whole = _points(percentageUsed);
    final mains = categoryBudgets.where((c) => c.subCategory == null);
    final lines = categoryBudgets.where((c) =>
        c.subCategory == null ||
        !mains.any((m) => m.mainCategory == c.mainCategory || (m.mainId != null && m.mainId == c.mainId)));
    if (lines.isEmpty) return whole;
    final average = lines.fold<double>(0, (sum, c) => sum + _linePoints(c)) / lines.length;
    return average < whole ? average : whole;
  }

  /// The server says 0% for a line with a limit of 0, whatever was spent on it:
  /// all of that spending is over.
  double _linePoints(CategoryBudget line) =>
      line.allocatedAmount > 0 ? _points(line.percentageUsed) : (line.isOverIn(currency) ? 0 : 100);

  /// 100 up to the limit, then one less for every percent over it.
  double _points(double percentUsed) => (200 - percentUsed).clamp(0, 100).toDouble();
}

class BudgetSummary {
  final int totalBudgets;
  final int activeBudgets;
  final int completedBudgets;
  final int exceededBudgets;
  final int upcomingBudgets;
  final double totalAllocated;
  final double totalSpent;
  final double overallRemaining;
  final Currency currency;  // NEW

  BudgetSummary({
    required this.totalBudgets,
    required this.activeBudgets,
    required this.completedBudgets,
    required this.exceededBudgets,
    required this.upcomingBudgets,
    required this.totalAllocated,
    required this.totalSpent,
    required this.overallRemaining,
    required this.currency,  // NEW
  });

  // NEW: Display methods
  String get displayTotalAllocated {
    return formatMoney(totalAllocated, currency);
  }

  String get displayTotalSpent {
    return formatMoney(totalSpent, currency);
  }

  String get displayOverallRemaining {
    return formatMoney(overallRemaining, currency);
  }

  factory BudgetSummary.fromJson(Map<String, dynamic> json) {
    return BudgetSummary(
      totalBudgets: json['total_budgets'],
      activeBudgets: json['active_budgets'],
      completedBudgets: json['completed_budgets'],
      exceededBudgets: json['exceeded_budgets'],
      upcomingBudgets: json['upcoming_budgets'] ?? 0,
      totalAllocated: json['total_allocated'].toDouble(),
      totalSpent: json['total_spent'].toDouble(),
      overallRemaining: json['overall_remaining'].toDouble(),
      currency: Currency.fromString(json['currency'] ?? 'usd'),  // NEW with fallback
    );
  }
}

class AIBudgetSuggestion {
  final String suggestedName;
  final BudgetPeriod period;
  final DateTime startDate;
  final DateTime endDate;
  final List<CategoryBudget> categoryBudgets;
  final double totalBudget;
  final String reasoning;
  final double dataConfidence;
  final List<String> warnings;
  final Map<String, dynamic> analysisSummary;
  final Currency currency;  // NEW

  /// False for the app's rule-based suggestions (too little data, or no AI could answer): they must not be shown as
  /// Ko Toe Pwar's analysis. An older server that doesn't send it means the AI's.
  final bool usedAi;

  AIBudgetSuggestion({
    required this.suggestedName,
    required this.period,
    required this.startDate,
    required this.endDate,
    required this.categoryBudgets,
    required this.totalBudget,
    required this.reasoning,
    required this.dataConfidence,
    required this.warnings,
    required this.analysisSummary,
    required this.currency,  // NEW
    this.usedAi = true,
  });

  factory AIBudgetSuggestion.fromJson(Map<String, dynamic> json) {
    return AIBudgetSuggestion(
      suggestedName: json['suggested_name'],
      period: BudgetPeriod.values.firstWhere((e) => e.name == json['period']),
      startDate: parseCalendarDate(json['start_date']),
      endDate: parseCalendarDate(json['end_date']),
      categoryBudgets: (json['category_budgets'] as List)
          .map((cat) => CategoryBudget.fromJson(cat))
          .toList(),
      totalBudget: json['total_budget'].toDouble(),
      reasoning: json['reasoning'],
      dataConfidence: json['data_confidence'].toDouble(),
      warnings: List<String>.from(json['warnings']),
      analysisSummary: json['analysis_summary'],
      currency: Currency.fromString(json['currency'] ?? 'usd'),  // NEW with fallback
      usedAi: json['used_ai'] as bool? ?? true,
    );
  }
}


class CurrencyBudgetSummary {
  final Currency currency;
  final int totalBudgets;
  final int activeBudgets;
  final int completedBudgets;
  final int exceededBudgets;
  final int upcomingBudgets;
  final double totalAllocated;
  final double totalSpent;
  final double overallRemaining;

  CurrencyBudgetSummary({
    required this.currency,
    required this.totalBudgets,
    required this.activeBudgets,
    required this.completedBudgets,
    required this.exceededBudgets,
    required this.upcomingBudgets,
    required this.totalAllocated,
    required this.totalSpent,
    required this.overallRemaining,
  });

  factory CurrencyBudgetSummary.fromJson(Map<String, dynamic> json) {
    return CurrencyBudgetSummary(
      currency: Currency.fromString(json['currency']),
      totalBudgets: json['total_budgets'],
      activeBudgets: json['active_budgets'],
      completedBudgets: json['completed_budgets'],
      exceededBudgets: json['exceeded_budgets'],
      upcomingBudgets: json['upcoming_budgets'],
      totalAllocated: json['total_allocated'].toDouble(),
      totalSpent: json['total_spent'].toDouble(),
      overallRemaining: json['overall_remaining'].toDouble(),
    );
  }

  String get displayTotalAllocated {
    return formatMoney(totalAllocated, currency);
  }

  String get displayTotalSpent {
    return formatMoney(totalSpent, currency);
  }

  String get displayOverallRemaining {
    return formatMoney(overallRemaining, currency);
  }

  double get percentageUsed {
    return totalAllocated > 0 ? (totalSpent / totalAllocated * 100) : 0;
  }
}

class MultiCurrencyBudgetSummary {
  final int totalBudgets;
  final int activeBudgets;
  final int completedBudgets;
  final int exceededBudgets;
  final int upcomingBudgets;
  final List<CurrencyBudgetSummary> currencySummaries;

  MultiCurrencyBudgetSummary({
    required this.totalBudgets,
    required this.activeBudgets,
    required this.completedBudgets,
    required this.exceededBudgets,
    required this.upcomingBudgets,
    required this.currencySummaries,
  });

  factory MultiCurrencyBudgetSummary.fromJson(Map<String, dynamic> json) {
    return MultiCurrencyBudgetSummary(
      totalBudgets: json['total_budgets'],
      activeBudgets: json['active_budgets'],
      completedBudgets: json['completed_budgets'],
      exceededBudgets: json['exceeded_budgets'],
      upcomingBudgets: json['upcoming_budgets'],
      currencySummaries: (json['currency_summaries'] as List)
          .map((e) => CurrencyBudgetSummary.fromJson(e))
          .toList(),
    );
  }

  CurrencyBudgetSummary? getSummaryForCurrency(Currency currency) {
    try {
      return currencySummaries.firstWhere((s) => s.currency == currency);
    } catch (e) {
      return null;
    }
  }

  List<Currency> get currencies {
    return currencySummaries.map((s) => s.currency).toList();
  }
}