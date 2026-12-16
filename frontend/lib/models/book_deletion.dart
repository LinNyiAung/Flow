import 'package:frontend/models/budget.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/goal_entry.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/utils/date_parsing.dart';

/// One item a family member deleted from the family book
/// (`items` of `GET /api/family/deletions`): what it was, who deleted it and
/// when, and a [snapshot] of the item as it stood.
///
/// The snapshot is `{"version": 1, "item": {...}, ...}`. The typed views below
/// read it and are null for an unknown version or anything that doesn't parse,
/// so a newer server never breaks the list: the row and the sheet's header and
/// footer still show.
class BookDeletion {
  static const String entry = 'entry';
  static const String move = 'move';
  static const String goal = 'goal';
  static const String budget = 'budget';

  final String id;

  /// [entry], [move], [goal] or [budget].
  final String itemType;

  /// Stored in English: the entry's note (or category), the goal's or budget's
  /// name, or the move's direction.
  final String title;
  final double? amount;
  final Currency? currency;
  final DateTime deletedAt;
  final FamilyMemberRef deletedBy;
  final Map<String, dynamic> snapshot;

  const BookDeletion({
    required this.id,
    required this.itemType,
    required this.title,
    this.amount,
    this.currency,
    required this.deletedAt,
    required this.deletedBy,
    this.snapshot = const {},
  });

  /// The record, or null when its id, item_type or deleted_at is missing or invalid.
  static BookDeletion? tryParse(Map<String, dynamic> json) {
    final id = json['id'];
    final itemType = json['item_type'];
    final deletedAt = parseInstantOrNull(json['deleted_at']);
    if (id is! String || itemType is! String || deletedAt == null) return null;
    return BookDeletion._fromJson(json, id, itemType, deletedAt);
  }

  factory BookDeletion.fromJson(Map<String, dynamic> json) =>
      tryParse(json) ?? (throw const FormatException('invalid deleted item record'));

  factory BookDeletion._fromJson(Map<String, dynamic> json, String id, String itemType, DateTime deletedAt) {
    final amount = json['amount'];
    final currency = json['currency'];
    final snapshot = json['snapshot'];
    return BookDeletion(
      id: id,
      itemType: itemType,
      title: json['title'] is String ? json['title'] as String : '',
      amount: amount is num ? amount.toDouble() : null,
      currency: currency is String ? Currency.fromString(currency) : null,
      deletedAt: deletedAt,
      deletedBy: FamilyMemberRef.tryParse(json['deleted_by']) ?? const FamilyMemberRef(memberId: '', displayName: ''),
      snapshot: snapshot is Map ? Map<String, dynamic>.from(snapshot) : const {},
    );
  }

  /// The snapshot's `item` when the snapshot is a version this app reads.
  Map<String, dynamic>? get _item {
    if (snapshot['version'] != 1) return null;
    final item = snapshot['item'];
    return item is Map ? Map<String, dynamic>.from(item) : null;
  }

  T? _parse<T>(T Function(Map<String, dynamic> json) build) {
    final item = _item;
    if (item == null) return null;
    try {
      return build(item);
    } catch (_) {
      return null;
    }
  }

  /// The deleted entry (type [entry]).
  Transaction? get entryItem => itemType == entry ? _parse(Transaction.fromJson) : null;

  /// The deleted goal (type [goal]).
  Goal? get goalItem => itemType == goal ? _parse(Goal.fromJson) : null;

  /// A deleted goal's whole history, newest first as the server sent it.
  List<GoalEntry> get goalHistory {
    if (itemType != goal || snapshot['version'] != 1) return const [];
    final history = snapshot['history'];
    final entries = history is Map ? history['entries'] : null;
    if (entries is! List) return const [];
    try {
      return [for (final e in entries) GoalEntry.fromJson(Map<String, dynamic>.from(e as Map))];
    } catch (_) {
      return const [];
    }
  }

  /// The deleted budget (type [budget]).
  Budget? get budgetItem => itemType == budget ? _parse(Budget.fromJson) : null;

  /// A move: money went into the family wallet (else it came out of it).
  bool get moveIntoFamily => _item?['direction'] == 'into_family';

  /// A move's date, or null.
  DateTime? get moveDate {
    if (itemType != move) return null;
    return parseWallClockOrNull(_item?['date']);
  }

  /// The names an entry was for (empty: the whole family).
  List<String> get forWhomNames {
    if (snapshot['version'] != 1) return const [];
    final names = snapshot['for_whom_names'];
    if (names is! List) return const [];
    return [
      for (final n in names)
        if (n is Map && n['display_name'] is String) n['display_name'] as String,
    ];
  }
}

/// A page of `GET /api/family/deletions`: the records, newest first, and the
/// id to pass as `before` for the next page (null on the last page).
class BookDeletionPage {
  final List<BookDeletion> items;
  final String? nextBefore;

  const BookDeletionPage({required this.items, this.nextBefore});

  factory BookDeletionPage.fromJson(Map<String, dynamic> json) {
    final items = json['items'];
    final next = json['next_before'];
    return BookDeletionPage(
      // A record that can't be read is skipped, so one bad row doesn't fail the page.
      items: items is List
          ? [
              for (final i in items.whereType<Map>())
                if (BookDeletion.tryParse(Map<String, dynamic>.from(i)) case final record?) record,
            ]
          : const [],
      nextBefore: next is String ? next : null,
    );
  }
}
