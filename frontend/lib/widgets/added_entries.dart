import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:provider/provider.dart';

/// The entries that were added on the new entry form, in a panel: tap one to
/// correct it in the form, or remove it.
class AddedEntriesSheet extends StatefulWidget {
  const AddedEntriesSheet({
    super.key,
    required this.entries,
    required this.total,
    required this.accountOf,
    required this.isMarked,
    required this.onCorrect,
    required this.onRemove,
  });

  static Key entryKey(int index) => ValueKey('added-entry-$index');
  static Key removeKey(int index) => ValueKey('added-entry-remove-$index');
  static const Key problemKey = ValueKey('added-entry-problem');

  /// The form's own list: [onRemove] changes it.
  final List<HeldEntry> entries;
  final String Function() total;

  /// The name of the account that an entry is saved with; null: not known.
  final String? Function(HeldEntry entry) accountOf;
  final bool Function(HeldEntry entry) isMarked;

  /// Takes an entry back into the form, or answers why it can't be yet.
  final String? Function(HeldEntry entry) onCorrect;
  final ValueChanged<HeldEntry> onRemove;

  @override
  State<AddedEntriesSheet> createState() => _AddedEntriesSheetState();
}

class _AddedEntriesSheetState extends State<AddedEntriesSheet> {
  /// Tapped, but the form could not take it.
  HeldEntry? _refused;
  String _problem = '';

  void _correct(HeldEntry entry) {
    final problem = widget.onCorrect(entry);
    if (problem == null) return Navigator.pop(context);
    setState(() {
      _refused = entry;
      _problem = problem;
    });
  }

  void _remove(HeldEntry entry) {
    widget.onRemove(entry);
    if (widget.entries.isEmpty) return Navigator.pop(context);
    setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(4, 0, 4, 12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '${l.total}: ${widget.total()}',
                style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurface),
              ),
              const SizedBox(height: 4),
              Text(l.tapEntryToCorrectHint, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant)),
            ],
          ),
        ),
        for (final (i, entry) in widget.entries.indexed) _tile(context, l, scheme, i, entry),
      ],
    );
  }

  Widget _tile(BuildContext context, AppLocalizations l, ColorScheme scheme, int index, HeldEntry entry) {
    final data = entry.data;
    final isInflow = data.type == TransactionType.inflow;
    final color = isInflow ? AppTheme.accentFor(context) : scheme.error;
    final amount = formatMoney(data.amount, data.currency);
    final category = categoryLabel(context, data.subCategory, entry.category?.subMy);
    final account = widget.accountOf(entry);
    final note = data.description ?? '';
    final forWhom = data.forWhom;
    final small = TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant);
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Material(
        color: Theme.of(context).cardTheme.color,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: BorderSide(color: scheme.outline),
        ),
        clipBehavior: Clip.antiAlias,
        child: Row(
          children: [
            Expanded(
              child: InkWell(
                key: AddedEntriesSheet.entryKey(index),
                onTap: () => _correct(entry),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(14, 12, 4, 12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (widget.isMarked(entry)) const SentBeforeNote(),
                      Row(
                        children: [
                          Icon(isInflow ? Icons.arrow_upward_rounded : Icons.arrow_downward_rounded, size: 18, color: color),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              category,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Icon(Icons.edit_rounded, size: 18, color: scheme.onSurfaceVariant),
                        ],
                      ),
                      const SizedBox(height: 2),
                      Text(amount, style: AppTheme.money(15, weight: FontWeight.w800, color: color)),
                      const SizedBox(height: 2),
                      Text([AppDates.full(context, data.date), if (account != null) account].join(' · '), style: small),
                      if (forWhom != null)
                        Text(
                          '${l.forWhomLabel}: ${forWhomSummary(l, forWhom, Provider.of<FamilyProvider?>(context))}',
                          style: small,
                        ),
                      if (note.isNotEmpty) Text(note, maxLines: 2, overflow: TextOverflow.ellipsis, style: small),
                      if (identical(_refused, entry))
                        Padding(
                          padding: const EdgeInsets.only(top: 6),
                          child: Semantics(
                            liveRegion: true,
                            child: Text(
                              _problem,
                              key: AddedEntriesSheet.problemKey,
                              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.error),
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
            IconButton(
              key: AddedEntriesSheet.removeKey(index),
              tooltip: l.removeNamed('$category $amount'),
              icon: const Icon(Icons.close_rounded),
              onPressed: () => _remove(entry),
            ),
          ],
        ),
      ),
    );
  }
}
