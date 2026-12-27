import 'package:frontend/models/family.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/utils/date_parsing.dart';

/// A repeat: the template and schedule that make an entry on its own every
/// so often (`RepeatResponse`). [canChange], [canStop] and [canDelete] are the
/// server's answer for the signed-in person.
class Repeat {
  static const statusActive = 'active';
  static const statusStopped = 'stopped';
  static const statusEnded = 'ended';

  final String id;
  final String bookId;
  final TransactionType type;
  final String? categoryId;
  final String mainCategory;
  final String subCategory;
  final String? mainCategoryMy;
  final String? subCategoryMy;
  final double amount;
  final Currency currency;
  final String? accountId;
  final String? description;

  /// Member ids it is for; empty is Whole family.
  final List<String> forWhom;

  /// Who set it up (family book); null in a personal book.
  final FamilyMemberRef? addedBy;

  /// My own account that pays the copies; null for anyone but the payer.
  final String? paidFromAccountId;

  /// Whose own account pays the next copies (every member of the family gets
  /// the name); null when nobody's does right now, and from an older server.
  final FamilyMemberRef? paidBy;

  /// The payer only: [paidFromAccountId] is archived, so the family wallet
  /// pays until it is restored or another account is chosen.
  final bool paidFromArchived;
  final RecurrenceConfig schedule;
  final DateTime? startsAt;
  final String status;

  /// The day it was stopped (the end date when it ended); null for repeats
  /// that were already stopped before the day was recorded.
  final DateTime? stoppedOn;

  /// The next copy's day; null when there is none.
  final DateTime? nextDate;
  final bool canChange;
  final bool canStop;

  /// Only one that makes no more copies; false from an older server.
  final bool canDelete;

  const Repeat({
    required this.id,
    required this.bookId,
    required this.type,
    this.categoryId,
    required this.mainCategory,
    required this.subCategory,
    this.mainCategoryMy,
    this.subCategoryMy,
    required this.amount,
    required this.currency,
    this.accountId,
    this.description,
    this.forWhom = const [],
    this.addedBy,
    this.paidFromAccountId,
    this.paidBy,
    this.paidFromArchived = false,
    required this.schedule,
    this.startsAt,
    required this.status,
    this.stoppedOn,
    this.nextDate,
    this.canChange = false,
    this.canStop = false,
    this.canDelete = false,
  });

  bool get isActive => status == statusActive;
  bool get isEnded => status == statusEnded;

  /// The note to show as its name, or null when there is none.
  String? get note => (description == null || description!.trim().isEmpty) ? null : description!.trim();

  factory Repeat.fromJson(Map<String, dynamic> json) => Repeat(
        id: json['id'] as String,
        bookId: (json['book_id'] ?? '') as String,
        type: json['type'] == 'inflow' ? TransactionType.inflow : TransactionType.outflow,
        categoryId: json['category_id'] as String?,
        mainCategory: (json['main_category'] ?? '') as String,
        subCategory: (json['sub_category'] ?? '') as String,
        mainCategoryMy: json['main_category_my'] as String?,
        subCategoryMy: json['sub_category_my'] as String?,
        amount: (json['amount'] as num).toDouble(),
        currency: Currency.fromString((json['currency'] ?? 'usd') as String),
        accountId: json['account_id'] as String?,
        description: json['description'] as String?,
        forWhom: [for (final id in (json['for_whom'] as List? ?? const [])) id as String],
        addedBy: FamilyMemberRef.tryParse(json['added_by']),
        paidFromAccountId: json['paid_from_account_id'] as String?,
        paidBy: FamilyMemberRef.tryParse(json['paid_by']),
        paidFromArchived: json['paid_from_archived'] == true,
        schedule: RecurrenceConfig.fromJson(Map<String, dynamic>.from(json['schedule'] as Map)),
        startsAt: parseWallClockOrNull(json['starts_at']),
        status: (json['status'] ?? statusActive) as String,
        stoppedOn: parseCalendarDateOrNull(json['stopped_on']),
        nextDate: parseCalendarDateOrNull(json['next_date']),
        canChange: json['can_change'] == true,
        canStop: json['can_stop'] == true,
        canDelete: json['can_delete'] == true,
      );
}
