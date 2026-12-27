import 'package:flutter/widgets.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/utils/book_currency.dart';
import 'package:provider/provider.dart';

/// Reads the entries, the balance and the budgets that Home shows again, for a
/// change made on a screen that Home did not open itself (it can't tell).
Future<void> refreshHomeFigures(BuildContext context) async {
  final transactions = Provider.of<TransactionProvider?>(context, listen: false);
  final budgets = Provider.of<BudgetProvider?>(context, listen: false);
  final currency = bookCurrency(context, listen: false);
  await Future.wait([
    if (transactions != null) ...[
      transactions.fetchTransactions(limit: 30),
      transactions.fetchWeekSpending(),
      transactions.fetchBalance(currency: currency),
    ],
    if (budgets != null) budgets.reload(),
  ]);
}
