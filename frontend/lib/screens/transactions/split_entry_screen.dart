import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

/// Divides one entry over several categories: 2 to 10 parts that add up to it
/// exactly, each an entry of its own afterwards. Pops true when it was saved,
/// [EditTransactionScreen.changedResult] when the entry changed meanwhile, and
/// [maybeStoredResult] when it was left after a try that may have been stored.
class SplitEntryScreen extends StatefulWidget {
  const SplitEntryScreen({
    super.key,
    required this.start,
    required this.total,
    required this.book,
    this.transactionId,
    this.categoriesLoader,
  });

  static const int minParts = 2;
  static const int maxParts = 10;

  static const Key addPartKey = ValueKey('split-add-part');
  static const Key takeRestKey = ValueKey('split-take-rest');

  /// What the parts share; its category and note are the first part's.
  final EntryStart start;

  /// The amount to divide, in hundredths.
  final int total;

  final BookMode book;

  /// The stored entry to split; null: a new one, that is not saved yet.
  final String? transactionId;

  /// [ApiService.getCategories] unless given (tests pass a fixed list).
  final Future<List<Category>> Function(TransactionType type)? categoriesLoader;

  @override
  State<SplitEntryScreen> createState() => _SplitEntryScreenState();
}

class _SplitEntryScreenState extends State<SplitEntryScreen> with SaveGuard, EntryRowsForm {
  EntryStart get _start => widget.start;

  /// The account the parts of a new entry are paid from; null is the default.
  late String? _accountId = _start.accountId;

  @override
  TransactionType get rowsType => _start.type;

  @override
  Currency get rowsCurrency => _start.currency;

  /// An older kyat entry can have cents; its parts could not add up without.
  @override
  bool get allowsHundredths => widget.total % smallestUnit(_start.currency) != 0;

  @override
  Future<List<Category>> Function(TransactionType type)? get categoriesLoader => widget.categoriesLoader;

  /// What is not divided yet; below zero: the parts are too much.
  int get _left => widget.total - rowsTotal;

  @override
  void initState() {
    super.initState();
    if (_start.tries != null) useTries(_start.tries!);
    addRow(EntryRow(category: _start.category, note: _start.note));
    addRow(EntryRow());
    loadCategories();
  }

  void _showError(String message) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  /// The parts of a new entry as entries of their own; null when the person did
  /// not add the account that they need.
  Future<List<ExtractedTransactionData>?> _entries(List<EntryRow> parts) async {
    final family = Provider.of<FamilyProvider?>(context, listen: false);
    final toFamily = widget.book == BookMode.family && (family?.inFamily ?? false);
    // As the new entry form does, but never from an own account in the
    // family book: a batch makes no family payments.
    final account = await AccountPickerField.idForSave(
      context,
      currency: _start.currency,
      isFamilyBook: toFamily,
      selectedId: _accountId,
      isIncome: _start.type == TransactionType.inflow,
      walletOnly: true,
    );
    if (!account.proceed || !mounted) return null;
    // Stays the choice, so that trying again names the same account.
    if (!toFamily) _accountId = account.id ?? _accountId;
    return [
      for (final part in parts)
        ExtractedTransactionData(
          type: _start.type,
          mainCategory: part.category!.main,
          subCategory: part.category!.sub,
          categoryId: part.category!.id,
          date: _start.date,
          description: _noteOf(part),
          amount: amountOf(part).hundredths! / 100,
          currency: _start.currency,
          confidence: 1,
          forWhom: toFamily ? _start.forWhom : null,
          accountId: account.id,
        ),
    ];
  }

  Future<void> _checkAndSave() async {
    final l = AppLocalizations.of(context);
    if (!checkRows()) return _showError(l.rowsToFix);
    final parts = usedRows.toList();
    if (parts.length < SplitEntryScreen.minParts) return _showError(l.splitNeedsTwo);

    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final provider = Provider.of<TransactionProvider>(context, listen: false);
    final messenger = ScaffoldMessenger.of(context);
    final id = widget.transactionId;
    final typed = asTyped([
      widget.book.name,
      _start.type.name,
      _start.currency.code,
      DateUtils.dateOnly(_start.date).toString(),
      _start.forWhom,
    ]);
    final bool saved;
    if (id == null) {
      final entries = await _entries(parts);
      if (entries == null || !mounted) return;
      saved = await provider.createTransactions(
        entries,
        context: context,
        bookOverride: widget.book,
        saveKey: saveKey,
      );
    } else {
      saved = await provider.splitTransaction(
        id,
        [
          for (final part in parts)
            (amount: amountOf(part).hundredths! / 100, categoryId: part.category!.id, description: _noteOf(part)),
        ],
        context: context,
        bookOverride: widget.book,
        saveKey: saveKey,
      );
    }
    if (!mounted) return;

    if (saved) {
      accounts?.load(); // the balances moved
      // A new entry: whoever opened its form says that it was added.
      if (id != null) {
        messenger.showSnackBar(
          SnackBar(content: Text(l.savedTransactions(parts.length))),
        );
      }
      closeForm(true);
    } else if (provider.writeErrorCode == ApiService.alreadySavedCode) {
      accounts?.load();
      if (tries.wereAll(typed)) return closeAlreadySaved(true);
      // An earlier try with this key was stored with other things in it. The
      // parts on the page are not, and stay.
      final text = id != null
          ? l.splitAlreadyDone
          // Parts may be stored by now, and then there is no whole entry to divide.
          : tries.hadRows
              ? l.splitLookFirst
              : l.splitStillUnsaved;
      await stayUnsaved(text);
    } else if (provider.writeErrorCode == EditTransactionScreen.changedResult) {
      // Changed meanwhile: the parts are not of this entry any more.
      accounts?.load();
      _showError(provider.writeError ?? l.genericErrorOccurred);
      closeForm(EditTransactionScreen.changedResult);
    } else {
      if (provider.writeOutcomeUnknown) {
        tries.unanswered(typed, rows: true);
        noteMaybeStored();
      }
      _showError(provider.writeError ?? l.genericErrorOccurred);
    }
  }

  String? _noteOf(EntryRow part) => part.note.text.trim().isEmpty ? null : part.note.text.trim();

  /// Under the last part: one tap gives it what the others leave.
  Widget? _takeRest(EntryRow row, AppLocalizations l) {
    if (row != rows.last) return null;
    final own = amountOf(row).hundredths ?? 0;
    final rest = _left + own;
    if (rest <= 0 || rest == own) return null;
    return Align(
      alignment: AlignmentDirectional.centerStart,
      child: TextButton(
        key: SplitEntryScreen.takeRestKey,
        onPressed: () {
          row.amount.text = formatStoredAmount(rest / 100, _start.currency);
          rowsChanged();
        },
        child: Text(l.splitTakeRest(rowMoney(rest, _start.currency))),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final left = _left;

    return FormGuard(
      saving: isSaving,
      hasChanges: rows.length > SplitEntryScreen.minParts || rows.any((row) => row.hasChanges),
      leaveResult: leaveResult,
      child: Scaffold(
        appBar: AppBar(
          leading: IconButton(
            tooltip: l.close,
            icon: const Icon(Icons.close_rounded),
            onPressed: () => Navigator.maybePop(context),
          ),
          titleSpacing: 0,
          title: AppBarTitle(l.splitTitle, style: const TextStyle(fontSize: 18)),
          actions: [
            AppBarSaveButton(
              label: l.save,
              saving: showsSpinner,
              onPressed: left == 0 ? () => guardSave(_checkAndSave) : null,
            ),
          ],
        ),
        body: EntryRowsPage(
          footer: [
            Text(l.splitTotal(rowMoney(widget.total, _start.currency))),
            Semantics(
              liveRegion: true,
              child: Text(
                left == 0
                    ? l.splitDone
                    : left > 0
                        ? l.splitLeft(rowMoney(left, _start.currency))
                        : l.splitOver(rowMoney(-left, _start.currency)),
                style: TextStyle(color: left < 0 ? scheme.error : AppTheme.accentFor(context)),
              ),
            ),
          ],
          children: [
            Text(l.splitExplain, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant)),
            const SizedBox(height: 14),
            for (final (i, row) in rows.indexed)
              entryRow(
                row,
                name: l.splitPart(i + 1),
                canRemove: rows.length > SplitEntryScreen.minParts,
                below: _takeRest(row, l),
              ),
            if (rows.length < SplitEntryScreen.maxParts)
              TextButton.icon(
                key: SplitEntryScreen.addPartKey,
                onPressed: () {
                  addRow(EntryRow());
                  rowsChanged();
                },
                icon: const Icon(Icons.add_rounded),
                label: Text(l.splitAddPart, textAlign: TextAlign.center),
              ),
          ],
        ),
      ),
    );
  }
}
