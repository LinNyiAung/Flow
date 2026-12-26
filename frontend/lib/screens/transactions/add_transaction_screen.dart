import 'package:frontend/services/currency_directory.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/widgets/recurrence_settings.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/utils/repeat_text.dart';
import 'package:provider/provider.dart';
import 'package:intl/intl.dart'; // Import for date formatting
import '../../models/transaction.dart';
import '../../models/voice_image_models.dart';
import '../../services/api_service.dart';
import '../../providers/transaction_provider.dart';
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

/// Minimum body height for pinning the type toggle + amount above the
/// scrolling area: header + full keypad + breathing room (≈460 dp at text
/// scale 1.0; larger text needs more room, else everything scrolls).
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
  const AddTransactionScreen({super.key, this.categoriesLoader, this.draft, this.draftBook});

  /// The "Adding to: Personal / (family name)" chip (members of a family only).
  static const Key bookChipKey = ValueKey('add-book-chip');

  /// Loads the category list for a type; [ApiService.getCategories] unless
  /// given (tests pass a fixed list).
  final Future<List<Category>> Function(TransactionType type)? categoriesLoader;

  /// Draft mode: an entry Ko Toe Pwar read (a voice list item or a receipt),
  /// to correct before its review screen saves it. Every field starts from
  /// it; Save checks as usual, then pops the corrected
  /// [ExtractedTransactionData] (nothing is created here). Close pops null.
  /// No repeat, no voice / scan, and the book chip doesn't switch the book.
  final ExtractedTransactionData? draft;

  /// Draft mode: the book the review screen was opened for; null: the app's
  /// current book.
  final BookMode? draftBook;

  @override
  _AddTransactionScreenState createState() => _AddTransactionScreenState();
}

class _AddTransactionScreenState extends State<AddTransactionScreen> with SaveGuard {
  final _descriptionController = TextEditingController();

  TransactionType _selectedType = TransactionType.outflow; // Default to outflow (expense)
  String? _selectedMainCategory;
  String? _selectedSubCategory;

  /// The chosen sub category's id; null until chosen, or from an older server
  /// that sends no ids (then the names go alone).
  String? _selectedCategoryId;
  List<Category> _categories = []; // List to hold fetched categories
  bool _isLoadingCategories = false;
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

  Currency _selectedCurrency = CurrencyDirectory.startingCurrency(Currency.usd);

  /// The account the person picked (an account id or `family_wallet`); null
  /// is the default for the currency and book, re-picked whenever either
  /// changes.
  String? _accountId;

  String _amountText = '';

  final GlobalKey _keypadAnchorKey = GlobalKey();
  final GlobalKey _keypadFirstRowKey = GlobalKey();

  /// Whether the type toggle + amount are pinned above the scroll area
  /// (decided per layout from the available height).
  bool _headerPinned = false;
  bool _initialCategoriesLoaded = false;

  bool get _isDraft => widget.draft != null;

  /// Whether closing the form would lose something: an amount, a category or a
  /// note; for a draft, anything that differs from what was read.
  bool get _hasChanges {
    final note = _descriptionController.text.trim();
    final draft = widget.draft;
    if (draft == null) return _amountText.isNotEmpty || _selectedMainCategory != null || note.isNotEmpty;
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
      _flippedBook = widget.draftBook;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      // A draft keeps the currency it was read in.
      if (!_isDraft) {
        setState(() {
          _selectedCurrency = CurrencyDirectory.startingCurrency(bookCurrency(context, listen: false));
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

  // Load categories from the API based on the selected transaction type
  Future<void> _loadCategories() async {
    setState(() {
      _isLoadingCategories = true; // Show loading indicator
    });

    try {
      final categories = await (widget.categoriesLoader ?? ApiService.getCategories)(_selectedType);
      if (!mounted) return;
      // A draft keeps its own category on the first load (type unchanged).
      final keepDraftCategory = !_initialCategoriesLoaded && widget.draft?.type == _selectedType;
      setState(() {
        _categories = categories;
        // Reset selected categories when type changes or categories load to ensure validity
        if (!keepDraftCategory) {
          _selectedMainCategory = null;
          _selectedSubCategory = null;
          _selectedCategoryId = null;
        }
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
      if (!mounted) return;
      setState(() {
        _isLoadingCategories = false;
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


  /// Whether [choice] under the main named [main] is the chosen category: by
  /// id, or by the names when either side has no id.
  bool _isChosen(String? main, (String, String?) choice) {
    if (choice.$2 != null && _selectedCategoryId != null) return choice.$2 == _selectedCategoryId;
    return main == _selectedMainCategory && choice.$1 == _selectedSubCategory;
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
        _selectedDate = picked;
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
    if (result == true) closeForm(true);
  }

  Future<void> _goScan() async {
    if (isSaving || showIfPaused(context, 'receipts')) return;
    final book = _targetBook(listen: false);
    final result = await Navigator.push(context, MaterialPageRoute(builder: (_) => ImageInputScreen(book: book)));
    if (result == true) closeForm(true);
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

  /// On open: on small phones the keypad starts below the fold. Reveal just
  /// its first row so the amount (and, when pinned, the type toggle) stays
  /// in view — never scroll the whole keypad up past the amount.
  void _revealFirstKeypadRow() => _revealAtBottom(_keypadFirstRowKey);

  /// Amount tapped: with the header pinned the amount can't scroll away, so
  /// reveal the whole keypad; otherwise only its first row.
  void _scrollKeypadIntoView() =>
      _revealAtBottom(_headerPinned ? _keypadAnchorKey : _keypadFirstRowKey);

  Future<void> _editNote() async {
    final localizations = AppLocalizations.of(context);
    final controller = TextEditingController(text: _descriptionController.text);
    final result = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(localizations.descriptionLabel),
        content: TextField(
          controller: controller,
          maxLines: 3,
          autofocus: true,
          decoration: InputDecoration(hintText: localizations.descriptionHint),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext), child: Text(localizations.dialogCancel)),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, controller.text), child: Text(localizations.save)),
        ],
      ),
    );
    if (result != null) {
      setState(() {
        _descriptionController.text = result.trim();
      });
    }
  }

  void _openCategorySheet({String? initialMain}) {
    final localizations = AppLocalizations.of(context);
    String? viewingMain = initialMain;
    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        return StatefulBuilder(
          builder: (context, setSheetState) {
            final scheme = Theme.of(context).colorScheme;
            final currentMainData =
                viewingMain == null ? null : _categories.firstWhereOrNull((c) => c.mainCategory == viewingMain);
            return SizedBox(
              height: MediaQuery.of(context).size.height * 0.7,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (viewingMain == null) ...[
                    Text(localizations.pickCategoryTitle, style: Theme.of(context).textTheme.titleLarge),
                    SizedBox(height: 4),
                    Text(
                      localizations.thenChooseSubCategoryHint,
                      style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
                    ),
                  ] else ...[
                    Row(
                      children: [
                        InkWell(
                          onTap: () => setSheetState(() => viewingMain = null),
                          borderRadius: BorderRadius.circular(18),
                          child: Container(
                            width: 36,
                            height: 36,
                            decoration: BoxDecoration(color: AppTheme.trackFor(context), shape: BoxShape.circle),
                            child: Icon(Icons.arrow_back_rounded, size: 20),
                          ),
                        ),
                        SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                categoryLabel(context, viewingMain!, currentMainData?.nameMy),
                                style: Theme.of(context).textTheme.titleMedium,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                              Text(
                                localizations.chooseSubCategoryTitle,
                                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ],
                  SizedBox(height: 14),
                  Expanded(
                    child: Container(
                      decoration: BoxDecoration(
                        color: Theme.of(context).cardTheme.color,
                        borderRadius: BorderRadius.circular(16),
                      ),
                      clipBehavior: Clip.antiAlias,
                      child: viewingMain == null
                          ? (_categories.isEmpty
                              ? Center(
                                  child: _isLoadingCategories
                                      ? CircularProgressIndicator()
                                      : Text(localizations.noCategoriesLabel, style: TextStyle(color: scheme.onSurfaceVariant)),
                                )
                              : ListView.separated(
                                  itemCount: _categories.length,
                                  separatorBuilder: (_, __) => Divider(height: 1, indent: 66),
                                  itemBuilder: (context, index) {
                                    final cat = _categories[index];
                                    return ListTile(
                                      leading: Container(
                                        width: 36,
                                        height: 36,
                                        decoration: BoxDecoration(
                                          color: scheme.secondaryContainer,
                                          shape: BoxShape.circle,
                                        ),
                                        child: Icon(iconForCategory(cat.icon, cat.mainCategory), size: 20, color: scheme.primary),
                                      ),
                                      title: Text(
                                        categoryLabel(context, cat.mainCategory, cat.nameMy),
                                        style: TextStyle(fontWeight: FontWeight.w600),
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                      ),
                                      subtitle: Text(
                                        '${cat.subCategories.length} ${localizations.subCategoriesCountLabel}',
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                      ),
                                      trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                                      onTap: () => setSheetState(() => viewingMain = cat.mainCategory),
                                    );
                                  },
                                ))
                          : ListView.separated(
                              itemCount: currentMainData == null ? 0 : currentMainData.subChoices.length,
                              separatorBuilder: (_, __) => Divider(height: 1, indent: 16),
                              itemBuilder: (context, index) {
                                final choice = currentMainData!.subChoices[index];
                                final sub = choice.$1;
                                final isSelected = _isChosen(viewingMain, choice);
                                return ListTile(
                                  title: Text(
                                    categoryLabel(
                                        context, sub, currentMainData.subs.firstWhereOrNull((s) => s.name == sub)?.nameMy),
                                    style: TextStyle(fontWeight: FontWeight.w600),
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                  trailing: isSelected ? Icon(Icons.check_circle_rounded, color: scheme.primary) : null,
                                  onTap: () {
                                    setState(() {
                                      _selectedMainCategory = viewingMain;
                                      _selectedSubCategory = sub;
                                      _selectedCategoryId = choice.$2;
                                    });
                                    Navigator.pop(sheetContext);
                                  },
                                );
                              },
                            ),
                    ),
                  ),
                ],
              ),
            );
          },
        );
      },
    );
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
    final typeInk = isInflow ? scheme.primary : scheme.error;

    return FormGuard(
      saving: isSaving,
      hasChanges: _hasChanges,
      child: Scaffold(
      appBar: AppBar(
        leading: IconButton(icon: Icon(Icons.close_rounded), onPressed: () => Navigator.maybePop(context)),
        titleSpacing: 0,
        // Same top-bar title as the other screens (one line, or two smaller
        // lines), so it never runs under the mic; dropped when the actions
        // leave no room for a legible title. X and Save always stay.
        title: LayoutBuilder(
          builder: (context, constraints) {
            if (constraints.maxWidth < AppBarTitle.minWidth) return const SizedBox.shrink();
            return AppBarTitle(
              _isDraft ? localizations.editTransactionTitle : localizations.addTransactionTitle,
              style: const TextStyle(fontSize: 18),
            );
          },
        ),
        actions: [
          // A draft already is Ko Toe Pwar's read: no second one from here.
          if (!_isDraft) ...[
            _appBarTonalIcon(icon: Icons.mic_rounded, tooltip: localizations.speakItTooltip, onTap: _goVoice, pausedKey: 'voice'),
            const SizedBox(width: 6),
            _appBarTonalIcon(icon: Icons.document_scanner_rounded, tooltip: localizations.scanReceipt, onTap: _goScan, pausedKey: 'receipts'),
          ],
          AppBarSaveButton(label: localizations.save, saving: showsSpinner, onPressed: _addTransaction),
        ],
      ),
      // No inline text fields here (note / conversion use dialogs, which
      // handle the keyboard themselves); not resizing keeps the pinned/
      // scrolling layout below stable while a dialog's keyboard is open.
      resizeToAvoidBottomInset: false,
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, constraints) {
            final header = _buildEntryHeader(localizations, scheme, typeInk);
            final details = _buildEntryDetails(localizations, scheme);
            // Pin type toggle + currency + amount above the scroll area when
            // there's room for them plus the keypad (e.g. 360×640 phones:
            // ~512 dp body, ~190 dp header, 232 dp keypad), so the amount
            // stays visible while typing on any keypad row. The header grows
            // with the text scale, so the threshold does too (otherwise the
            // scroll area could end up smaller than the keypad).
            _headerPinned = constraints.maxHeight >=
                pinnedHeaderMinHeight(MediaQuery.textScalerOf(context),
                    withBookChip: _familyOrNull() != null, withAccountField: _showsAccountField());
            if (_headerPinned) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: header),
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
            // Very short viewports (landscape, huge text): scroll everything.
            return SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [...header, ...details],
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
  /// review screen's).
  Widget _bookChip(AppLocalizations localizations, ColorScheme scheme, FamilyProvider family) {
    final target = _targetBook();
    final toFamily = target == BookMode.family;
    final name = toFamily ? (family.family?.name.trim() ?? '') : localizations.bookPersonal;
    return Center(
      child: Semantics(
        button: !_isDraft,
        child: InkWell(
          key: AddTransactionScreen.bookChipKey,
          onTap: _isDraft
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
                if (!_isDraft) ...[
                  const SizedBox(width: 6),
                  Icon(Icons.swap_horiz_rounded, size: 16, color: scheme.primary),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// Book chip (members of a family), type toggle, currency chips and the
  /// amount display.
  List<Widget> _buildEntryHeader(AppLocalizations localizations, ColorScheme scheme, Color typeInk) {
    final family = _familyOrNull();
    return [
              if (family != null) ...[
                _bookChip(localizations, scheme, family),
                const SizedBox(height: 10),
              ],
              // Type segmented control
              Container(
                padding: const EdgeInsets.all(4),
                decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(12)),
                child: Row(
                  children: [
                    Expanded(child: _typeSegment(localizations.outflow, TransactionType.outflow)),
                    Expanded(child: _typeSegment(localizations.inflow, TransactionType.inflow)),
                  ],
                ),
              ),
              SizedBox(height: 12),

              // Currency chips
              CurrencyListBuilder(
                builder: (_) => Wrap(
                  alignment: WrapAlignment.center,
                  spacing: 8,
                  // A draft keeps the currency it was read in, even if switched off.
                  children: CurrencyDirectory.choices(own: widget.draft?.currency)
                      .map((currency) => _currencyPill(currency))
                      .toList(),
                ),
              ),
              if (_showsAccountField()) ...[
                const SizedBox(height: 10),
                AccountPickerField(
                  currency: _selectedCurrency,
                  isFamilyBook: _entryInFamilyBook(),
                  selectedId: _accountId,
                  isIncome: _selectedType == TransactionType.inflow,
                  onChanged: (id) => setState(() => _accountId = id),
                  label: _selectedType == TransactionType.inflow
                      ? localizations.accountReceivedInto
                      : localizations.accountPaidFrom,
                ),
              ],

              // Amount display
              Padding(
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
                        InkWell(
                          onTap: () {
                            if (_amountText.isEmpty) {
                              _showError(localizations.enterAmountBeforeConverting);
                              return;
                            }
                            _showCurrencyConversionDialog();
                          },
                          borderRadius: BorderRadius.circular(12),
                          child: Icon(Icons.currency_exchange_rounded, size: 16, color: scheme.primary),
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
              ),
    ];
  }

  /// Category, date / note / repeat, error and the keypad.
  List<Widget> _buildEntryDetails(
    AppLocalizations localizations,
    ColorScheme scheme,
  ) {
    return [
              // Category picker
              InkWell(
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
                      children: _quickPickSubCategories().map((pick) {
                        return Padding(
                          padding: const EdgeInsets.only(right: 8),
                          child: ActionChip(
                            avatar: Icon(Icons.label_rounded, size: 16, color: scheme.primary),
                            label: Text(categoryLabel(context, pick.$2, pick.$4)),
                            labelStyle: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface),
                            backgroundColor: Theme.of(context).cardTheme.color,
                            side: BorderSide(color: scheme.outline),
                            onPressed: () => setState(() {
                              _selectedMainCategory = pick.$1;
                              _selectedSubCategory = pick.$2;
                              _selectedCategoryId = pick.$3;
                            }),
                          ),
                        );
                      }).toList(),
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
                    // A draft is one entry, saved by its review screen: no repeat.
                    if (!_isDraft) ...[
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
                              Switch(
                                value: _recurrence?.enabled ?? false,
                                onChanged: (value) {
                                  if (value) {
                                    _openRepeatSheet();
                                  } else {
                                    setState(() => _recurrence = null);
                                  }
                                },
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
    ];
  }

  Widget _currencyPill(Currency currency) {
    final selected = _selectedCurrency == currency;
    final scheme = Theme.of(context).colorScheme;
    return InkWell(
      onTap: () => setState(() {
        if (currency != _selectedCurrency) _accountId = null; // re-pick the default
        _selectedCurrency = currency;
        _amountText = _trimAmountTo(_amountText, currency);
      }),
      borderRadius: BorderRadius.circular(8),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
        decoration: BoxDecoration(
          color: selected ? scheme.primaryContainer : Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(8),
          border: selected ? null : Border.all(color: scheme.outline),
        ),
        child: Text(
          '${currency.symbol} ${currency.displayCode}',
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w600,
            color: selected ? scheme.onPrimaryContainer : scheme.onSurface,
          ),
        ),
      ),
    );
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

  Widget _typeSegment(String label, TransactionType type) {
    final selected = _selectedType == type;
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: () {
        if (_selectedType != type) {
          setState(() {
            _selectedType = type;
            _selectedMainCategory = null;
            _selectedSubCategory = null;
            _selectedCategoryId = null;
          });
          _loadCategories();
        }
      },
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 10),
        decoration: BoxDecoration(
          color: selected ? Theme.of(context).cardTheme.color : Colors.transparent,
          borderRadius: BorderRadius.circular(9),
          boxShadow: selected ? [BoxShadow(color: const Color(0x14101815), blurRadius: 2)] : null,
        ),
        child: Text(
          label,
          textAlign: TextAlign.center,
          style: TextStyle(
            fontSize: 14,
            fontWeight: FontWeight.w600,
            color: selected ? scheme.onSurface : scheme.onSurfaceVariant,
          ),
        ),
      ),
    );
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
            ? Icon(Icons.backspace_rounded, size: 20)
            : FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(label, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w600)),
              ),
      ),
    );
  }

  void _showCurrencyConversionDialog() {
    final localizations = AppLocalizations.of(context);
    final TextEditingController rateController = TextEditingController();
    Currency? targetCurrency;

    showDialog(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            final scheme = Theme.of(context).colorScheme;
            return AlertDialog(
              title: Text(localizations.convertCurrency),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(8)),
                      child: Row(
                        children: [
                          Text(localizations.current, style: TextStyle(color: scheme.onSurfaceVariant)),
                          Expanded(
                            child: Text(
                              '${_selectedCurrency.symbol} ${_selectedCurrency.labelFor(Localizations.localeOf(context).languageCode)}',
                              textAlign: TextAlign.end,
                              style: TextStyle(fontWeight: FontWeight.bold),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ),
                    ),
                    SizedBox(height: 16),
                    Text(localizations.convertTo, style: TextStyle(fontWeight: FontWeight.w600)),
                    SizedBox(height: 8),
                    DropdownButtonFormField<Currency>(
                      isExpanded: true,
                      hint: Text(localizations.selectTargetCurrency),
                      value: targetCurrency,
                      items: CurrencyDirectory.choices(own: widget.draft?.currency).where((c) => c != _selectedCurrency).map((currency) {
                        return DropdownMenuItem(
                            value: currency,
                            child: Text(
                                '${currency.symbol} - ${currency.labelFor(Localizations.localeOf(context).languageCode)}'));
                      }).toList(),
                      onChanged: (value) => setDialogState(() => targetCurrency = value),
                    ),
                    SizedBox(height: 16),
                    Text(localizations.exchangeRate, style: TextStyle(fontWeight: FontWeight.w600)),
                    SizedBox(height: 8),
                    TextField(
                      controller: rateController,
                      keyboardType: TextInputType.numberWithOptions(decimal: true),
                      decoration: InputDecoration(
                        hintText: localizations.egExchangeRateHint,
                        prefixText: '1 ${_selectedCurrency.symbol} = ',
                        suffixText: targetCurrency?.symbol ?? '',
                      ),
                      onChanged: (_) => setDialogState(() {}),
                    ),
                    SizedBox(height: 12),
                    if (targetCurrency != null && rateController.text.isNotEmpty && _amountText.isNotEmpty)
                      Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(color: scheme.primaryContainer, borderRadius: BorderRadius.circular(8)),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(localizations.preview, style: TextStyle(fontWeight: FontWeight.w600, color: AppTheme.jadeLabelFor(context))),
                            SizedBox(height: 4),
                            Text(
                              '${formatMoney(_parsedAmount() ?? 0, _selectedCurrency)} → ${formatMoney((_parsedAmount() ?? 0) * (double.tryParse(rateController.text) ?? 1), targetCurrency!)}',
                              style: TextStyle(fontWeight: FontWeight.bold),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              actions: [
                TextButton(onPressed: () => Navigator.pop(dialogContext), child: Text(localizations.dialogCancel)),
                FilledButton(
                  onPressed: () {
                    if (targetCurrency == null || rateController.text.isEmpty) {
                      _showError(localizations.pleaseFillAllFields);
                      return;
                    }
                    if (_amountText.isEmpty) {
                      _showError(localizations.pleaseEnterAmountFirst);
                      return;
                    }
                    final rate = double.tryParse(rateController.text);
                    if (rate == null || rate <= 0) {
                      _showError(localizations.pleaseEnterValidExchangeRate);
                      return;
                    }
                    Navigator.pop(dialogContext);
                    _applyConversion(targetCurrency!, rate);
                  },
                  child: Text(localizations.convert),
                ),
              ],
            );
          },
        );
      },
    );
  }

  void _applyConversion(Currency targetCurrency, double exchangeRate) {
    final currentAmount = _parsedAmount();
    final localizations = AppLocalizations.of(context);
    if (currentAmount == null) {
      _showError(localizations.pleaseEnterValidAmount);
      return;
    }

    final convertedAmount = currentAmount * exchangeRate;

    setState(() {
      _selectedCurrency = targetCurrency;
      _accountId = null;
      _amountText = _formatAmountForField(convertedAmount, targetCurrency);
    });

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('${localizations.currencyConvertedMessage} ${formatMoney(convertedAmount, targetCurrency)}')),
    );
  }

  // Function to handle adding the transaction
  void _addTransaction() => guardSave(_checkAndSave);

  Future<void> _checkAndSave() async {
    final localizations = AppLocalizations.of(context);

    if (_amountText.isEmpty) {
      _showError(localizations.validationAmountRequired);
      return;
    }
    final amount = _parsedAmount();
    if (amount == null) {
      _showError(localizations.validationAmountInvalid);
      return;
    }
    if (amount <= 0) {
      _showError(localizations.validationAmountPositive);
      return;
    }
    if (_selectedMainCategory == null) {
      _showError(localizations.validationMainCategoryRequired);
      return;
    }
    if (_selectedSubCategory == null) {
      _showError(localizations.validationSubCategoryRequired);
      return;
    }

    final family = _familyOrNull(listen: false);
    final current = _currentBook(listen: false);
    final target = _targetBook(listen: false);
    final toFamily = target == BookMode.family;
    // A read-only family takes no new entries (the server would refuse).
    if (toFamily && (family?.readOnly ?? false)) {
      _showError(localizations.familyReadOnlyBanner);
      return;
    }

    final description = _descriptionController.text.trim().isEmpty ? null : _descriptionController.text.trim();
    final draft = widget.draft;
    if (draft != null) {
      // Checked by a person now, so never left unticked as "unsure". The
      // review screen saves it, in the draft's book.
      closeForm(
        draft.copyWith(
          type: _selectedType,
          mainCategory: _selectedMainCategory,
          subCategory: _selectedSubCategory,
          categoryId: _selectedCategoryId,
          date: _selectedDate,
          description: description,
          amount: amount,
          currency: _selectedCurrency,
          confidence: 1.0,
          forWhom: toFamily && family != null ? _forWhom : null,
        ),
      );
      return;
    }

    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);

    // A personal entry in a currency with no account asks for one first.
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final account = await AccountPickerField.idForSave(
      context,
      currency: _selectedCurrency,
      isFamilyBook: toFamily && family != null,
      selectedId: _accountId,
      isIncome: _selectedType == TransactionType.inflow,
    );
    if (!account.proceed || !mounted) return;

    setState(() => _saveError = null);
    // The current book's providers are refreshed by the caller; the mode
    // never changes here, even when the entry went to the other book.
    final success = await transactionProvider.createTransaction(
      forWhom: toFamily && family != null ? _forWhom : null,
      bookOverride: target == current ? null : target,
      type: _selectedType,
      mainCategory: _selectedMainCategory!,
      subCategory: _selectedSubCategory!,
      categoryId: _selectedCategoryId,
      date: _selectedDate,
      description: description,
      amount: amount,
      currency: _selectedCurrency,
      context: context,
      recurrence: _recurrence,
      accountId: account.id,
    );
    if (!mounted) return;

    if (success) {
      // The balances moved (and the server remembers the account used).
      accounts?.load();
      closeForm(true);
    } else {
      setState(() => _saveError = transactionProvider.writeError);
      // Save is in the top bar, and the inline error box sits at the bottom
      // of the form, often scrolled out of view: say it where the user is
      // looking too (as Edit transaction does).
      _showError(_saveError ?? localizations.genericErrorOccurred);
    }
  }

  // Dispose of controllers to prevent memory leaks
  @override
  void dispose() {
    _descriptionController.dispose();
    super.dispose();
  }
}
