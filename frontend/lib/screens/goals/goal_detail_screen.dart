import 'dart:math' as math;

import 'package:frontend/utils/money.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/family_permissions.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/error_snack_bar.dart';
import 'package:frontend/widgets/read_only_banner.dart';
import 'package:frontend/widgets/amount_placeholder.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart' show AmountDigitsFormatter;
import 'package:frontend/widgets/currency_sign.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:frontend/utils/text_limits.dart';
import 'package:provider/provider.dart';
import '../../models/goal.dart';
import '../../providers/goal_provider.dart';
import '../../providers/transaction_provider.dart';
import '../../services/api_service.dart';
import 'goal_history_section.dart';

class GoalDetailScreen extends StatefulWidget {
  final Goal goal;

  GoalDetailScreen({required this.goal});

  @override
  _GoalDetailScreenState createState() => _GoalDetailScreenState();
}

class _GoalDetailScreenState extends State<GoalDetailScreen> {
  final _historyKey = GlobalKey<GoalHistorySectionState>();
  bool _isLoading = false;
  bool _isContributing = false; // One contribution at a time, also when its sheet is gone
  late Goal _currentGoal;

  @override
  void initState() {
    super.initState();
    _currentGoal = widget.goal;
  }

  Future<void> _refreshGoalData() async {
    final goalProvider = Provider.of<GoalProvider>(context, listen: false);
    final updatedGoal = await goalProvider.getGoal(_currentGoal.id);
    if (updatedGoal != null && mounted) {
      setState(() {
        _currentGoal = updatedGoal;
      });
    }
  }

  /// Adds to or takes [amount] from the goal, then closes [sheet]; a refusal
  /// is said in it, or here when it is gone.
  Future<void> _contributeToGoal(_ManageFundsSheetState sheet, double amount, bool isAdd) async {
    if (_isContributing) return;
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final goalProvider = Provider.of<GoalProvider>(context, listen: false);
    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);

    setState(() => _isContributing = true);
    try {
      final success = await goalProvider.contributeToGoal(
        goalId: _currentGoal.id,
        amount: isAdd ? amount : -amount,
        shownAmount: _currentGoal.currentAmount,
        saveKey: sheet.saveKey,
      );
      final alreadySaved = !success && goalProvider.errorCode == ApiService.alreadySavedCode;
      if (!success && !alreadySaved) {
        // Skipped when the app already said it (a Family-mode no_family).
        if (goalProvider.errorReported) {
          sheet.closeForm();
          return;
        }
        final reason = goalProvider.error ?? localizations.operationFailed;
        if (!sheet.showRefusal(reason) && mounted) {
          ScaffoldMessenger.of(context).showSnackBar(errorSnackBar(scheme, reason));
        }
        return;
      }

      await transactionProvider.fetchBalance();
      sheet.closeForm();
      if (!mounted) return;
      _historyKey.currentState?.reload(); // The new entry, alongside the new amount
      await _refreshGoalData(); // Refresh the goal data
      if (!mounted) return;
      if (alreadySaved) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(localizations.saveAlreadyStored)));
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(isAdd ? localizations.fundsAddedSuccessfully : localizations.fundsWithdrawnSuccessfully),
          backgroundColor: scheme.primary,
          behavior: SnackBarBehavior.floating,
        ),
      );
    } finally {
      if (mounted) setState(() => _isContributing = false);
    }
  }

  void _showManageFundsSheet() {
    // Fetch balance for the goal's currency
    Provider.of<TransactionProvider>(context, listen: false).fetchBalance(currency: _currentGoal.currency);

    final canManage = canManageBudgetsGoals(context, listen: false);
    showAppBottomSheet<void>(
      context: context,
      builder: (_) => _ManageFundsSheet(
        goal: _currentGoal,
        canAdd: _currentGoal.status == GoalStatus.active,
        // Family book: only admins take money out; a member can only add.
        canWithdraw: _currentGoal.currentAmount > 0 && canManage,
        title: canManage ? AppLocalizations.of(context).manageFunds : AppLocalizations.of(context).addMoney,
        onSubmit: _contributeToGoal,
      ),
    );
  }

  void _showEditDialog() {
    final nameController = TextEditingController(text: _currentGoal.name);
    final targetAmountController = TextEditingController(
      text: formatStoredAmount(_currentGoal.targetAmount, _currentGoal.currency),
    );
    DateTime? targetDate = _currentGoal.targetDate;
    GoalType selectedGoalType = _currentGoal.goalType;
    String? nameError;
    String? amountError;
    final localizations = AppLocalizations.of(context);

    // Matches the app's bottom-sheet convention used everywhere else on this
    // screen (Manage Funds, delete confirmation) rather than a centered
    // AlertDialog, which was the one editing flow still using the old style.
    showAppBottomSheet<void>(
      context: context,
      // The builder ignores its own context: the save handler keeps using the
      // screen's context after the sheet has closed (and been deactivated).
      builder: (sheetContext) => StatefulBuilder(
        builder: (_, setDialogState) => SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(localizations.editGoal, style: Theme.of(sheetContext).textTheme.titleLarge),
              const SizedBox(height: 16),
              TextField(
                  controller: nameController,
                  maxLength: lengthLimit(nameMaxLength, _currentGoal.name),
                  buildCounter: counterNearLimit,
                  decoration: InputDecoration(
                    labelText: localizations.goalName,
                    prefixIcon: const Icon(Icons.label_rounded),
                    errorText: nameError,
                  ),
                  onChanged: (_) {
                    if (nameError != null) setDialogState(() => nameError = null);
                  },
                ),
                const SizedBox(height: 16),
                DropdownButtonFormField<GoalType>(
                  value: selectedGoalType,
                  decoration: InputDecoration(
                    labelText: localizations.goalType,
                    prefixIcon: const Icon(Icons.category_rounded),
                  ),
                  isExpanded: true,
                  items: GoalType.values.map((type) {
                    IconData icon;
                    switch (type) {
                      case GoalType.savings:
                        icon = Icons.savings_rounded;
                        break;
                      case GoalType.debt_reduction:
                        icon = Icons.money_off_rounded;
                        break;
                      case GoalType.large_purchase:
                        icon = Icons.shopping_bag_rounded;
                        break;
                    }
                    return DropdownMenuItem(
                      value: type,
                      child: Row(
                        children: [
                          Icon(icon, size: 20),
                          const SizedBox(width: 8),
                          Flexible(
                            child: Text(
                              localizations.goalTypeLabel(type).toUpperCase(),
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ),
                    );
                  }).toList(),
                  onChanged: (value) {
                    setDialogState(() {
                      selectedGoalType = value!;
                    });
                  },
                ),
                const SizedBox(height: 16),
                TextField(
                  controller: targetAmountController,
                  keyboardType: TextInputType.numberWithOptions(decimal: true),
                  inputFormatters: const [AmountDigitsFormatter()],
                  decoration: InputDecoration(
                    labelText: localizations.targetAmount,
                    prefixIcon: CurrencySign(_currentGoal.currency),
                    errorText: amountError,
                    errorMaxLines: 10,
                  ),
                  onChanged: (_) {
                    if (amountError != null) setDialogState(() => amountError = null);
                  },
                ),
                const SizedBox(height: 16),
                InkWell(
                  borderRadius: BorderRadius.circular(12),
                  onTap: () async {
                    // An overdue goal's target date is before firstDate
                    // (today): clamp it, or showDatePicker asserts and the
                    // picker never opens.
                    final bounds = DatePickerBounds.clamped(
                      initialDate: targetDate ?? DateTime.now().add(Duration(days: 30)),
                      firstDate: DateTime.now(),
                      lastDate: DateTime.now().add(Duration(days: 3650)),
                    );
                    final picked = await showDatePicker(
                      context: context,
                      initialDate: bounds.initialDate,
                      firstDate: bounds.firstDate,
                      lastDate: bounds.lastDate,
                      // The picker already inherits the app's theme (jade in
                      // light, darkPrimary in dark) — no override needed.
                      // The previous override hardcoded AppTheme.jade,
                      // which forced the light-mode green even in dark mode.
                    );
                    if (picked != null) {
                      setDialogState(() {
                        targetDate = picked;
                      });
                    }
                  },
                  child: Container(
                    padding: const EdgeInsets.all(15),
                    decoration: BoxDecoration(
                      border: Border.all(color: Theme.of(context).colorScheme.outline),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Row(
                      children: [
                        Icon(Icons.event_rounded, color: Theme.of(context).colorScheme.onSurfaceVariant),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Text(
                            targetDate == null ? localizations.selectTargetDate : AppDates.full(context, targetDate!),
                            style: TextStyle(
                              fontSize: 14,
                              color: targetDate == null ? AppTheme.hintFor(context) : null,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 24),
                SizedBox(
                  width: double.infinity,
                  child: ElevatedButton(
                    onPressed: () async {
                      // A second tap while the sheet is closing.
                      if (!(ModalRoute.of(sheetContext)?.isCurrent ?? false)) return;
                      final (value: targetAmount, problem: amountProblem) = readTypedAmount(
                          targetAmountController.text, _currentGoal.currency, localizations,
                          stored: _currentGoal.targetAmount);
                      if (nameController.text.trim().isEmpty || targetAmount == null) {
                        setDialogState(() {
                          nameError = nameController.text.trim().isEmpty ? localizations.enterAGoalName : null;
                          amountError = amountProblem;
                        });
                        return;
                      }

                      Navigator.pop(sheetContext); // Close sheet
                      setState(() {
                        _isLoading = true;
                      });

                      final goalProvider = Provider.of<GoalProvider>(context, listen: false);
                      final success = await goalProvider.updateGoal(
                        goalId: _currentGoal.id,
                        name: nameController.text.trim(),
                        targetAmount: targetAmount,
                        targetDate: targetDate,
                        goalType: selectedGoalType,
                      );

                      if (!mounted) return;
                      setState(() {
                        _isLoading = false;
                      });
                      if (success) {
                        await _refreshGoalData();
                        if (!mounted) return;
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            content: Text(localizations.goalUpdatedSuccessfully),
                            backgroundColor: Theme.of(context).colorScheme.primary,
                            behavior: SnackBarBehavior.floating,
                          ),
                        );
                      } else if (!goalProvider.errorReported) {
                        // (Not when the app already said it: a Family-mode no_family.)
                        ScaffoldMessenger.of(context).showSnackBar(
                          errorSnackBar(Theme.of(context).colorScheme, goalProvider.error ?? localizations.failedToUpdateGoal),
                        );
                      }
                    },
                    child: Text(localizations.save),
                  ),
                ),
                const SizedBox(height: 8),
                SizedBox(
                  width: double.infinity,
                  child: TextButton(
                    onPressed: () => Navigator.pop(sheetContext),
                    child: Text(localizations.dialogCancel),
                  ),
                ),
              ],
            ),
          ),
        ),
      );
  }

  void _showDeleteDialog() {
    final localizations = AppLocalizations.of(context);
    bool isDeleteLoading = false;
    final familyBook = showsFamilyBook(context, listen: false);

    showDialog(
      context: context,
      barrierDismissible: false, // Prevent dismissal while deleting
      builder: (dialogContext) => StatefulBuilder(
        builder: (context, setDialogState) => PopScope(
          canPop: !isDeleteLoading, // Back can't dismiss it mid-delete
          child: AlertDialog(
          title: Text(localizations.deleteGoal),
          content: familyBook
              ? Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(localizations.deleteGoalConfirmation),
                    const SizedBox(height: 8),
                    Text(localizations.familyDeletedListedNote, key: const ValueKey('family-deleted-note')),
                  ],
                )
              : Text(localizations.deleteGoalConfirmation),
          actions: [
            TextButton(
              onPressed: isDeleteLoading ? null : () => Navigator.pop(context),
              child: Text(localizations.dialogCancel),
            ),
            ElevatedButton(
              onPressed: isDeleteLoading
                  ? null
                  : () async {
                      setDialogState(() {
                        isDeleteLoading = true;
                      });
                      _deleteGoal(dialogContext);
                      // Don't reset loading state here as we're navigating away
                    },
              style: AppTheme.errorButton(Theme.of(context).colorScheme),
              child: isDeleteLoading
                  ? const SizedBox(
                      height: 16,
                      width: 16,
                      child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2),
                    )
                  : Text(localizations.delete),
            ),
          ],
          ),
        ),
      ),
    );
  }

  void _deleteGoal(BuildContext dialogContext) async {
    final goalProvider = Provider.of<GoalProvider>(context, listen: false);
    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);
    final localizations = AppLocalizations.of(context);
    final success = await goalProvider.deleteGoal(_currentGoal.id);

    if (success) {
      await transactionProvider.fetchBalance();
      if (dialogContext.mounted) Navigator.pop(dialogContext); // Close dialog
      if (!mounted) return;
      Navigator.pop(context, 'deleted'); // Go back to goals screen
    } else {
      if (dialogContext.mounted) Navigator.pop(dialogContext); // Close dialog
      if (!mounted) return;
      if (goalProvider.errorReported) return;
      ScaffoldMessenger.of(context).showSnackBar(
        errorSnackBar(Theme.of(context).colorScheme, goalProvider.error ?? localizations.failedToDeleteGoal),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);

    IconData goalIcon;
    switch (_currentGoal.goalType) {
      case GoalType.savings:
        goalIcon = Icons.savings_rounded;
        break;
      case GoalType.debt_reduction:
        goalIcon = Icons.money_off_rounded;
        break;
      case GoalType.large_purchase:
        goalIcon = Icons.shopping_bag_rounded;
        break;
    }

    final scheme = Theme.of(context).colorScheme;
    final canManage = canManageBudgetsGoals(context);
    final canAdd = canAddToGoal(context);
    return Scaffold(
      appBar: AppBar(
        title: Text(localizations.goalDetails),
        leading: IconButton(
          tooltip: localizations.goBack,
          icon: const Icon(Icons.arrow_back_rounded),
          onPressed: () => Navigator.pop(context, true),
        ),
        actions: [
          // Family book: admins edit and delete (nobody while read-only).
          if (canManage)
            IconButton(
              tooltip: localizations.editGoal,
              icon: Icon(Icons.edit_rounded, color: scheme.onSurfaceVariant),
              onPressed: _showEditDialog,
            ),
          if (canManage)
            IconButton(tooltip: localizations.deleteGoal, icon: Icon(Icons.delete_rounded, color: scheme.error), onPressed: _showDeleteDialog),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Read-only family: nothing can be changed, and this says why.
            if (isFamilyReadOnly(context)) ...[
              const ReadOnlyBanner(),
              const SizedBox(height: 16),
            ],
            _buildHeader(goalIcon),
            if (_currentGoal.isOverdue) ...[
              const SizedBox(height: 16),
              _buildOverdueBanner(),
            ],
            const SizedBox(height: 20),
            _buildDetailsCard(),
            const SizedBox(height: 16),
            _buildHeldFundsBanner(),
            const SizedBox(height: 20),

            // Action Button
            // A member (family book) can only add money, so an achieved goal has
            // nothing for them; nobody can add while the family is read-only.
            if (canAdd && (_currentGoal.status == GoalStatus.active || (canManage && _currentGoal.currentAmount > 0))) ...[
              SizedBox(
                width: double.infinity,
                child: ElevatedButton.icon(
                  onPressed: _isLoading || _isContributing ? null : _showManageFundsSheet,
                  icon: const Icon(Icons.account_balance_wallet_rounded),
                  label: Text(canManage ? localizations.manageFunds : localizations.addMoney),
                ),
              ),
              const SizedBox(height: 20),
            ],

            // Who added or took out money, and when (everyone can read it). Last, so a
            // long history never pushes the money button below the fold.
            GoalHistorySection(key: _historyKey, goal: _currentGoal),
          ],
        ),
      ),
    );
  }

  Widget _buildHeader(IconData goalIcon) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final achieved = _currentGoal.status == GoalStatus.achieved;
    final accent = AppTheme.accentFor(context);
    final onHeroMuted = AppTheme.jadeLabelFor(context);

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(color: scheme.primaryContainer, borderRadius: BorderRadius.circular(24)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // The goal is reached: Ko Toe Pwar with the trophy, above the
          // ACHIEVED header.
          if (achieved) ...[
            Center(
              child: Mascot(
                MascotPose.trophyJoy,
                motion: MascotMotion.trophy,
                size: mascotSizeFor(context, 160),
              ),
            ),
            const SizedBox(height: 8),
            Center(
              child: Text(
                localizations.mascotGoalDone,
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: scheme.onPrimaryContainer),
              ),
            ),
            const SizedBox(height: 16),
          ],
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(color: scheme.surface, shape: BoxShape.circle),
                child: Icon(goalIcon, color: accent, size: 24),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      _currentGoal.name,
                      style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: scheme.onPrimaryContainer),
                    ),
                    const SizedBox(height: 2),
                    // Overdue: just the category. The OVERDUE badge and the
                    // red banner below already say it and when it was due.
                    Text(
                      _currentGoal.targetDate != null && !_currentGoal.isOverdue
                          ? '${localizations.goalTypeLabel(_currentGoal.goalType).toUpperCase()} · ${localizations.dueDatePrefix} ${AppDates.full(context, _currentGoal.targetDate!)}'
                          : localizations.goalTypeLabel(_currentGoal.goalType).toUpperCase(),
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: onHeroMuted),
                    ),
                  ],
                ),
              ),
              if (achieved)
                StatusPill(label: localizations.achieved.toUpperCase(), background: scheme.primary, foreground: Colors.white)
              else if (_currentGoal.isOverdue)
                StatusPill(
                  label: localizations.goalOverdue.toUpperCase(),
                  background: scheme.errorContainer,
                  foreground: scheme.onErrorContainer,
                ),
            ],
          ),
          const SizedBox(height: 18),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Flexible(
                child: Text(
                  _currentGoal.displayCurrentAmount,
                  style: AppTheme.money(32, weight: FontWeight.w800, color: scheme.onPrimaryContainer),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              const SizedBox(width: 8),
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Text(
                  localizations.ofAmount(_currentGoal.displayTargetAmount),
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: onHeroMuted),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          ProgressMeter(value: _currentGoal.progressPercentage / 100, height: 8, onHero: true, overrideColor: accent),
          const SizedBox(height: 8),
          // Flexible: in Myanmar the two halves don't fit one line at 360 px.
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Flexible(
                child: Text(
                  '${_currentGoal.progressLabel} ${localizations.completed}',
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: onHeroMuted),
                ),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: Text(
                  localizations.amountToGo(_currentGoal.displayRemainingAmount),
                  textAlign: TextAlign.end,
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: onHeroMuted),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildDetailsCard() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    // Order and rows match the mockup's info card exactly (target, saved,
    // remaining, currency, created). The target date is deliberately left
    // out here — it's already shown in the header subtitle above, and
    // repeating it made the card redundant with the mockup's leaner list.
    // Achieved date is appended as a genuinely new fact for achieved goals.
    final rows = <Widget>[
      _infoRow(localizations.targetAmount, _currentGoal.displayTargetAmount),
      _infoRow(localizations.currentAmount, _currentGoal.displayCurrentAmount),
      _infoRow(localizations.remaining, _currentGoal.displayRemainingAmount),
      _infoRow(localizations.currency, _currentGoal.currency.labelFor(Localizations.localeOf(context).languageCode), muted: true),
      _infoRow(localizations.created, AppDates.full(context, _currentGoal.createdAt), muted: true),
      if (_currentGoal.achievedAt != null)
        _infoRow(localizations.achieved, AppDates.full(context, _currentGoal.achievedAt!), muted: true),
    ];

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(localizations.goalInformation, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 12),
            for (var i = 0; i < rows.length; i++) ...[
              rows[i],
              if (i != rows.length - 1) ...[
                const SizedBox(height: 12),
                Container(height: 1, color: scheme.outlineVariant),
                const SizedBox(height: 12),
              ],
            ],
          ],
        ),
      ),
    );
  }

  // Mockup labels are full-strength ink at weight 600 (not muted, unlike
  // most "label" text elsewhere) and values are weight 700 — only the
  // Currency/Created (and Achieved) rows use the muted ink-3 tone for
  // their value, per the prototype's info card.
  Widget _infoRow(String label, String value, {bool muted = false}) {
    final scheme = Theme.of(context).colorScheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Expanded(
          child: Text(
            label,
            style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurface),
          ),
        ),
        const SizedBox(width: 12),
        Flexible(
          child: Text(
            value,
            style: TextStyle(
              fontSize: 14,
              fontWeight: FontWeight.w700,
              color: muted ? scheme.onSurfaceVariant : scheme.onSurface,
            ),
            textAlign: TextAlign.right,
            overflow: TextOverflow.ellipsis,
          ),
        ),
      ],
    );
  }

  /// Shown for active goals whose target date has passed: explains it and
  /// offers to extend the date (opens the edit sheet).
  Widget _buildOverdueBanner() {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    return Container(
      key: const ValueKey('goal-overdue-banner'),
      padding: const EdgeInsets.fromLTRB(16, 14, 8, 14),
      decoration: BoxDecoration(color: scheme.errorContainer, borderRadius: BorderRadius.circular(16)),
      child: Row(
        children: [
          Icon(Icons.schedule_rounded, color: scheme.onErrorContainer),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  localizations.goalOverdueWasDue(AppDates.compactDay(context, _currentGoal.targetDate!)),
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onErrorContainer),
                ),
                const SizedBox(height: 2),
                Text(
                  localizations.goalOverdueHint,
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onErrorContainer, height: 1.4),
                ),
              ],
            ),
          ),
          // Extending the date is an edit: admins only in a family book.
          if (canManageBudgetsGoals(context))
            TextButton(
              onPressed: _isLoading ? null : _showEditDialog,
              style: TextButton.styleFrom(foregroundColor: scheme.onErrorContainer),
              child: Text(localizations.goalExtendDate),
            ),
        ],
      ),
    );
  }

  Widget _buildHeldFundsBanner() {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
      decoration: BoxDecoration(color: scheme.tertiaryContainer, borderRadius: BorderRadius.circular(16)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            localizations.moneyHeldNotSpendable,
            style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onTertiaryContainer),
          ),
          const SizedBox(height: 4),
          Text(
            localizations.heldFundsExplanation,
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onTertiaryContainer, height: 1.4),
          ),
        ],
      ),
    );
  }
}

/// The Manage funds sheet: an amount to add to [goal] or take out of it, sent
/// by [onSubmit], which closes the sheet or calls [_ManageFundsSheetState.showRefusal].
class _ManageFundsSheet extends StatefulWidget {
  const _ManageFundsSheet({
    required this.goal,
    required this.canAdd,
    required this.canWithdraw,
    required this.title,
    required this.onSubmit,
  });

  final Goal goal;
  final bool canAdd;
  final bool canWithdraw;
  final String title;
  final Future<void> Function(_ManageFundsSheetState sheet, double amount, bool isAdd) onSubmit;

  @override
  State<_ManageFundsSheet> createState() => _ManageFundsSheetState();
}

class _ManageFundsSheetState extends State<_ManageFundsSheet> with SaveGuard {
  final _amount = TextEditingController();
  late bool _isAdd = widget.canAdd;
  String? _amountError;
  String? _refusal;

  @override
  void dispose() {
    _amount.dispose();
    super.dispose();
  }

  void _clearErrors() => setState(() => _amountError = _refusal = null);

  void _setMode(bool isAdd) => setState(() {
        _isAdd = isAdd;
        _refusal = null;
      });

  /// Says why the amount was refused; false when the sheet is already closed.
  bool showRefusal(String reason) {
    if (!mounted || !(ModalRoute.of(context)?.isActive ?? false)) return false;
    setState(() => _refusal = reason);
    return true;
  }

  Future<void> _submit() async {
    final localizations = AppLocalizations.of(context);
    final typed = _amount.text.trim();
    // All of what the goal holds can be taken out, whatever its decimals.
    final read = readTypedAmount(typed, widget.goal.currency, localizations,
        stored: _isAdd ? null : widget.goal.currentAmount);
    final amount = read.value;
    if (amount == null) {
      setState(() => _amountError = typed.isEmpty ? localizations.validationAmountRequired : read.problem);
      return;
    }
    _clearErrors();
    await widget.onSubmit(this, amount, _isAdd);
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final goal = widget.goal;
    final scheme = Theme.of(context).colorScheme;
    final balanceProvider = Provider.of<TransactionProvider>(context);
    // What can be moved: added from the money at hand, taken out of what the
    // goal holds. Null: the balance is not known (that is not zero).
    final available =
        _isAdd ? balanceProvider.balanceIn(goal.currency)?.availableBalance : goal.currentAmount;
    final availableStyle = TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant);

    // Mockup's segmented control tracks/thumbs use `--seg-track` /
    // `--seg-thumb`, which are NOT the generic `--track`/card tokens —
    // in dark mode `--seg-track` equals `--surface` (not `--track`)
    // and `--seg-thumb` equals `--divider` (not `--surface`). Using
    // the generic tokens here made the track glow light-grey and the
    // selected thumb disappear against it in dark mode.
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final segTrackColor = isDark ? scheme.surface : AppTheme.trackFor(context);
    final segThumbColor = isDark ? scheme.outlineVariant : Colors.white;

    // Quick-amount presets, mirroring the mockup's `fundQuick` chips.
    // Add: shares of what the goal still needs, never more than what is
    // available to move (when that is known; the server checks anyway).
    // Withdraw: of what the goal currently holds.
    final stillNeeded = goal.targetAmount - goal.currentAmount;

    // Scrollable so the open keyboard can't push it into an overflow.
    return FormGuard(
      saving: isSaving,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(widget.title, style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 4),
            if (available == null && !balanceProvider.balanceFailedIn(goal.currency))
              Wrap(
                children: [
                  Text('${localizations.available}: ', style: availableStyle),
                  AmountPlaceholder(style: availableStyle, spoken: true),
                ],
              )
            else
              Text(
                '${localizations.available}: '
                '${available == null ? unknownAmount : formatMoney(available, goal.currency)}',
                style: availableStyle,
              ),
            if (widget.canAdd && widget.canWithdraw) ...[
              const SizedBox(height: 18),
              Container(
                padding: const EdgeInsets.all(4),
                decoration: BoxDecoration(color: segTrackColor, borderRadius: BorderRadius.circular(12)),
                child: Row(
                  children: [
                    Expanded(
                      child: GestureDetector(
                        onTap: isSaving ? null : () => _setMode(true),
                        child: Container(
                          padding: const EdgeInsets.symmetric(vertical: 10),
                          decoration: BoxDecoration(
                            color: _isAdd ? segThumbColor : Colors.transparent,
                            borderRadius: BorderRadius.circular(9),
                          ),
                          alignment: Alignment.center,
                          child: Text(
                            localizations.add,
                            style: TextStyle(
                              fontSize: 14,
                              fontWeight: FontWeight.w600,
                              color: _isAdd ? AppTheme.accentFor(context) : scheme.onSurfaceVariant,
                            ),
                          ),
                        ),
                      ),
                    ),
                    Expanded(
                      child: GestureDetector(
                        onTap: isSaving ? null : () => _setMode(false),
                        child: Container(
                          padding: const EdgeInsets.symmetric(vertical: 10),
                          decoration: BoxDecoration(
                            color: !_isAdd ? segThumbColor : Colors.transparent,
                            borderRadius: BorderRadius.circular(9),
                          ),
                          alignment: Alignment.center,
                          child: Text(
                            localizations.withdraw,
                            style: TextStyle(
                              fontSize: 14,
                              fontWeight: FontWeight.w600,
                              color: !_isAdd ? scheme.error : scheme.onSurfaceVariant,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 20),
            // Mockup shows the amount as a single giant centered number
            // (`{{ fundAmountStr }}`, 36/800) rather than a conventional
            // labeled field — this keeps the real TextField (so typing,
            // validation and parsing are untouched) but styles it to
            // match that look.
            TextField(
              controller: _amount,
              keyboardType: TextInputType.numberWithOptions(decimal: true),
              inputFormatters: const [AmountDigitsFormatter()],
              enabled: !isSaving,
              autofocus: true,
              textAlign: TextAlign.center,
              style: AppTheme.money(36, weight: FontWeight.w800, color: scheme.onSurface),
              decoration: InputDecoration(
                filled: false,
                border: InputBorder.none,
                enabledBorder: InputBorder.none,
                focusedBorder: InputBorder.none,
                contentPadding: const EdgeInsets.symmetric(vertical: 8),
                errorText: _amountError,
                errorMaxLines: 10,
                errorBorder: InputBorder.none,
                focusedErrorBorder: InputBorder.none,
                hintText: '0',
                hintStyle: AppTheme.money(36, weight: FontWeight.w800, color: AppTheme.hintFor(context)),
                prefixText: '${goal.currency.symbol} ',
                prefixStyle: TextStyle(fontSize: 20, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
              ),
              onChanged: (_) {
                if (_amountError != null || _refusal != null) _clearErrors();
              },
            ),
            const SizedBox(height: 16),
            Row(
              children: [0.25, 0.5, 1.0].map((frac) {
                final amount = _isAdd
                    ? math.min(stillNeeded * frac, available ?? double.infinity)
                    : goal.currentAmount * frac;
                final text = formatAmountWithin(math.max(amount, 0), goal.currency);
                final label = frac == 1.0 ? '100%' : '${(frac * 100).round()}%';
                final enabled = !isSaving && double.parse(text) > 0;
                return Expanded(
                  child: Padding(
                    padding: EdgeInsets.only(right: frac == 1.0 ? 0 : 8),
                    child: OutlinedButton(
                      onPressed: enabled
                          ? () => setState(() {
                                _amount.text = text;
                                _amountError = _refusal = null;
                              })
                          : null,
                      style: OutlinedButton.styleFrom(
                        foregroundColor: scheme.onSurface,
                        side: BorderSide(color: scheme.outline),
                        padding: const EdgeInsets.symmetric(vertical: 12),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      ),
                      child: Text(label, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
                    ),
                  ),
                );
              }).toList(),
            ),
            if (_refusal != null) ...[
              const SizedBox(height: 14),
              Text(_refusal!, style: TextStyle(fontSize: 13, color: scheme.error, height: 1.4)),
            ],
            const SizedBox(height: 18),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton(
                onPressed: isSaving ? null : () => guardSave(_submit),
                style: _isAdd ? null : AppTheme.errorButton(scheme),
                child: isSaving
                    ? const SizedBox(
                        height: 20,
                        width: 20,
                        child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2),
                      )
                    : Text(_isAdd ? localizations.add : localizations.withdraw),
              ),
            ),
            const SizedBox(height: 8),
            SizedBox(
              width: double.infinity,
              child: TextButton(
                onPressed: isSaving ? null : () => Navigator.pop(context),
                child: Text(localizations.dialogCancel),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
