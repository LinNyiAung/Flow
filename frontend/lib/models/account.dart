import 'package:frontend/models/report.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/utils/money.dart';

/// The kinds of a personal account, as the server names them.
const List<String> accountKinds = ['cash', 'mobile_wallet', 'bank', 'other'];

/// One of a person's accounts (cash, a mobile wallet, a bank), with its balance
/// from `GET /api/accounts`.
class Account {
  final String id;
  final String name;

  /// `cash`, `mobile_wallet`, `bank` or `other`.
  final String kind;

  /// The currency's lower-case code (`mmk`, `usd`, `thb`).
  final String currency;
  final double openingBalance;
  final double balance;
  final int position;
  final bool archived;
  final DateTime? lastUsedAt;

  const Account({
    required this.id,
    required this.name,
    required this.kind,
    required this.currency,
    this.openingBalance = 0,
    this.balance = 0,
    this.position = 0,
    this.archived = false,
    this.lastUsedAt,
  });

  factory Account.fromJson(Map<String, dynamic> json) => Account(
        id: json['id'] as String,
        name: json['name'] as String,
        kind: json['kind'] as String,
        currency: json['currency'] as String,
        openingBalance: (json['opening_balance'] as num?)?.toDouble() ?? 0,
        balance: (json['balance'] as num?)?.toDouble() ?? 0,
        position: (json['position'] as num?)?.toInt() ?? 0,
        archived: json['archived'] == true,
        lastUsedAt: json['last_used_at'] == null ? null : parseInstant(json['last_used_at']),
      );

  Currency get currencyEnum => Currency.fromString(currency);
}

/// Each amount's part (0 to 1) of the amounts above zero; an amount at or below
/// zero has none. The amounts must be of one currency. Empty when fewer than
/// [atLeast] are above zero.
Map<String, double> amountShares(Map<String, double> amounts, {int atLeast = 1}) {
  final positive = {
    for (final e in amounts.entries)
      if (e.value > 0) e.key: e.value
  };
  if (positive.length < atLeast) return const {};
  final total = positive.values.fold(0.0, (sum, amount) => sum + amount);
  return {for (final e in positive.entries) e.key: e.value / total};
}

/// Each account's share of the money in its currency, by account id: none
/// for a currency where only one balance is above zero.
Map<String, double> balanceShares(Iterable<Account> accounts) {
  final byCurrency = <String, Map<String, double>>{};
  for (final a in accounts) {
    // A balance that reads as zero is no part of the money.
    if (roundsToZero(a.balance, a.currencyEnum)) continue;
    (byCurrency[a.currency] ??= {})[a.id] = a.balance;
  }
  return {for (final amounts in byCurrency.values) ...amountShares(amounts, atLeast: 2)};
}

/// A share in whole percent. A part never reads as nothing or as everything:
/// "<1%" under one percent, ">99%" when it would round up to 100%.
String shareLabel(double share) {
  if (share > 0 && share < 0.01) return '<1%';
  final percent = (share * 100).round();
  return share < 1 && percent == 100 ? '>99%' : '$percent%';
}

/// The balance at the end of [date].
class BalancePoint {
  final DateTime date;
  final double balance;

  const BalancePoint({required this.date, required this.balance});

  factory BalancePoint.fromJson(Map<String, dynamic> json) => BalancePoint(
        date: parseCalendarDate(json['date'] as String),
        balance: (json['balance'] as num).toDouble(),
      );
}

/// `GET /api/accounts/{id}/analysis`: one account's figures for a period.
/// Moves and family bills are neither [income] nor [spending].
class AccountAnalysis {
  final double startBalance;
  final double income;
  final double spending;
  final double movedIn;
  final double movedOut;
  final double paidForFamily;
  final double endBalance;
  final List<CategoryBreakdown> spendingByCategory;
  final List<BalancePoint> balancePoints;

  const AccountAnalysis({
    required this.startBalance,
    required this.income,
    required this.spending,
    required this.movedIn,
    required this.movedOut,
    required this.paidForFamily,
    required this.endBalance,
    required this.spendingByCategory,
    required this.balancePoints,
  });

  factory AccountAnalysis.fromJson(Map<String, dynamic> json) {
    double figure(String key) => (json[key] as num?)?.toDouble() ?? 0;
    return AccountAnalysis(
      startBalance: figure('start_balance'),
      income: figure('income'),
      spending: figure('spending'),
      movedIn: figure('moved_in'),
      movedOut: figure('moved_out'),
      paidForFamily: figure('paid_for_family'),
      endBalance: figure('end_balance'),
      spendingByCategory: [
        for (final c in (json['spending_by_category'] as List? ?? const []))
          CategoryBreakdown.fromJson(Map<String, dynamic>.from(c as Map)),
      ],
      balancePoints: [
        for (final p in (json['balance_points'] as List? ?? const []))
          BalancePoint.fromJson(Map<String, dynamic>.from(p as Map)),
      ],
    );
  }
}

/// The family's wallet in one currency, as `GET /api/accounts` reports it to a
/// member of the family; a member who can write may set its real balance by
/// [id].
class FamilyWalletBalance {
  final String id;
  final String currency;
  final double balance;

  const FamilyWalletBalance({required this.id, required this.currency, required this.balance});

  factory FamilyWalletBalance.fromJson(Map<String, dynamic> json) => FamilyWalletBalance(
        id: json['id'] as String,
        currency: json['currency'] as String,
        balance: (json['balance'] as num?)?.toDouble() ?? 0,
      );

  Currency get currencyEnum => Currency.fromString(currency);
}

/// One entry of an account's history with the account's balance right after it.
class AccountHistoryItem {
  final Transaction entry;
  final double runningBalance;

  const AccountHistoryItem({required this.entry, required this.runningBalance});

  factory AccountHistoryItem.fromJson(Map<String, dynamic> json) => AccountHistoryItem(
        entry: Transaction.fromJson(json),
        runningBalance: (json['running_balance'] as num?)?.toDouble() ?? 0,
      );
}

/// A page of `GET /api/accounts/{id}/history` (newest first); [next] is the
/// `before` cursor of the following page, null on the last.
class AccountHistoryPage {
  final List<AccountHistoryItem> items;
  final String? next;

  const AccountHistoryPage({required this.items, this.next});

  factory AccountHistoryPage.fromJson(Map<String, dynamic> json) => AccountHistoryPage(
        items: [
          for (final i in (json['items'] as List? ?? const []))
            AccountHistoryItem.fromJson(Map<String, dynamic>.from(i as Map)),
        ],
        next: json['next'] as String?,
      );
}

/// What `POST /api/accounts/{id}/set-balance` answers: the account with its new
/// balance, and the correction entry written (null when it already matched).
class SetBalanceResult {
  final Account account;
  final Transaction? correction;

  const SetBalanceResult({required this.account, this.correction});

  factory SetBalanceResult.fromJson(Map<String, dynamic> json) => SetBalanceResult(
        account: Account.fromJson(Map<String, dynamic>.from(json['account'] as Map)),
        correction: json['correction'] == null
            ? null
            : Transaction.fromJson(Map<String, dynamic>.from(json['correction'] as Map)),
      );
}

/// `GET /api/accounts`.
class AccountsOverview {
  final List<Account> accounts;

  /// Currency code -> the id of the account last used in it.
  final Map<String, String> lastUsed;

  /// The family's wallets; null when the person is not in a family.
  final List<FamilyWalletBalance>? familyWallet;

  const AccountsOverview({required this.accounts, required this.lastUsed, this.familyWallet});

  factory AccountsOverview.fromJson(Map<String, dynamic> json) => AccountsOverview(
        accounts: [
          for (final a in (json['accounts'] as List? ?? const []))
            Account.fromJson(Map<String, dynamic>.from(a as Map)),
        ],
        lastUsed: {
          for (final e in ((json['last_used'] as Map?) ?? const {}).entries) e.key as String: e.value as String,
        },
        familyWallet: json['family_wallet'] is List
            ? [
                for (final w in (json['family_wallet'] as List))
                  FamilyWalletBalance.fromJson(Map<String, dynamic>.from(w as Map)),
              ]
            : null,
      );
}
