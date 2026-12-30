import 'package:flutter/material.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/utils/book_currency.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/usual_categories.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/added_entries.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/convert_currency_dialog.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/date_sheet.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/entry_sheet.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:frontend/widgets/note_dialog.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/widgets/recurrence_settings.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

class AddTransactionScreen extends StatefulWidget {
  const AddTransactionScreen({
    super.key,
    this.categoriesLoader,
    this.draft,
    this.draftBook,
    this.forReview = false,
  });

  /// The "Adding to: Personal / (family name)" chip (members of a family only).
  static const Key bookChipKey = ValueKey('add-book-chip');

  /// Keeps the entry in the form for later and empties the form for the next.
  static const Key addKey = ValueKey('add-another-entry');

  /// The line about the entries that were added: opens the list of them.
  static const Key addedKey = ValueKey('added-entries');

  /// Empties the form when other entries were added.
  static const Key clearKey = ValueKey('add-clear');

  /// A currency in the panel, and "Convert Currency" under them.
  static Key currencyKey(Currency currency) => ValueKey('entry-currency-${currency.code}');
  static const Key convertKey = ValueKey('entry-convert');

  /// Loads the category list for a type; [ApiService.getCategories] unless
  /// given (tests pass a fixed list).
  final Future<List<Category>> Function(TransactionType type)? categoriesLoader;

  /// Draft mode: an entry Ko Toe Pwar read (a voice list item or a receipt),
  /// to correct before its review screen saves it. Every field starts from
  /// it; its button ("Update") checks as usual, then pops the corrected
  /// [ExtractedTransactionData] (nothing is created here). Close pops null.
  /// No repeat, no voice / scan, no other entries, and the book chip doesn't
  /// switch the book.
  final ExtractedTransactionData? draft;

  /// Draft mode: the book the review screen was opened for; null: the app's
  /// current book.
  final BookMode? draftBook;

  /// Draft mode for an entry typed on a review screen: the form starts empty,
  /// in [draftBook] and its currency.
  final bool forReview;

  @override
  _AddTransactionScreenState createState() => _AddTransactionScreenState();
}

class _AddTransactionScreenState extends State<AddTransactionScreen> with SaveGuard, EntriesSave {
  final _descriptionController = TextEditingController();

  TransactionType _selectedType = TransactionType.outflow; // Default to outflow (expense)
  CategoryPick? _category;
  List<Category> _categories = []; // List to hold fetched categories
  TransactionType? _categoriesType; // The type they are for
  bool _isLoadingCategories = false;
  Future<void> _categoriesLoad = Future.value(); // The last one that was started
  int _categoryRequest = 0; // An older answer must not replace a newer one

  /// The tiles of each type. Decided once, so that they don't move while
  /// someone is typing.
  final Map<TransactionType, List<CategoryPick>> _usual = {};
  DateTime _selectedDate = DateTime.now(); // Default date is today

  // This screen's own save error. TransactionProvider.isLoading / error are
  // shared with background fetches (e.g. Home refreshing), which must not
  // disable Save (see SaveGuard) or show their errors here. It stays until the
  // entry is changed ([_change]) or saved again.
  String? _saveError;

  /// What was missing when Save was tapped, until it is filled in.
  String? _amountError;
  String? _categoryError;

  TransactionRecurrence? _recurrence;

  /// The book this entry goes to when the book chip flipped it; null: the
  /// app's current book. For this entry only: the app's mode never changes.
  BookMode? _flippedBook;

  /// Family book: who it was for (member ids); empty is Whole family.
  List<String> _forWhom = const [];

  Currency _selectedCurrency = CurrencyDirectory.startingCurrency(Currency.mmk);

  /// The account the person picked (an account id or `family_wallet`); null
  /// is the default for the currency and book, re-picked whenever either
  /// changes.
  String? _accountId;

  String _amountText = '';

  /// The entries that "Add another" took from the form. They are saved
  /// with the one in it, and may differ in everything but the book.
  final List<HeldEntry> _added = [];

  /// The type, day, currency, account and for whom that stood in the form when
  /// an entry was taken back from [_added] to correct it: the next new one goes
  /// on with these, not with those of the corrected one. Null: none was.
  ({TransactionType type, DateTime date, Currency currency, String? accountId, List<String> forWhom})? _before;

  /// What the entry in the form was when it was last sent, or taken back from
  /// [_added] to correct it; null: a new one.
  HeldEntry? _inForm;

  final _tilesKey = GlobalKey();

  @override
  Iterable<HeldEntry> get heldEntries => [..._added, if (_formIsUsed && _inForm != null) _inForm!];

  bool get _isDraft => widget.forReview || widget.draft != null;

  /// The currency that the entry in the form came with.
  Currency? get _ownCurrency => widget.draft?.currency ?? _inForm?.data.currency;

  /// An amount, a category or a note is in the form.
  bool get _formIsUsed =>
      _amountText.isNotEmpty || _category != null || _descriptionController.text.trim().isNotEmpty;

  /// Whether closing the form would lose something: [_formIsUsed], or entries
  /// that were added; for a draft, anything that differs from what was read.
  bool get _hasChanges {
    final note = _descriptionController.text.trim();
    final draft = widget.draft;
    if (draft == null) return _formIsUsed || _added.isNotEmpty;
    final readAmount = draft.needsAmount ? '' : formatStoredAmount(draft.amount, draft.currency);
    return _amountText != readAmount ||
        _selectedType != draft.type ||
        _category?.main != draft.mainCategory ||
        _category?.sub != draft.subCategory ||
        _selectedCurrency != draft.currency ||
        !DateUtils.isSameDay(_selectedDate, draft.date) ||
        note != (draft.description?.trim() ?? '') ||
        !sameMembers(_forWhom, draft.forWhom ?? const []);
  }

  @override
  void initState() {
    super.initState();
    final draft = widget.draft;
    if (draft != null) {
      _selectedType = draft.type;
      _category = CategoryPick(main: draft.mainCategory, sub: draft.subCategory, id: draft.categoryId);
      _selectedDate = draft.date;
      _descriptionController.text = draft.description?.trim() ?? '';
      _selectedCurrency = draft.currency;
      _amountText = draft.needsAmount ? '' : formatStoredAmount(draft.amount, draft.currency);
      _forWhom = draft.forWhom ?? const [];
    }
    // Also for one that is typed there: the review screen saves it to its book.
    _flippedBook = widget.draftBook;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      // A draft keeps the currency it was read in.
      if (widget.draft == null) {
        setState(() {
          _selectedCurrency = CurrencyDirectory.startingCurrency(
              bookCurrency(context, book: widget.draftBook, listen: false));
        });
      }
    });

    _loadCategories(); // Load categories when the screen initializes
  }

  /// Whether [_categories] are those of the selected type: after a switch none
  /// can be picked until the new ones are there.
  bool get _categoriesFit => _categoriesType == _selectedType;

  /// Loads the categories of the selected type.
  Future<void> _loadCategories() => _categoriesLoad = _readCategories();

  /// Also when those of the other type are still on their way.
  void _loadCategoriesThatFit() {
    if (!_categoriesFit || _isLoadingCategories) _loadCategories();
  }

  Future<void> _readCategories() async {
    final request = ++_categoryRequest;
    final type = _selectedType;
    setState(() {
      _isLoadingCategories = true; // Show loading indicator
    });

    try {
      final categories = await (widget.categoriesLoader ?? ApiService.getCategories)(type);
      if (!mounted || request != _categoryRequest) return;
      setState(() {
        _categories = categories;
        _categoriesType = type;
        _isLoadingCategories = false;
        _usual[type] ??= _usualOf(type);
      });
    } catch (e) {
      debugPrint("Error loading categories: $e");
      if (!mounted || request != _categoryRequest) return;
      setState(() {
        _isLoadingCategories = false;
        if (!_categoriesFit) {
          _categories = const [];
          _categoriesType = null;
        }
      });
    }
  }

  /// The tiles of [type]: what the person uses, as far as Home has read it.
  /// Those are entries of the app's current book, so none of them count when
  /// this one goes to the other.
  List<CategoryPick> _usualOf(TransactionType type) => usualCategories(
        categories: _categories,
        type: type,
        recent: _targetBook(listen: false) == _currentBook(listen: false)
            ? Provider.of<TransactionProvider?>(context, listen: false)?.transactions ?? const []
            : const [],
      );

  /// The chosen category with what the list says about it: found by its id,
  /// else by the English names.
  CategoryPick? _shownCategory() {
    final chosen = _category;
    if (chosen == null) return null;
    final byId = _categories.where((c) => c.subById(chosen.id) != null).firstOrNull;
    final main = byId ?? _categories.where((c) => c.mainCategory == chosen.main).firstOrNull;
    final sub = byId?.subById(chosen.id) ?? main?.subs.where((s) => s.name == chosen.sub).firstOrNull;
    return CategoryPick(
      main: chosen.main,
      sub: chosen.sub,
      id: chosen.id,
      mainMy: main?.nameMy ?? chosen.mainMy,
      subMy: sub?.nameMy ?? chosen.subMy,
      icon: main?.icon ?? chosen.icon,
    );
  }

  /// A change to what is entered: what was said about the last try to save it
  /// is not true of it any more.
  void _change(VoidCallback change) => setState(() {
        _saveError = null;
        change();
      });

  void _pickCategory(CategoryPick pick) => _change(() {
        _category = pick;
        _categoryError = null;
      });

  Future<void> _pickDate() async {
    final picked = await showDateSheet(context, date: _selectedDate);
    if (picked != null && mounted) _change(() => _selectedDate = picked);
  }

  void _say(String message) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  /// The app's current book (Personal where the family providers aren't in
  /// the tree).
  BookMode _currentBook({bool listen = true}) =>
      Provider.of<BookModeProvider?>(context, listen: listen)?.mode ?? BookMode.personal;

  /// The book this entry goes to: the flipped one, else the current one.
  BookMode _targetBook({bool listen = true}) => _flippedBook ?? _currentBook(listen: listen);

  /// The signed-in person's family; null with no family (no chip then).
  FamilyProvider? _familyOrNull({bool listen = true}) {
    final family = Provider.of<FamilyProvider?>(context, listen: listen);
    return family != null && family.inFamily ? family : null;
  }

  /// Whether this entry goes to the family book (a family and the chip on it).
  bool _entryInFamilyBook() => _familyOrNull() != null && _targetBook() == BookMode.family;

  /// The account field: not for a draft (its review screen saves it), and only
  /// where the accounts are in the tree.
  bool _showsAccountField() => !_isDraft && Provider.of<AccountProvider?>(context) != null;

  Future<void> _goVoice() async {
    if (isSaving || showIfPaused(context, 'voice')) return;
    // The entries go to the book the chip shows (R20).
    final book = _targetBook(listen: false);
    final result = await Navigator.push(context, MaterialPageRoute(builder: (_) => VoiceInputScreen(book: book)));
    _goOnAfter(result);
  }

  Future<void> _goScan() async {
    if (isSaving || showIfPaused(context, 'receipts')) return;
    final book = _targetBook(listen: false);
    final result = await Navigator.push(context, MaterialPageRoute(builder: (_) => ImageInputScreen(book: book)));
    _goOnAfter(result);
  }

  /// Whether there can be other entries beside this one: not for a draft (it
  /// is one of a list already) or one that repeats, and not in a read-only
  /// family.
  bool _canBecomeSeveral() => !_isDraft && _recurrence?.enabled != true && !_goesToReadOnly();

  /// The family that this entry goes to takes no new ones.
  bool _goesToReadOnly({bool listen = true}) =>
      _targetBook(listen: listen) == BookMode.family && (_familyOrNull(listen: listen)?.readOnly ?? false);

  /// The accounts, to name one; null while they are not read.
  AccountProvider? _accountsOrNull({bool listen = true}) {
    final accounts = Provider.of<AccountProvider?>(context, listen: listen);
    return accounts != null && accounts.loaded ? accounts : null;
  }

  /// The account of the entry in the form, as the page shows it: the wallet
  /// beside other entries of the family. Null: the default, not known yet.
  String? _shownAccount() {
    final toFamily = _familyOrNull(listen: false) != null && _targetBook(listen: false) == BookMode.family;
    if (toFamily && _added.isNotEmpty) return familyWalletId;
    final accounts = _accountsOrNull(listen: false);
    if (accounts == null) return _accountId;
    return AccountPickerField.resolve(
          accounts,
          currency: _selectedCurrency,
          isFamilyBook: toFamily,
          selectedId: _accountId,
          isIncome: _selectedType == TransactionType.inflow,
        ) ??
        _accountId;
  }

  String? _amountProblem() {
    final localizations = AppLocalizations.of(context);
    if (_amountText.isEmpty) return localizations.validationAmountRequired;
    final amount = typedAmount(_amountText);
    if (amount == null) return localizations.validationAmountInvalid;
    return amount <= 0 ? localizations.validationAmountPositive : null;
  }

  String? _categoryProblem() => _category == null ? AppLocalizations.of(context).chooseCategoryFallback : null;

  /// A read-only family takes no new entries (the server would refuse).
  String? _bookProblem() => _goesToReadOnly(listen: false) ? AppLocalizations.of(context).familyReadOnlyBanner : null;

  /// What is wrong with the entry in the form; null: it can be saved.
  String? _formProblem() => _amountProblem() ?? _categoryProblem() ?? _bookProblem();

  /// Whether the entry in the form can be saved. What is missing is said beside
  /// it.
  bool _checkForm() {
    final amount = _amountProblem();
    final category = _categoryProblem();
    if (amount != null || category != null) {
      setState(() {
        _amountError = amount;
        _categoryError = category;
      });
      return false;
    }
    final problem = _bookProblem();
    if (problem != null) _say(problem);
    return problem == null;
  }

  /// The entry in the form, which has no [_formProblem].
  ExtractedTransactionData _formData() {
    final note = _descriptionController.text.trim();
    final category = _category!;
    final toFamily = _targetBook(listen: false) == BookMode.family && _familyOrNull(listen: false) != null;
    return ExtractedTransactionData(
      type: _selectedType,
      mainCategory: category.main,
      subCategory: category.sub,
      categoryId: category.id,
      date: _selectedDate,
      description: note.isEmpty ? null : note,
      amount: typedAmount(_amountText)!,
      currency: _selectedCurrency,
      // Checked by a person, so never left unticked as "unsure".
      confidence: 1.0,
      forWhom: toFamily ? _forWhom : null,
      accountId: _accountId,
    );
  }

  /// The entry in the form as one of several.
  HeldEntry _takeFromForm() {
    final entry = _inForm ?? HeldEntry(_formData());
    final pick = _shownCategory();
    entry.data = _formData().copyWith(accountId: _shownAccount());
    // The categories of its type may not be loaded again yet.
    if (!(entry.category?.isSame(pick) ?? false)) entry.category = pick;
    return entry;
  }

  /// Empties the form for the next entry: type, date, currency, account and
  /// for whom stay, or are again what they were before an entry was corrected.
  void _clearForm() {
    if (_before case final before?) {
      _selectedType = before.type;
      _selectedDate = before.date;
      _selectedCurrency = before.currency;
      _accountId = before.accountId;
      _forWhom = before.forWhom;
      _before = null;
    }
    _inForm = null;
    _amountText = '';
    _category = null;
    _descriptionController.clear();
    _saveError = null;
    _amountError = null;
    _categoryError = null;
  }

  void _addAnother() {
    if (isSaving) return;
    ScaffoldMessenger.of(context).clearSnackBars();
    if (!_checkForm()) return;
    // The form holds one of them too.
    if (_added.length + 1 >= maxEntriesAtOnce) {
      return _say(AppLocalizations.of(context).severalFull(maxEntriesAtOnce));
    }
    setState(() {
      _flippedBook = _targetBook(listen: false); // all go to one book, also when the app's changes
      _added.add(_takeFromForm());
      _clearForm();
    });
    _revealTiles();
    _loadCategoriesThatFit();
  }

  /// "Clear this entry"; asks first when it was one of [_added].
  Future<void> _clearEntry() async {
    if (_before != null) {
      final message = AppLocalizations.of(context).clearAddedAlert;
      if (!await confirmDiscardChanges(context, message: message) || !mounted) return;
    }
    setState(_clearForm);
    _revealTiles();
    _loadCategoriesThatFit();
  }

  /// Takes [entry] back into the form. What is in the form takes its place, or
  /// if that is not complete, it stays and this answers what is missing.
  String? _correct(HeldEntry entry) {
    final index = _added.indexOf(entry);
    if (index < 0) return null;
    final problem = _formIsUsed ? _formProblem() : null;
    if (problem != null) return AppLocalizations.of(context).finishEntryFirst(problem);
    setState(() {
      if (_formIsUsed) {
        _added[index] = _takeFromForm();
      } else {
        _added.removeAt(index);
      }
      _clearForm();
      _before = (
        type: _selectedType,
        date: _selectedDate,
        currency: _selectedCurrency,
        accountId: _accountId,
        forWhom: _forWhom,
      );
      final data = entry.data;
      _inForm = entry;
      _selectedType = data.type;
      _category = CategoryPick(
        main: data.mainCategory,
        sub: data.subCategory,
        id: data.categoryId,
        mainMy: entry.category?.mainMy,
        subMy: entry.category?.subMy,
        icon: entry.category?.icon,
      );
      _selectedDate = data.date;
      _descriptionController.text = data.description ?? '';
      _selectedCurrency = data.currency;
      _amountText = formatStoredAmount(data.amount, data.currency);
      _forWhom = data.forWhom ?? const [];
      _accountId = data.accountId;
    });
    _revealTiles();
    _loadCategoriesThatFit();
    return null;
  }

  /// Another entry is in the form now. Where the page scrolls, its tiles may be
  /// above what is in sight.
  void _revealTiles() => WidgetsBinding.instance.addPostFrameCallback((_) {
        final tiles = _tilesKey.currentContext;
        if (!mounted || tiles == null) return;
        Scrollable.ensureVisible(
          tiles,
          alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtStart,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      });

  /// The total of the entries that were added.
  String _addedTotal() => voiceSelectedTotal([for (final entry in _added) entry.data]);

  void _openAdded() {
    if (isSaving) return;
    final localizations = AppLocalizations.of(context);
    final toFamily = _familyOrNull(listen: false) != null && _targetBook(listen: false) == BookMode.family;
    showEntrySheet<void>(
      context,
      title: localizations.entriesLabel,
      builder: (_) => AddedEntriesSheet(
        entries: _added,
        total: _addedTotal,
        isMarked: isMarked,
        accountOf: (entry) {
          final several = _added.length > 1 || _formIsUsed;
          if (toFamily && several) return localizations.accountFamilyWallet;
          final accounts = _accountsOrNull(listen: false);
          if (accounts == null) return null;
          final data = entry.data;
          final id = AccountPickerField.resolve(
            accounts,
            currency: data.currency,
            isFamilyBook: toFamily,
            selectedId: data.accountId,
            isIncome: data.type == TransactionType.inflow,
          );
          if (id == familyWalletId) return localizations.accountFamilyWallet;
          return id == null ? null : accounts.byId(id)?.name;
        },
        onCorrect: _correct,
        onRemove: (entry) => _change(() => _added.remove(entry)),
      ),
    );
  }

  /// A page that was opened from here closed. One that was left after a try
  /// without an answer leaves this form open; it says so when it is left itself.
  void _goOnAfter(Object? result) {
    if (result == true) {
      closeForm(true);
    } else if (result == maybeStoredResult && mounted) {
      noteMaybeStored();
    }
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

  Future<void> _openCategorySheet() async {
    // Not read at the first try.
    if (!_categoriesFit && !_isLoadingCategories) _loadCategories();
    List<Category> fitting() => _categoriesFit ? _categories : const [];
    final pick = await showCategorySheet(
      context,
      categories: fitting(),
      loading: _isLoadingCategories ? _categoriesLoad.then((_) => fitting()) : null,
      chosen: _shownCategory(),
    );
    if (pick != null && mounted) _pickCategory(pick);
  }

  void _openRepeatSheet() => showRepeatSheet(
        context,
        initial: _recurrence,
        date: _selectedDate,
        onChanged: (recurrence) => _change(() => _recurrence = recurrence),
      );

  /// The currencies, and "Convert Currency".
  void _openCurrencySheet() {
    final localizations = AppLocalizations.of(context);
    showEntrySheet<void>(
      context,
      title: localizations.currency,
      builder: (sheetContext) => CurrencyListBuilder(
        builder: (_) => SheetOptions(
          children: [
            // An entry keeps its currency, even if switched off.
            for (final currency in CurrencyDirectory.choices(own: _ownCurrency))
              SheetOption(
                key: AddTransactionScreen.currencyKey(currency),
                icon: Icons.payments_rounded,
                label: '${currency.symbol} ${currency.displayCode}',
                selected: currency == _selectedCurrency,
                onTap: () {
                  Navigator.pop(sheetContext);
                  _pickCurrency(currency);
                },
              ),
            SheetOption(
              key: AddTransactionScreen.convertKey,
              icon: Icons.currency_exchange_rounded,
              label: localizations.convertCurrency,
              onTap: () {
                Navigator.pop(sheetContext);
                _convertCurrency();
              },
            ),
          ],
        ),
      ),
    );
  }

  void _pickCurrency(Currency currency) {
    if (currency == _selectedCurrency) return;
    _change(() {
      _accountId = null; // re-pick the default
      _selectedCurrency = currency;
      _amountText = trimAmountTo(_amountText, currency);
    });
  }

  void _pickType(TransactionType type) {
    _change(() {
      _selectedType = type;
      _category = null;
      _amountError = null;
      _categoryError = null;
    });
    _loadCategories();
  }

  void _flipBook() {
    _change(() {
      _flippedBook = _targetBook(listen: false) == BookMode.family ? BookMode.personal : BookMode.family;
      _accountId = null; // the other book has its own default
      _usual.clear(); // and its own tiles
      if (_categoriesFit) _usual[_selectedType] = _usualOf(_selectedType);
    });
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final family = _familyOrNull();
    final notice = _notice(localizations);
    // An empty form is no entry when others were added.
    final usesForm = _formIsUsed || _added.isEmpty;
    final count = _added.length + (usesForm ? 1 : 0);
    return FormGuard(
      saving: isSaving,
      hasChanges: _hasChanges,
      leaveResult: leaveResult,
      child: EntryFormPage(
        leading: IconButton(
          tooltip: localizations.close,
          icon: const Icon(Icons.close_rounded),
          onPressed: () => Navigator.maybePop(context),
        ),
        title: widget.draft != null ? localizations.editDetailsButton : localizations.addTransactionTitle,
        actions: [
          // A draft already is Ko Toe Pwar's read: no second one from here. And
          // voice and scan save what they read by themselves, not with others.
          if (!_isDraft && _added.isEmpty) ...[
            _tonalIcon(Icons.mic_rounded, localizations.speakItTooltip, _goVoice, pausedKey: 'voice'),
            const SizedBox(width: 2),
            _tonalIcon(Icons.document_scanner_rounded, localizations.scanReceipt, _goScan, pausedKey: 'receipts'),
          ],
          if (_added.isNotEmpty)
            IconButton(
              key: AddTransactionScreen.clearKey,
              tooltip: localizations.clearEntry,
              icon: const Icon(Icons.delete_outline_rounded),
              onPressed: _formIsUsed ? _clearEntry : null,
            ),
        ],
        type: _selectedType,
        onType: _pickType,
        bookChip: family == null ? null : _bookChip(localizations, family),
        currency: _selectedCurrency,
        amountText: _amountText,
        onCurrency: _openCurrencySheet,
        amountError: _amountError,
        categoryError: _categoryError,
        usual: _categoriesFit ? _usual[_selectedType] ?? const [] : const [],
        chosen: _shownCategory(),
        tilesKey: _tilesKey,
        loadingCategories: !_categoriesFit && _isLoadingCategories,
        onCategory: _categoriesFit ? _pickCategory : null,
        onMore: _openCategorySheet,
        oneTileRow: _entryInFamilyBook(),
        fuller: family != null || notice != null,
        details: _details(localizations),
        notice: notice,
        onKey: _pressKey,
        side: _canBecomeSeveral()
            ? EntrySideButton(
                key: AddTransactionScreen.addKey,
                icon: Icons.add_rounded,
                label: localizations.addAnotherShort,
                onTap: _addAnother,
              )
            : null,
        // A draft goes back to its review screen, and only that one saves.
        saveLabel: widget.draft != null
            ? localizations.updateReadEntry
            : widget.forReview
                ? localizations.addToReadEntries
                : count > 1
                    ? localizations.saveTickedButton(count)
                    : localizations.save,
        // Solid exactly when a tap saves.
        saveReady: (usesForm ? _formProblem() : _bookProblem()) == null,
        saving: showsSpinner,
        onSave: _addTransaction,
      ),
    );
  }

  /// The one line above the keypad: the first of these that applies.
  EntryNotice? _notice(AppLocalizations localizations) {
    // Whatever it says, the entries that were added stay within reach.
    final openAdded = _added.isEmpty ? null : _openAdded;
    if (_saveError case final message?) {
      return EntryNotice(
        kind: EntryNoticeKind.error,
        icon: Icons.error_outline_rounded,
        text: message,
        onTap: openAdded,
        actionLabel: localizations.tryAgain,
        onAction: _addTransaction,
      );
    }
    if (_formIsUsed && _inForm != null && isMarked(_inForm!)) {
      return EntryNotice(
        kind: EntryNoticeKind.error,
        icon: Icons.info_outline_rounded,
        text: localizations.rowSentBefore,
        onTap: openAdded,
      );
    }
    if (_goesToReadOnly()) {
      return EntryNotice(kind: EntryNoticeKind.warning, text: localizations.familyReadOnlyBanner, onTap: openAdded);
    }
    if (openAdded == null) return null;
    // One of them may be saved already.
    final marked = _added.any(isMarked);
    return EntryNotice(
      key: AddTransactionScreen.addedKey,
      kind: marked ? EntryNoticeKind.error : EntryNoticeKind.info,
      icon: marked ? Icons.info_outline_rounded : null,
      text: localizations.entriesCount(_added.length),
      value: _addedTotal(),
      onTap: openAdded,
    );
  }

  /// The lines of the details card.
  List<List<Widget>> _details(AppLocalizations localizations) {
    final date = EntryCell(
      icon: Icons.event_rounded,
      label: localizations.dateLabel,
      value: entryDayText(context, _selectedDate),
      onTap: _pickDate,
    );
    final hint = Theme.of(context).colorScheme.onSurfaceVariant;
    final text = _descriptionController.text;
    final note = EntryCell(
      icon: Icons.notes_rounded,
      label: localizations.noteLabel,
      value: text.isEmpty ? localizations.addNoteHint : text,
      valueColor: text.isEmpty ? hint : null,
      onTap: _editNote,
    );
    final repeats = _recurrence?.enabled == true;
    // A draft is one entry, saved by its review screen: no repeat. Nor for
    // several at once, nor in a family that takes no new ones.
    final repeat = _isDraft || _added.isNotEmpty || _goesToReadOnly()
        ? null
        : EntryCell(
            icon: Icons.autorenew_rounded,
            label: localizations.repeatLabel,
            value: repeats ? _recurrence!.config!.frequency.getDisplayName(context) : localizations.offLabel,
            valueColor: repeats ? null : hint,
            onTap: _openRepeatSheet,
          );
    final first = [if (_showsAccountField()) _accountCell(localizations), date];
    if (!_entryInFamilyBook()) return [first, [note, if (repeat != null) repeat]];
    final forWhom = ForWhomCell(selected: _forWhom, onChanged: (picked) => _change(() => _forWhom = picked));
    return repeat == null ? [first, [forWhom, note]] : [first, [forWhom, repeat], [note]];
  }

  Widget _accountCell(AppLocalizations localizations) {
    final toFamily = _entryInFamilyBook();
    // Several at once are paid from the family's wallet only. Said when an own
    // account was picked for one of them, also the one that is being corrected.
    final walletOnly = toFamily && _added.isNotEmpty;
    final corrected = _before == null ? null : _inForm;
    final notUsed =
        walletOnly ? ownAccountPicked(_accountsOrNull(), [..._added, if (corrected != null) corrected]) : null;
    return AccountPickerField(
      currency: _selectedCurrency,
      isFamilyBook: toFamily,
      selectedId: _accountId,
      isIncome: _selectedType == TransactionType.inflow,
      walletOnly: walletOnly,
      whyWallet: notUsed == null ? null : localizations.severalFromWallet(notUsed),
      onChanged: (id) {
        // The wallet is no choice then: what was picked stays, for when this is
        // the only one again.
        if (!walletOnly) _change(() => _accountId = id);
      },
      label: _selectedType == TransactionType.inflow
          ? localizations.accountReceivedInto
          : localizations.accountPaidFrom,
      asCell: true,
    );
  }

  /// "Adding to: Personal / (family name)": which book the entry goes to. Tapping
  /// it flips the book for this entry only (never for a draft: its book is the
  /// review screen's; nor with other entries added: all go to one book).
  Widget _bookChip(AppLocalizations localizations, FamilyProvider family) {
    final scheme = Theme.of(context).colorScheme;
    final toFamily = _targetBook() == BookMode.family;
    final fixed = _isDraft || _added.isNotEmpty;
    final name = toFamily ? (family.family?.name.trim() ?? '') : localizations.bookPersonal;
    final ink = toFamily ? scheme.onSecondaryContainer : scheme.onSurface;
    return Semantics(
      button: !fixed,
      child: Material(
        color: toFamily ? scheme.secondaryContainer : AppTheme.trackFor(context),
        borderRadius: BorderRadius.circular(22),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          key: AddTransactionScreen.bookChipKey,
          onTap: fixed ? null : _flipBook,
          child: Container(
            constraints: const BoxConstraints(minHeight: 44),
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(toFamily ? Icons.family_restroom_rounded : Icons.person_rounded, size: 18, color: ink),
                const SizedBox(width: 8),
                // A long family name ends in "…"; the swap icon always shows.
                Flexible(
                  child: Text(
                    localizations.addingToBook(name),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: ink),
                  ),
                ),
                if (!fixed) ...[
                  const SizedBox(width: 8),
                  Icon(Icons.swap_horiz_rounded, size: 18, color: ink),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// Voice and scan, on a round background. Paused by the owner: greyed, still
  /// tappable (the tap shows the message).
  Widget _tonalIcon(IconData icon, String tooltip, VoidCallback onTap, {required String pausedKey}) {
    final scheme = Theme.of(context).colorScheme;
    return PausedLook(
      featureKey: pausedKey,
      child: Tooltip(
        message: tooltip,
        excludeFromSemantics: true,
        child: Semantics(
          button: true,
          label: tooltip,
          child: InkWell(
            onTap: onTap,
            borderRadius: BorderRadius.circular(22),
            // Larger to tap than it is drawn.
            child: SizedBox.square(
              dimension: 44,
              child: Center(
                child: Container(
                  width: 40,
                  height: 40,
                  decoration: BoxDecoration(color: scheme.secondaryContainer, shape: BoxShape.circle),
                  child: Icon(icon, size: 22, color: scheme.onSecondaryContainer),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _convertCurrency() async {
    final localizations = AppLocalizations.of(context);
    if (_amountText.isEmpty) return _say(localizations.enterAmountBeforeConverting);
    final amount = typedAmount(_amountText);
    if (amount == null) return _say(localizations.pleaseEnterValidAmount);
    final chosen =
        await showConvertCurrencyDialog(context, from: _selectedCurrency, amount: amount, own: _ownCurrency);
    if (chosen == null || !mounted) return;

    final converted = amount * chosen.rate;
    _change(() {
      _selectedCurrency = chosen.currency;
      _accountId = null;
      _amountText = amountAsTyped(converted, chosen.currency);
    });
    _say('${localizations.currencyConvertedMessage} ${formatMoney(converted, chosen.currency)}');
  }

  Future<void> _addTransaction() async {
    var marked = false;
    await guardSave(() async => marked = await _checkAndSave());
    // Shows which ones to leave out.
    if (marked && mounted && _added.isNotEmpty) _openAdded();
  }

  /// True when the form stays because an earlier try was stored (see
  /// [saveEntries]).
  Future<bool> _checkAndSave() async {
    // An empty form is no entry when others were added.
    final usesForm = _formIsUsed || _added.isEmpty;
    if (usesForm) {
      if (!_checkForm()) return false;
    } else if (_bookProblem() case final problem?) {
      _say(problem);
      return false;
    }

    if (_isDraft) {
      // Checked by a person now, so never left unticked as "unsure". The
      // review screen saves it, in the draft's book.
      final data = _formData();
      final draft = widget.draft;
      closeForm(
        draft == null
            ? data
            : draft.copyWith(
                type: data.type,
                mainCategory: data.mainCategory,
                subCategory: data.subCategory,
                categoryId: data.categoryId,
                date: data.date,
                description: data.description,
                amount: data.amount,
                currency: data.currency,
                // The account that was read is in the currency that was read.
                accountId: data.currency == draft.currency ? draft.accountId : null,
                confidence: data.confidence,
                forWhom: data.forWhom,
              ),
      );
      return false;
    }

    final book = _targetBook(listen: false);
    final toFamily = book == BookMode.family && _familyOrNull(listen: false) != null;
    final entry = usesForm ? _takeFromForm() : null;
    setState(() {
      _saveError = null;
      _inForm = entry;
    });
    // The current book's providers are refreshed by the caller; the mode
    // never changes here, even when the entries went to the other book.
    final marked = await saveEntries(
      [..._added, if (entry != null) entry],
      book: book,
      toFamily: toFamily,
      recurrence: _recurrence,
      onError: (message) => setState(() => _saveError = message),
    );
    if (!mounted) return false;
    // The account that was used stays the choice, so that trying again names it.
    if (entry != null && (_added.isEmpty || !toFamily)) setState(() => _accountId = entry.data.accountId);
    return marked;
  }

  // Dispose of controllers to prevent memory leaks
  @override
  void dispose() {
    _descriptionController.dispose();
    super.dispose();
  }
}
