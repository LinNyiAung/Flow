import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/models/user.dart';

enum ReportPeriod { week, month, year, custom }

class CategoryBreakdown {
  final String category;
  final String mainCategory; // NEW - Add this field

  /// The sub category's id and its main's; null from an older server.
  final String? categoryId;
  final String? mainCategoryId;
  final String? mainCategoryMy;
  final String? subCategoryMy;
  final double amount;
  final double percentage;
  final int transactionCount;

  CategoryBreakdown({
    required this.category,
    required this.mainCategory, // NEW
    this.categoryId,
    this.mainCategoryId,
    this.mainCategoryMy,
    this.subCategoryMy,
    required this.amount,
    required this.percentage,
    required this.transactionCount,
  });

  /// The sub's English name when [category] reads "Main > Sub" (what the server
  /// sends), else null.
  String? get subCategory {
    final prefix = '$mainCategory > ';
    return category.startsWith(prefix) ? category.substring(prefix.length) : null;
  }

  factory CategoryBreakdown.fromJson(Map<String, dynamic> json) {
    return CategoryBreakdown(
      category: json['category'],
      mainCategory: json['main_category'], // NEW
      categoryId: json['category_id'] as String?,
      mainCategoryId: json['main_category_id'] as String?,
      mainCategoryMy: json['main_category_my'] as String?,
      subCategoryMy: json['sub_category_my'] as String?,
      amount: json['amount'].toDouble(),
      percentage: json['percentage'].toDouble(),
      transactionCount: json['transaction_count'],
    );
  }
}

/// One account's figures over a report's period. Moves and family bills are
/// neither [income] nor [spending].
class AccountBreakdown {
  final String accountId;
  final String name;
  final double income;
  final double spending;
  final double movedIn;
  final double movedOut;
  final double paidForFamily;
  final double endBalance;

  const AccountBreakdown({
    required this.accountId,
    required this.name,
    this.income = 0,
    this.spending = 0,
    this.movedIn = 0,
    this.movedOut = 0,
    this.paidForFamily = 0,
    this.endBalance = 0,
  });

  factory AccountBreakdown.fromJson(Map<String, dynamic> json) {
    double figure(String key) => (json[key] as num?)?.toDouble() ?? 0;
    return AccountBreakdown(
      accountId: json['account_id'] as String,
      name: json['name'] as String,
      income: figure('income'),
      spending: figure('spending'),
      movedIn: figure('moved_in'),
      movedOut: figure('moved_out'),
      paidForFamily: figure('paid_for_family'),
      endBalance: figure('end_balance'),
    );
  }

  /// Empty when the server sends none (an older one, or a family report).
  static List<AccountBreakdown> listFrom(Object? json) => [
        for (final a in (json as List? ?? const [])) AccountBreakdown.fromJson(Map<String, dynamic>.from(a as Map)),
      ];
}

class FinancialReport {
  final ReportPeriod period;
  final DateTime startDate;
  final DateTime endDate;
  final double totalInflow;
  final double totalOutflow;
  final double netBalance;
  final List<CategoryBreakdown> inflowByCategory;
  final List<CategoryBreakdown> outflowByCategory;
  final List<GoalProgressReport> goals;
  final double totalAllocatedToGoals;
  final int totalTransactions;
  final int inflowCount;
  final int outflowCount;
  final String? topIncomeCategory;
  final String? topExpenseCategory;
  final double averageDailyInflow;
  final double averageDailyOutflow;
  /// The days the averages are divided by, as the server counted them: only
  /// those so far while the period is running. Null from an older server.
  final int? daysCounted;
  final DateTime generatedAt;
  final Currency currency; // NEW
  final List<AccountBreakdown> byAccount;

  FinancialReport({
    required this.period,
    required this.startDate,
    required this.endDate,
    required this.totalInflow,
    required this.totalOutflow,
    required this.netBalance,
    required this.inflowByCategory,
    required this.outflowByCategory,
    required this.goals,
    required this.totalAllocatedToGoals,
    required this.totalTransactions,
    required this.inflowCount,
    required this.outflowCount,
    this.topIncomeCategory,
    this.topExpenseCategory,
    required this.averageDailyInflow,
    required this.averageDailyOutflow,
    this.daysCounted,
    required this.generatedAt,
    required this.currency, // NEW
    this.byAccount = const [],
  });

  factory FinancialReport.fromJson(Map<String, dynamic> json) {
    return FinancialReport(
      period: ReportPeriod.values.firstWhere((e) => e.name == json['period']),
      startDate: parseWallClock(json['start_date']),
      endDate: parseWallClock(json['end_date']),
      totalInflow: json['total_inflow'].toDouble(),
      totalOutflow: json['total_outflow'].toDouble(),
      netBalance: json['net_balance'].toDouble(),
      inflowByCategory: (json['inflow_by_category'] as List)
          .map((e) => CategoryBreakdown.fromJson(e))
          .toList(),
      outflowByCategory: (json['outflow_by_category'] as List)
          .map((e) => CategoryBreakdown.fromJson(e))
          .toList(),
      goals: (json['goals'] as List)
          .map((e) => GoalProgressReport.fromJson(e))
          .toList(),
      totalAllocatedToGoals: json['total_allocated_to_goals'].toDouble(),
      totalTransactions: json['total_transactions'],
      inflowCount: json['inflow_count'],
      outflowCount: json['outflow_count'],
      topIncomeCategory: json['top_income_category'],
      topExpenseCategory: json['top_expense_category'],
      averageDailyInflow: json['average_daily_inflow'].toDouble(),
      averageDailyOutflow: json['average_daily_outflow'].toDouble(),
      daysCounted: json['days_counted'] as int?,
      generatedAt: parseInstant(json['generated_at']),
      currency: Currency.fromString(json['currency'] ?? 'usd'), // NEW
      byAccount: AccountBreakdown.listFrom(json['by_account']),
    );
  }

  // NEW - Helper method to format amount with currency
  String formatAmount(double amount) {
    return formatMoney(amount, currency);
  }

  /// Calendar days the report covers, both ends included (Nov 1 – Nov 30 is
  /// 30, and 11 on Nov 11): what the daily averages are divided by.
  int get daysCovered => daysCounted ?? inclusiveCalendarDays(startDate, endDate);
}

/// Number of calendar days from [start]'s date to [end]'s date, both
/// included; at least 1. Times of day are ignored (a report ends at
/// 23:59:59.999999 local time on its last day) and so are DST shifts.
int inclusiveCalendarDays(DateTime start, DateTime end) {
  final days = calendarDaysBetween(start, end) + 1;
  return days < 1 ? 1 : days;
}

class GoalProgressReport {
  final String goalId;
  final String name;
  final double targetAmount;
  final double currentAmount;
  final double progressPercentage;
  final String status;
  final Currency currency; // NEW

  GoalProgressReport({
    required this.goalId,
    required this.name,
    required this.targetAmount,
    required this.currentAmount,
    required this.progressPercentage,
    required this.status,
    required this.currency, // NEW
  });

  factory GoalProgressReport.fromJson(Map<String, dynamic> json) {
    return GoalProgressReport(
      goalId: json['goal_id'],
      name: json['name'],
      targetAmount: json['target_amount'].toDouble(),
      currentAmount: json['current_amount'].toDouble(),
      progressPercentage: json['progress_percentage'].toDouble(),
      status: json['status'],
      currency: Currency.fromString(json['currency'] ?? 'usd'), // NEW
    );
  }
}

class CurrencyReport {
  final Currency currency;
  final double totalInflow;
  final double totalOutflow;
  final double netBalance;
  final List<CategoryBreakdown> inflowByCategory;
  final List<CategoryBreakdown> outflowByCategory;
  final int totalTransactions;
  final int inflowCount;
  final int outflowCount;
  final double averageDailyInflow;
  final double averageDailyOutflow;
  final List<AccountBreakdown> byAccount;

  CurrencyReport({
    required this.currency,
    required this.totalInflow,
    required this.totalOutflow,
    required this.netBalance,
    required this.inflowByCategory,
    required this.outflowByCategory,
    required this.totalTransactions,
    required this.inflowCount,
    required this.outflowCount,
    required this.averageDailyInflow,
    required this.averageDailyOutflow,
    this.byAccount = const [],
  });

  factory CurrencyReport.fromJson(Map<String, dynamic> json) {
    return CurrencyReport(
      currency: Currency.fromString(json['currency']),
      totalInflow: json['total_inflow'].toDouble(),
      totalOutflow: json['total_outflow'].toDouble(),
      netBalance: json['net_balance'].toDouble(),
      inflowByCategory: (json['inflow_by_category'] as List)
          .map((e) => CategoryBreakdown.fromJson(e))
          .toList(),
      outflowByCategory: (json['outflow_by_category'] as List)
          .map((e) => CategoryBreakdown.fromJson(e))
          .toList(),
      totalTransactions: json['total_transactions'],
      inflowCount: json['inflow_count'],
      outflowCount: json['outflow_count'],
      averageDailyInflow: json['average_daily_inflow'].toDouble(),
      averageDailyOutflow: json['average_daily_outflow'].toDouble(),
      byAccount: AccountBreakdown.listFrom(json['by_account']),
    );
  }
}

class MultiCurrencyFinancialReport {
  final ReportPeriod period;
  final DateTime startDate;
  final DateTime endDate;
  final List<CurrencyReport> currencyReports;
  final List<GoalProgressReport> goals;
  final int totalTransactions;
  final DateTime generatedAt;

  MultiCurrencyFinancialReport({
    required this.period,
    required this.startDate,
    required this.endDate,
    required this.currencyReports,
    required this.goals,
    required this.totalTransactions,
    required this.generatedAt,
  });

  factory MultiCurrencyFinancialReport.fromJson(Map<String, dynamic> json) {
    return MultiCurrencyFinancialReport(
      period: ReportPeriod.values.firstWhere((e) => e.name == json['period']),
      startDate: parseWallClock(json['start_date']),
      endDate: parseWallClock(json['end_date']),
      currencyReports: (json['currency_reports'] as List)
          .map((e) => CurrencyReport.fromJson(e))
          .toList(),
      goals: (json['goals'] as List)
          .map((e) => GoalProgressReport.fromJson(e))
          .toList(),
      totalTransactions: json['total_transactions'],
      generatedAt: parseInstant(json['generated_at']),
    );
  }
}
