import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:intl/intl.dart' show NumberFormat;

/// What the edit form hands on to Split, which makes several entries of the
/// stored one.
class EntryStart {
  const EntryStart({
    required this.type,
    required this.currency,
    this.category,
    this.note = '',
  });

  final TransactionType type;
  final Currency currency;
  final CategoryPick? category;
  final String note;
}

/// One amount with its category and note, in a form that has several.
class EntryRow {
  EntryRow({this.category, this.note = ''})
      : _startNote = note,
        _startCategory = category;

  /// As it was typed on the keypad (see [typeAmount]); empty: none yet.
  String amount = '';
  String note;

  /// Where the row is on the page, to scroll to it.
  final GlobalKey key = GlobalKey();

  /// And where its amount is: a part can be higher than the room for it.
  final GlobalKey amountPlace = GlobalKey();

  CategoryPick? category;

  final String _startNote;
  final CategoryPick? _startCategory;

  /// Whether anything is in it; a row with nothing is no entry.
  bool get isUsed => amount.isNotEmpty || note.trim().isNotEmpty || category != null;

  /// Whether something was typed or picked here, beside what it came with.
  bool get hasChanges =>
      amount.isNotEmpty ||
      note != _startNote ||
      !(category?.isSame(_startCategory) ?? _startCategory == null);
}

/// The smallest amount [currency] has, in hundredths: 100 for kyat, 1 for
/// dollars.
int smallestUnit(Currency currency) => switch (currency.decimals) { 0 => 100, 1 => 10, _ => 1 };

/// [hundredths] as [formatMoney] shows it, with the cents that an older entry
/// in a currency without them can have.
String rowMoney(int hundredths, Currency currency) => hundredths % smallestUnit(currency) == 0
    ? formatMoney(hundredths / 100, currency)
    : '${currency.symbol}${NumberFormat('#,##0.00', 'en_US').format(hundredths / 100)}';

/// The rows of a form with several amounts, and the categories they choose
/// from. The form adds its first rows and calls [loadCategories] once.
mixin EntryRowsForm<T extends StatefulWidget> on State<T> {
  final List<EntryRow> rows = [];

  List<Category> _categories = [];
  int _categoryRequest = 0;
  bool _loadingCategories = false;
  bool get loadingCategories => _loadingCategories;

  TransactionType get rowsType;

  /// Something in a row changed, or a row came or went.
  void rowsChanged() => setState(() {});

  /// The categories could not be read when one was to be picked.
  void categoriesFailed();

  void addRow(EntryRow row) => rows.add(row);

  void removeRow(EntryRow row) {
    rows.remove(row);
    rowsChanged();
  }

  /// The amount of [row] in whole hundredths, so that amounts add up exactly;
  /// or what is wrong with it.
  ({int? hundredths, String? problem}) amountOf(EntryRow row) {
    final l = AppLocalizations.of(context);
    if (row.amount.isEmpty) return (hundredths: null, problem: l.validationAmountRequired);
    final hundredths = ((typedAmount(row.amount) ?? 0) * 100).round();
    if (hundredths == 0) return (hundredths: null, problem: l.validationAmountPositive);
    return (hundredths: hundredths, problem: null);
  }

  /// The sum of the amounts, in hundredths.
  int get rowsTotal => rows.fold(0, (sum, row) => sum + (amountOf(row).hundredths ?? 0));

  Iterable<EntryRow> get usedRows => rows.where((row) => row.isUsed);

  /// Whether [row] has an amount and a category.
  bool isComplete(EntryRow row) => row.category != null && amountOf(row).hundredths != null;

  /// What the person typed and picked in the rows, to know a try to save them
  /// again.
  String asTyped() => jsonEncode([
        for (final row in usedRows)
          [amountOf(row).hundredths, row.category?.id, row.category?.main, row.category?.sub, row.note.trim()],
      ]);

  /// Reads the categories of [rowsType]; true when they are there.
  Future<bool> loadCategories() async {
    final request = ++_categoryRequest;
    setState(() => _loadingCategories = true);
    List<Category>? read;
    try {
      read = await ApiService.getCategories(rowsType);
    } catch (e) {
      debugPrint('Error loading categories: $e');
    }
    if (!mounted || request != _categoryRequest) return false;
    setState(() {
      _loadingCategories = false;
      _categories = read ?? const [];
    });
    return read != null;
  }

  Future<void> pickCategory(EntryRow row) async {
    // Not read yet, or not at the first try.
    if (_categories.isEmpty && !await loadCategories()) {
      if (mounted && !_loadingCategories) categoriesFailed();
      return;
    }
    if (!mounted) return;
    final pick = await showCategorySheet(context, categories: _categories, chosen: row.category);
    if (pick == null || !mounted || !rows.contains(row)) return;
    row.category = pick;
    rowsChanged();
  }
}

/// The category, note and amount of one [EntryRow]. The keypad types into the
/// [chosen] one.
class EntryRowCard extends StatelessWidget {
  const EntryRowCard({
    super.key,
    required this.row,
    required this.index,
    required this.name,
    required this.currency,
    required this.chosen,
    required this.onChoose,
    required this.onPickCategory,
    required this.onNote,
    this.onRemove,
    this.loadingCategories = false,
    this.amountProblem,
    this.categoryProblem = false,
  });

  static Key amountKey(int index) => ValueKey('row-amount-$index');
  static Key categoryKey(int index) => ValueKey('row-category-$index');
  static Key noteKey(int index) => ValueKey('row-note-$index');
  static Key removeKey(int index) => ValueKey('row-remove-$index');

  /// Whether a card whose content is [width] wide has its amount on a line of
  /// its own.
  static bool stacks(BuildContext context, double width) =>
      width < 300 || MediaQuery.textScalerOf(context).scale(14) > 17;

  static double _amountHeight(BuildContext context) =>
      math.max(60, MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3).scale(20) * 1.6);

  /// How high a card is, with a category name of two lines.
  static double height(BuildContext context, double width) {
    final scaler = MediaQuery.textScalerOf(context);
    final line = Localizations.localeOf(context).languageCode == 'my' ? 1.6 : 1.4;
    final texts = math.max(48.0, 2 * scaler.scale(15) * line + 4) + math.max(44.0, scaler.scale(13) * line + 4);
    final amount = _amountHeight(context);
    // Its padding and outline.
    return 8 + (stacks(context, width) ? texts + amount : math.max(texts, amount));
  }

  /// How much of a card shows an amount.
  static double amountRoom(BuildContext context) => _amountHeight(context) + 8;

  final EntryRow row;
  final int index;

  /// "Part 1".
  final String name;
  final Currency currency;
  final bool chosen;
  final VoidCallback onChoose;
  final VoidCallback onPickCategory;
  final VoidCallback onNote;

  /// Null where the row can't go.
  final VoidCallback? onRemove;
  final bool loadingCategories;
  final String? amountProblem;

  /// The category is missing, and that is pointed out.
  final bool categoryProblem;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final wrong = amountProblem != null || categoryProblem;
    return Semantics(
      container: true,
      explicitChildNodes: true,
      label: name,
      child: DecoratedBox(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(16),
          boxShadow: const [BoxShadow(color: Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
        ),
        child: Material(
          color: Theme.of(context).cardTheme.color,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(16),
            side: BorderSide(
              width: 2,
              color: chosen ? AppTheme.accentFor(context) : (wrong ? scheme.error : Colors.transparent),
            ),
          ),
          child: GestureDetector(
            // Anywhere on the part chooses it; the amount is its button.
            behavior: HitTestBehavior.opaque,
            excludeFromSemantics: true,
            onTap: onChoose,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(6, 2, 6, 2),
              child: LayoutBuilder(builder: _content),
            ),
          ),
        ),
      ),
    );
  }

  Widget _content(BuildContext context, BoxConstraints constraints) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    // Beside each other where both can be read, else the amount below.
    final stacked = stacks(context, constraints.maxWidth);
    final remove = onRemove == null
        ? null
        : IconButton(
            key: removeKey(index),
            tooltip: l.removeNamed(name),
            icon: const Icon(Icons.close_rounded, size: 20),
            color: scheme.onSurfaceVariant,
            // At least 44 to tap, also where the theme is compact.
            visualDensity: VisualDensity.standard,
            onPressed: onRemove,
          );
    final texts = Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [_category(context, l, scheme), _note(context, l, scheme)],
    );
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          crossAxisAlignment: stacked ? CrossAxisAlignment.start : CrossAxisAlignment.center,
          children: [
            Expanded(child: texts),
            if (!stacked) ...[
              const SizedBox(width: 4),
              ConstrainedBox(
                constraints: BoxConstraints(minWidth: 72, maxWidth: constraints.maxWidth * 0.4),
                child: _amount(context, l),
              ),
              if (remove == null) const SizedBox(width: 6),
            ],
            if (remove != null) remove,
          ],
        ),
        if (stacked)
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: Padding(padding: const EdgeInsets.only(right: 6), child: _amount(context, l)),
          ),
        if (amountProblem case final problem?)
          Padding(
            padding: const EdgeInsets.fromLTRB(6, 0, 6, 6),
            child: Text(
              problem,
              textAlign: TextAlign.end,
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.error),
            ),
          ),
      ],
    );
  }

  Widget _category(BuildContext context, AppLocalizations l, ColorScheme scheme) {
    final pick = row.category;
    final ink = categoryProblem ? scheme.error : scheme.onSurface;
    return Semantics(
      button: true,
      child: InkWell(
        key: categoryKey(index),
        onTap: loadingCategories ? null : onPickCategory,
        borderRadius: BorderRadius.circular(12),
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 48),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(6, 4, 6, 0),
            child: Row(
              children: [
                Container(
                  width: 40,
                  height: 40,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: categoryProblem ? scheme.errorContainer : scheme.secondaryContainer,
                    shape: BoxShape.circle,
                  ),
                  child: loadingCategories && pick == null
                      ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                      : Icon(
                          pick == null ? Icons.category_rounded : iconForCategory(pick.icon, pick.main),
                          size: 22,
                          color: categoryProblem ? scheme.onErrorContainer : AppTheme.accentFor(context),
                        ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    pick == null ? l.chooseCategoryFallback : categoryLabel(context, pick.sub, pick.subMy),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: ink),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _note(BuildContext context, AppLocalizations l, ColorScheme scheme) => Semantics(
        button: true,
        child: InkWell(
          key: noteKey(index),
          onTap: onNote,
          borderRadius: BorderRadius.circular(12),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 44),
            child: Padding(
              // Under the category's name.
              padding: const EdgeInsets.fromLTRB(58, 0, 6, 4),
              child: Align(
                alignment: AlignmentDirectional.centerStart,
                heightFactor: 1,
                child: Text(
                  row.note.isEmpty ? l.addNoteHint : row.note.replaceAll('\n', ' '),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                ),
              ),
            ),
          ),
        ),
      );

  Widget _amount(BuildContext context, AppLocalizations l) =>
      KeyedSubtree(key: row.amountPlace, child: _amountButton(context, l));

  Widget _amountButton(BuildContext context, AppLocalizations l) {
    final scheme = Theme.of(context).colorScheme;
    final shown = '${currency.symbol}${shownAmount(row.amount)}';
    final scaler = MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3);
    return Semantics(
      button: true,
      selected: chosen,
      label: l.amountLabel,
      value: shown,
      excludeSemantics: true,
      onTap: onChoose,
      child: InkWell(
        key: amountKey(index),
        onTap: onChoose,
        borderRadius: BorderRadius.circular(12),
        child: SizedBox(
          height: _amountHeight(context),
          child: Padding(
            padding: const EdgeInsets.only(left: 4),
            // A long amount shrinks to the width that there is.
            child: FittedBox(
              fit: BoxFit.scaleDown,
              alignment: Alignment.centerRight,
              child: Text(
                shown,
                maxLines: 1,
                textScaler: scaler,
                style: AppTheme.money(
                  20,
                  weight: FontWeight.w800,
                  color: row.amount.isEmpty ? scheme.onSurfaceVariant : scheme.onSurface,
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
