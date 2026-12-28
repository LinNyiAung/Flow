import 'package:frontend/services/currency_directory.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/added_entries.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/entry_form_parts.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/widgets/recurrence_settings.dart';
import 'package:frontend/widgets/convert_currency_dialog.dart';
import 'package:frontend/widgets/note_dialog.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/utils/repeat_text.dart';
import 'package:provider/provider.dart';
import 'package:intl/intl.dart'; // Import for date formatting
import '../../models/transaction.dart';
import '../../models/voice_image_models.dart';
import '../../services/api_service.dart';
import 'split_entry_screen.dart';
import 'voice_input_screen.dart';
import 'image_input_screen.dart';
import 'package:frontend/utils/book_currency.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';

/// Keypad height: 4 rows of 52 dp keys + 3 gaps of 8 dp.
const double _kKeypadHeight = 4 * 52 + 3 * 8;

/// Breathing room kept below the keypad when the header is pinned.
const double _kPinnedHeaderSlack = 36;

/// Estimated height of the entry header (type toggle, currency chips,
/// amount label and amount) at [textScaler]. Only the text parts grow with
/// the text scale; paddings stay fixed. ≈190 dp at scale 1.0. [withBookChip]:
/// the "Adding to" chip above them (members of a family), ≈39 dp more.
/// [withAccountField]: the "Paid from" field under the currency chips, ≈66 dp.
@visibleForTesting
double estimatedEntryHeaderHeight(TextScaler textScaler, {bool withBookChip = false, bool withAccountField = false}) {
  // Toggle padding (4+4+10+10) + chip padding (7+7) + gaps (12 + 14 + 6 + 8)
  // + top padding 4.
  const fixed = 28.0 + 14.0 + 40.0 + 4.0;
  // Line boxes ≈ 1.3 × font size: toggle 14, chip 13, label 13, amount 42.
  final text = textScaler.scale(14) +
      textScaler.scale(13) +
      textScaler.scale(13) +
      textScaler.scale(42);
  // Book chip: padding 6+6 and a 10 dp gap below, plus a 13 pt line.
  final chip = withBookChip ? 22.0 + textScaler.scale(13) * 1.3 : 0.0;
  final account = withAccountField ? 66.0 + textScaler.scale(15) * 0.3 : 0.0;
  return fixed + text * 1.3 + chip + account;
}

/// Estimated height of the amount and its label alone, the last part of that
/// header. ≈100 dp at scale 1.0.
double _estimatedAmountHeight(TextScaler textScaler) => 28 + (textScaler.scale(13) + textScaler.scale(42)) * 1.3;

/// Minimum body height for pinning the type toggle + amount above the
/// scrolling area: header + full keypad + breathing room (≈460 dp at text
/// scale 1.0; larger text needs more room). With less room only the amount
/// stays in sight, or everything scrolls.
@visibleForTesting
double pinnedHeaderMinHeight(TextScaler textScaler, {bool withBookChip = false, bool withAccountField = false}) =>
    estimatedEntryHeaderHeight(textScaler, withBookChip: withBookChip, withAccountField: withAccountField) +
    _kKeypadHeight +
    _kPinnedHeaderSlack;

// Extension for safely finding an element in a list
extension FirstWhereOrNullExtension<E> on Iterable<E> {
  E? firstWhereOrNull(bool Function(E) test) {
    for (E element in this) {
      if (test(element)) {
        return element;
      }
    }
    return null;
  }
}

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

  /// Empties the form when other entries were added.
  static const Key clearKey = ValueKey('add-clear');

  /// "Split" among the quick categories.
  static const Key splitKey = ValueKey('add-split');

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
  String? _selectedMainCategory;
  String? _selectedSubCategory;

  /// The chosen sub category's id; null until chosen, or from an older server
  /// that sends no ids (then the names go alone).
  String? _selectedCategoryId;
  List<Category> _categories = []; // List to hold fetched categories
  TransactionType? _categoriesType; // The type they are for
  bool _isLoadingCategories = false;
  Future<void> _categoriesLoad = Future.value(); // The last one that was started
  int _categoryRequest = 0; // An older answer must not replace a newer one
  DateTime _selectedDate = DateTime.now(); // Default date is today

  // This screen's own save error. TransactionProvider.isLoading / error are
  // shared with background fetches (e.g. Home refreshing), which must not
  // disable Save (see SaveGuard) or show their errors here.
  String? _saveError;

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

  final GlobalKey _keypadAnchorKey = GlobalKey();
  final GlobalKey _keypadFirstRowKey = GlobalKey();
  final GlobalKey _categoryKey = GlobalKey();

  /// Whether the amount stays in sight above what scrolls (decided per layout
  /// from the available height).
  bool _amountPinned = false;
  bool _initialCategoriesLoaded = false;

  /// The entries that "Add another entry" took from the form. They are saved
  /// with the one in it, and may differ in everything but the book.
  final List<HeldEntry> _added = [];

  /// The type, day, currency, account and for whom that stood in the form when
  /// an entry was taken back from [_added] to correct it: the next new one goes
  /// on with these, not with those of the corrected one. Null: none was.
  ({TransactionType type, DateTime date, Currency currency, String? accountId, List<String> forWhom})? _before;

  /// What the entry in the form was when it was last sent, or taken back from
  /// [_added] to correct it; null: a new one.
  HeldEntry? _inForm;

  @override
  Iterable<HeldEntry> get heldEntries => [..._added, if (_formIsUsed && _inForm != null) _inForm!];

  bool get _isDraft => widget.forReview || widget.draft != null;

  /// The currency that the entry in the form came with.
  Currency? get _ownCurrency => widget.draft?.currency ?? _inForm?.data.currency;

  /// An amount, a category or a note is in the form.
  bool get _formIsUsed =>
      _amountText.isNotEmpty || _selectedMainCategory != null || _descriptionController.text.trim().isNotEmpty;

  /// Whether closing the form would lose something: [_formIsUsed], or entries
  /// that were added; for a draft, anything that differs from what was read.
  bool get _hasChanges {
    final note = _descriptionController.text.trim();
    final draft = widget.draft;
    if (draft == null) return _formIsUsed || _added.isNotEmpty;
    final readAmount = draft.needsAmount ? '' : _formatReadAmount(draft.amount, draft.currency);
    return _amountText != readAmount ||
        _selectedType != draft.type ||
        _selectedMainCategory != draft.mainCategory ||
        _selectedSubCategory != draft.subCategory ||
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
      _selectedMainCategory = draft.mainCategory;
      _selectedSubCategory = draft.subCategory;
      _selectedCategoryId = draft.categoryId;
      _selectedDate = draft.date;
      _descriptionController.text = draft.description?.trim() ?? '';
      _selectedCurrency = draft.currency;
      _amountText = draft.needsAmount ? '' : _formatReadAmount(draft.amount, draft.currency);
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
      // On small phones the keypad starts below the fold — reveal its first
      // row once the first layout is done.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _revealFirstKeypadRow();
      });
    });

    _loadCategories(); // Load categories when the screen initializes
  }

  /// Whether [_categories] are those of the selected type: after a switch the
  /// other type's stay in sight until the new ones are there, but can't be
  /// picked.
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
      });
      if (!_initialCategoriesLoaded) {
        _initialCategoriesLoaded = true;
        // The quick-pick row that just appeared pushes the keypad down.
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _revealFirstKeypadRow();
        });
      }
    } catch (e) {
      debugPrint("Error loading categories: $e");
      if (!mounted || request != _categoryRequest) return;
      setState(() {
        _isLoadingCategories = false;
        if (!_categoriesFit) _categories = const [];
      });
    }
  }

  /// One real sub-category per main category, capped at 6 — quick-pick
  /// shortcuts below the category row. No usage-frequency data exists, so
  /// this takes the first sub-category of each main category rather than
  /// fabricating a "most used" ranking.
  /// (main, sub, sub id, sub's Myanmar name).
  List<(String, String, String?, String?)> _quickPickSubCategories() {
    final picks = <(String, String, String?, String?)>[];
    for (final cat in _categories) {
      if (cat.subs.isNotEmpty) {
        picks.add((cat.mainCategory, cat.subs.first.name, cat.subs.first.id, cat.subs.first.nameMy));
      } else if (cat.subCategories.isNotEmpty) {
        picks.add((cat.mainCategory, cat.subCategories.first, null, null));
      }
      if (picks.length >= 6) break;
    }
    return picks;
  }

  /// The icon of the chosen main (its icon key, found by the chosen sub's id,
  /// else by the English name); the generic one while nothing is chosen.
  IconData _chosenIcon() {
    final name = _selectedMainCategory;
    if (name == null) return Icons.category_rounded;
    for (final cat in _categories) {
      if (cat.subById(_selectedCategoryId) != null) return iconForCategory(cat.icon, name);
    }
    return iconForCategory(_categories.firstWhereOrNull((c) => c.mainCategory == name)?.icon, name);
  }

  /// The Myanmar names of the chosen main and sub, for display only: found by
  /// the chosen sub's id, else by the English names.
  (String?, String?) _chosenNamesMy() {
    for (final cat in _categories) {
      final byId = cat.subById(_selectedCategoryId);
      if (byId != null) return (cat.nameMy, byId.nameMy);
    }
    for (final cat in _categories) {
      if (cat.mainCategory != _selectedMainCategory) continue;
      final sub = cat.subs.firstWhereOrNull((s) => s.name == _selectedSubCategory);
      return (cat.nameMy, sub?.nameMy);
    }
    return (null, null);
  }


  /// The chosen category, with what it is shown with; null until a sub is
  /// chosen.
  CategoryPick? _chosenCategory() {
    final main = _selectedMainCategory;
    final sub = _selectedSubCategory;
    if (main == null || sub == null) return null;
    final (mainMy, subMy) = _chosenNamesMy();
    final listed = _categories.firstWhereOrNull((c) => c.subById(_selectedCategoryId) != null) ??
        _categories.firstWhereOrNull((c) => c.mainCategory == main);
    return CategoryPick(main: main, sub: sub, id: _selectedCategoryId, mainMy: mainMy, subMy: subMy, icon: listed?.icon);
  }

  // Function to show the date picker dialog
  Future<void> _selectDate(BuildContext context) async {
    final bounds = DatePickerBounds.clamped(
      initialDate: _selectedDate, // Pre-fill with the current selected date
      firstDate: DateTime(2000), // Set the earliest possible date
      lastDate: DateTime.now().add(Duration(days: 365)), // Set the latest possible date (1 year from now)
    );
    final DateTime? picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
      builder: (BuildContext context, Widget? child) {
        return child!;
      },
    );
    // If a date was picked and it's different from the current selection, update the state
    if (picked != null && picked != _selectedDate) {
      setState(() {
        _selectedDate = pickedDay(picked, _selectedDate);
      });
    }
  }

  void _showError(String message) {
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
  bool _canBecomeSeveral() =>
      !_isDraft && _recurrence?.enabled != true && !(_entryInFamilyBook() && (_familyOrNull()?.readOnly ?? false));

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

  /// Says [problem] (of [_formProblem]), with the category in sight when that
  /// is what is missing.
  void _showProblem(String problem) {
    _showError(problem);
    if ((_parsedAmount() ?? 0) > 0 && _selectedSubCategory == null) _revealCategory();
  }

  /// What is wrong with the entry in the form; null: it can be saved.
  String? _formProblem() {
    final localizations = AppLocalizations.of(context);
    if (_amountText.isEmpty) return localizations.validationAmountRequired;
    final amount = _parsedAmount();
    if (amount == null) return localizations.validationAmountInvalid;
    if (amount <= 0) return localizations.validationAmountPositive;
    if (_selectedMainCategory == null) return localizations.validationMainCategoryRequired;
    if (_selectedSubCategory == null) return localizations.validationSubCategoryRequired;
    // A read-only family takes no new entries (the server would refuse).
    if (_targetBook(listen: false) == BookMode.family && (_familyOrNull(listen: false)?.readOnly ?? false)) {
      return localizations.familyReadOnlyBanner;
    }
    return null;
  }

  /// The entry in the form, which has no [_formProblem].
  ExtractedTransactionData _formData() {
    final note = _descriptionController.text.trim();
    final toFamily = _targetBook(listen: false) == BookMode.family && _familyOrNull(listen: false) != null;
    return ExtractedTransactionData(
      type: _selectedType,
      mainCategory: _selectedMainCategory!,
      subCategory: _selectedSubCategory!,
      categoryId: _selectedCategoryId,
      date: _selectedDate,
      description: note.isEmpty ? null : note,
      amount: _parsedAmount()!,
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
    final pick = _chosenCategory();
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
    _selectedMainCategory = null;
    _selectedSubCategory = null;
    _selectedCategoryId = null;
    _descriptionController.clear();
    _saveError = null;
  }

  void _addAnother() {
    if (isSaving) return;
    ScaffoldMessenger.of(context).clearSnackBars();
    final problem = _formProblem();
    if (problem != null) return _showProblem(problem);
    // The form holds one of them too.
    if (_added.length + 1 >= maxEntriesAtOnce) {
      return _showError(AppLocalizations.of(context).severalFull(maxEntriesAtOnce));
    }
    setState(() {
      _flippedBook = _targetBook(listen: false); // all go to one book, also when the app's changes
      _added.add(_takeFromForm());
      _clearForm();
    });
    _revealCategory();
    _loadCategoriesThatFit();
  }

  /// "Clear this entry"; asks first when it was one of [_added].
  Future<void> _clearEntry() async {
    if (_before != null) {
      final message = AppLocalizations.of(context).clearAddedAlert;
      if (!await confirmDiscardChanges(context, message: message) || !mounted) return;
    }
    setState(_clearForm);
    _revealCategory();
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
      _selectedMainCategory = data.mainCategory;
      _selectedSubCategory = data.subCategory;
      _selectedCategoryId = data.categoryId;
      _selectedDate = data.date;
      _descriptionController.text = data.description ?? '';
      _selectedCurrency = data.currency;
      _amountText = _formatReadAmount(data.amount, data.currency);
      _forWhom = data.forWhom ?? const [];
      _accountId = data.accountId;
    });
    _revealCategory();
    _loadCategoriesThatFit();
    return null;
  }

  /// The total of the entries that were added.
  String _addedTotal() => voiceSelectedTotal([for (final entry in _added) entry.data]);

  void _openAdded() {
    if (isSaving) return;
    final localizations = AppLocalizations.of(context);
    final toFamily = _familyOrNull(listen: false) != null && _targetBook(listen: false) == BookMode.family;
    showAppBottomSheet<void>(
      context: context,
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
        onRemove: (entry) => setState(() => _added.remove(entry)),
      ),
    );
  }

  /// What is in the form beside the amount, for Split.
  EntryStart _asStart() => EntryStart(
        type: _selectedType,
        date: _selectedDate,
        currency: _selectedCurrency,
        accountId: _accountId,
        forWhom: _forWhom,
        category: _chosenCategory(),
        note: _descriptionController.text.trim(),
        tries: tries,
      );

  /// A page that was opened from here closed. One that was left after a try
  /// without an answer leaves this form open; it says so when it is left itself.
  void _goOnAfter(Object? result) {
    if (result == true) {
      closeForm(true);
    } else if (result == maybeStoredResult && mounted) {
      noteMaybeStored();
    }
  }

  /// Whether it can be split: not beside other entries, and not a family bill
  /// paid from an own account (the parts would be paid from the family wallet).
  bool _canSplit() {
    if (!_canBecomeSeveral() || _added.isNotEmpty) return false;
    final accounts = Provider.of<AccountProvider?>(context);
    if (accounts == null || !_entryInFamilyBook()) return true;
    return AccountPickerField.resolve(
          accounts,
          currency: _selectedCurrency,
          isFamilyBook: true,
          selectedId: _accountId,
          isIncome: _selectedType == TransactionType.inflow,
        ) ==
        familyWalletId;
  }

  Future<void> _goSplit() async {
    if (isSaving) return;
    final total = ((_parsedAmount() ?? 0) * 100).round();
    if (total <= 0) {
      _showError(AppLocalizations.of(context).splitAmountFirst);
      return;
    }
    final result = await Navigator.push<Object?>(
      context,
      MaterialPageRoute(
        builder: (_) => SplitEntryScreen(
          start: _asStart(),
          total: total,
          book: _targetBook(listen: false),
          categoriesLoader: widget.categoriesLoader,
        ),
      ),
    );
    if (result == maybeStoredResult) noteSentElsewhere();
    _goOnAfter(result);
  }

  void _pressKey(String key) {
    setState(() {
      if (key == '⌫') {
        if (_amountText.isNotEmpty) {
          _amountText = _amountText.substring(0, _amountText.length - 1);
          // No dot is left behind in a currency without decimals (kyat),
          // where an older amount may still carry some.
          if (_selectedCurrency.decimals == 0 && _amountText.endsWith('.')) {
            _amountText = _amountText.substring(0, _amountText.length - 1);
          }
        }
      } else if (key == '.') {
        if (_selectedCurrency.decimals > 0 && !_amountText.contains('.')) {
          _amountText = _amountText.isEmpty ? '0.' : '$_amountText.';
        }
      } else {
        if (_amountText.contains('.')) {
          final decimals = _amountText.split('.')[1];
          if (decimals.length >= _selectedCurrency.decimals) return;
        }
        if (_amountText.replaceAll('.', '').length >= 12) return;
        if (_amountText == '0') {
          _amountText = key;
        } else {
          _amountText += key;
        }
      }
    });
  }

  String get _displayAmount {
    if (_amountText.isEmpty) return '0';
    final dotIndex = _amountText.indexOf('.');
    if (dotIndex == -1) {
      final n = int.tryParse(_amountText) ?? 0;
      return NumberFormat('#,##0').format(n);
    }
    final intPart = _amountText.substring(0, dotIndex);
    final fracPart = _amountText.substring(dotIndex + 1);
    final n = int.tryParse(intPart.isEmpty ? '0' : intPart) ?? 0;
    return '${NumberFormat('#,##0').format(n)}.$fracPart';
  }

  double? _parsedAmount() {
    var text = _amountText;
    if (text.endsWith('.')) text = text.substring(0, text.length - 1);
    return double.tryParse(text);
  }

  /// [amount] as typed text in [currency]: its decimals, without trailing zeros.
  String _formatAmountForField(double amount, Currency currency) {
    var s = amount.toStringAsFixed(currency.decimals);
    if (s.contains('.')) {
      s = s.replaceFirst(RegExp(r'0+$'), '');
      if (s.endsWith('.')) s = s.substring(0, s.length - 1);
    }
    return s;
  }

  /// A read amount as typed text: the currency's decimals at least, two at
  /// most, trailing zeros beyond the currency's decimals trimmed.
  String _formatReadAmount(double amount, Currency currency) {
    var s = amount.toStringAsFixed(2);
    var frac = s.length - s.indexOf('.') - 1;
    while (frac > currency.decimals && s.endsWith('0')) {
      s = s.substring(0, s.length - 1);
      frac--;
    }
    if (s.endsWith('.')) s = s.substring(0, s.length - 1);
    return s;
  }

  /// Cuts typed decimals the currency does not have.
  String _trimAmountTo(String text, Currency currency) {
    final dot = text.indexOf('.');
    if (dot == -1) return text;
    if (currency.decimals == 0) return text.substring(0, dot);
    final end = dot + 1 + currency.decimals;
    return end >= text.length ? text : text.substring(0, end);
  }

  String _dateRowLabel() {
    final now = DateTime.now();
    final isToday = _selectedDate.year == now.year && _selectedDate.month == now.month && _selectedDate.day == now.day;
    final formatted = AppDates.full(context, _selectedDate);
    return isToday ? '${AppLocalizations.of(context).todayLabel}, $formatted' : formatted;
  }

  /// Scrolls (forward only, as little as needed) until [key]'s widget is
  /// fully visible at the bottom edge of the scroll area. No-op when it is
  /// already visible.
  void _revealAtBottom(GlobalKey key) {
    final targetContext = key.currentContext;
    if (targetContext == null) return;
    Scrollable.ensureVisible(
      targetContext,
      alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtEnd,
      duration: const Duration(milliseconds: 300),
      curve: Curves.easeOut,
    );
  }

  /// Scrolls back to the category when it is out of sight above, where the
  /// keypad was typed on: the next entry starts there.
  void _revealCategory() => WidgetsBinding.instance.addPostFrameCallback((_) {
        final row = _categoryKey.currentContext;
        if (!mounted || row == null) return;
        Scrollable.ensureVisible(
          row,
          alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtStart,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      });

  /// On open: on small phones the keypad starts below the fold. Reveal just
  /// its first row so the amount (and, when pinned, the type toggle) stays
  /// in view — never scroll the whole keypad up past the amount.
  void _revealFirstKeypadRow() => _revealAtBottom(_keypadFirstRowKey);

  /// Amount tapped: when it can't scroll away, reveal the whole keypad;
  /// otherwise only its first row.
  void _scrollKeypadIntoView() =>
      _revealAtBottom(_amountPinned ? _keypadAnchorKey : _keypadFirstRowKey);

  Future<void> _editNote() async {
    final note = await showNoteDialog(context, _descriptionController.text);
    if (note != null && mounted) setState(() => _descriptionController.text = note);
  }

  Future<void> _openCategorySheet() async {
    // Not read at the first try.
    if (!_categoriesFit && !_isLoadingCategories) _loadCategories();
    List<Category> fitting() => _categoriesFit ? _categories : const [];
    final pick = await showCategorySheet(
      context,
      categories: fitting(),
      loading: _isLoadingCategories ? _categoriesLoad.then((_) => fitting()) : null,
      chosen: _chosenCategory(),
    );
    if (pick == null || !mounted) return;
    setState(() {
      _selectedMainCategory = pick.main;
      _selectedSubCategory = pick.sub;
      _selectedCategoryId = pick.id;
    });
  }

  void _openRepeatSheet() {
    final localizations = AppLocalizations.of(context);
    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        return SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(localizations.repeatLabel, style: Theme.of(context).textTheme.titleLarge),
              SizedBox(height: 12),
              RecurrenceSettings(
                initialRecurrence: _recurrence,
                transactionDate: _selectedDate,
                onRecurrenceChanged: (recurrence) {
                  setState(() {
                    _recurrence = recurrence;
                  });
                },
              ),
              SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: FilledButton(onPressed: () => Navigator.pop(sheetContext), child: Text(localizations.doneLabel)),
              ),
            ],
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final isInflow = _selectedType == TransactionType.inflow;
    final typeInk = isInflow ? AppTheme.accentFor(context) : scheme.error;

    return FormGuard(
      saving: isSaving,
      hasChanges: _hasChanges,
      leaveResult: leaveResult,
      child: Scaffold(
      appBar: AppBar(
        leading: IconButton(tooltip: localizations.close, icon: Icon(Icons.close_rounded), onPressed: () => Navigator.maybePop(context)),
        titleSpacing: 0,
        // Same top-bar title as the other screens (one line, or two smaller
        // lines), so it never runs under the mic; dropped when the actions
        // leave no room for a legible title. X and Save always stay.
        title: LayoutBuilder(
          builder: (context, constraints) {
            if (constraints.maxWidth < AppBarTitle.minWidth) return const SizedBox.shrink();
            return AppBarTitle(
              widget.draft != null ? localizations.editDetailsButton : localizations.addTransactionTitle,
              style: const TextStyle(fontSize: 18),
            );
          },
        ),
        actions: [
          // A draft already is Ko Toe Pwar's read: no second one from here. And
          // voice and scan save what they read by themselves, not with others.
          if (!_isDraft && _added.isEmpty) ...[
            _appBarTonalIcon(icon: Icons.mic_rounded, tooltip: localizations.speakItTooltip, onTap: _goVoice, pausedKey: 'voice'),
            const SizedBox(width: 6),
            _appBarTonalIcon(icon: Icons.document_scanner_rounded, tooltip: localizations.scanReceipt, onTap: _goScan, pausedKey: 'receipts'),
          ],
          AppBarSaveButton(
            // A draft goes back to its review screen, and only that one saves.
            label: widget.draft != null
                ? localizations.updateReadEntry
                : widget.forReview
                    ? localizations.addToReadEntries
                    : localizations.save,
            saving: showsSpinner,
            onPressed: _addTransaction,
          ),
        ],
      ),
      // No inline text fields here (note / conversion use dialogs, which
      // handle the keyboard themselves); not resizing keeps the pinned/
      // scrolling layout below stable while a dialog's keyboard is open.
      resizeToAvoidBottomInset: false,
      bottomNavigationBar: _added.isEmpty && !_canBecomeSeveral()
          ? null
          : AddedEntriesBar(
              count: _added.length,
              total: _addedTotal(),
              marked: _added.any(isMarked),
              onAdd: _canBecomeSeveral() ? _addAnother : null,
              onOpen: _openAdded,
            ),
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, constraints) {
            final header = _buildEntryHeader(localizations, scheme);
            final amount = _buildAmount(localizations, scheme, typeInk);
            final details = _buildEntryDetails(localizations, scheme);
            // Pin type toggle + currency + amount above the scroll area when
            // there's room for them plus the keypad, so the amount stays
            // visible while typing on any keypad row. The header grows with
            // the text scale, so the threshold does too (otherwise the scroll
            // area could end up smaller than the keypad).
            final textScaler = MediaQuery.textScalerOf(context);
            final headerPinned = constraints.maxHeight >=
                pinnedHeaderMinHeight(textScaler,
                    withBookChip: _familyOrNull() != null, withAccountField: _showsAccountField());
            _amountPinned = headerPinned ||
                constraints.maxHeight >= _estimatedAmountHeight(textScaler) + _kKeypadHeight + _kPinnedHeaderSlack;
            if (headerPinned) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [...header, amount]),
                  ),
                  Expanded(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: details),
                    ),
                  ),
                ],
              );
            }
            // Less room (360x640 phones with the account field and the bar
            // below): the rest scrolls away and the amount alone stays.
            if (_amountPinned) {
              return CustomScrollView(
                slivers: [
                  SliverPadding(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
                    sliver: SliverToBoxAdapter(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: header),
                    ),
                  ),
                  PinnedHeaderSliver(
                    child: ColoredBox(
                      color: Theme.of(context).scaffoldBackgroundColor,
                      child: Padding(padding: const EdgeInsets.symmetric(horizontal: 16), child: amount),
                    ),
                  ),
                  SliverPadding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
                    sliver: SliverToBoxAdapter(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: details),
                    ),
                  ),
                ],
              );
            }
            // Very short viewports (landscape, huge text): scroll everything.
            return SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [...header, amount, ...details],
              ),
            );
          },
        ),
      ),
      ),
    );
  }

  /// "Adding to: Personal / (family name)": which book the entry goes to. Tapping
  /// it flips the book for this entry only (never for a draft: its book is the
  /// review screen's; nor with other entries added: all go to one book).
  Widget _bookChip(AppLocalizations localizations, ColorScheme scheme, FamilyProvider family) {
    final target = _targetBook();
    final toFamily = target == BookMode.family;
    final fixed = _isDraft || _added.isNotEmpty;
    final name = toFamily ? (family.family?.name.trim() ?? '') : localizations.bookPersonal;
    return Center(
      child: Semantics(
        button: !fixed,
        child: InkWell(
          key: AddTransactionScreen.bookChipKey,
          onTap: fixed
              ? null
              : () => setState(() {
                    _flippedBook = toFamily ? BookMode.personal : BookMode.family;
                    _accountId = null; // the other book has its own default
                  }),
          borderRadius: BorderRadius.circular(20),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            decoration: BoxDecoration(
              color: toFamily ? scheme.secondaryContainer : Theme.of(context).cardTheme.color,
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: toFamily ? Colors.transparent : scheme.outline),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  toFamily ? Icons.family_restroom_rounded : Icons.person_rounded,
                  size: 16,
                  color: toFamily ? scheme.onSecondaryContainer : scheme.onSurfaceVariant,
                ),
                const SizedBox(width: 6),
                // A long family name ends in "…"; the swap icon always shows.
                Flexible(
                  child: Text(
                    localizations.addingToBook(name),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: toFamily ? scheme.onSecondaryContainer : scheme.onSurface,
                    ),
                  ),
                ),
                if (!fixed) ...[
                  const SizedBox(width: 6),
                  Icon(Icons.swap_horiz_rounded, size: 16, color: AppTheme.accentFor(context)),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// Book chip (members of a family), type toggle, currency chips and account.
  List<Widget> _buildEntryHeader(AppLocalizations localizations, ColorScheme scheme) {
    final family = _familyOrNull();
    final accountLabel =
        _selectedType == TransactionType.inflow ? localizations.accountReceivedInto : localizations.accountPaidFrom;
    return [
              if (family != null) ...[
                _bookChip(localizations, scheme, family),
                const SizedBox(height: 10),
              ],
              // Type segmented control
              EntryTypeToggle(
                selected: _selectedType,
                onChanged: (type) {
                  setState(() {
                    _selectedType = type;
                    _selectedMainCategory = null;
                    _selectedSubCategory = null;
                    _selectedCategoryId = null;
                  });
                  _loadCategories();
                },
              ),
              SizedBox(height: 12),

              // Currency chips
              CurrencyListBuilder(
                builder: (_) => Wrap(
                  alignment: WrapAlignment.center,
                  spacing: 8,
                  // An entry keeps its currency, even if switched off.
                  children: CurrencyDirectory.choices(own: _ownCurrency)
                      .map((currency) => CurrencyPill(
                            currency: currency,
                            selected: currency == _selectedCurrency,
                            onTap: () => setState(() {
                              if (currency != _selectedCurrency) _accountId = null; // re-pick the default
                              _selectedCurrency = currency;
                              _amountText = _trimAmountTo(_amountText, currency);
                            }),
                          ))
                      .toList(),
                ),
              ),
              if (_showsAccountField()) ...[
                const SizedBox(height: 10),
                if (_entryInFamilyBook() && _added.isNotEmpty)
                  WalletLine(label: accountLabel) // several at once: from the wallet only
                else
                  AccountPickerField(
                    currency: _selectedCurrency,
                    isFamilyBook: _entryInFamilyBook(),
                    selectedId: _accountId,
                    isIncome: _selectedType == TransactionType.inflow,
                    onChanged: (id) => setState(() => _accountId = id),
                    label: accountLabel,
                  ),
              ],
    ];
  }

  /// The amount display, with its label.
  Widget _buildAmount(AppLocalizations localizations, ColorScheme scheme, Color typeInk) => Padding(
      padding: const EdgeInsets.fromLTRB(0, 14, 0, 6),
      child: Column(
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Flexible(
                child: Text(
                  '${localizations.amountLabel} · ${_selectedCurrency.displayCode}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                ),
              ),
              const SizedBox(width: 6),
              Tooltip(
                message: localizations.convertCurrency,
                child: InkWell(
                  onTap: () {
                    if (_amountText.isEmpty) {
                      _showError(localizations.enterAmountBeforeConverting);
                      return;
                    }
                    _showCurrencyConversionDialog();
                  },
                  borderRadius: BorderRadius.circular(12),
                  child: Icon(Icons.currency_exchange_rounded, size: 16, color: AppTheme.accentFor(context)),
                ),
              ),
            ],
          ),
          SizedBox(height: 8),
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: _scrollKeypadIntoView,
            // Long amounts (11–12 digits) and large text scales
            // shrink to the available width instead of overflowing.
            child: FittedBox(
              key: const ValueKey('amount-display'),
              fit: BoxFit.scaleDown,
              child: Row(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.baseline,
                textBaseline: TextBaseline.alphabetic,
                children: [
                  Text(
                    _selectedCurrency.symbol,
                    maxLines: 1,
                    style: TextStyle(fontSize: 24, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                  ),
                  SizedBox(width: 4),
                  Text(
                    _displayAmount,
                    maxLines: 1,
                    softWrap: false,
                    style: AppTheme.money(
                      42,
                      weight: FontWeight.w800,
                      color: _amountText.isEmpty ? scheme.onSurfaceVariant : typeInk,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );

  /// Category, date / note / repeat, error and the keypad.
  List<Widget> _buildEntryDetails(
    AppLocalizations localizations,
    ColorScheme scheme,
  ) {
    // Also of the one that is being corrected.
    final corrected = _before == null ? null : _inForm;
    final beside = [..._added, if (corrected != null) corrected];
    final notUsed = _entryInFamilyBook() && _added.isNotEmpty ? ownAccountPicked(_accountsOrNull(), beside) : null;
    return [
              if (notUsed != null)
                Padding(padding: const EdgeInsets.only(bottom: 10), child: WalletOnlyNote(account: notUsed)),
              if (_formIsUsed && _inForm != null && isMarked(_inForm!)) const SentBeforeNote(),
              // Category picker
              InkWell(
                key: _categoryKey,
                onTap: () => _openCategorySheet(),
                borderRadius: BorderRadius.circular(16),
                child: Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: Theme.of(context).cardTheme.color,
                    borderRadius: BorderRadius.circular(16),
                    boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
                  ),
                  child: Row(
                    children: [
                      Container(
                        width: 40,
                        height: 40,
                        decoration: BoxDecoration(color: scheme.secondaryContainer, shape: BoxShape.circle),
                        child: Icon(_chosenIcon(), color: scheme.onSecondaryContainer),
                      ),
                      SizedBox(width: 14),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              _selectedSubCategory != null
                                  ? categoryLabel(context, _selectedSubCategory!, _chosenNamesMy().$2)
                                  : (_selectedMainCategory != null
                                      ? localizations.selectSubCategoryHint
                                      : localizations.chooseCategoryFallback),
                              style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            SizedBox(height: 2),
                            Text(
                              _selectedMainCategory != null
                                  ? categoryLabel(context, _selectedMainCategory!, _chosenNamesMy().$1)
                                  : localizations.categoryAndSubCategoryFallback,
                              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ],
                        ),
                      ),
                      Icon(Icons.unfold_more_rounded, color: scheme.onSurfaceVariant),
                    ],
                  ),
                ),
              ),
              if (_categories.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: SizedBox(
                    height: 36,
                    child: ListView(
                      scrollDirection: Axis.horizontal,
                      children: [
                        if (_canSplit())
                          Padding(
                            padding: const EdgeInsets.only(right: 8),
                            child: ActionChip(
                              key: AddTransactionScreen.splitKey,
                              avatar: Icon(Icons.call_split_rounded, size: 16, color: AppTheme.accentFor(context)),
                              label: Text(localizations.split),
                              tooltip: localizations.splitHint,
                              labelStyle: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.accentFor(context)),
                              backgroundColor: Theme.of(context).cardTheme.color,
                              side: BorderSide(color: AppTheme.accentFor(context)),
                              onPressed: _goSplit,
                            ),
                          ),
                        ..._quickPickSubCategories().map((pick) {
                          return Padding(
                            padding: const EdgeInsets.only(right: 8),
                            child: ActionChip(
                              avatar: Icon(Icons.label_rounded, size: 16, color: AppTheme.accentFor(context)),
                              label: Text(categoryLabel(context, pick.$2, pick.$4)),
                              labelStyle: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface),
                              backgroundColor: Theme.of(context).cardTheme.color,
                              side: BorderSide(color: scheme.outline),
                              onPressed: !_categoriesFit
                                  ? null
                                  : () => setState(() {
                                        _selectedMainCategory = pick.$1;
                                        _selectedSubCategory = pick.$2;
                                        _selectedCategoryId = pick.$3;
                                      }),
                            ),
                          );
                        }),
                      ],
                    ),
                  ),
                ),

              SizedBox(height: 18),

              // Date / note / repeat card
              Container(
                decoration: BoxDecoration(
                  color: Theme.of(context).cardTheme.color,
                  borderRadius: BorderRadius.circular(16),
                  boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
                ),
                clipBehavior: Clip.antiAlias,
                child: Column(
                  children: [
                    InkWell(
                      onTap: () => _selectDate(context),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(
                          children: [
                            Icon(Icons.event_rounded, color: scheme.onSurface),
                            SizedBox(width: 14),
                            Expanded(
                              child: Text(
                                _dateRowLabel(),
                                style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            Icon(Icons.expand_more_rounded, color: scheme.onSurfaceVariant),
                          ],
                        ),
                      ),
                    ),
                    Divider(height: 1, indent: 52),
                    InkWell(
                      onTap: _editNote,
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(
                          children: [
                            Icon(Icons.notes_rounded, color: scheme.onSurface),
                            SizedBox(width: 14),
                            Expanded(
                              child: Text(
                                _descriptionController.text.isEmpty
                                    ? localizations.descriptionHint
                                    : _descriptionController.text,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontSize: 15,
                                  fontWeight: FontWeight.w500,
                                  color: _descriptionController.text.isEmpty ? scheme.onSurfaceVariant : scheme.onSurface,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    if (_familyOrNull() != null && _targetBook() == BookMode.family) ...[
                      Divider(height: 1, indent: 52),
                      ForWhomRow(
                        selected: _forWhom,
                        onChanged: (picked) => setState(() => _forWhom = picked),
                      ),
                    ],
                    // A draft is one entry, saved by its review screen: no
                    // repeat. Nor for several at once.
                    if (!_isDraft && _added.isEmpty) ...[
                      Divider(height: 1, indent: 52),
                      InkWell(
                        onTap: _openRepeatSheet,
                        child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Row(
                            children: [
                              Icon(Icons.autorenew_rounded, color: scheme.onSurface),
                              SizedBox(width: 14),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(localizations.repeatLabel, style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                                    SizedBox(height: 2),
                                    Text(
                                      _recurrence?.enabled == true
                                          ? repeatScheduleText(_recurrence!.config!, localizations)
                                          : localizations.offLabel,
                                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ],
                                ),
                              ),
                              Semantics(
                                label: localizations.repeatLabel,
                                child: Switch(
                                  value: _recurrence?.enabled ?? false,
                                  onChanged: (value) {
                                    if (value) {
                                      _openRepeatSheet();
                                    } else {
                                      setState(() => _recurrence = null);
                                    }
                                  },
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),

              if (_saveError != null)
                Container(
                  margin: const EdgeInsets.only(top: 16),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: scheme.errorContainer,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Row(
                    children: [
                      Icon(Icons.error_outline_rounded, color: scheme.error),
                      SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _saveError!,
                          style: TextStyle(color: scheme.onErrorContainer),
                        ),
                      ),
                    ],
                  ),
                ),

              SizedBox(height: 18),

              // Keypad (explicit rows so the first row can be revealed on
              // its own).
              Column(
                key: _keypadAnchorKey,
                children: [
                  for (final (i, row) in const [
                    ['1', '2', '3'],
                    ['4', '5', '6'],
                    ['7', '8', '9'],
                    ['.', '0', '⌫'],
                  ].indexed) ...[
                    if (i > 0) const SizedBox(height: 8),
                    // Keys share the width the Row actually gets (inside the
                    // SafeArea + padding), not the screen width — landscape,
                    // notches and side nav bars would otherwise overflow.
                    Row(
                      key: i == 0 ? _keypadFirstRowKey : null,
                      children: [
                        for (final (j, label) in row.indexed) ...[
                          if (j > 0) const SizedBox(width: 8),
                          Expanded(child: _keypadKey(label)),
                        ],
                      ],
                    ),
                  ],
                ],
              ),
              if (_added.isNotEmpty) ...[
                const SizedBox(height: 12),
                TextButton.icon(
                  key: AddTransactionScreen.clearKey,
                  onPressed: _formIsUsed ? _clearEntry : null,
                  icon: const Icon(Icons.backspace_outlined),
                  label: Text(localizations.clearEntry, textAlign: TextAlign.center),
                ),
              ],
    ];
  }

  Widget _appBarTonalIcon({
    required IconData icon,
    required String tooltip,
    required VoidCallback onTap,
    String? pausedKey,
  }) {
    final scheme = Theme.of(context).colorScheme;
    final button = Tooltip(
      message: tooltip,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(20),
        child: Container(
          width: 40,
          height: 40,
          decoration: BoxDecoration(color: scheme.secondaryContainer, shape: BoxShape.circle),
          child: Icon(icon, size: 22, color: scheme.onSecondaryContainer),
        ),
      ),
    );
    // Paused by the owner: greyed, still tappable (the tap shows the message).
    return pausedKey == null ? button : PausedLook(featureKey: pausedKey, child: button);
  }

  /// One keypad key; its width comes from the parent Row (Expanded).
  Widget _keypadKey(String label) {
    return InkWell(
      key: ValueKey('keypad-$label'),
      onTap: () => _pressKey(label),
      borderRadius: BorderRadius.circular(16),
      child: Container(
        height: 52,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(16),
          boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 2)],
        ),
        child: label == '⌫'
            ? Icon(Icons.backspace_rounded, size: 20, semanticLabel: AppLocalizations.of(context).deleteLastDigit)
            : FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(label, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w600)),
              ),
      ),
    );
  }

  Future<void> _showCurrencyConversionDialog() async {
    final amount = _parsedAmount();
    if (amount == null) {
      _showError(AppLocalizations.of(context).pleaseEnterValidAmount);
      return;
    }
    final chosen = await showConvertCurrencyDialog(context,
        from: _selectedCurrency, amount: amount, own: _ownCurrency);
    if (chosen == null || !mounted) return;

    final converted = amount * chosen.rate;
    setState(() {
      _selectedCurrency = chosen.currency;
      _accountId = null;
      _amountText = _formatAmountForField(converted, chosen.currency);
    });

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text('${AppLocalizations.of(context).currencyConvertedMessage} ${formatMoney(converted, chosen.currency)}'),
      ),
    );
  }

  // Function to handle adding the transaction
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
    final problem = usesForm ? _formProblem() : null;
    if (problem != null) {
      _showProblem(problem);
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
      onError: (message) {
        setState(() => _saveError = message);
        // Save is in the top bar, and the inline error box sits at the bottom
        // of the form, often scrolled out of view: say it where the user is
        // looking too (as Edit transaction does).
        _showError(message);
      },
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
