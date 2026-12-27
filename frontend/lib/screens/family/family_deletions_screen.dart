import 'package:flutter/material.dart';
import 'package:frontend/models/book_deletion.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/family/family_deletion_sheet.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:provider/provider.dart';

/// Loads one page of the deleted items (see [ApiService.getFamilyDeletions]).
typedef FamilyDeletionsLoader = Future<BookDeletionPage> Function({int limit, String? before});

/// What a record is called on screen. The server stores English titles, so the
/// app localizes: a move by its direction, an entry without a note by its
/// category's name (Myanmar where set), anything else as stored.
String deletionDisplayTitle(BuildContext context, BookDeletion record) {
  final l = AppLocalizations.of(context);
  switch (record.itemType) {
    case BookDeletion.move:
      return record.moveIntoFamily ? l.transferToFamily : l.transferFromFamily;
    case BookDeletion.entry:
      final entry = record.entryItem;
      if (entry != null && (entry.description ?? '').trim().isEmpty) {
        return categoryLabel(context, entry.subCategory, entry.subCategoryMy);
      }
      return record.title;
    default:
      return record.title;
  }
}

/// The "Deleted by ... · date" line of a record.
String deletionByLine(BuildContext context, BookDeletion record) {
  final l = AppLocalizations.of(context);
  final family = Provider.of<FamilyProvider?>(context, listen: false);
  return l.familyDeletedBy(memberRefName(l, record.deletedBy, family), AppDates.full(context, record.deletedAt));
}

/// The icon of a record's type.
IconData deletionIcon(String itemType) => switch (itemType) {
      BookDeletion.move => Icons.swap_horiz_rounded,
      BookDeletion.goal => Icons.flag_rounded,
      BookDeletion.budget => Icons.pie_chart_rounded,
      _ => Icons.receipt_long_rounded,
    };

/// The family book's Deleted items (from the Family screen): what members
/// deleted, newest first, 30 at a time behind a "Show more" button. A tap
/// opens the read-only [FamilyDeletionSheet]. Every member can read it.
///
/// No mascot: an empty list is good news, not missing data to add.
class FamilyDeletionsScreen extends StatefulWidget {
  const FamilyDeletionsScreen({super.key, this.loader});

  /// Tests: stands in for [ApiService.getFamilyDeletions].
  final FamilyDeletionsLoader? loader;

  static const Key loadMoreKey = ValueKey('family-deletions-more');
  static const Key retryKey = ValueKey('family-deletions-retry');
  static const Key emptyKey = ValueKey('family-deletions-empty');

  static Key rowKey(String id) => ValueKey('family-deletion-$id');

  @override
  State<FamilyDeletionsScreen> createState() => _FamilyDeletionsScreenState();
}

class _FamilyDeletionsScreenState extends State<FamilyDeletionsScreen> {
  final List<BookDeletion> _items = [];
  String? _nextBefore;
  bool _loading = true;
  bool _loadingMore = false;
  bool _failed = false;

  /// Bumped by every [_first]: a page that comes back after a newer reload started is dropped.
  int _generation = 0;

  FamilyDeletionsLoader get _load => widget.loader ?? ApiService.getFamilyDeletions;

  @override
  void initState() {
    super.initState();
    _first();
  }

  Future<void> _first() async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _loadingMore = false;
      _failed = false;
    });
    try {
      final page = await _load();
      if (!mounted || generation != _generation) return;
      setState(() {
        _items
          ..clear()
          ..addAll(page.items);
        _nextBefore = page.nextBefore;
        _loading = false;
      });
    } catch (_) {
      if (!mounted || generation != _generation) return;
      // A failed refresh keeps the list that is shown; only a failed first load shows the error view.
      final keep = _items.isNotEmpty;
      setState(() {
        _failed = !keep;
        _loading = false;
      });
      if (keep) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(AppLocalizations.of(context).familyDeletedLoadFailed)));
      }
    }
  }

  Future<void> _more() async {
    final before = _nextBefore;
    if (before == null || _loadingMore) return;
    final generation = _generation;
    setState(() => _loadingMore = true);
    try {
      final page = await _load(before: before);
      if (!mounted || generation != _generation) return;
      setState(() {
        _items.addAll(page.items);
        _nextBefore = page.nextBefore;
        _loadingMore = false;
      });
    } catch (_) {
      if (!mounted || generation != _generation) return;
      setState(() => _loadingMore = false);
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(AppLocalizations.of(context).familyDeletedLoadFailed)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(l.familyDeletedItems)),
      body: RefreshIndicator(onRefresh: _first, color: AppTheme.accentFor(context), child: _body(context, l)),
    );
  }

  Widget _body(BuildContext context, AppLocalizations l) {
    final scheme = Theme.of(context).colorScheme;
    if (_loading && _items.isEmpty) {
      return ListView(children: const [Padding(padding: EdgeInsets.all(48), child: Center(child: CircularProgressIndicator()))]);
    }
    if (_failed) {
      return ListView(
        padding: const EdgeInsets.all(32),
        children: [
          Text(l.familyDeletedLoadFailed, textAlign: TextAlign.center),
          const SizedBox(height: 12),
          Center(child: FilledButton(key: FamilyDeletionsScreen.retryKey, onPressed: _first, child: Text(l.tryAgain))),
        ],
      );
    }
    if (_items.isEmpty) {
      return ListView(
        padding: const EdgeInsets.all(32),
        children: [
          Text(
            l.familyDeletedNone,
            key: FamilyDeletionsScreen.emptyKey,
            textAlign: TextAlign.center,
            style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant, height: 1.5),
          ),
        ],
      );
    }
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
      children: [
        Card(
          child: Column(
            children: [
              for (final record in _items) _row(context, l, record),
            ],
          ),
        ),
        if (_nextBefore != null) ...[
          const SizedBox(height: 12),
          Center(
            child: TextButton(
              key: FamilyDeletionsScreen.loadMoreKey,
              onPressed: _loadingMore ? null : _more,
              child: _loadingMore
                  ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(l.familyDeletedLoadMore),
            ),
          ),
        ],
      ],
    );
  }

  Widget _row(BuildContext context, AppLocalizations l, BookDeletion record) {
    final amount = record.amount;
    final currency = record.currency;
    return AppListRow(
      key: FamilyDeletionsScreen.rowKey(record.id),
      icon: deletionIcon(record.itemType),
      title: deletionDisplayTitle(context, record),
      subtitle: deletionByLine(context, record),
      trailingText: amount != null && currency != null ? formatMoney(amount, currency) : null,
      trailingTextColor: Theme.of(context).colorScheme.onSurface,
      onTap: () => FamilyDeletionSheet.show(context, record),
    );
  }
}
