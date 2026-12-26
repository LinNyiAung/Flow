import 'package:frontend/services/currency_directory.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/transactions/move_detail_view.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/models/repeat.dart';
import 'package:frontend/screens/repeats/repeat_screen.dart';
import 'package:frontend/utils/repeat_text.dart';
import 'package:provider/provider.dart';
import 'package:intl/intl.dart'; // Import for date formatting
import '../../models/transaction.dart';
import '../../services/api_service.dart';
import '../../providers/transaction_provider.dart';

// Extension for safely finding an element in a list (useful for dropdowns)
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

class EditTransactionScreen extends StatefulWidget {
  /// The result when the server refused a save or delete with `entry_changed`
  /// (the entry was changed meanwhile): the screen closes and its caller
  /// reloads the list.
  static const String changedResult = 'entry_changed';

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
  late TextEditingController _descriptionController;

  late TransactionType _selectedType;
  String? _selectedMainCategory;
  String? _selectedSubCategory;

  /// The chosen sub category's id; null from an older server (names go alone).
  String? _selectedCategoryId;
  List<Category> _categories = []; // List to hold fetched categories
  bool _isLoadingCategories = false;
  late DateTime _selectedDate; // Will be initialized with the transaction's date

  late Currency _selectedCurrency;

  late String _amountText;

  bool _isDeleting = false;

  // This screen's own save error. TransactionProvider.isLoading / error are
  // shared with background fetches (e.g. Home refreshing), which must not
  // disable Save (see SaveGuard) or show their errors here.
  String? _saveError;

  // Bumped on every category load so a slow response for a previous
  // transaction type can't overwrite the list for the current one.
  int _categoryRequestId = 0;

  /// Family book: who it is for (member ids; empty is Whole family). Sent
  /// only when it differs from the entry's.
  late List<String> _forWhom;

  /// The account the form holds: an account id, `family_wallet`, or null for
  /// the default in the current currency (re-picked when the currency changes).
  String? _accountId;

  /// What the entry shows when the form opens (see [_openingAccountId]).
  String? _openingAccount;

  /// The repeat the entry is part of, once read (see [_loadRepeat]).
  Repeat? _repeat;

  @override
  void initState() {
    super.initState();
    _forWhom = widget.transaction.forWhom;
    if (widget.transaction.repeatId != null) _loadRepeat(quiet: true);
    _openingAccount = _openingAccountId();
    _accountId = _openingAccount;
    // A move opens read-only (MoveDetailView): no form, no categories.
    if (widget.transaction.isMove) {
      _amountText = '';
      _descriptionController = TextEditingController();
      _selectedType = widget.transaction.type;
      _selectedDate = widget.transaction.date;
      _selectedCurrency = widget.transaction.currency;
      return;
    }

    // Initialize form fields with the data from the passed transaction
    _amountText = _formatStoredAmount(widget.transaction.amount, widget.transaction.currency);
    _descriptionController = TextEditingController(text: widget.transaction.description ?? '');
    _selectedType = widget.transaction.type;
    _selectedMainCategory = widget.transaction.mainCategory;
    _selectedSubCategory = widget.transaction.subCategory;
    _selectedCategoryId = widget.transaction.categoryId;
    _selectedDate = widget.transaction.date; // Initialize with the transaction's date
    _selectedCurrency = widget.transaction.currency;

    _loadCategories(); // Load categories specific to the transaction's type
  }

  /// Whether the form differs from the entry as it was opened. The category is
  /// compared by id where both have one: a renamed category is still the same.
  bool get _hasChanges {
    final t = widget.transaction;
    final sameCategory = _selectedCategoryId != null && t.categoryId != null
        ? _selectedCategoryId == t.categoryId
        : _selectedMainCategory == t.mainCategory && _selectedSubCategory == t.subCategory;
    return _amountText != _formatStoredAmount(t.amount, t.currency) ||
        _selectedType != t.type ||
        !sameCategory ||
        _selectedCurrency != t.currency ||
        !DateUtils.isSameDay(_selectedDate, t.date) ||
        _descriptionController.text.trim() != (t.description?.trim() ?? '') ||
        _accountId != _openingAccount ||
        !sameMembers(_forWhom, t.forWhom);
  }

  // Load categories from the API based on the selected transaction type
  Future<void> _loadCategories() async {
    final requestId = ++_categoryRequestId;
    setState(() {
      _isLoadingCategories = true; // Show loading indicator
    });

    try {
      final categories = await ApiService.getCategories(_selectedType);
      if (!mounted || requestId != _categoryRequestId) return;

      // Validate and re-select categories if they exist in the new list
      String? validatedMainCategory;
      String? validatedSubCategory;
      String? validatedCategoryId;

      if (categories.isNotEmpty) {
        // By id when the entry and the list have ids (a renamed category is
        // still found, under its current name), else by the names.
        final selectedId = _selectedCategoryId;
        Category? matchingCategory;
        SubCategory? matchingSub;
        if (selectedId != null) {
          for (final cat in categories) {
            final sub = cat.subById(selectedId);
            if (sub != null) {
              matchingCategory = cat;
              matchingSub = sub;
              break;
            }
          }
        }
        if (matchingCategory == null && _selectedMainCategory != null) {
          matchingCategory = categories.firstWhereOrNull(
            (cat) => cat.mainCategory == _selectedMainCategory,
          );
          if (matchingCategory != null && _selectedSubCategory != null) {
            matchingSub = matchingCategory.subs.firstWhereOrNull((s) => s.name == _selectedSubCategory);
            if (matchingSub == null && matchingCategory.subCategories.contains(_selectedSubCategory)) {
              // An older server: names only.
              validatedMainCategory = matchingCategory.mainCategory;
              validatedSubCategory = _selectedSubCategory;
            }
          }
        }
        if (matchingCategory != null && validatedMainCategory == null) {
          validatedMainCategory = matchingCategory.mainCategory; // Keep the valid main category
          if (matchingSub != null) {
            validatedSubCategory = matchingSub.name;
            validatedCategoryId = matchingSub.id;
          }
        }
      }

      // The entry's own category is not in the visible list (hidden or removed
      // since): keep it as it is, so an edit that leaves the category alone
      // still saves. Picking another category replaces it.
      if (validatedSubCategory == null && _selectedSubCategory != null) {
        validatedMainCategory = _selectedMainCategory;
        validatedSubCategory = _selectedSubCategory;
        validatedCategoryId = _selectedCategoryId;
      }

      setState(() {
        _categories = categories;
        _selectedMainCategory = validatedMainCategory; // Update with validated category
        _selectedSubCategory = validatedSubCategory; // Update with validated sub-category
        _selectedCategoryId = validatedCategoryId;
        _isLoadingCategories = false;
      });
    } catch (e) {
      if (!mounted || requestId != _categoryRequestId) return;
      setState(() {
        _isLoadingCategories = false;
        print("Error loading categories: $e"); // Log error for debugging
      });
    }
  }


  /// The icon of the chosen main (its icon key, found by the chosen sub's id,
  /// else by the English name; a hidden main keeps the guess from its name).
  IconData _chosenIcon() {
    final name = _selectedMainCategory;
    if (name == null) return Icons.category_rounded;
    for (final cat in _categories) {
      if (cat.subById(_selectedCategoryId) != null) return iconForCategory(cat.icon, name);
    }
    return iconForCategory(_categories.firstWhereOrNull((c) => c.mainCategory == name)?.icon, name);
  }

  /// The Myanmar names of the chosen main and sub, for display only: found by
  /// the chosen sub's id, else by the English names; an entry's own category
  /// that is no longer in the list (hidden) keeps the names the entry carries.
  (String?, String?) _chosenNamesMy() {
    for (final cat in _categories) {
      final byId = cat.subById(_selectedCategoryId);
      if (byId != null) return (cat.nameMy, byId.nameMy);
    }
    final t = widget.transaction;
    // The entry's own category, no longer in the list (hidden), even under a main that is still listed.
    if (_selectedCategoryId != null && _selectedCategoryId == t.categoryId) {
      return (t.mainCategoryMy, t.subCategoryMy);
    }
    for (final cat in _categories) {
      if (cat.mainCategory != _selectedMainCategory) continue;
      final sub = cat.subs.firstWhereOrNull((s) => s.name == _selectedSubCategory);
      return (cat.nameMy, sub?.nameMy);
    }
    if (_selectedMainCategory == t.mainCategory && _selectedSubCategory == t.subCategory) {
      return (t.mainCategoryMy, t.subCategoryMy);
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
    // An existing (e.g. scheduled) transaction can be dated beyond the usual
    // one-year window: extend it so the current date stays selectable.
    final bounds = DatePickerBounds.clamped(
      initialDate: _selectedDate, // Pre-fill with the current selected date
      firstDate: DateTime(2000), // Set the earliest possible date
      lastDate: laterDate(DateTime.now().add(Duration(days: 365)), _selectedDate),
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
    // The picker returns midnight; keep the transaction's original time of day.
    if (picked != null && mounted) {
      setState(() {
        _selectedDate = DateTime(
          picked.year,
          picked.month,
          picked.day,
          _selectedDate.hour,
          _selectedDate.minute,
          _selectedDate.second,
        );
      });
    }
  }

  void _showError(String message) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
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

  String _formatStoredAmount(double amount, Currency currency) => formatStoredAmount(amount, currency);

  String _dateRowLabel() {
    return AppDates.full(context, _selectedDate);
  }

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
                                    categoryLabel(context, sub,
                                        currentMainData.subs.firstWhereOrNull((s) => s.name == sub)?.nameMy),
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

  /// The repeat this entry belongs to, once it is read: its schedule goes on
  /// the "Part of a repeat" row. A failed read leaves the row with just the
  /// label (tapping it tries again, and says why it failed; [quiet] does not).
  Future<Repeat?> _loadRepeat({bool quiet = false}) async {
    final repeatId = widget.transaction.repeatId;
    if (repeatId == null) return null;
    try {
      final repeat = await ApiService.getRepeat(repeatId, bookOverride: widget.book);
      if (mounted) setState(() => _repeat = repeat);
      return repeat;
    } catch (e) {
      if (mounted && !quiet) _showError(e.toString().replaceAll('Exception: ', ''));
      return null;
    }
  }

  /// Opens the repeat this entry belongs to.
  Future<void> _openRepeat() async {
    final repeat = _repeat ?? await _loadRepeat();
    if (repeat == null || !mounted || isSaving) return;
    await Navigator.push(context, MaterialPageRoute<void>(builder: (_) => RepeatScreen(repeat: repeat)));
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
    final t = widget.transaction;
    if (!_inFamilyBook(listen: false)) return t.accountId;
    return t.paidFromAccountId ?? familyWalletId;
  }

  /// The account to hold after the currency changed to [currency]: null is the
  /// default (the personal default, or the family wallet). The payer of a family
  /// bill keeps the payment by moving to their own non-archived account in the
  /// new currency (the server moves both legs); with none, the field falls back
  /// to the Family wallet, which drops the payment, and says so by showing it.
  String? _accountForNewCurrency(Currency currency) {
    if (widget.transaction.paidFromAccountId == null || !_inFamilyBook(listen: false)) return null;
    return Provider.of<AccountProvider?>(context, listen: false)?.defaultFor(currency.code)?.id;
  }

  /// Whether I may choose this family entry's account: I paid it from my own
  /// account, or I added it and it is on the wallet.
  bool _mayPickFamilyAccount() {
    final t = widget.transaction;
    if (t.paidFromAccountId != null) return true;
    if (t.paidByMoveId != null) return false; // another member's payment
    final me = Provider.of<FamilyProvider?>(context, listen: false)?.me?.id;
    return me != null && t.addedBy?.memberId == me;
  }

  /// "Paid from" / "Received into" (personal book, and the family entries I may
  /// choose for), or "Paid by (name)" on another member's payment; nothing
  /// without the accounts in the tree or where there is nothing to show.
  Widget _accountSection(AppLocalizations l) {
    if (Provider.of<AccountProvider?>(context) == null) return const SizedBox.shrink();
    final familyBook = _inFamilyBook();
    final t = widget.transaction;
    final label = _selectedType == TransactionType.inflow ? l.accountReceivedInto : l.accountPaidFrom;
    if (familyBook) {
      final family = Provider.of<FamilyProvider?>(context);
      final canChange = !(family?.readOnly ?? false) && canChangeEntry(t, familyBook: true, family: family);
      if (t.paidByMoveId != null && t.paidFromAccountId == null && t.addedBy != null) {
        return Padding(padding: const EdgeInsets.only(top: 14), child: PaidByLine(name: memberRefName(l, t.addedBy!, family)));
      }
      if (!canChange || !_mayPickFamilyAccount()) {
        // Someone else's entry on the wallet: show where it was paid from.
        if (t.paidFromAccountId == null && t.paidByMoveId == null) {
          return Padding(padding: const EdgeInsets.only(top: 14), child: WalletLine(label: label));
        }
        return const SizedBox.shrink();
      }
    }
    return Padding(
      padding: const EdgeInsets.only(top: 14),
      child: AccountPickerField(
        currency: _selectedCurrency,
        isFamilyBook: familyBook,
        selectedId: _accountId,
        isIncome: _selectedType == TransactionType.inflow,
        onChanged: (id) => setState(() => _accountId = id),
        label: label,
      ),
    );
  }

  /// "Added by (name)" (family entries) and, when the entry can't be
  /// changed, why: a short block above the form.
  Widget _entryInfo(AppLocalizations l, ColorScheme scheme, {String? addedBy, String? lockReason}) {
    Widget line(IconData icon, String text) => Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 18, color: scheme.onSurfaceVariant),
            const SizedBox(width: 10),
            // Wraps; never cut short.
            Expanded(
              child: Text(text, style: TextStyle(fontSize: 13, height: 1.4, color: scheme.onSurfaceVariant)),
            ),
          ],
        );
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(12)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (addedBy != null) line(Icons.person_rounded, l.addedByName(addedBy)),
          if (addedBy != null && lockReason != null) const SizedBox(height: 8),
          if (lockReason != null) line(Icons.lock_outline_rounded, lockReason),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    // Moves can't be edited: a read-only view, with Undo for its maker.
    if (widget.transaction.isMove) {
      return MoveDetailView(transaction: widget.transaction, siblings: widget.siblings, book: widget.book);
    }

    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final isInflow = _selectedType == TransactionType.inflow;
    final typeInk = isInflow ? scheme.primary : scheme.error;

    final familyBook = _inFamilyBook();
    final family = Provider.of<FamilyProvider?>(context);
    final readOnly = familyBook && (family?.readOnly ?? false);
    final canChange = !readOnly && canChangeEntry(widget.transaction, familyBook: familyBook, family: family);
    final lockReason = readOnly ? localizations.familyReadOnlyBanner : (canChange ? null : localizations.entryNotYoursReason);
    final addedBy = familyBook && widget.transaction.addedBy != null
        ? memberRefName(localizations, widget.transaction.addedBy!, family)
        : null;

    return FormGuard(
      saving: isSaving || _isDeleting,
      hasChanges: canChange && _hasChanges,
      child: Scaffold(
      appBar: AppBar(
        // Laid out like New entry: back is the cancel, Save sits in the bar
        // (it used to be a button below the keypad, off-screen on phones).
        leading: IconButton(icon: Icon(Icons.arrow_back_rounded), onPressed: () => Navigator.maybePop(context)),
        titleSpacing: 0,
        title: LayoutBuilder(
          builder: (context, constraints) {
            if (constraints.maxWidth < AppBarTitle.minWidth) return const SizedBox.shrink();
            return AppBarTitle(localizations.editTransactionTitle, style: const TextStyle(fontSize: 18));
          },
        ),
        actions: [
          IconButton(
            // The colour on the button, not the Icon, so it greys out when disabled.
            icon: const Icon(Icons.delete_outline_rounded),
            color: scheme.error,
            tooltip: localizations.deleteTransactionTitle,
            // Not while a save is in flight: deleting under it races the update.
            // Nor on someone else's family entry (see lockReason).
            onPressed: isSaving || !canChange ? null : _showDeleteSheet,
          ),
          AppBarSaveButton(
            label: localizations.save,
            saving: showsSpinner,
            onPressed: canChange ? _updateTransaction : null,
          ),
        ],
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (addedBy != null || lockReason != null)
                _entryInfo(localizations, scheme, addedBy: addedBy, lockReason: lockReason),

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

              // Amount display
              Padding(
                padding: const EdgeInsets.fromLTRB(0, 20, 0, 6),
                child: Column(
                  children: [
                    Text(
                      '${localizations.amountLabel} · ${_selectedCurrency.displayCode}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                    ),
                    SizedBox(height: 8),
                    // Long amounts / large text shrink instead of overflowing.
                    FittedBox(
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
                            style: AppTheme.money(40, weight: FontWeight.w800, color: typeInk),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),

              _accountSection(localizations),

              SizedBox(height: 14),

              // Category / date / note / convert-currency card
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
                      onTap: () => _openCategorySheet(),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(
                          children: [
                            Icon(_chosenIcon(), color: scheme.onSurface),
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
                            Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                          ],
                        ),
                      ),
                    ),
                    Divider(height: 1, indent: 52),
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
                    if (familyBook) ...[
                      Divider(height: 1, indent: 52),
                      ForWhomRow(
                        selected: _forWhom,
                        onChanged: (picked) => setState(() => _forWhom = picked),
                      ),
                    ],
                    Divider(height: 1, indent: 52),
                    InkWell(
                      onTap: () {
                        if (_amountText.isEmpty) {
                          _showError(localizations.enterAmountBeforeConverting);
                          return;
                        }
                        _showCurrencyConversionDialog();
                      },
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(
                          children: [
                            Icon(Icons.currency_exchange_rounded, color: scheme.onSurface),
                            SizedBox(width: 14),
                            Expanded(
                              child: Text(
                                localizations.convertCurrency,
                                style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),

              if (widget.transaction.repeatId != null)
                Padding(
                  padding: const EdgeInsets.only(top: 14),
                  child: Container(
                    key: const ValueKey('entry-part-of-repeat'),
                    decoration: BoxDecoration(
                      color: Theme.of(context).cardTheme.color,
                      borderRadius: BorderRadius.circular(16),
                      boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
                    ),
                    clipBehavior: Clip.antiAlias,
                    child: InkWell(
                      onTap: _inShownBook() ? _openRepeat : null,
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(
                          children: [
                            Icon(Icons.autorenew_rounded, color: scheme.onSurface),
                            SizedBox(width: 14),
                            Expanded(
                              child: Text(
                                _repeat == null
                                    ? localizations.partOfRepeat
                                    : '${localizations.partOfRepeat} · ${repeatScheduleText(_repeat!.schedule, localizations)}',
                                style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            if (_inShownBook()) Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),

              if (_saveError != null)
                Container(
                  margin: const EdgeInsets.only(top: 16),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(color: scheme.errorContainer, borderRadius: BorderRadius.circular(12)),
                  child: Row(
                    children: [
                      Icon(Icons.error_outline_rounded, color: scheme.error),
                      SizedBox(width: 8),
                      Expanded(child: Text(_saveError!, style: TextStyle(color: scheme.onErrorContainer))),
                    ],
                  ),
                ),

              SizedBox(height: 18),

              // Keypad
              // Key width from the width actually available (SafeArea +
              // padding), not the screen width, so landscape / notches /
              // side nav bars can't overflow the 3-per-row layout.
              LayoutBuilder(
                builder: (context, constraints) {
                  final keyWidth = ((constraints.maxWidth - 16) / 3).floorToDouble();
                  return Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: ['1', '2', '3', '4', '5', '6', '7', '8', '9', '.', '0', '⌫'].map((k) {
                      return _keypadKey(k, keyWidth);
                    }).toList(),
                  );
                },
              ),
            ],
          ),
        ),
      ),
      ),
    );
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

  Widget _keypadKey(String label, double width) {
    return InkWell(
      onTap: () => _pressKey(label),
      borderRadius: BorderRadius.circular(16),
      child: Container(
        width: width,
        height: 52,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(16),
          boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 2)],
        ),
        child: label == '⌫'
            ? Icon(Icons.backspace_rounded, size: 20)
            : Text(label, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w600)),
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
                      items: CurrencyDirectory.choices(own: widget.transaction.currency).where((c) => c != _selectedCurrency).map((currency) {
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
                    if (targetCurrency != null && rateController.text.isNotEmpty)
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
                  onPressed: () async {
                    if (targetCurrency == null || rateController.text.isEmpty) {
                      _showError(localizations.pleaseFillAllFields);
                      return;
                    }
                    final rate = double.tryParse(rateController.text);
                    if (rate == null || rate <= 0) {
                      _showError(localizations.pleaseEnterValidExchangeRate);
                      return;
                    }
                    Navigator.pop(dialogContext);
                    _convertCurrency(targetCurrency!, rate);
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

  void _convertCurrency(Currency targetCurrency, double exchangeRate) {
    final currentAmount = _parsedAmount();
    final localizations = AppLocalizations.of(context);
    if (currentAmount == null) {
      _showError(localizations.pleaseEnterValidAmount);
      return;
    }

    final convertedAmount = currentAmount * exchangeRate;

    // ONLY UPDATE LOCAL STATE - don't save to backend
    setState(() {
      _selectedCurrency = targetCurrency;
      // Another currency needs another account: re-pick its default (back in
      // the entry's own currency, its own account again).
      _accountId = targetCurrency == widget.transaction.currency ? _openingAccount : _accountForNewCurrency(targetCurrency);
      _amountText = _formatAmountForField(convertedAmount, targetCurrency);
    });

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('${localizations.currencyConvertedMessage} ${formatMoney(convertedAmount, targetCurrency)}')),
    );
  }

  // Function to handle the update transaction logic
  void _updateTransaction() => guardSave(_checkAndSave);

  Future<void> _checkAndSave() async {
    final localizations = AppLocalizations.of(context);

    if (_amountText.isEmpty) {
      _showError(localizations.validationAmountRequired);
      return;
    }
    final amount = _parsedAmount();
    if (amount == null) {
      _showError(localizations.pleaseEnterAValidAmount);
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

    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);

    // The account, only when it changed (or a payer's own: never the wallet's
    // id, which would drop their payment); a personal entry moved to a
    // currency with no account asks for one first.
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final inFamilyBook = _inFamilyBook(listen: false);
    String? accountToSend;
    final payer = inFamilyBook && widget.transaction.paidFromAccountId != null;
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
    final forWhomChanged = !sameMembers(_forWhom, widget.transaction.forWhom);
    final forWhomToSend = inFamilyBook && forWhomChanged ? _forWhom : null;

    setState(() => _saveError = null);
    final success = await transactionProvider.updateTransaction(
      transactionId: widget.transaction.id,
      type: _selectedType,
      mainCategory: _selectedMainCategory!,
      subCategory: _selectedSubCategory!,
      categoryId: _selectedCategoryId,
      date: _selectedDate,
      // Always sent: an empty string tells the server to clear the note.
      description: _descriptionController.text.trim(),
      // Only when changed: a stored value the field cannot show exactly stays.
      amount: amount == widget.transaction.amount ? null : amount,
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
    } else if (transactionProvider.writeErrorCode == EditTransactionScreen.changedResult) {
      // Changed meanwhile: say so, then close; the caller reloads the list.
      accounts?.load();
      _showError(transactionProvider.writeError ?? localizations.genericErrorOccurred);
      closeForm(EditTransactionScreen.changedResult);
    } else {
      setState(() => _saveError = transactionProvider.writeError);
      // Save is in the top bar now, and the inline error box sits at the
      // bottom of the form, often scrolled out of view: say it where the
      // user is looking too (the same snackbar New entry uses for errors).
      _showError(_saveError ?? localizations.genericErrorOccurred);
    }
  }

  // Function to show the delete confirmation sheet
  void _showDeleteSheet() {
    final localizations = AppLocalizations.of(context);
    final familyBook = _inFamilyBook(listen: false);
    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        return StatefulBuilder(
          builder: (context, setSheetState) {
            final scheme = Theme.of(context).colorScheme;
            return Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 52,
                  height: 52,
                  decoration: BoxDecoration(color: scheme.errorContainer, shape: BoxShape.circle),
                  child: Icon(Icons.delete_rounded, color: scheme.error),
                ),
                SizedBox(height: 14),
                Text(localizations.deleteTransactionTitle, style: Theme.of(context).textTheme.titleLarge),
                SizedBox(height: 8),
                Text(localizations.deleteConfirmMessage, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant, height: 1.5)),
                if (familyBook) ...[
                  SizedBox(height: 8),
                  Text(localizations.familyDeletedListedNote,
                      key: const ValueKey('family-deleted-note'),
                      style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant, height: 1.5)),
                ],
                if (widget.transaction.repeatId != null) ...[
                  SizedBox(height: 8),
                  Text(localizations.repeatKeepsGoing, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant, height: 1.5)),
                ],
                SizedBox(height: 18),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: scheme.error),
                    onPressed: _isDeleting
                        ? null
                        : () async {
                            if (_isDeleting) return;
                            setSheetState(() => _isDeleting = true);
                            setState(() => _isDeleting = true);
                            final deleted = await _deleteTransaction();
                            // Leave the screen (and this sheet) with 'deleted'
                            // so the caller refreshes its list.
                            if (deleted) {
                              closeForm('deleted');
                            } else if (_changedMeanwhile) {
                              if (mounted) _showError(_saveError ?? localizations.genericErrorOccurred);
                              closeForm(EditTransactionScreen.changedResult);
                            } else if (sheetContext.mounted && (ModalRoute.of(sheetContext)?.isCurrent ?? false)) {
                              Navigator.pop(sheetContext);
                            }
                          },
                    child: _isDeleting
                        ? SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                        : Text(localizations.delete),
                  ),
                ),
                SizedBox(height: 10),
                Center(
                  child: TextButton(
                    onPressed: _isDeleting ? null : () => Navigator.pop(sheetContext),
                    child: Text(localizations.keepItButton),
                  ),
                ),
              ],
            );
          },
        );
      },
    );
  }

  // Set when a failed delete was refused with `entry_changed`.
  bool _changedMeanwhile = false;

  // Function to handle the actual deletion of the transaction
  Future<bool> _deleteTransaction() async {
    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);

    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final success = await transactionProvider.deleteTransaction(
      widget.transaction.id,
      context: context,
      bookOverride: widget.book,
    );

    if (success) {
      accounts?.load();
      if (mounted) {
        setState(() {
          _isDeleting = false;
        });
      }
      return true;
    } else {
      _changedMeanwhile = transactionProvider.writeErrorCode == EditTransactionScreen.changedResult;
      if (_changedMeanwhile) accounts?.load();
      if (mounted) {
        setState(() {
          _isDeleting = false;
          _saveError = transactionProvider.writeError;
        });
      }
      return false;
    }
  }

  // Dispose of controllers to prevent memory leaks
  @override
  void dispose() {
    _descriptionController.dispose();
    super.dispose();
  }
}
