import 'package:flutter/material.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/repeat.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/repeats/repeat_screen.dart';
import 'package:frontend/screens/transactions/move_detail_view.dart';
import 'package:frontend/screens/transactions/split_entry_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/repeat_text.dart';
import 'package:frontend/utils/usual_categories.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/convert_currency_dialog.dart';
import 'package:frontend/widgets/date_sheet.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/entry_sheet.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:frontend/widgets/note_dialog.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

class EditTransactionScreen extends StatefulWidget {
  /// The result when the server refused a save or delete with `entry_changed`
  /// (the entry was changed meanwhile): the screen closes and its caller
  /// reloads the list.
  static const String changedResult = 'entry_changed';

  static const Key splitKey = ValueKey('entry-split');

  /// The line about the repeat that the entry belongs to: opens it.
  static const Key repeatKey = ValueKey('entry-part-of-repeat');

  final Transaction transaction; // The transaction to be edited

  /// The other entries on the list it was opened from: a move's other leg is
  /// among them (for its "From → To").
  final List<Transaction> siblings;

  /// The entry's book when it may not be the app's current one (an account's
  /// history is the person's own in Family mode too); null: the current one.
  final BookMode? book;

  EditTransactionScreen({required this.transaction, this.siblings = const [], this.book});

  /// Opens [transaction] (an entry, or a leg of a move). True when it was
  /// changed there (edited, deleted, undone, or changed meanwhile elsewhere):
  /// the caller reads its list again.
  static Future<bool> open(
    BuildContext context,
    Transaction transaction, {
    List<Transaction> siblings = const [],
    BookMode? book,
  }) async {
    final result = await Navigator.push<Object?>(
      context,
      MaterialPageRoute(
        builder: (_) => EditTransactionScreen(transaction: transaction, siblings: siblings, book: book),
      ),
    );
    return result == true || result == 'deleted' || result == MoveDetailView.undoneResult || result == changedResult;
  }

  @override
  _EditTransactionScreenState createState() => _EditTransactionScreenState();
}

class _EditTransactionScreenState extends State<EditTransactionScreen> with SaveGuard {
  /// The entry as it is stored.
  Transaction get _stored => widget.transaction;

  final _descriptionController = TextEditingController();
  late TransactionType _selectedType = _stored.type;

  /// Null after the type was changed, until one of that type is picked.
  late CategoryPick? _category = _storedCategory;
  List<Category> _categories = []; // List to hold fetched categories
  TransactionType? _categoriesType; // The type they are for
  bool _isLoadingCategories = false;
  Future<void> _categoriesLoad = Future.value(); // The last one that was started

  /// The tiles of each type. Decided once, so that they don't move.
  final Map<TransactionType, List<CategoryPick>> _usual = {};
  late DateTime _selectedDate = _stored.date;
  late Currency _selectedCurrency = _stored.currency;
  late String _amountText = _storedAmount;

  bool _isDeleting = false;

  /// What the last try to save or delete said, until the entry is changed
  /// ([_change]) or it is tried again. TransactionProvider.isLoading / error are
  /// shared with background fetches (e.g. Home refreshing), which must not
  /// disable Save (see SaveGuard) or show their errors here.
  ({String message, VoidCallback again})? _failed;

  /// What was missing when Save was tapped, until it is filled in.
  String? _amountError;
  String? _categoryError;

  // Bumped on every category load so a slow response for a previous
  // transaction type can't overwrite the list for the current one.
  int _categoryRequestId = 0;

  /// Family book: who it is for (member ids; empty is Whole family). Sent
  /// only when it differs from the entry's.
  late List<String> _forWhom = _stored.forWhom;

  /// The account the form holds: an account id, `family_wallet`, or null for
  /// the default in the current currency (re-picked when the currency changes).
  String? _accountId;

  /// What the entry shows when the form opens (see [_openingAccountId]).
  String? _openingAccount;

  /// The repeat the entry is part of, once read (see [_loadRepeat]).
  Repeat? _repeat;

  /// The repeat was deleted since the entry was read: it is a plain entry now.
  bool _repeatGone = false;

  /// The repeat the entry is part of, as far as is known.
  String? get _repeatId => _repeatGone ? null : _stored.repeatId;

  String get _storedAmount => formatStoredAmount(_stored.amount, _stored.currency);

  CategoryPick get _storedCategory => CategoryPick(
        main: _stored.mainCategory,
        sub: _stored.subCategory,
        id: _stored.categoryId,
        mainMy: _stored.mainCategoryMy,
        subMy: _stored.subCategoryMy,
      );

  @override
  void initState() {
    super.initState();
    _descriptionController.text = _stored.description ?? '';
    _openingAccount = _openingAccountId();
    _accountId = _openingAccount;
    if (_stored.repeatId != null) _loadRepeat(quiet: true);
    // A move opens read-only (MoveDetailView): no form, no categories.
    if (!_stored.isMove) _loadCategories();
  }

  /// Whether the form differs from the entry as it was opened. The category is
  /// compared by id where both have one: a renamed category is still the same.
  bool get _hasChanges =>
      _amountText != _storedAmount ||
      _selectedType != _stored.type ||
      !_storedCategory.isSame(_category) ||
      _selectedCurrency != _stored.currency ||
      !DateUtils.isSameDay(_selectedDate, _stored.date) ||
      _descriptionController.text.trim() != (_stored.description?.trim() ?? '') ||
      _accountId != _openingAccount ||
      !sameMembers(_forWhom, _stored.forWhom);

  /// Whether [_categories] are those of the selected type: after a switch none
  /// can be picked until the new ones are there.
  bool get _categoriesFit => _categoriesType == _selectedType;

  /// Loads the categories of the selected type.
  Future<void> _loadCategories() => _categoriesLoad = _readCategories();

  Future<void> _readCategories() async {
    final requestId = ++_categoryRequestId;
    final type = _selectedType;
    setState(() {
      _isLoadingCategories = true; // Show loading indicator
    });

    try {
      final categories = await ApiService.getCategories(type);
      if (!mounted || requestId != _categoryRequestId) return;
      setState(() {
        _categories = categories;
        _categoriesType = type;
        _isLoadingCategories = false;
        // A renamed one goes under its current name.
        if (_category case final chosen?) _category = _asListed(chosen);
        _usual[type] ??= _usualOf(type);
      });
    } catch (e) {
      debugPrint("Error loading categories: $e");
      if (!mounted || requestId != _categoryRequestId) return;
      setState(() => _isLoadingCategories = false);
    }
  }

  /// [pick] as the list has it now: found by its id, else by the English names
  /// (an older server has no ids). One that is not in the list (hidden or
  /// removed since) stays as it is, so that an edit that leaves the category
  /// alone still saves.
  CategoryPick _asListed(CategoryPick pick) {
    CategoryPick listed(Category main, String sub, String? id) => CategoryPick(
          main: main.mainCategory,
          sub: sub,
          id: id,
          mainMy: main.nameMy,
          subMy: main.subById(id)?.nameMy,
          icon: main.icon,
        );
    for (final main in _categories) {
      final sub = main.subById(pick.id);
      if (sub != null) return listed(main, sub.name, sub.id);
    }
    final main = _categories.where((c) => c.mainCategory == pick.main).firstOrNull;
    if (main == null) return pick;
    for (final (name, id) in main.subChoices) {
      if (name == pick.sub) return listed(main, name, id);
    }
    return CategoryPick(
      main: pick.main,
      sub: pick.sub,
      id: pick.id,
      mainMy: main.nameMy ?? pick.mainMy,
      subMy: pick.subMy,
      icon: main.icon,
    );
  }

  /// The tiles of [type]: what the person uses, as far as Home has read it.
  /// Those are entries of the app's current book, so none of them count when
  /// this one is of the other.
  List<CategoryPick> _usualOf(TransactionType type) => usualCategories(
        categories: _categories,
        type: type,
        recent: _inShownBook(listen: false)
            ? Provider.of<TransactionProvider?>(context, listen: false)?.transactions ?? const []
            : const [],
      );

  /// A change to what is entered: what was said about the last try to save it
  /// is not true of it any more.
  void _change(VoidCallback change) => setState(() {
        _failed = null;
        change();
      });

  void _pickType(TransactionType type) {
    _change(() {
      _selectedType = type;
      _category = null;
      _amountError = null;
      _categoryError = null;
    });
    _loadCategories();
  }

  void _pickCategory(CategoryPick pick) => _change(() {
        _category = pick;
        _categoryError = null;
      });

  Future<void> _openCategorySheet() async {
    // Not read at the first try.
    if (!_categoriesFit && !_isLoadingCategories) _loadCategories();
    // Not those of the other type meanwhile.
    List<Category> fitting() => _categoriesFit ? _categories : const [];
    final pick = await showCategorySheet(
      context,
      categories: fitting(),
      loading: _isLoadingCategories ? _categoriesLoad.then((_) => fitting()) : null,
      chosen: _category,
    );
    if (pick != null && mounted) _pickCategory(pick);
  }

  Future<void> _pickDate() async {
    final picked = await showDateSheet(context, date: _selectedDate);
    if (picked == null || !mounted) return;
    // Another day is answered as its midnight: the entry keeps its time of day.
    final time = _selectedDate;
    _change(() => _selectedDate =
        DateTime(picked.year, picked.month, picked.day, time.hour, time.minute, time.second));
  }

  void _say(String message) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  void _pressKey(String key) {
    final text = typeAmount(_amountText, key, decimals: _selectedCurrency.decimals);
    if (text == _amountText) return;
    _change(() {
      _amountText = text;
      _amountError = null;
    });
  }

  Future<void> _editNote() async {
    final note = await showNoteDialog(context, _descriptionController.text);
    if (note != null && mounted) _change(() => _descriptionController.text = note);
  }

  /// Whether the server would split it: not a bill paid from a member's own
  /// account (that payment belongs to the whole of it). The caller sees to it
  /// that the entry may be changed.
  bool get _canSplit => _stored.paidByMoveId == null && _stored.paidFromAccountId == null;

  /// Divides the entry as it is stored over several categories.
  Future<void> _split() async {
    if (isSaving) return;
    if (_hasChanges) {
      _say(AppLocalizations.of(context).splitSaveFirst);
      return;
    }
    final result = await Navigator.push<Object?>(
      context,
      MaterialPageRoute(
        builder: (_) => SplitEntryScreen(
          transactionId: _stored.id,
          start: EntryStart(
            type: _stored.type,
            currency: _stored.currency,
            // The parts are sent with their ids: one without is chosen again.
            category: _category?.id == null ? null : _category,
            note: _stored.description?.trim() ?? '',
          ),
          total: (_stored.amount * 100).round(),
          book: _inFamilyBook(listen: false) ? BookMode.family : BookMode.personal,
        ),
      ),
    );
    if (result == null) return;
    // After a try without an answer it may be split already, and what this form
    // shows may be the first part's by now.
    closeForm(result == maybeStoredResult ? EditTransactionScreen.changedResult : result);
  }

  /// The repeat this entry belongs to, once it is read: its schedule goes on
  /// the "Part of a repeat" line. A failed read leaves the line with just the
  /// label (tapping it tries again, and says why it failed; [quiet] does not).
  Future<Repeat?> _loadRepeat({bool quiet = false}) async {
    final repeatId = _repeatId;
    if (repeatId == null) return null;
    try {
      final repeat = await ApiService.getRepeat(repeatId, bookOverride: widget.book);
      if (mounted) setState(() => _repeat = repeat);
      return repeat;
    } catch (e) {
      if (mounted && e is ApiException && e.code == 'not_found') {
        setState(() {
          _repeatGone = true;
          _repeat = null;
        });
      }
      if (mounted && !quiet) _say(e.toString().replaceAll('Exception: ', ''));
      return null;
    }
  }

  /// Opens the repeat this entry belongs to.
  Future<void> _openRepeat() async {
    final repeat = _repeat ?? await _loadRepeat();
    if (repeat == null || !mounted || isSaving) return;
    await Navigator.push(context, MaterialPageRoute<void>(builder: (_) => RepeatScreen(repeat: repeat)));
    // It may have been changed, stopped or deleted there.
    if (mounted && await _loadRepeat(quiet: true) == null && mounted) setState(() => _repeat = null);
  }

  /// Whether the entry is the family book's.
  bool _inFamilyBook({bool listen = true}) =>
      widget.book == null ? showsFamilyBook(context, listen: listen) : widget.book == BookMode.family;

  /// Whether the entry's book is the one the app shows: a repeat opens only
  /// then (its screen works on the app's book).
  bool _inShownBook({bool listen = true}) =>
      _inFamilyBook(listen: listen) == showsFamilyBook(context, listen: listen);

  /// The account the entry opens on. Personal book: its account. Family book:
  /// the payer's own account when I paid it (the response's `account_id` is the
  /// wallet; sending it back would drop the payment), else the family wallet.
  String? _openingAccountId() {
    if (!_inFamilyBook(listen: false)) return _stored.accountId;
    return _stored.paidFromAccountId ?? familyWalletId;
  }

  /// The account to hold after the currency changed to [currency]: null is the
  /// default (the personal default, or the family wallet). The payer of a family
  /// bill keeps the payment by moving to their own non-archived account in the
  /// new currency (the server moves both legs); with none, the field falls back
  /// to the Family wallet, which drops the payment, and says so by showing it.
  String? _accountForNewCurrency(Currency currency) {
    if (_stored.paidFromAccountId == null || !_inFamilyBook(listen: false)) return null;
    return Provider.of<AccountProvider?>(context, listen: false)?.defaultFor(currency.code)?.id;
  }

  /// Whether I may choose this family entry's account: I paid it from my own
  /// account, or I added it and it is on the wallet.
  bool _mayPickFamilyAccount() {
    if (_stored.paidFromAccountId != null) return true;
    if (_stored.paidByMoveId != null) return false; // another member's payment
    final me = Provider.of<FamilyProvider?>(context, listen: false)?.me?.id;
    return me != null && _stored.addedBy?.memberId == me;
  }

  /// "Paid from" / "Received into" (personal book, and the family entries I may
  /// choose for), or who paid it on another member's payment; null without the
  /// accounts in the tree or where there is nothing to show. [locked]: nothing
  /// of the entry can be changed.
  Widget? _accountCell(AppLocalizations l, {bool locked = false}) {
    if (Provider.of<AccountProvider?>(context) == null) return null;
    final familyBook = _inFamilyBook();
    final type = locked ? _stored.type : _selectedType;
    final label = type == TransactionType.inflow ? l.accountReceivedInto : l.accountPaidFrom;
    if (familyBook) {
      if (_stored.paidByMoveId != null && _stored.paidFromAccountId == null && _stored.addedBy != null) {
        final name = memberRefName(l, _stored.addedBy!, Provider.of<FamilyProvider?>(context));
        return PaidByLine(l, name: name, locked: locked);
      }
      if (locked || !_mayPickFamilyAccount()) {
        // Someone else's entry on the wallet: show where it was paid from.
        final onWallet = _stored.paidFromAccountId == null && _stored.paidByMoveId == null;
        return onWallet ? WalletLine(l, label: label, locked: locked) : null;
      }
    }
    return AccountPickerField(
      currency: _selectedCurrency,
      isFamilyBook: familyBook,
      selectedId: _accountId,
      isIncome: _selectedType == TransactionType.inflow,
      onChanged: (id) => _change(() => _accountId = id),
      label: label,
      asCell: true,
    );
  }

  @override
  Widget build(BuildContext context) {
    // Moves can't be edited: a read-only view, with Undo for its maker.
    if (_stored.isMove) {
      return MoveDetailView(transaction: _stored, siblings: widget.siblings, book: widget.book);
    }

    final localizations = AppLocalizations.of(context);
    final familyBook = _inFamilyBook();
    final family = Provider.of<FamilyProvider?>(context);
    final readOnly = familyBook && (family?.readOnly ?? false);
    final canChange = !readOnly && canChangeEntry(_stored, familyBook: familyBook, family: family);
    final addedBy =
        familyBook && _stored.addedBy != null ? memberRefName(localizations, _stored.addedBy!, family) : null;

    return FormGuard(
      saving: isSaving || _isDeleting,
      hasChanges: canChange && _hasChanges,
      child: canChange
          ? _form(localizations, addedBy: addedBy)
          : _lockedPage(
              localizations,
              addedBy: addedBy,
              reason: readOnly ? localizations.familyReadOnlyBanner : localizations.entryNotYoursReason,
            ),
    );
  }

  Widget _back(AppLocalizations localizations) => IconButton(
        tooltip: localizations.goBack,
        icon: const Icon(Icons.arrow_back_rounded),
        onPressed: () => Navigator.maybePop(context),
      );

  Widget _form(AppLocalizations localizations, {String? addedBy}) {
    final notice = _notice(localizations);
    return EntryFormPage(
      leading: _back(localizations),
      title: localizations.editTransactionTitle,
      actions: [
        IconButton(
          // The colour on the button, not the Icon, so it greys out when disabled.
          icon: const Icon(Icons.delete_outline_rounded),
          color: Theme.of(context).colorScheme.error,
          tooltip: localizations.deleteTransactionTitle,
          // Not while a save is in flight: deleting under it races the update.
          onPressed: isSaving ? null : _showDeleteSheet,
        ),
      ],
      type: _selectedType,
      onType: _pickType,
      currency: _selectedCurrency,
      amountText: _amountText,
      // The currency of a stored entry changes by converting only.
      onCurrency: _convertCurrency,
      amountError: _amountError,
      categoryError: _categoryError,
      usual: _categoriesFit ? _usual[_selectedType] ?? const [] : const [],
      chosen: _category,
      loadingCategories: !_categoriesFit && _isLoadingCategories,
      onCategory: _categoriesFit ? _pickCategory : null,
      onMore: _openCategorySheet,
      oneTileRow: addedBy != null,
      fuller: addedBy != null || notice != null,
      details: _details(localizations, addedBy: addedBy),
      notice: notice,
      onKey: _pressKey,
      side: _canSplit
          ? EntrySideButton(
              key: EditTransactionScreen.splitKey,
              icon: Icons.call_split_rounded,
              label: localizations.split,
              onTap: _split,
            )
          : null,
      saveLabel: localizations.save,
      saveReady: _amountProblem() == null && _category != null,
      saving: showsSpinner,
      onSave: _updateTransaction,
    );
  }

  /// The one line above the keypad: a try that failed, else the repeat.
  EntryNotice? _notice(AppLocalizations localizations) {
    final failed = _failed;
    if (failed == null) return _repeatNotice(localizations);
    return EntryNotice(
      kind: EntryNoticeKind.error,
      icon: Icons.error_outline_rounded,
      text: failed.message,
      actionLabel: localizations.tryAgain,
      onAction: failed.again,
    );
  }

  /// "Part of a repeat · Monthly on the 1st".
  EntryNotice? _repeatNotice(AppLocalizations localizations) {
    if (_repeatId == null) return null;
    return EntryNotice(
      key: EditTransactionScreen.repeatKey,
      kind: EntryNoticeKind.info,
      icon: Icons.autorenew_rounded,
      text: _repeat == null
          ? localizations.partOfRepeat
          : '${localizations.partOfRepeat} · ${repeatScheduleText(_repeat!.schedule, localizations)}',
      onTap: _inShownBook() ? _openRepeat : null,
    );
  }

  /// The lines of the details card.
  List<List<Widget>> _details(AppLocalizations localizations, {String? addedBy}) {
    final account = _accountCell(localizations);
    final text = _descriptionController.text;
    final note = EntryCell(
      icon: Icons.notes_rounded,
      label: localizations.noteLabel,
      value: text.isEmpty ? localizations.addNoteHint : text,
      valueColor: text.isEmpty ? Theme.of(context).colorScheme.onSurfaceVariant : null,
      onTap: _editNote,
    );
    final first = [
      if (account != null) account,
      EntryCell(
        icon: Icons.event_rounded,
        label: localizations.dateLabel,
        value: entryDayText(context, _selectedDate),
        onTap: _pickDate,
      ),
    ];
    if (!_inFamilyBook()) return [first, [note]];
    final forWhom = ForWhomCell(selected: _forWhom, onChanged: (picked) => _change(() => _forWhom = picked));
    if (addedBy == null) return [first, [forWhom, note]];
    final adder = EntryCell(
      key: const ValueKey('entry-added-by'),
      icon: Icons.person_rounded,
      label: localizations.addedByLabel,
      value: addedBy,
      wraps: true,
      onTap: null,
    );
    return [first, [forWhom, adder], [note]];
  }

  /// The entry as it is stored, for someone who can't change it.
  Widget _lockedPage(AppLocalizations localizations, {String? addedBy, required String reason}) {
    final category = _asListed(_storedCategory);
    final account = _accountCell(localizations, locked: true);
    final note = _stored.description?.trim() ?? '';
    return EntryFormPage.locked(
      leading: _back(localizations),
      title: localizations.editTransactionTitle,
      type: _stored.type,
      currency: _stored.currency,
      amountText: _storedAmount,
      details: [
        [
          EntryCell(
            icon: iconForCategory(category.icon, category.main),
            label: localizations.categoryLabel,
            // There are no tiles or list to see the main category in.
            value: '${categoryLabel(context, category.main, category.mainMy)} · '
                '${categoryLabel(context, category.sub, category.subMy)}',
            wraps: true,
            onTap: null,
          ),
        ],
        [
          if (account != null) account,
          EntryCell(
            icon: Icons.event_rounded,
            label: localizations.dateLabel,
            value: entryDayText(context, _stored.date),
            wraps: true,
            onTap: null,
          ),
        ],
        [
          if (_inFamilyBook())
            EntryCell(
              key: ForWhomPicker.rowKey,
              icon: Icons.groups_rounded,
              label: localizations.forWhomLabel,
              value: forWhomSummary(localizations, _stored.forWhom, Provider.of<FamilyProvider?>(context)),
              wraps: true,
              onTap: null,
            ),
          if (note.isNotEmpty)
            EntryCell(
              icon: Icons.notes_rounded,
              label: localizations.noteLabel,
              value: note,
              wraps: true,
              onTap: null,
            ),
        ],
      ],
      notice: _repeatNotice(localizations),
      footer: Column(
        children: [
          for (final line in [if (addedBy != null) localizations.addedByName(addedBy), reason])
            Text(
              line,
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 14, height: 1.5, color: Theme.of(context).colorScheme.onSurfaceVariant),
            ),
        ],
      ),
    );
  }

  /// Changes what is on the form only; Save sends it.
  Future<void> _convertCurrency() async {
    final localizations = AppLocalizations.of(context);
    if (_amountText.isEmpty) return _say(localizations.enterAmountBeforeConverting);
    final amount = typedAmount(_amountText);
    if (amount == null) return _say(localizations.pleaseEnterValidAmount);
    final chosen =
        await showConvertCurrencyDialog(context, from: _selectedCurrency, amount: amount, own: _stored.currency);
    if (chosen == null || !mounted) return;

    final converted = amount * chosen.rate;
    _change(() {
      _selectedCurrency = chosen.currency;
      // Another currency needs another account: re-pick its default (back in
      // the entry's own currency, its own account again).
      _accountId = chosen.currency == _stored.currency ? _openingAccount : _accountForNewCurrency(chosen.currency);
      _amountText = amountAsTyped(converted, chosen.currency);
      _amountError = null;
    });
    _say('${localizations.currencyConvertedMessage} ${formatMoney(converted, chosen.currency)}');
  }

  String? _amountProblem() {
    final localizations = AppLocalizations.of(context);
    if (_amountText.isEmpty) return localizations.validationAmountRequired;
    final amount = typedAmount(_amountText);
    if (amount == null) return localizations.validationAmountInvalid;
    return amount <= 0 ? localizations.validationAmountPositive : null;
  }

  // Function to handle the update transaction logic
  void _updateTransaction() => guardSave(_checkAndSave);

  Future<void> _checkAndSave() async {
    final localizations = AppLocalizations.of(context);
    final amountProblem = _amountProblem();
    final category = _category;
    if (amountProblem != null || category == null) {
      setState(() {
        _amountError = amountProblem;
        _categoryError = category == null ? localizations.chooseCategoryFallback : null;
      });
      return;
    }
    final amount = typedAmount(_amountText)!;

    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);

    // The account, only when it changed (or a payer's own: never the wallet's
    // id, which would drop their payment); a personal entry moved to a
    // currency with no account asks for one first.
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final inFamilyBook = _inFamilyBook(listen: false);
    String? accountToSend;
    final payer = inFamilyBook && _stored.paidFromAccountId != null;
    if (accounts != null && (!inFamilyBook || _mayPickFamilyAccount()) && (payer || _accountId != _openingAccount)) {
      final chosen = await AccountPickerField.idForSave(
        context,
        currency: _selectedCurrency,
        isFamilyBook: inFamilyBook,
        selectedId: _accountId,
        isIncome: _selectedType == TransactionType.inflow,
      );
      if (!chosen.proceed || !mounted) return;
      if (chosen.id != null && (payer || chosen.id != _openingAccount)) accountToSend = chosen.id;
    }

    // Family book: who it is for, only when it changed (null keeps it).
    final forWhomChanged = !sameMembers(_forWhom, _stored.forWhom);
    final forWhomToSend = inFamilyBook && forWhomChanged ? _forWhom : null;

    setState(() => _failed = null);
    final success = await transactionProvider.updateTransaction(
      transactionId: _stored.id,
      type: _selectedType,
      mainCategory: category.main,
      subCategory: category.sub,
      categoryId: category.id,
      date: _selectedDate,
      // Always sent: an empty string tells the server to clear the note.
      description: _descriptionController.text.trim(),
      // Only when changed: a stored value the field cannot show exactly stays.
      amount: amount == _stored.amount ? null : amount,
      currency: _selectedCurrency,
      context: context,
      forWhom: forWhomToSend,
      accountId: accountToSend,
      bookOverride: widget.book,
    );
    if (!mounted) return;

    if (success) {
      accounts?.load();
      closeForm(true);
      return;
    }
    final message = transactionProvider.writeError ?? localizations.genericErrorOccurred;
    if (transactionProvider.writeErrorCode == EditTransactionScreen.changedResult) {
      // Changed meanwhile: say so, then close; the caller reloads the list.
      accounts?.load();
      _say(message);
      closeForm(EditTransactionScreen.changedResult);
    } else {
      setState(() => _failed = (message: message, again: _updateTransaction));
    }
  }

  // Function to show the delete confirmation sheet
  void _showDeleteSheet() {
    final localizations = AppLocalizations.of(context);
    final said = [
      Text(localizations.deleteConfirmMessage),
      if (_inFamilyBook(listen: false))
        Text(localizations.familyDeletedListedNote, key: const ValueKey('family-deleted-note')),
      // Nothing to say about one that was stopped or has ended.
      if (_repeatId != null && (_repeat?.isActive ?? true))
        Text(_repeat == null ? localizations.repeatStaysAsItIs : localizations.repeatKeepsGoing),
    ];
    showEntrySheet<void>(
      context,
      title: localizations.deleteTransactionTitle,
      builder: (sheetContext) => StatefulBuilder(
        builder: (context, setSheetState) {
          final scheme = Theme.of(context).colorScheme;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final text in said)
                Padding(
                  padding: const EdgeInsets.fromLTRB(4, 0, 4, 8),
                  child: DefaultTextStyle.merge(
                    style: TextStyle(fontSize: 15, height: 1.5, color: scheme.onSurfaceVariant),
                    child: text,
                  ),
                ),
              const SizedBox(height: 12),
              FilledButton(
                style: AppTheme.errorButton(scheme),
                onPressed: _isDeleting ? null : () => _delete(sheetContext, setSheetState),
                child: _isDeleting
                    ? SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(strokeWidth: 2, color: scheme.onSurfaceVariant),
                      )
                    : Text(localizations.delete),
              ),
              const SizedBox(height: 8),
              TextButton(
                onPressed: _isDeleting ? null : () => Navigator.pop(sheetContext),
                child: Text(localizations.keepItButton),
              ),
            ],
          );
        },
      ),
    );
  }

  Future<void> _delete(BuildContext sheetContext, StateSetter setSheetState) async {
    if (_isDeleting) return;
    setSheetState(() => _isDeleting = true);
    setState(() => _failed = null);
    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final deleted =
        await transactionProvider.deleteTransaction(_stored.id, context: context, bookOverride: widget.book);
    final changedMeanwhile =
        !deleted && transactionProvider.writeErrorCode == EditTransactionScreen.changedResult;
    if (deleted || changedMeanwhile) accounts?.load();
    if (!mounted) return;
    setState(() => _isDeleting = false);
    // Leave the screen (and the sheet) with 'deleted' so the caller refreshes
    // its list.
    if (deleted) return closeForm('deleted');
    final message = transactionProvider.writeError ?? AppLocalizations.of(context).genericErrorOccurred;
    if (changedMeanwhile) {
      _say(message);
      return closeForm(EditTransactionScreen.changedResult);
    }
    // Trying again asks again.
    setState(() => _failed = (message: message, again: _showDeleteSheet));
    if (sheetContext.mounted && (ModalRoute.of(sheetContext)?.isCurrent ?? false)) Navigator.pop(sheetContext);
  }

  // Dispose of controllers to prevent memory leaks
  @override
  void dispose() {
    _descriptionController.dispose();
    super.dispose();
  }
}
