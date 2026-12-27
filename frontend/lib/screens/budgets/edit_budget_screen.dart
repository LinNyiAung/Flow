import 'package:frontend/utils/money.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_groups.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart' show AmountDigitsFormatter;
import 'package:frontend/widgets/currency_sign.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/utils/text_limits.dart';
import 'package:provider/provider.dart';
import '../../models/budget.dart';
import '../../providers/budget_provider.dart';

import '../../services/localization_service.dart';

/// Loads the categories offered in the add/edit cap sheet.
typedef CategoriesLoader = Future<List<Category>> Function(TransactionType type);

class EditBudgetScreen extends StatefulWidget {
  final Budget budget;

  /// Where the cap sheet gets its categories (tests pass a fake).
  final CategoriesLoader categoriesLoader;

  EditBudgetScreen({required this.budget, CategoriesLoader? categoriesLoader})
      : categoriesLoader = categoriesLoader ?? ApiService.getCategories;

  @override
  _EditBudgetScreenState createState() => _EditBudgetScreenState();
}

class _EditBudgetScreenState extends State<EditBudgetScreen> with CategoryIconsRefresh, SaveGuard {
  final _formKey = GlobalKey<FormState>();
  late TextEditingController _nameController;
  late TextEditingController _descriptionController;

  late List<CategoryBudget> _categoryBudgets;

  late bool _autoCreateEnabled;
  late bool _autoCreateWithAi;

  @override
  void initState() {
    super.initState();
    _nameController = TextEditingController(text: widget.budget.name);
    _descriptionController = TextEditingController(
      text: widget.budget.description ?? '',
    );
    _categoryBudgets = List.from(widget.budget.categoryBudgets);
    _autoCreateEnabled = widget.budget.autoCreateEnabled;
    _autoCreateWithAi = widget.budget.autoCreateWithAi;
  }

  @override
  void dispose() {
    _nameController.dispose();
    _descriptionController.dispose();
    super.dispose();
  }

  String? _validateDuplicateCategory(
    CategoryBudget candidate, {
    int? excludeIndex,
  }) {
    final localizations = AppLocalizations.of(context);
    for (int i = 0; i < _categoryBudgets.length; i++) {
      if (excludeIndex != null && i == excludeIndex) continue;

      // The same category, by id (names from an older server).
      if (sameBudgetLine(_categoryBudgets[i], candidate)) {
        return localizations.categoryAlreadyExists;
      }
    }
    return null;
  }

  /// The total the budget will be saved with. The stored total is the user's
  /// own value and may be larger than the sum of the category caps, so it is
  /// never recomputed from the caps on open: it only moves by however much
  /// the caps' sum moved in this session, and never ends below that sum.
  double _calculateTotalBudget() {
    final original = widget.budget.totalBudget;
    final sumNow = sumOfCaps(_categoryBudgets);
    final delta = sumNow - sumOfCaps(widget.budget.categoryBudgets);
    if (delta.abs() < 0.005) return original;
    final edited = original + delta;
    return edited < sumNow ? sumNow : edited;
  }

  /// Category caps the user added or changed in this session whose new cap is
  /// below what has already been spent against that same category on the live
  /// budget. A category that was already over its (unchanged) cap before the
  /// edit is not listed: the user hasn't done anything to warn about.
  List<CategoryBudget> get _categoriesBelowSpent {
    final result = <CategoryBudget>[];
    for (final cat in _categoryBudgets) {
      CategoryBudget? original;
      for (final orig in widget.budget.categoryBudgets) {
        if (sameBudgetLine(orig, cat)) {
          original = orig;
          break;
        }
      }
      if (original == null) continue; // brand new: nothing spent against it yet
      final changed = (cat.allocatedAmount - original.allocatedAmount).abs() >= 0.005;
      if (changed && cat.allocatedAmount < original.spentAmount) {
        result.add(cat);
      }
    }
    return result;
  }

  void _addCategoryBudget() {
    showAppBottomSheet<void>(
      context: context,
      builder: (context) => _CategoryCapSheet(
        currency: widget.budget.currency,
        title: AppLocalizations.of(context).addCategoryBudget,
        loadCategories: widget.categoriesLoader,
        validateDuplicate: (candidate) => _validateDuplicateCategory(candidate),
        onSave: (categoryBudget) {
          setState(() {
            _categoryBudgets.add(categoryBudget);
          });
        },
      ),
    );
  }

  void _editCategoryBudget(int index) {
    showAppBottomSheet<void>(
      context: context,
      builder: (context) => _CategoryCapSheet(
        currency: widget.budget.currency,
        title: AppLocalizations.of(context).editCategoryBudget,
        loadCategories: widget.categoriesLoader,
        initialCategory: _categoryBudgets[index],
        validateDuplicate: (candidate) =>
            _validateDuplicateCategory(candidate, excludeIndex: index),
        onSave: (categoryBudget) {
          setState(() {
            _categoryBudgets[index] = categoryBudget;
          });
        },
      ),
    );
  }

  void _removeCategoryBudget(int index) {
    setState(() {
      _categoryBudgets.removeAt(index);
    });
  }

  Future<void> _saveBudget() async {
    final localizations = AppLocalizations.of(context);
    if (!_formKey.currentState!.validate()) return;

    if (_categoryBudgets.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(localizations.addOneCategoryBudget)),
      );
      return;
    }

    final totalBudget = _calculateTotalBudget();

    final success = await Provider.of<BudgetProvider>(context, listen: false)
        .updateBudget(
          budgetId: widget.budget.id,
          name: _nameController.text,
          categoryBudgets: _categoryBudgets,
          totalBudget: totalBudget,
          description: _descriptionController.text.isEmpty
              ? null
              : _descriptionController.text,
          autoCreateEnabled: _autoCreateEnabled,
          autoCreateWithAi: _autoCreateWithAi,
        );

    if (!mounted) return;

    if (success) {
      closeForm(true);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(localizations.budgetUpdatedSuccessfully)),
      );
    } else {
      final budgets = Provider.of<BudgetProvider>(context, listen: false);
      // Skipped when the app already said it (a Family-mode no_family).
      if (!budgets.errorReported) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(budgets.error ?? localizations.failedToUpdateBudget)),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final totalBudget = _calculateTotalBudget();
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final belowSpent = _categoriesBelowSpent;

    return FormGuard(
      saving: isSaving,
      child: Scaffold(
      appBar: AppBar(
        title: Text(localizations.editBudget),
        leading: IconButton(
          tooltip: localizations.close,
          icon: const Icon(Icons.close_rounded),
          onPressed: () => Navigator.maybePop(context),
        ),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: Center(
              child: GestureDetector(
                onTap: isSaving ? null : () => guardSave(_saveBudget),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 9),
                  decoration: BoxDecoration(
                    color: isSaving ? scheme.outline : scheme.primary,
                    borderRadius: BorderRadius.circular(20),
                  ),
                  child: isSaving
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                        )
                      : Text(
                          localizations.save,
                          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 14),
                        ),
                ),
              ),
            ),
          ),
        ],
      ),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 40),
          children: [
            // Locked period + currency
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: _tintNeutral(context),
                borderRadius: BorderRadius.circular(16),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.lock_rounded, size: 18, color: scheme.onSurfaceVariant),
                      const SizedBox(width: 8),
                      Text(
                        localizations.fixedForThisBudget,
                        style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      Expanded(
                        child: _lockedField(
                          localizations.period,
                          localizations.budgetPeriodLabel(widget.budget.period).toUpperCase(),
                        ),
                      ),
                      const SizedBox(width: 16),
                      Expanded(
                        child: _lockedField(
                          localizations.duration,
                          AppDates.range(context, widget.budget.startDate, widget.budget.endDate),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  _lockedField(
                    localizations.currencyC,
                    '${widget.budget.currency.symbol}  ${widget.budget.currency.labelFor(Localizations.localeOf(context).languageCode)}',
                  ),
                  const SizedBox(height: 10),
                  Text(
                    localizations.periodCurrencyLockedNotice,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant, height: 1.5),
                  ),
                ],
              ),
            ),

            const SizedBox(height: 20),

            // Name Field
            TextFormField(
              controller: _nameController,
              maxLength: lengthLimit(nameMaxLength, widget.budget.name),
              buildCounter: counterNearLimit,
              decoration: InputDecoration(
                labelText: localizations.budgetName,
                prefixIcon: const Icon(Icons.label_outline_rounded),
              ),
              validator: (value) {
                if (value == null || value.trim().isEmpty) {
                  return localizations.enterBudgetName;
                }
                return null;
              },
            ),

            const SizedBox(height: 16),

            // Description Field
            TextFormField(
              controller: _descriptionController,
              maxLength: lengthLimit(noteMaxLength, widget.budget.description ?? ''),
              buildCounter: counterNearLimit,
              decoration: InputDecoration(
                labelText: localizations.descriptionLabel,
                prefixIcon: const Icon(Icons.notes_rounded),
              ),
              maxLines: 2,
            ),

            if (widget.budget.period != BudgetPeriod.custom) ...[
              const SizedBox(height: 24),
              _buildAutoCreateCard(localizations),
            ],

            const SizedBox(height: 24),

            // Category Budgets Section
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                // Flexible: long (e.g. Myanmar) labels wrap at large font sizes.
                Flexible(child: Text(localizations.categoryBudgets, style: _sectionLabelStyle(context))),
                TextButton.icon(
                  onPressed: _addCategoryBudget,
                  icon: const Icon(Icons.add_circle_rounded, size: 18),
                  label: Text(localizations.add),
                ),
              ],
            ),
            const SizedBox(height: 8),

            if (_categoryBudgets.isEmpty)
              Container(
                padding: const EdgeInsets.symmetric(vertical: 26, horizontal: 20),
                decoration: BoxDecoration(
                  border: Border.all(color: scheme.outline, width: 2),
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Center(
                  child: Text(
                    localizations.noCategoriesAddedYet,
                    style: TextStyle(color: AppTheme.hintFor(context)),
                  ),
                ),
              )
            else
              Container(
                decoration: BoxDecoration(
                  color: Theme.of(context).cardTheme.color,
                  borderRadius: BorderRadius.circular(16),
                  boxShadow: [
                    BoxShadow(color: Theme.of(context).cardTheme.shadowColor ?? const Color(0x14101815), blurRadius: 8, offset: Offset(0, 1)),
                  ],
                ),
                child: Column(
                  children: [
                    for (var i = 0; i < _categoryBudgets.length; i++)
                      _buildCategoryBudgetRow(_categoryBudgets[i], i, isFirst: i == 0),
                  ],
                ),
              ),

            if (belowSpent.isNotEmpty) ...[
              const SizedBox(height: 16),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
                decoration: BoxDecoration(
                  color: scheme.errorContainer,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(Icons.warning_rounded, color: scheme.error, size: 22),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            localizations.capAlreadySpentTitle,
                            style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onErrorContainer),
                          ),
                          const SizedBox(height: 3),
                          Text(
                            '${belowSpent.map((c) => c.labelIn(AppLocalizations.of(context).locale.languageCode)).join(', ')} ${belowSpent.length > 1 ? localizations.alreadyHaveMoreSpent : localizations.alreadyHasMoreSpent}',
                            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onErrorContainer, height: 1.5),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ],

            if (totalBudget != widget.budget.totalBudget) ...[
              const SizedBox(height: 16),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
                decoration: BoxDecoration(
                  color: scheme.primaryContainer,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      localizations.totalCapLabel,
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: scheme.onPrimaryContainer.withValues(alpha: 0.8)),
                    ),
                    const SizedBox(height: 10),
                    // Wrap, not Row: large totals (e.g. in MMK) don't fit
                    // side by side at phone widths.
                    Wrap(
                      crossAxisAlignment: WrapCrossAlignment.center,
                      spacing: 12,
                      children: [
                        Text(
                          formatMoney(widget.budget.totalBudget, widget.budget.currency),
                          style: TextStyle(
                            fontSize: 16,
                            fontWeight: FontWeight.w600,
                            color: scheme.onPrimaryContainer.withValues(alpha: 0.7),
                            decoration: TextDecoration.lineThrough,
                          ),
                        ),
                        Icon(Icons.arrow_forward_rounded, size: 20, color: scheme.onPrimaryContainer),
                        Text(
                          formatMoney(totalBudget, widget.budget.currency),
                          style: AppTheme.money(24, weight: FontWeight.w800, color: scheme.onPrimaryContainer),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Icon(
                          totalBudget > widget.budget.totalBudget ? Icons.trending_up_rounded : Icons.trending_down_rounded,
                          size: 18,
                          color: scheme.onPrimaryContainer,
                        ),
                        const SizedBox(width: 6),
                        Expanded(
                          child: Text(
                            localizations.againstCurrentCap(
                                formatMoney(totalBudget - widget.budget.totalBudget, widget.budget.currency, showPlus: true)),
                            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.onPrimaryContainer),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ] else ...[
              const SizedBox(height: 12),
              HeroCard(
                label: localizations.currentTotal,
                value: formatMoney(totalBudget, widget.budget.currency),
              ),
            ],
          ],
        ),
      ),
      ),
    );
  }

  TextStyle _sectionLabelStyle(BuildContext context) => TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: Theme.of(context).colorScheme.onSurfaceVariant);

  /// Mockup's `--tint-neutral` (F1F5F3 light / 1F2723 dark) — a plain
  /// neutral surface used for the "locked" info box, distinct from the
  /// jade-tinted `secondaryContainer`. Not in [AppTheme] as a named token,
  /// so it's reproduced here directly, brightness-aware.
  Color _tintNeutral(BuildContext context) => Theme.of(context).brightness == Brightness.dark
      ? const Color(0xFF1F2723)
      : const Color(0xFFF1F5F3);

  Widget _lockedField(String label, String value) {
    final scheme = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant)),
        const SizedBox(height: 2),
        Text(value, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.onSurface)),
      ],
    );
  }

  Widget _buildAutoCreateCard(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Theme.of(context).cardTheme.color,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [
          BoxShadow(color: Theme.of(context).cardTheme.shadowColor ?? const Color(0x14101815), blurRadius: 8, offset: Offset(0, 1)),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.autorenew_rounded, color: AppTheme.accentFor(context)),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(localizations.autoCreateNextBudget, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 2),
                    Text(
                      localizations.automaticallyCreateNewBudget,
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                    ),
                  ],
                ),
              ),
              Switch(
                value: _autoCreateEnabled,
                onChanged: (value) {
                  setState(() {
                    _autoCreateEnabled = value;
                    if (!value) {
                      _autoCreateWithAi = false;
                    }
                  });
                },
              ),
            ],
          ),
          if (_autoCreateEnabled) ...[
            const SizedBox(height: 10),
            _autoOptionCard(
              selected: !_autoCreateWithAi,
              title: localizations.useCurrentCategories,
              subtitle: localizations.keepTheSameBudgetAmounts,
              onTap: () => setState(() => _autoCreateWithAi = false),
            ),
            const SizedBox(height: 8),
            _autoOptionCard(
              selected: _autoCreateWithAi,
              title: localizations.aiOptimizedBudget,
              subtitle: localizations.aiAnalyzesSpendingAndSuggestsAmounts,
              icon: Icons.auto_awesome_rounded,
              onTap: () => setState(() => _autoCreateWithAi = true),
            ),
          ],
        ],
      ),
    );
  }

  Widget _autoOptionCard({
    required bool selected,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
    IconData? icon,
  }) {
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
        decoration: BoxDecoration(
          color: selected ? scheme.secondaryContainer : Colors.transparent,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: selected ? AppTheme.accentFor(context) : scheme.outline),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                if (icon != null) ...[
                  Icon(icon, size: 18, color: scheme.tertiary),
                  const SizedBox(width: 6),
                ],
                Flexible(
                  child: Text(
                    title,
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurface),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 3),
            Text(subtitle, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant)),
          ],
        ),
      ),
    );
  }

  Widget _buildCategoryBudgetRow(CategoryBudget catBudget, int index, {required bool isFirst}) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final name = catBudget.labelIn(localizations.locale.languageCode);
    return Container(
      decoration: BoxDecoration(
        border: isFirst ? null : Border(top: BorderSide(color: scheme.outlineVariant)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        child: Row(
          children: [
            Container(
              width: 36,
              height: 36,
              alignment: Alignment.center,
              decoration: BoxDecoration(color: scheme.secondaryContainer, shape: BoxShape.circle),
              child: Icon(CategoryIconDirectory.iconFor(catBudget.mainId, catBudget.label), color: scheme.onSecondaryContainer, size: 20),
            ),
            const SizedBox(width: 12),
            // Name gets its own full-width line instead of sharing one with
            // the amount — the two were fighting for space and the name
            // (often longer, e.g. "Housing & Utilities") lost, truncating
            // to "Housing & Uti…" even at a readable screen width.
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    name,
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: scheme.onSurface),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  const SizedBox(height: 2),
                  Text(
                    formatMoney(catBudget.allocatedAmount, widget.budget.currency),
                    style: AppTheme.money(14, weight: FontWeight.w700, color: AppTheme.accentFor(context)),
                  ),
                ],
              ),
            ),
            IconButton(
              tooltip: localizations.editNamed(name),
              icon: Icon(Icons.edit_rounded, size: 18, color: AppTheme.accentFor(context)),
              onPressed: () => _editCategoryBudget(index),
            ),
            IconButton(
              tooltip: localizations.deleteNamed(name),
              icon: Icon(Icons.delete_rounded, size: 20, color: scheme.error),
              onPressed: () => _removeCategoryBudget(index),
            ),
          ],
        ),
      ),
    );
  }
}

/// Bottom sheet for adding or editing a single category cap.
class _CategoryCapSheet extends StatefulWidget {
  final String title;
  final Currency currency;
  final CategoriesLoader loadCategories;
  final CategoryBudget? initialCategory;
  final String? Function(CategoryBudget candidate) validateDuplicate;
  final void Function(CategoryBudget) onSave;

  const _CategoryCapSheet({
    required this.title,
    required this.currency,
    required this.loadCategories,
    this.initialCategory,
    required this.validateDuplicate,
    required this.onSave,
  });

  @override
  State<_CategoryCapSheet> createState() => _CategoryCapSheetState();
}

class _CategoryCapSheetState extends State<_CategoryCapSheet> {
  final _amountController = TextEditingController();
  Category? _main;
  String? get _selectedMainCategory => _main?.mainCategory;
  String? _selectedSubCategory;
  String? _selectedSubId;

  /// The line being edited when its category is no longer in the list (an admin
  /// hid it): kept as it is, with its own names, until another category is picked.
  CategoryBudget? _keptLine;
  List<Category> _categories = [];
  bool _isLoadingCategories = false;
  String? _amountError;

  /// What is wrong with the chosen category, shown above Save.
  String? _categoryError;

  @override
  void initState() {
    super.initState();
    if (widget.initialCategory != null) {
      _amountController.text = formatStoredAmount(widget.initialCategory!.allocatedAmount, widget.currency);
    }
    _loadCategories();
  }

  Future<void> _loadCategories() async {
    setState(() => _isLoadingCategories = true);

    try {
      final categories = await widget.loadCategories(TransactionType.outflow);
      if (!mounted) return;

      setState(() {
        _categories = categories;
        _isLoadingCategories = false;

        if (widget.initialCategory != null) {
          // By id: a renamed category is still found, under its current name.
          final match = matchBudgetLine(_categories, widget.initialCategory!);
          if (match != null) {
            _main = match.main;
            _selectedSubCategory = match.subName;
            _selectedSubId = match.subId;
          } else if (widget.initialCategory!.categoryId != null) {
            // Hidden since it was saved: the cap can still be changed (the server keeps a hidden category on an
            // existing line), so the line stays chosen under its own names.
            _keptLine = widget.initialCategory;
          }
        }
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _isLoadingCategories = false);
      print("Error loading categories: $e");
    }
  }

  @override
  void dispose() {
    _amountController.dispose();
    super.dispose();
  }

  void _submit() {
    final localizations = AppLocalizations.of(context);

    final kept = _main == null ? _keptLine : null;
    final noCategory = _selectedMainCategory == null && kept == null;
    final amountText = _amountController.text;
    final read = readTypedAmount(amountText, widget.currency, localizations,
        stored: widget.initialCategory?.allocatedAmount);
    final amount = read.value;
    setState(() {
      _categoryError = noCategory ? localizations.validationMainCategoryRequired : null;
      _amountError = amountText.isEmpty ? localizations.enterAmount : read.problem;
    });
    if (noCategory || amount == null) return;

    final candidate = kept != null
        ? CategoryBudget(
            categoryId: kept.categoryId,
            mainCategoryId: kept.mainCategoryId,
            mainCategory: kept.mainCategory,
            subCategory: kept.subCategory,
            mainCategoryMy: kept.mainCategoryMy,
            subCategoryMy: kept.subCategoryMy,
            allocatedAmount: amount,
            spentAmount: 0,
            percentageUsed: 0,
            isExceeded: false,
          )
        : CategoryBudget(
            // A main's id for a main-only line, else the sub's id.
            categoryId: _selectedSubCategory == null ? _main!.id : _selectedSubId,
            mainCategoryId: _main!.id,
            mainCategory: _main!.mainCategory,
            subCategory: _selectedSubCategory,
            mainCategoryMy: _main!.nameMy,
            subCategoryMy: _selectedSubCategory == null
                ? null
                : _main!.subById(_selectedSubId)?.nameMy,
            allocatedAmount: amount,
            spentAmount: 0,
            percentageUsed: 0,
            isExceeded: false,
          );
    final error = widget.validateDuplicate(candidate);
    if (error != null) {
      setState(() => _categoryError = error);
      return;
    }

    widget.onSave(candidate);
    Navigator.pop(context);
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    return SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(widget.title, style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 16),
          Text(localizations.selectMainCategoryHint, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant)),
          const SizedBox(height: 8),
          if (_isLoadingCategories)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 12),
              child: Center(child: CircularProgressIndicator()),
            )
          else
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (_keptLine != null && _main == null)
                  _keptChip(_keptLine!.labelIn(localizations.locale.languageCode)),
                ..._categories.map((category) {
                final selected = identical(_main, category);
                return GestureDetector(
                  onTap: () {
                    setState(() {
                      _main = category;
                      _categoryError = null;
                      _selectedSubCategory = null;
                      _selectedSubId = null;
                    });
                  },
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
                    decoration: BoxDecoration(
                      color: selected ? scheme.primary : Theme.of(context).cardTheme.color,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: selected ? scheme.primary : scheme.outline),
                    ),
                    child: Text(
                      categoryLabel(context, category.mainCategory, category.nameMy),
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: selected ? Colors.white : scheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                );
                }),
              ],
            ),
          if (_selectedMainCategory != null && !_isLoadingCategories) ...[
            const SizedBox(height: 16),
            Text(localizations.subCategory, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant)),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _subCategoryChip(localizations.allNoFilter, null),
                for (final choice in _main!.subChoices) _subCategoryChip(categoryLabel(context, choice.$1, _main!.subById(choice.$2)?.nameMy), choice),
              ],
            ),
          ],
          const SizedBox(height: 18),
          Text(localizations.budgetAmount, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant)),
          const SizedBox(height: 8),
          TextField(
            controller: _amountController,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            inputFormatters: const [AmountDigitsFormatter()],
            decoration: InputDecoration(
              hintText: formatMoneyNumber(0, widget.currency),
              prefixIcon: CurrencySign(widget.currency),
              errorText: _amountError,
              errorMaxLines: 10,
            ),
            onChanged: (_) {
              if (_amountError != null) setState(() => _amountError = null);
            },
          ),
          if (_categoryError != null) ...[
            const SizedBox(height: 14),
            Text(_categoryError!, style: TextStyle(fontSize: 13, color: scheme.error, height: 1.4)),
          ],
          const SizedBox(height: 18),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              onPressed: _submit,
              child: Text(localizations.save),
            ),
          ),
        ],
      ),
    );
  }

  /// The chosen-and-kept category of a line whose category is hidden.
  Widget _keptChip(String label) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
      decoration: BoxDecoration(
        color: scheme.primary,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: scheme.primary),
      ),
      child: Text(label, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: Colors.white)),
    );
  }

  /// [choice] is (name, id), or null for "All" (the whole main category).
  Widget _subCategoryChip(String label, (String, String?)? choice) {
    final selected = choice == null
        ? _selectedSubCategory == null
        : (choice.$2 != null && _selectedSubId != null
            ? choice.$2 == _selectedSubId
            : choice.$1 == _selectedSubCategory);
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: () => setState(() {
        _selectedSubCategory = choice?.$1;
        _selectedSubId = choice?.$2;
        _categoryError = null;
      }),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
        decoration: BoxDecoration(
          color: selected ? scheme.primary : Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: selected ? scheme.primary : scheme.outline),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w600,
            color: selected ? Colors.white : scheme.onSurfaceVariant,
          ),
        ),
      ),
    );
  }
}
