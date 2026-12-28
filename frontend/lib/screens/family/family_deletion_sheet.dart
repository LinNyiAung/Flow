import 'package:flutter/material.dart';
import 'package:frontend/models/book_deletion.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/family/family_deletions_screen.dart';
import 'package:frontend/screens/goals/goal_entry_tile.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:provider/provider.dart';

/// A deleted item as it stood, read only (a tap on a row of the Deleted items
/// list): what it was, its details by type, and who deleted it and when. An
/// unknown snapshot version, or one that doesn't parse, shows the header and
/// the footer only.
class FamilyDeletionSheet extends StatelessWidget {
  const FamilyDeletionSheet({super.key, required this.record});

  final BookDeletion record;

  static const Key sheetKey = ValueKey('family-deletion-sheet');

  static Future<void> show(BuildContext context, BookDeletion record) =>
      showAppBottomSheet<void>(context: context, builder: (_) => FamilyDeletionSheet(record: record));

  String _typeTitle(AppLocalizations l) => switch (record.itemType) {
        BookDeletion.move => l.familyDeletedMove,
        BookDeletion.goal => l.familyDeletedGoal,
        BookDeletion.budget => l.familyDeletedBudget,
        _ => l.familyDeletedEntry,
      };

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final amount = record.amount;
    final currency = record.currency;
    return SingleChildScrollView(
      key: sheetKey,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            _typeTitle(l),
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
          ),
          const SizedBox(height: 6),
          Text(deletionDisplayTitle(context, record), style: Theme.of(context).textTheme.titleLarge),
          if (amount != null && currency != null) ...[
            const SizedBox(height: 4),
            Text(formatMoney(amount, currency),
                style: AppTheme.money(22, weight: FontWeight.w700, color: Theme.of(context).colorScheme.onSurface)),
          ],
          const SizedBox(height: 12),
          ..._details(context, l),
          const SizedBox(height: 16),
          Text(
            deletionByLine(context, record),
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
          ),
        ],
      ),
    );
  }

  List<Widget> _details(BuildContext context, AppLocalizations l) => switch (record.itemType) {
        BookDeletion.entry => _entry(context, l),
        BookDeletion.goal => _goal(context, l),
        BookDeletion.budget => _budget(context, l),
        BookDeletion.move => _move(context, l),
        _ => const [],
      };

  List<Widget> _entry(BuildContext context, AppLocalizations l) {
    final Transaction? entry = record.entryItem;
    if (entry == null) return const [];
    final family = Provider.of<FamilyProvider?>(context, listen: false);
    final note = (entry.description ?? '').trim();
    final by = entry.addedBy;
    final names = record.forWhomNames;
    return [
      _Field(l.categoryLabel, categoryLabel(context, entry.subCategory, entry.subCategoryMy)),
      _Field(l.dateLabel, AppDates.full(context, entry.date)),
      if (note.isNotEmpty) _Field(l.dataLabelDescription, note),
      if (by != null) _Field(null, l.addedByName(memberRefName(l, by, family))),
      _Field(l.forWhomLabel, names.isEmpty ? l.wholeFamily : names.join(', ')),
    ];
  }

  List<Widget> _goal(BuildContext context, AppLocalizations l) {
    final Goal? goal = record.goalItem;
    if (goal == null) return const [];
    final history = record.goalHistory;
    return [
      _Field(l.targetAmount, formatMoney(goal.targetAmount, goal.currency)),
      _Field(l.savedLabel, formatMoney(goal.currentAmount, goal.currency)),
      for (final entry in history) ...[
        const Divider(height: 20),
        GoalEntryTile(entry: entry, currency: goal.currency, showName: true),
      ],
    ];
  }

  List<Widget> _budget(BuildContext context, AppLocalizations l) {
    final Budget? budget = record.budgetItem;
    if (budget == null) return const [];
    final language = l.locale.languageCode;
    final period = switch (budget.period) {
      BudgetPeriod.weekly => l.weekly,
      BudgetPeriod.monthly => l.monthly,
      BudgetPeriod.yearly => l.yearly,
      BudgetPeriod.custom => l.custom,
    };
    return [
      _Field(l.period, '$period · ${AppDates.range(context, budget.startDate, budget.endDate)}'),
      _Field(l.totalBudget, formatMoney(budget.totalBudget, budget.currency)),
      for (final line in budget.categoryBudgets)
        _Field(line.labelIn(language), formatMoney(line.allocatedAmount, budget.currency)),
    ];
  }

  List<Widget> _move(BuildContext context, AppLocalizations l) {
    // The header already shows the direction and the amount. Only the mover can undo a move, so they are the
    // footer's deleter: show that resolved name (the snapshot's own may be from before a rename).
    final family = Provider.of<FamilyProvider?>(context, listen: false);
    final date = record.moveDate;
    return [
      _Field(null, l.addedByName(memberRefName(l, record.deletedBy, family))),
      if (date != null) _Field(l.dateLabel, AppDates.full(context, date)),
    ];
  }
}

/// A label and its value on one line (the value wraps); no label: just the text.
class _Field extends StatelessWidget {
  const _Field(this.label, this.value);

  final String? label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final label = this.label;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: label == null
          ? Text(value, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w500, color: scheme.onSurface))
          : Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  flex: 4,
                  child: Text(label, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant)),
                ),
                const SizedBox(width: 12),
                Expanded(
                  flex: 6,
                  child: Text(
                    value,
                    textAlign: TextAlign.end,
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurface),
                  ),
                ),
              ],
            ),
    );
  }
}
