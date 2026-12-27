import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/utils/money.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_groups.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/utils/family_permissions.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart' show AmountDigitsFormatter;
import 'package:frontend/widgets/currency_sign.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:provider/provider.dart';
import '../../models/budget.dart';
import '../../providers/budget_provider.dart';
import 'ai_budget_suggestion_screen.dart';
import 'package:frontend/utils/book_currency.dart';
import 'package:frontend/utils/text_limits.dart';

/// The last day (included) of a weekly, monthly or yearly budget starting on
/// [start], a local calendar date; null for custom (the user picks it).
@visibleForTesting
DateTime? periodEndFor(BudgetPeriod period, DateTime start) {
  switch (period) {
    case BudgetPeriod.weekly:
      return DateTime(start.year, start.month, start.day + 6);
    case BudgetPeriod.monthly:
      // Day 0 of the next month is the last day of this one.
      return DateTime(start.year, start.month + 1, 0);
    case BudgetPeriod.yearly:
      return DateTime(start.year, 12, 31);
    case BudgetPeriod.custom:
      return null;
  }
}

/// A custom budget's default last day: 30 days in all, the end date included.
@visibleForTesting
DateTime defaultCustomEnd(DateTime start) => DateTime(start.year, start.month, start.day + 29);

class CreateBudgetScreen extends StatefulWidget {
  @override
  _CreateBudgetScreenState createState() => _CreateBudgetScreenState();
}

class _CreateBudgetScreenState extends State<CreateBudgetScreen> with CategoryIconsRefresh, SaveGuard {
  final _formKey = GlobalKey<FormState>();
  final _nameController = TextEditingController();
  final _descriptionController = TextEditingController();
  final _contextController = TextEditingController();

  BudgetPeriod _selectedPeriod = BudgetPeriod.monthly;
  // Budget dates are calendar dates: local midnight of the user's first and
  // last day (the end date is included).
  DateTime _startDate = _today();
  DateTime? _endDate;
  List<CategoryBudget> _categoryBudgets = [];

  bool _autoCreateEnabled = false;
  bool _autoCreateWithAi = false;
  Currency _selectedCurrency = CurrencyDirectory.startingCurrency(Currency.mmk);

  @override
  void initState() {
    super.initState();
    // Initialize dates based on the default period (Monthly)
    _updateDatesForPeriod(_selectedPeriod);

    // Default currency: the book's (a family book's is the family's)
    WidgetsBinding.instance.addPostFrameCallback((_) {
      setState(() {
        _selectedCurrency = CurrencyDirectory.startingCurrency(bookCurrency(context, listen: false));
      });
    });
  }

  @override
  void dispose() {
    _nameController.dispose();
    _descriptionController.dispose();
    _contextController.dispose();
    super.dispose();
  }

  /// Today's local calendar date (midnight).
  static DateTime _today() {
    final now = DateTime.now();
    return DateTime(now.year, now.month, now.day);
  }

  /// Sets the Start and End dates to the "Current" period range based on Today.
  void _updateDatesForPeriod(BudgetPeriod period) {
    final today = _today();

    DateTime newStart;
    switch (period) {
      case BudgetPeriod.weekly:
        // Start of current week (Monday); DateTime.weekday: Monday=1, Sunday=7.
        newStart = DateTime(today.year, today.month, today.day - (today.weekday - 1));
        break;
      case BudgetPeriod.monthly:
        newStart = DateTime(today.year, today.month, 1);
        break;
      case BudgetPeriod.yearly:
        newStart = DateTime(today.year, 1, 1);
        break;
      case BudgetPeriod.custom:
        // Keep existing dates or default if null
        newStart = _startDate;
        break;
    }
    final newEnd = periodEndFor(period, newStart) ?? _endDate ?? defaultCustomEnd(newStart);

    setState(() {
      _selectedPeriod = period;
      _startDate = newStart;
      _endDate = newEnd;
    });
  }

  /// Recalculates the End Date based on the current _startDate and _selectedPeriod.
  /// This is used when the user changes start date but keeps the Period type (if aligned).
  /// Custom is left as it is.
  void _recalculateEndDateForStandardPeriod() {
    final end = periodEndFor(_selectedPeriod, _startDate);
    if (end != null) _endDate = end;
  }

  Future<void> _selectStartDate() async {
    final scheme = Theme.of(context).colorScheme;
    final bounds = DatePickerBounds.clamped(
      initialDate: _startDate,
      firstDate: DateTime.now().subtract(Duration(days: 365)),
      lastDate: DateTime.now().add(Duration(days: 365)),
    );
    final picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
      builder: (context, child) {
        return Theme(
          data: Theme.of(context).copyWith(
            colorScheme: scheme.brightness == Brightness.dark ? scheme : ColorScheme.light(primary: scheme.primary),
          ),
          child: child!,
        );
      },
    );

    if (picked != null) {
      // The picked local calendar day.
      final newStart = DateTime(picked.year, picked.month, picked.day);

      setState(() {
        _startDate = newStart;

        // CHECK ALIGNMENT:
        // If the user picked a date that doesn't fit the standard definition
        // of the selected period, switch to Custom.
        bool shouldSwitchToCustom = false;

        if (_selectedPeriod != BudgetPeriod.custom) {
          switch (_selectedPeriod) {
            case BudgetPeriod.weekly:
              // Must be a Monday (1)
              if (newStart.weekday != 1) shouldSwitchToCustom = true;
              break;
            case BudgetPeriod.monthly:
              // Must be the 1st of the month
              if (newStart.day != 1) shouldSwitchToCustom = true;
              break;
            case BudgetPeriod.yearly:
              // Must be Jan 1st
              if (newStart.month != 1 || newStart.day != 1)
                shouldSwitchToCustom = true;
              break;
            default:
              break;
          }

          if (shouldSwitchToCustom) {
            _selectedPeriod = BudgetPeriod.custom;
            // Ensure end date is valid (after start date)
            if (_endDate != null && _endDate!.isBefore(_startDate)) {
              _endDate = defaultCustomEnd(_startDate);
            } else if (_endDate == null) {
              _endDate = defaultCustomEnd(_startDate);
            }
          } else {
            // It aligns (e.g., user picked 1st of NEXT month for a Monthly budget),
            // so we keep the period type but update the end date.
            _recalculateEndDateForStandardPeriod();
          }
        } else {
          // Already custom, just ensure end date validity
          if (_endDate != null && _endDate!.isBefore(_startDate)) {
            // Default to next day
            _endDate = DateTime(_startDate.year, _startDate.month, _startDate.day + 1);
          }
        }
      });
    }
  }

  Future<void> _selectEndDate() async {
    final scheme = Theme.of(context).colorScheme;
    // A start date near the end of the start picker's range (now + 365)
    // plus the default 30 days (or a yearly period's Dec 31) would exceed a
    // fixed now + 365 limit and trip showDatePicker's assertion: allow up to
    // a year after the start date as well, and clamp the initial date.
    final bounds = DatePickerBounds.clamped(
      initialDate: _endDate ?? defaultCustomEnd(_startDate),
      firstDate: _startDate,
      lastDate: laterDate(
        DateTime.now().add(Duration(days: 365)),
        DateTime(_startDate.year, _startDate.month, _startDate.day + 365),
      ),
    );
    final picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
      builder: (context, child) {
        return Theme(
          data: Theme.of(context).copyWith(
            colorScheme: scheme.brightness == Brightness.dark ? scheme : ColorScheme.light(primary: scheme.primary),
          ),
          child: child!,
        );
      },
    );

    if (picked != null) {
      setState(() {
        // The picked local calendar day: the budget's last day, included.
        _endDate = DateTime(picked.year, picked.month, picked.day);
      });
    }
  }

  String? _validateDuplicateCategory(CategoryBudget candidate, {int? excludeIndex}) {
    final localizations = AppLocalizations.of(context);
    // The same category, by id (names from an older server).
    for (final (i, existingCat) in _categoryBudgets.indexed) {
      if (i != excludeIndex && sameBudgetLine(existingCat, candidate)) {
        return localizations.categoryAlreadyExists;
      }
    }
    return null;
  }

  double _calculateTotalBudget() => sumOfCaps(_categoryBudgets);

  void _addCategoryBudget() {
    showAppBottomSheet<void>(
      context: context,
      builder: (context) => _CategoryCapSheet(
        currency: _selectedCurrency,
        title: AppLocalizations.of(context).addCategoryBudget,
        validateDuplicate: _validateDuplicateCategory,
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
        currency: _selectedCurrency,
        title: AppLocalizations.of(context).editCategoryBudget,
        initialCategory: _categoryBudgets[index],
        validateDuplicate: (candidate) => _validateDuplicateCategory(candidate, excludeIndex: index),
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

  void _navigateToAISuggestion() async {
    final localizations = AppLocalizations.of(context);

    if (showIfPaused(context, 'budget_ideas')) return;

    // Not in this plan (the owner left it out): the Upgrade screen. A used-up
    // allowance is explained by the limit sheet once the server says so.
    if (Provider.of<PlanProvider>(context, listen: false)
        .isLocked(PlanFeature.budgetSuggestion)) {
      Navigator.pushNamed(context, '/subscription');
      return;
    }

    if (_selectedPeriod == BudgetPeriod.custom && _endDate == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(localizations.selectEndDate)),
      );
      return;
    }

    final userContext = _contextController.text.trim().isEmpty
        ? null
        : _contextController.text.trim();

    final result = await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => AIBudgetSuggestionScreen(
          period: _selectedPeriod,
          startDate: _startDate,
          endDate: _endDate,
          userContext: userContext,
          currency: _selectedCurrency,
        ),
      ),
    );

    if (result is AIBudgetSuggestion) {
      setState(() {
        _nameController.text = result.suggestedName;
        _categoryBudgets = result.categoryBudgets;
      });
    } else if (result is PlanLimitException && mounted) {
      await showPlanLimitSheet(context, result);
    }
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

    if (_selectedPeriod == BudgetPeriod.custom && _endDate == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(localizations.addOneCategoryBudget)),
      );
      return;
    }

    final totalBudget = _calculateTotalBudget();

    final success = await Provider.of<BudgetProvider>(context, listen: false)
        .createBudget(
          name: _nameController.text,
          period: _selectedPeriod,
          startDate: _startDate,
          endDate: _endDate,
          categoryBudgets: _categoryBudgets,
          totalBudget: totalBudget,
          description: _descriptionController.text.isEmpty
              ? null
              : _descriptionController.text,
          autoCreateEnabled: _autoCreateEnabled,
          autoCreateWithAi: _autoCreateWithAi,
          currency: _selectedCurrency,
          saveKey: saveKey,
        );

    if (!mounted) return;

    final budgets = Provider.of<BudgetProvider>(context, listen: false);
    if (success) {
      closeForm(true);
    } else if (budgets.errorCode == ApiService.alreadySavedCode) {
      closeAlreadySaved(true);
    } else {
      // Skipped when the app already said it (a Family-mode no_family).
      if (!budgets.errorReported) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(budgets.error ?? localizations.failedToCreateBudget)),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final totalBudget = _calculateTotalBudget();
    final suggestionsLocked =
        context.watch<PlanProvider>().isLocked(PlanFeature.budgetSuggestion);
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    return FormGuard(
      saving: isSaving,
      child: Scaffold(
      appBar: AppBar(
        title: Text(localizations.createBudget),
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
                  padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 9),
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
                          localizations.createBudget,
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
            // AI entry point (a family's AI suggestion is an admin's too).
            if (canManageBudgetsGoals(context)) ...[
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
              decoration: BoxDecoration(
                color: scheme.tertiaryContainer,
                borderRadius: BorderRadius.circular(16),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.auto_awesome_rounded, color: scheme.tertiary, size: 22),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          localizations.getAiPoweredBudgetSuggestions,
                          style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onTertiaryContainer),
                        ),
                      ),
                      if (suggestionsLocked) ...[
                        const SizedBox(width: 6),
                        Icon(Icons.lock_rounded, size: 16, color: scheme.tertiary),
                      ],
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    localizations.aiWillAnalyzeAndSuggestBudgets,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onTertiaryContainer, height: 1.5),
                  ),
                  const SizedBox(height: 6),
                  const PlanUsageLine(
                    feature: PlanFeature.budgetSuggestion,
                    padding: EdgeInsets.zero,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _contextController,
                    decoration: InputDecoration(
                      hintText: localizations.egTravelingHolidaySeason,
                      filled: true,
                      // Mockup's --warn-field (FFFDF6 light / 2A2618 dark) —
                      // plain white reads wrong against the gold container
                      // in dark mode.
                      fillColor: Theme.of(context).brightness == Brightness.dark
                          ? const Color(0xFF2A2618)
                          : const Color(0xFFFFFDF6),
                      isDense: true,
                      prefixIcon: Icon(Icons.note_alt_rounded, color: scheme.tertiary),
                      counterText: '',
                    ),
                    maxLines: 2,
                    maxLength: 200,
                  ),
                  const SizedBox(height: 12),
                  PausedLook(
                    featureKey: 'budget_ideas',
                    child: SizedBox(
                      width: double.infinity,
                      child: FilledButton.icon(
                        onPressed: _navigateToAISuggestion,
                        style: FilledButton.styleFrom(
                          backgroundColor: scheme.tertiary,
                          foregroundColor: scheme.onTertiary,
                        ),
                        icon: const Icon(Icons.auto_awesome_rounded, size: 18),
                        label: Text(localizations.generateAiBudget),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 24),
            ],

            // Name Field
            TextFormField(
              controller: _nameController,
              maxLength: lengthLimit(nameMaxLength),
              buildCounter: counterNearLimit,
              decoration: InputDecoration(
                labelText: localizations.budgetName,
                hintText: localizations.egMonthlyExpenses,
                prefixIcon: const Icon(Icons.label_outline_rounded),
              ),
              validator: (value) {
                if (value == null || value.trim().isEmpty) {
                  return localizations.enterBudgetName;
                }
                return null;
              },
            ),

            const SizedBox(height: 20),

            // Currency Selector
            Text(localizations.currency, style: _sectionLabelStyle(context)),
            const SizedBox(height: 8),
            CurrencyListBuilder(
              builder: (_) => Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [for (final currency in CurrencyDirectory.choices()) _currencyChip(currency)],
              ),
            ),
            const SizedBox(height: 8),
            Text(
              '${localizations.onlyTransactionsInPrefix} ${_selectedCurrency.labelFor(Localizations.localeOf(context).languageCode)} ${localizations.willAffectThisBudgetSuffix}',
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
            ),

            const SizedBox(height: 20),

            // Period Selector
            Text(localizations.budgetPeriod, style: _sectionLabelStyle(context)),
            const SizedBox(height: 8),
            Container(
              padding: const EdgeInsets.all(4),
              decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(12)),
              child: Row(
                children: [
                  _periodSegment(localizations.week, BudgetPeriod.weekly),
                  _periodSegment(localizations.month, BudgetPeriod.monthly),
                  _periodSegment(localizations.year, BudgetPeriod.yearly),
                  _periodSegment(localizations.custom, BudgetPeriod.custom),
                ],
              ),
            ),

            const SizedBox(height: 16),

            // Date Selection
            Row(
              children: [
                Expanded(
                  child: _dateCard(
                    label: localizations.startDate,
                    value: AppDates.full(context, _startDate),
                    onTap: _selectStartDate,
                    enabled: true,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _dateCard(
                    label: localizations.endDateNoOp,
                    value: _endDate != null
                        ? AppDates.full(context, _endDate!)
                        : localizations.auto,
                    onTap: _selectEndDate,
                    enabled: _selectedPeriod == BudgetPeriod.custom,
                  ),
                ),
              ],
            ),

            const SizedBox(height: 20),

            // Description Field
            TextFormField(
              controller: _descriptionController,
              maxLength: lengthLimit(noteMaxLength),
              buildCounter: counterNearLimit,
              decoration: InputDecoration(
                labelText: localizations.descriptionLabel,
                hintText: localizations.notesThisBudget,
                prefixIcon: const Icon(Icons.notes_rounded),
              ),
              maxLines: 2,
            ),

            if (_selectedPeriod != BudgetPeriod.custom) ...[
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
            else ...[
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
              const SizedBox(height: 10),
              HeroCard(label: localizations.totalBudget, value: formatMoney(totalBudget, _selectedCurrency)),
            ],
          ],
        ),
      ),
      ),
    );
  }

  TextStyle _sectionLabelStyle(BuildContext context) => TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: Theme.of(context).colorScheme.onSurfaceVariant);

  Widget _currencyChip(Currency currency) {
    final selected = _selectedCurrency == currency;
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: () => setState(() => _selectedCurrency = currency),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
        decoration: BoxDecoration(
          color: selected ? scheme.primary : Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: selected ? scheme.primary : scheme.outline),
        ),
        child: Text(
          '${currency.symbol} ${currency.displayCode}',
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w600,
            color: selected ? Colors.white : scheme.onSurfaceVariant,
          ),
        ),
      ),
    );
  }

  Widget _periodSegment(String label, BudgetPeriod period) {
    final isSelected = _selectedPeriod == period;
    final scheme = Theme.of(context).colorScheme;
    return Expanded(
      child: GestureDetector(
        onTap: () => _updateDatesForPeriod(period),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            color: isSelected ? scheme.primary : Colors.transparent,
            borderRadius: BorderRadius.circular(9),
          ),
          child: Text(
            label,
            textAlign: TextAlign.center,
            style: TextStyle(
              fontSize: 12,
              fontWeight: isSelected ? FontWeight.w700 : FontWeight.w600,
              color: isSelected ? Colors.white : scheme.onSurfaceVariant,
            ),
          ),
        ),
      ),
    );
  }

  Widget _dateCard({
    required String label,
    required String value,
    required VoidCallback onTap,
    required bool enabled,
  }) {
    final scheme = Theme.of(context).colorScheme;
    // Read-only (e.g. the End Date worked out from the period) is quieter
    // than an editable box: no fill, a fainter border, muted value. It used
    // to get a lighter fill, which in dark mode looked more active.
    return GestureDetector(
      onTap: enabled ? onTap : null,
      child: Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: enabled ? Theme.of(context).cardTheme.color : Colors.transparent,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: enabled ? scheme.outline : scheme.outlineVariant),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant)),
            const SizedBox(height: 4),
            Text(
              value,
              style: TextStyle(
                fontSize: 14,
                fontWeight: enabled ? FontWeight.w600 : FontWeight.w500,
                color: enabled ? scheme.onSurface : scheme.onSurfaceVariant,
              ),
            ),
          ],
        ),
      ),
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
                    formatMoney(catBudget.allocatedAmount, _selectedCurrency),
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

/// Bottom sheet for adding or editing a single category cap. Shared shape
/// used by both the create and edit budget flows.
class _CategoryCapSheet extends StatefulWidget {
  final String title;
  final Currency currency;
  final CategoryBudget? initialCategory;
  final String? Function(CategoryBudget candidate) validateDuplicate;
  final void Function(CategoryBudget) onSave;

  const _CategoryCapSheet({
    required this.title,
    required this.currency,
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
      final categories = await ApiService.getCategories(TransactionType.outflow);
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

    final noCategory = _selectedMainCategory == null;
    final amountText = _amountController.text;
    final read = readTypedAmount(amountText, widget.currency, localizations,
        stored: widget.initialCategory?.allocatedAmount);
    final amount = read.value;
    setState(() {
      _categoryError = noCategory ? localizations.validationMainCategoryRequired : null;
      _amountError = amountText.isEmpty ? localizations.enterAmount : read.problem;
    });
    if (noCategory || amount == null) return;

    final candidate = CategoryBudget(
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
              children: _categories.map((category) {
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
              }).toList(),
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
