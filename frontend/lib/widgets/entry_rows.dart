import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/currency_sign.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/utils/text_limits.dart';
import 'package:intl/intl.dart' show NumberFormat;

/// What an entry form holds, handed on to a screen that makes several entries
/// of it (Several entries, Split).
class EntryStart {
  const EntryStart({
    required this.type,
    required this.date,
    required this.currency,
    this.accountId,
    this.forWhom = const [],
    this.amount = '',
    this.category,
    this.note = '',
    this.tries,
    this.mayBeStored = false,
  });

  final TransactionType type;
  final DateTime date;
  final Currency currency;
  final String? accountId;
  final List<String> forWhom;

  /// As it was typed.
  final String amount;
  final CategoryPick? category;
  final String note;

  /// The form's own save key and tries: one that may have been stored counts
  /// for the screen it is handed to as well.
  final SaveTries? tries;

  /// A try to save the form got no answer.
  final bool mayBeStored;
}

/// One amount with its category and note, in a form that has several.
class EntryRow {
  EntryRow({String amount = '', this.category, String note = '', this.wasSent = false})
      : amount = TextEditingController(text: amount),
        note = TextEditingController(text: note),
        _startAmount = amount,
        _startNote = note,
        _startCategory = category;

  final TextEditingController amount;
  final TextEditingController note;

  /// The most letters its note can have.
  late final int noteLimit = lengthLimit(noteMaxLength, _startNote);
  final FocusNode amountFocus = FocusNode();
  final FocusNode noteFocus = FocusNode();

  /// Where the row is on the page, to scroll to it.
  final GlobalKey key = GlobalKey();

  CategoryPick? category;

  /// It was in a try that got no answer: that one may be stored.
  bool wasSent;

  final String _startAmount;
  final String _startNote;
  final CategoryPick? _startCategory;

  /// Whether anything is in it; a row with nothing is no entry.
  bool get isUsed => amount.text.trim().isNotEmpty || note.text.trim().isNotEmpty || category != null;

  /// Whether something was typed or picked here, beside what it came with.
  bool get hasChanges =>
      amount.text != _startAmount ||
      note.text != _startNote ||
      !(category?.isSame(_startCategory) ?? _startCategory == null);

  void dispose() {
    amount.dispose();
    note.dispose();
    amountFocus.dispose();
    noteFocus.dispose();
  }
}

/// An amount has at most 12 digits before the point (as on the entry forms).
const double _amountLimit = 1e12;

/// The smallest amount [currency] has, in hundredths: 100 for kyat, 1 for
/// dollars.
int smallestUnit(Currency currency) => switch (currency.decimals) { 0 => 100, 1 => 10, _ => 1 };

/// [hundredths] as [formatMoney] shows it, with the cents that an older entry
/// in a currency without them can have.
String rowMoney(int hundredths, Currency currency) => hundredths % smallestUnit(currency) == 0
    ? formatMoney(hundredths / 100, currency)
    : '${currency.symbol}${NumberFormat('#,##0.00', 'en_US').format(hundredths / 100)}';

/// A typed amount in whole hundredths, so that amounts add up exactly; or what
/// is wrong with it. Decimals that [currency] does not have are wrong, unless
/// [allowsHundredths] (an older kyat entry can have them).
({int? hundredths, String? problem}) readRowAmount(
  AppLocalizations l,
  String text,
  Currency currency, {
  bool allowsHundredths = false,
}) {
  if (text.trim().isEmpty) return (hundredths: null, problem: l.validationAmountRequired);
  final read = parseAmountInput(text);
  final value = read.value;
  if (value == null) {
    return (
      hundredths: null,
      problem: switch (read.error) {
        AmountInputError.notPositive => l.validationAmountPositive,
        AmountInputError.ambiguous => l.amountAmbiguousFormat,
        _ => l.validationAmountInvalid,
      },
    );
  }
  if (value >= _amountLimit) {
    return (hundredths: null, problem: l.validationAmountInvalid);
  }
  final hundredths = (value * 100).round();
  if (!allowsHundredths && hundredths % smallestUnit(currency) != 0) {
    return (hundredths: null, problem: l.amountTooManyDecimals(currency.displayCode));
  }
  return (hundredths: hundredths, problem: null);
}

/// The rows of a form with several amounts, and the categories they choose
/// from. The form calls [startRows] and [loadCategories] once.
mixin EntryRowsForm<T extends StatefulWidget> on State<T> {
  final List<EntryRow> rows = [];

  /// Taken off the page; their fields may still be on it for a frame.
  final List<EntryRow> _removed = [];

  List<Category> _categories = [];
  int _categoryRequest = 0;
  bool _loadingCategories = false;

  /// After a Save that found something wrong, everything that is wrong shows.
  bool _showsProblems = false;

  /// Whether the rows that were sent before say so: once the server said that
  /// an earlier try was stored, another save would store them twice.
  bool _showsSent = false;
  void showSentRows() => setState(() => _showsSent = true);

  /// A row that was sent before was removed: typed again it is not marked.
  bool sentRowRemoved = false;

  TransactionType get rowsType;
  Currency get rowsCurrency;

  /// Whether an amount may have hundredths in a currency that has none.
  bool get allowsHundredths => false;

  /// [ApiService.getCategories] unless given (tests pass a fixed list).
  Future<List<Category>> Function(TransactionType type)? get categoriesLoader;

  /// Something in a row changed, or a row came or went.
  void rowsChanged() => setState(() {});

  void addRow(EntryRow row) {
    row.amountFocus.addListener(_focusChanged);
    rows.add(row);
  }

  void removeRow(EntryRow row) {
    rows.remove(row);
    if (row.wasSent) sentRowRemoved = true;
    _removed.add(row);
    rowsChanged();
  }

  // A wrong amount is pointed out once its field is left.
  void _focusChanged() {
    if (mounted) setState(() {});
  }

  ({int? hundredths, String? problem}) amountOf(EntryRow row) =>
      readRowAmount(AppLocalizations.of(context), row.amount.text, rowsCurrency, allowsHundredths: allowsHundredths);

  /// The sum of the amounts that can be read, in hundredths.
  int get rowsTotal => rows.fold(0, (sum, row) => sum + (amountOf(row).hundredths ?? 0));

  Iterable<EntryRow> get usedRows => rows.where((row) => row.isUsed);

  /// What the person typed and picked in the rows, for [SaveTries]; [shared]:
  /// what the rows have in common, without the account.
  String asTyped(List<Object?> shared) => jsonEncode([
        ...shared,
        for (final row in usedRows)
          [amountOf(row).hundredths, row.category?.id, row.category?.main, row.category?.sub, row.note.text.trim()],
      ]);

  /// Whether every used row can be saved. If not, the first that can't is
  /// scrolled to, and all that is wrong is marked.
  bool checkRows() {
    for (final row in usedRows) {
      final amountIsWrong = amountOf(row).hundredths == null;
      if (!amountIsWrong && row.category != null) continue;
      setState(() => _showsProblems = true);
      WidgetsBinding.instance.addPostFrameCallback((_) {
        final place = row.key.currentContext;
        if (!mounted || place == null || !place.mounted) return;
        Scrollable.ensureVisible(place, alignment: 0.1, duration: const Duration(milliseconds: 250));
      });
      return false;
    }
    return true;
  }

  /// Reads the categories of [rowsType]; true when they are there.
  Future<bool> loadCategories() async {
    final request = ++_categoryRequest;
    setState(() => _loadingCategories = true);
    List<Category>? read;
    try {
      read = await (categoriesLoader ?? ApiService.getCategories)(rowsType);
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

  /// The type changed: money spent and money received have their own
  /// categories. What was typed stays.
  void clearCategories() {
    for (final row in rows) {
      row.category = null;
    }
    _categories = const [];
    loadCategories();
  }

  Future<void> _pickCategory(EntryRow row) async {
    FocusManager.instance.primaryFocus?.unfocus();
    // Not read yet, or not at the first try.
    if (_categories.isEmpty && !await loadCategories()) {
      if (!mounted || _loadingCategories) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(AppLocalizations.of(context).genericErrorOccurred)));
      return;
    }
    if (!mounted) return;
    final pick = await showCategorySheet(context, categories: _categories, chosen: row.category);
    if (pick == null || !mounted || !rows.contains(row)) return;
    row.category = pick;
    rowsChanged();
  }

  /// [row] as it is on the page. [name] is what a screen reader calls it;
  /// [below]: a widget under its amount.
  Widget entryRow(EntryRow row, {required String name, required bool canRemove, Widget? below}) {
    final l = AppLocalizations.of(context);
    final typed = row.amount.text.trim().isNotEmpty;
    final showsAmount = typed ? _showsProblems || !row.amountFocus.hasFocus : _showsProblems && row.isUsed;
    return EntryRowCard(
      key: row.key,
      row: row,
      index: rows.indexOf(row),
      name: name,
      currency: rowsCurrency,
      loadingCategories: _loadingCategories,
      amountProblem: showsAmount ? amountOf(row).problem : null,
      categoryProblem: _showsProblems && row.isUsed && row.category == null ? l.chooseCategoryFallback : null,
      onChanged: rowsChanged,
      onPickCategory: () => _pickCategory(row),
      onRemove: canRemove ? () => removeRow(row) : null,
      sentBefore: _showsSent && row.wasSent,
      below: below,
    );
  }

  @override
  void dispose() {
    for (final row in [...rows, ..._removed]) {
      row.dispose();
    }
    super.dispose();
  }
}

/// The amount, category and note of one [EntryRow].
class EntryRowCard extends StatelessWidget {
  const EntryRowCard({
    super.key,
    required this.row,
    required this.index,
    required this.name,
    required this.currency,
    required this.onChanged,
    required this.onPickCategory,
    this.onRemove,
    this.loadingCategories = false,
    this.amountProblem,
    this.categoryProblem,
    this.sentBefore = false,
    this.below,
  });

  static Key amountKey(int index) => ValueKey('row-amount-$index');
  static Key categoryKey(int index) => ValueKey('row-category-$index');
  static Key noteKey(int index) => ValueKey('row-note-$index');
  static Key removeKey(int index) => ValueKey('row-remove-$index');
  static Key sentKey(int index) => ValueKey('row-sent-$index');

  final EntryRow row;
  final int index;

  /// "Entry 2", "Part 1".
  final String name;
  final Currency currency;
  final VoidCallback onChanged;
  final VoidCallback onPickCategory;

  /// Null where the row can't go.
  final VoidCallback? onRemove;
  final bool loadingCategories;
  final String? amountProblem;
  final String? categoryProblem;

  /// Says that the row may be saved already.
  final bool sentBefore;
  final Widget? below;

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final amount = TextField(
      key: amountKey(index),
      controller: row.amount,
      focusNode: row.amountFocus,
      onChanged: (_) => onChanged(),
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      textInputAction: TextInputAction.next,
      // Not to the category, which is no text field: the keyboard would close.
      onEditingComplete: row.noteFocus.requestFocus,
      inputFormatters: const [AmountDigitsFormatter()],
      decoration: InputDecoration(
        labelText: l.amountLabel,
        floatingLabelBehavior: FloatingLabelBehavior.always,
        isDense: true,
        prefixIcon: CurrencySign(currency),
        prefixIconConstraints: const BoxConstraints(minHeight: 48),
        contentPadding: const EdgeInsets.fromLTRB(0, 14, 12, 14),
        errorText: amountProblem,
        errorMaxLines: 4,
      ),
    );
    final category = _categoryField(context, l, scheme);
    // Side by side where both can be read, else one under the other.
    final wide = MediaQuery.sizeOf(context).width >= 360 && MediaQuery.textScalerOf(context).scale(14) <= 17;

    return Semantics(
      container: true,
      explicitChildNodes: true,
      label: name,
      child: Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.fromLTRB(12, 12, 4, 12),
        decoration: BoxDecoration(
          color: Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(16),
          boxShadow: const [BoxShadow(color: Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (sentBefore)
              Padding(
                key: sentKey(index),
                padding: const EdgeInsets.only(right: 8, bottom: 10),
                child: Row(
                  children: [
                    Icon(Icons.info_outline_rounded, size: 18, color: scheme.error),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        l.rowSentBefore,
                        style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.error),
                      ),
                    ),
                  ],
                ),
              ),
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: wide
                  ? Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [Expanded(child: amount), const SizedBox(width: 8), Expanded(child: category)],
                    )
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [amount, const SizedBox(height: 10), category],
                    ),
            ),
            if (below != null) below!,
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    key: noteKey(index),
                    controller: row.note,
                    maxLength: row.noteLimit,
                    buildCounter: counterNearLimit,
                    focusNode: row.noteFocus,
                    // A note from the entry forms can have more than one line.
                    minLines: 1,
                    maxLines: 3,
                    onChanged: (_) => onChanged(),
                    textCapitalization: TextCapitalization.sentences,
                    decoration: InputDecoration(
                      labelText: l.descriptionLabel,
                      isDense: true,
                      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 14),
                    ),
                  ),
                ),
                if (onRemove == null)
                  const SizedBox(width: 8)
                else
                  IconButton(
                    key: removeKey(index),
                    tooltip: l.removeNamed(name),
                    icon: const Icon(Icons.close_rounded),
                    onPressed: onRemove,
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _categoryField(BuildContext context, AppLocalizations l, ColorScheme scheme) {
    final pick = row.category;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Semantics(
          button: true,
          child: InkWell(
            key: categoryKey(index),
            onTap: loadingCategories ? null : onPickCategory,
            borderRadius: BorderRadius.circular(12),
            child: Container(
              constraints: const BoxConstraints(minHeight: 48),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: categoryProblem == null ? scheme.outline : scheme.error),
              ),
              child: Row(
                children: [
                  if (loadingCategories && pick == null)
                    const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  else
                    Icon(
                      pick == null ? Icons.category_rounded : iconForCategory(pick.icon, pick.main),
                      size: 20,
                      color: pick == null ? scheme.onSurfaceVariant : AppTheme.accentFor(context),
                    ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      pick == null ? l.chooseCategoryFallback : categoryLabel(context, pick.sub, pick.subMy),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: pick == null ? FontWeight.w500 : FontWeight.w600,
                        color: pick == null ? scheme.onSurfaceVariant : scheme.onSurface,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (categoryProblem != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 6, 0, 0),
            child: Text(categoryProblem!, style: TextStyle(fontSize: 12, color: scheme.error)),
          ),
      ],
    );
  }
}

/// The page of a form with several amounts: [children] scroll, the [footer]
/// (how many, how much) stays in sight under them.
class EntryRowsPage extends StatelessWidget {
  const EntryRowsPage({super.key, required this.children, required this.footer});

  final List<Widget> children;
  final List<Widget> footer;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return LayoutBuilder(
      builder: (context, constraints) => Column(
        children: [
          Expanded(
            // Not a lazy list: a row that is wrong is scrolled to.
            child: SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
            ),
          ),
          Container(
            width: double.infinity,
            // Large text over the keyboard of a small phone: it scrolls too.
            constraints: BoxConstraints(maxHeight: constraints.maxHeight * 0.4),
            decoration: BoxDecoration(
              color: Theme.of(context).cardTheme.color,
              border: Border(top: BorderSide(color: scheme.outline)),
            ),
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
              child: SafeArea(
                top: false,
                child: DefaultTextStyle.merge(
                  style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: scheme.onSurface),
                  child: Wrap(alignment: WrapAlignment.spaceBetween, spacing: 16, runSpacing: 4, children: footer),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
