import 'package:frontend/models/family.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/user.dart';

enum TransactionType { inflow, outflow }


class Transaction {
  final String id;
  final String bookId;
  final TransactionType type;
  final String mainCategory;
  final String subCategory;

  /// The sub category's id and its main's, and the Myanmar names; null from an
  /// older server.
  final String? categoryId;
  final String? mainCategoryId;
  final String? mainCategoryMy;
  final String? subCategoryMy;
  final DateTime date;
  final String? description;
  final double amount;
  final Currency currency; // NEW
  final DateTime createdAt;
  final DateTime updatedAt;
  final TransactionRecurrence? recurrence;
  final String? parentTransactionId;

  /// Family book: who recorded it (null in a personal book).
  final FamilyMemberRef? addedBy;

  /// Family book: the member ids it was for; empty means Whole family.
  final List<String> forWhom;

  /// The account the entry is on. A family-book row never carries a personal
  /// account: it is the family wallet's id (or null from an older server).
  final String? accountId;

  /// Set on each leg of a move (between two accounts, or with the family
  /// wallet); null for a normal entry.
  final String? moveId;

  /// `own_accounts`, `family_wallet` or `family_payment` on a leg of a move.
  final String? moveKind;

  /// A family bill paid from a member's account: the payment move's id. Set
  /// for everyone in the family; the payer's account only reaches the payer
  /// ([paidFromAccountId]).
  final String? paidByMoveId;

  /// A family bill's payer account, sent only to the member who paid.
  final String? paidFromAccountId;

  Transaction({
    required this.id,
    required this.bookId,
    required this.type,
    required this.mainCategory,
    required this.subCategory,
    this.categoryId,
    this.mainCategoryId,
    this.mainCategoryMy,
    this.subCategoryMy,
    required this.date,
    this.description,
    required this.amount,
    required this.currency, // NEW
    required this.createdAt,
    required this.updatedAt,
    this.recurrence,
    this.parentTransactionId,
    this.addedBy,
    this.forWhom = const [],
    this.accountId,
    this.moveId,
    this.moveKind,
    this.paidByMoveId,
    this.paidFromAccountId,
  });

  /// One leg of a move: not income or spending, and it can't be edited.
  bool get isMove => moveId != null;

  factory Transaction.fromJson(Map<String, dynamic> json) {
    return Transaction(
      id: json['id'],
      bookId: json['book_id'],
      type: json['type'] == 'inflow'
          ? TransactionType.inflow
          : TransactionType.outflow,
      mainCategory: json['main_category'],
      subCategory: json['sub_category'],
      categoryId: json['category_id'] as String?,
      mainCategoryId: json['main_category_id'] as String?,
      mainCategoryMy: json['main_category_my'] as String?,
      subCategoryMy: json['sub_category_my'] as String?,
      date: parseWallClock(json['date']),
      description: json['description'],
      amount: json['amount'].toDouble(),
      currency: Currency.fromString(json['currency'] ?? 'usd'), // NEW
      createdAt: parseInstant(json['created_at']),
      updatedAt: parseInstant(json['updated_at']),
      recurrence: json['recurrence'] != null
          ? TransactionRecurrence.fromJson(json['recurrence'])
          : null,
      parentTransactionId: json['parent_transaction_id'],
      addedBy: FamilyMemberRef.tryParse(json['added_by']),
      forWhom: json['for_whom'] is List
          ? List<String>.unmodifiable((json['for_whom'] as List).whereType<String>())
          : const [],
      accountId: json['account_id'] as String?,
      moveId: json['move_id'] as String?,
      moveKind: json['move_kind'] as String?,
      paidByMoveId: json['paid_by_move_id'] as String?,
      paidFromAccountId: json['paid_from_account_id'] as String?,
    );
  }

  Map<String, dynamic> toJson({bool forUpdate = false}) {
    Map<String, dynamic> data = {
      'type': type.name,
      'main_category': mainCategory,
      'sub_category': subCategory,
      if (categoryId != null) 'category_id': categoryId,
      'date': toWallClockString(date),
      'description': description,
      'amount': amount,
      'currency': currency.name, // NEW
      if (recurrence != null) 'recurrence': recurrence!.toJson(),
    };
    if (forUpdate) {
      data.remove('created_at');
      data.remove('updated_at');
      data.remove('book_id');
      data.remove('id');
    }
    return data;
  }

  // Helper method to display amount with currency symbol
  String get displayAmount {
    return formatMoney(amount, currency);
  }
}

class Balance {
  final Currency currency;
  final double balance;
  final double availableBalance;
  final double allocatedToGoals;
  final double totalInflow;
  final double totalOutflow;

  Balance({
    required this.currency,
    required this.balance,
    required this.availableBalance,
    required this.allocatedToGoals,
    required this.totalInflow,
    required this.totalOutflow,
  });

  factory Balance.fromJson(Map<String, dynamic> json) {
    return Balance(
      currency: Currency.fromString(json['currency'] ?? 'usd'),
      // FIX: Add (json['field'] ?? 0) to handle nulls safely
      balance: (json['balance'] ?? 0).toDouble(),
      availableBalance: (json['available_balance'] ?? 0).toDouble(),
      allocatedToGoals: (json['allocated_to_goals'] ?? 0).toDouble(),
      totalInflow: (json['total_inflow'] ?? 0).toDouble(),
      totalOutflow: (json['total_outflow'] ?? 0).toDouble(),
    );
  }

  // Helper method to display balance with currency symbol
  String get displayBalance {
    return formatMoney(balance, currency);
  }
}

// NEW - Multi-currency balance model
class MultiCurrencyBalance {
  final Map<Currency, Balance> balances;

  MultiCurrencyBalance({required this.balances});

  factory MultiCurrencyBalance.fromJson(Map<String, dynamic> json) {
    final balancesData = json['balances'] as Map<String, dynamic>;
    final balances = <Currency, Balance>{};

    balancesData.forEach((key, value) {
      final currency = Currency.fromString(key);
      balances[currency] = Balance.fromJson(value as Map<String, dynamic>);
    });

    return MultiCurrencyBalance(balances: balances);
  }

  // Get balance for specific currency
  Balance? getBalanceForCurrency(Currency currency) {
    return balances[currency];
  }

  // Get all currencies with transactions
  List<Currency> get currencies => balances.keys.toList();
}

/// One sub category of the picker: its permanent id, the English name and the
/// Myanmar name (null when none was set).
class SubCategory {
  final String id;
  final String name;
  final String? nameMy;

  const SubCategory({required this.id, required this.name, this.nameMy});

  factory SubCategory.fromJson(Map<String, dynamic> json) => SubCategory(
        id: json['id'] as String,
        name: json['name'] as String,
        nameMy: json['name_my'] as String?,
      );
}

class Category {
  /// Null from an older server.
  final String? id;
  final String mainCategory;
  final String? nameMy;
  final String? icon;
  final List<String> subCategories;

  /// The subs with their ids; empty from an older server (use [subCategories]).
  final List<SubCategory> subs;

  Category({
    this.id,
    required this.mainCategory,
    this.nameMy,
    this.icon,
    required this.subCategories,
    this.subs = const [],
  });

  factory Category.fromJson(Map<String, dynamic> json) {
    final subs = (json['subs'] is List)
        ? (json['subs'] as List).whereType<Map>().map((s) => SubCategory.fromJson(Map<String, dynamic>.from(s))).toList()
        : <SubCategory>[];
    return Category(
      id: json['id'] as String?,
      mainCategory: json['main_category'],
      nameMy: json['name_my'] as String?,
      icon: json['icon'] as String?,
      subCategories: List<String>.from(json['sub_categories']),
      subs: subs,
    );
  }

  /// The id of the sub named [name] (null from an older server).
  String? subIdFor(String name) {
    for (final s in subs) {
      if (s.name == name) return s.id;
    }
    return null;
  }

  /// The subs as (name, id) for a picker; the id is null from an older server.
  List<(String, String?)> get subChoices => subs.isNotEmpty
      ? [for (final s in subs) (s.name, s.id)]
      : [for (final n in subCategories) (n, null)];

  /// The sub with id [id], or null.
  SubCategory? subById(String? id) {
    if (id == null) return null;
    for (final s in subs) {
      if (s.id == id) return s;
    }
    return null;
  }
}
