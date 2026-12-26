import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/book_currency.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/entry_form_parts.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

/// Several entries typed in one list and saved together, all or none. They
/// share the type, the date, the currency, the account and (family book) whom
/// they are for. Pops true when they were saved, [maybeStoredResult] when it was
/// left after a try that may have been stored.
class SeveralEntriesScreen extends StatefulWidget {
  const SeveralEntriesScreen({super.key, this.start, this.book, this.categoriesLoader});

  /// The most entries the server takes in one save.
  static const int maxEntries = 50;

  static const Key dateKey = ValueKey('several-date');
  static const Key walletNoteKey = ValueKey('several-wallet-note');

  /// What the new entry form held when it was opened from there; its amount,
  /// category and note are the first row.
  final EntryStart? start;

  /// The book the entries go to; null: the app's current one.
  final BookMode? book;

  /// [ApiService.getCategories] unless given (tests pass a fixed list).
  final Future<List<Category>> Function(TransactionType type)? categoriesLoader;

  @override
  State<SeveralEntriesScreen> createState() => _SeveralEntriesScreenState();
}

class _SeveralEntriesScreenState extends State<SeveralEntriesScreen> with SaveGuard, EntryRowsForm {
  late TransactionType _type = widget.start?.type ?? TransactionType.outflow;
  late DateTime _date = widget.start?.date ?? DateTime.now();
  late Currency _currency =
      widget.start?.currency ?? CurrencyDirectory.startingCurrency(bookCurrency(context, listen: false));
  late String? _accountId = widget.start?.accountId;
  late List<String> _forWhom = widget.start?.forWhom ?? const [];

  /// Kept from when the screen opened, also when the app's book changes.
  late final BookMode _book =
      widget.book ?? Provider.of<BookModeProvider?>(context, listen: false)?.mode ?? BookMode.personal;

  /// Rows were sent from another visit, or as parts, and may be stored: they
  /// can't be marked when they are typed again here.
  late final bool _sentElsewhere;

  @override
  TransactionType get rowsType => _type;

  @override
  Currency get rowsCurrency => _currency;

  @override
  Future<List<Category>> Function(TransactionType type)? get categoriesLoader => widget.categoriesLoader;

  @override
  void initState() {
    super.initState();
    final start = widget.start;
    _sentElsewhere = start?.tries?.hadRows ?? false;
    if (start != null) {
      if (start.tries != null) useTries(start.tries!);
      final first = EntryRow(
        amount: start.amount,
        category: start.category,
        note: start.note,
        wasSent: start.mayBeStored,
      );
      if (first.isUsed) addRow(first);
    }
    addRow(EntryRow());
    loadCategories();
  }

  /// There is always an empty row to go on with, up to the most there can be.
  @override
  void rowsChanged() {
    setState(() {
      if (rows.length < SeveralEntriesScreen.maxEntries && (rows.isEmpty || rows.last.isUsed)) addRow(EntryRow());
    });
  }

  FamilyProvider? _familyOrNull({bool listen = true}) {
    final family = Provider.of<FamilyProvider?>(context, listen: listen);
    return family != null && family.inFamily ? family : null;
  }

  /// Whether the entries go to the family book.
  bool _toFamily({bool listen = true}) => _familyOrNull(listen: listen) != null && _book == BookMode.family;

  /// The own account that was chosen in the form for a family entry, which
  /// can't pay for several at once; null when there is none.
  String? _accountNotUsed(AccountProvider accounts) {
    final start = widget.start;
    if (start == null) return null;
    final id = AccountPickerField.resolve(
      accounts,
      currency: start.currency,
      isFamilyBook: true,
      selectedId: start.accountId,
      isIncome: start.type == TransactionType.inflow,
    );
    return id == null || id == familyWalletId ? null : accounts.byId(id)?.name;
  }

  void _showError(String message) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _pickDate() async {
    final bounds = DatePickerBounds.clamped(
      initialDate: _date,
      firstDate: DateTime(2000),
      lastDate: DateTime.now().add(const Duration(days: 365)),
    );
    final picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
    );
    if (picked != null && mounted) setState(() => _date = picked);
  }

  /// The rows as entries; null when the person did not add the account that
  /// they need.
  Future<List<ExtractedTransactionData>?> _entries() async {
    final toFamily = _toFamily(listen: false);
    // Asks for an account first where there is none in the currency. In the
    // family book only the wallet: a batch makes no family payments.
    final account = await AccountPickerField.idForSave(
      context,
      currency: _currency,
      isFamilyBook: toFamily,
      selectedId: _accountId,
      isIncome: _type == TransactionType.inflow,
      walletOnly: true,
    );
    if (!account.proceed || !mounted) return null;
    // Stays the choice, and stays what the page shows.
    if (!toFamily) _accountId = account.id ?? _accountId;
    return [
      for (final row in usedRows)
        ExtractedTransactionData(
          type: _type,
          mainCategory: row.category!.main,
          subCategory: row.category!.sub,
          categoryId: row.category!.id,
          date: _date,
          description: row.note.text.trim().isEmpty ? null : row.note.text.trim(),
          amount: amountOf(row).hundredths! / 100,
          currency: _currency,
          confidence: 1,
          forWhom: toFamily ? _forWhom : null,
          accountId: account.id,
        ),
    ];
  }

  Future<void> _checkAndSave() async {
    final l = AppLocalizations.of(context);
    if (usedRows.isEmpty) return _showError(l.severalNone);
    if (!checkRows()) return _showError(l.rowsToFix);

    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final provider = Provider.of<TransactionProvider>(context, listen: false);
    final typed = asTyped([_book.name, _type.name, _currency.code, _date.toIso8601String(), _forWhom]);
    final picked = _accountId;
    final entries = tries.sentFor<List<ExtractedTransactionData>>(typed, picked) ?? await _entries();
    if (entries == null || !mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    final saved = await provider.createTransactions(
      entries,
      context: context,
      bookOverride: _book,
      saveKey: saveKey,
    );
    if (!mounted) return;
    if (saved) {
      accounts?.load(); // the balances moved
      messenger.showSnackBar(
        SnackBar(content: Text('${l.successfullySavedPrefix} ${entries.length} ${l.transactionsSuffix}')),
      );
      closeForm(true);
    } else if (provider.writeErrorCode == ApiService.alreadySavedCode) {
      accounts?.load();
      if (tries.wereAll(typed)) return closeAlreadySaved(true);
      // An earlier try with this key, from here or from the form, was stored
      // with other things in it. What is on the page is not, and stays.
      showSentRows();
      await stayUnsaved(_sentElsewhere || sentRowRemoved ? l.severalLookFirst : l.severalStillUnsaved);
    } else {
      if (provider.writeOutcomeUnknown) {
        for (final row in usedRows) {
          row.wasSent = true;
        }
        tries.unanswered(typed, {picked, _accountId}, entries, rows: true);
        noteMaybeStored();
      } else {
        tries.refused();
      }
      _showError(provider.writeError ?? l.genericErrorOccurred);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final family = _familyOrNull();
    final toFamily = _toFamily();
    final readOnly = toFamily && family!.readOnly;
    final accounts = Provider.of<AccountProvider?>(context);
    final accountNotUsed = toFamily && accounts != null ? _accountNotUsed(accounts) : null;
    final accountLabel = _type == TransactionType.inflow ? l.accountReceivedInto : l.accountPaidFrom;

    return FormGuard(
      saving: isSaving,
      hasChanges: rows.any((row) => row.hasChanges),
      leaveResult: leaveResult,
      child: Scaffold(
        appBar: AppBar(
          leading: IconButton(
            tooltip: l.close,
            icon: const Icon(Icons.close_rounded),
            onPressed: () => Navigator.maybePop(context),
          ),
          titleSpacing: 0,
          title: AppBarTitle(l.severalEntries, style: const TextStyle(fontSize: 18)),
          actions: [
            AppBarSaveButton(
              label: l.save,
              saving: showsSpinner,
              onPressed: readOnly ? null : () => guardSave(_checkAndSave),
            ),
          ],
        ),
        body: EntryRowsPage(
          footer: [
            Text(l.entriesCount(usedRows.length)),
            Text('${l.total}: ${formatMoney(rowsTotal / 100, _currency)}'),
          ],
          children: [
            if (family != null) ...[
              Text(
                l.addingToBook(toFamily ? (family.family?.name.trim() ?? '') : l.bookPersonal),
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 10),
            ],
            if (readOnly) ...[
              Text(l.familyReadOnlyBanner, style: TextStyle(fontSize: 14, color: scheme.error)),
              const SizedBox(height: 10),
            ],
            EntryTypeToggle(
              selected: _type,
              onChanged: (type) {
                setState(() => _type = type);
                clearCategories();
              },
            ),
            const SizedBox(height: 12),
            CurrencyListBuilder(
              builder: (_) => Wrap(
                alignment: WrapAlignment.center,
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final currency in CurrencyDirectory.choices(own: widget.start?.currency))
                    CurrencyPill(
                      currency: currency,
                      selected: currency == _currency,
                      onTap: () => setState(() {
                        if (currency != _currency) _accountId = null; // the other one has its own default
                        _currency = currency;
                      }),
                    ),
                ],
              ),
            ),
            if (accounts != null) ...[
              const SizedBox(height: 12),
              // Several at once can't be paid from an own account in
              // the family book: it says that it is the wallet.
              if (toFamily)
                WalletLine(label: accountLabel)
              else
                AccountPickerField(
                  currency: _currency,
                  isFamilyBook: false,
                  selectedId: _accountId,
                  onChanged: (id) => setState(() => _accountId = id),
                  label: accountLabel,
                ),
              if (accountNotUsed != null) ...[
                const SizedBox(height: 8),
                Text(
                  l.severalFromWallet(accountNotUsed),
                  key: SeveralEntriesScreen.walletNoteKey,
                  style: TextStyle(fontSize: 13, height: 1.4, color: scheme.error),
                ),
              ],
            ],
            const SizedBox(height: 12),
            Container(
              decoration: BoxDecoration(
                color: Theme.of(context).cardTheme.color,
                borderRadius: BorderRadius.circular(16),
                boxShadow: const [BoxShadow(color: Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
              ),
              clipBehavior: Clip.antiAlias,
              child: Column(
                children: [
                  InkWell(
                    key: SeveralEntriesScreen.dateKey,
                    onTap: _pickDate,
                    child: Padding(
                      padding: const EdgeInsets.all(14),
                      child: Row(
                        children: [
                          Icon(Icons.event_rounded, color: scheme.onSurface),
                          const SizedBox(width: 14),
                          Expanded(
                            child: Text(
                              DateUtils.isSameDay(_date, DateTime.now())
                                  ? '${l.todayLabel}, ${AppDates.full(context, _date)}'
                                  : AppDates.full(context, _date),
                              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          Icon(Icons.expand_more_rounded, color: scheme.onSurfaceVariant),
                        ],
                      ),
                    ),
                  ),
                  if (toFamily) ...[
                    const Divider(height: 1, indent: 52),
                    ForWhomRow(
                      selected: _forWhom,
                      onChanged: (picked) => setState(() => _forWhom = picked),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(height: 16),
            for (final (i, row) in rows.indexed)
              entryRow(
                row,
                name: l.entryNumbered(i + 1),
                // The last one stays while it is empty: it is there to go on with.
                canRemove: row.isUsed || i < rows.length - 1,
              ),
            if (rows.length == SeveralEntriesScreen.maxEntries)
              Text(
                l.severalFull(SeveralEntriesScreen.maxEntries),
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
              ),
          ],
        ),
      ),
    );
  }
}
