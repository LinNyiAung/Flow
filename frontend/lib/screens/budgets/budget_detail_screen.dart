import 'package:frontend/utils/money.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/screens/budgets/edit_budget_screen.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/family_permissions.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:provider/provider.dart';
import '../../models/budget.dart';
import '../../providers/budget_provider.dart';

import '../../services/localization_service.dart';

class BudgetDetailScreen extends StatefulWidget {
  final Budget budget;

  BudgetDetailScreen({required this.budget});

  @override
  _BudgetDetailScreenState createState() => _BudgetDetailScreenState();
}

class _BudgetDetailScreenState extends State<BudgetDetailScreen> with CategoryIconsRefresh {
  late Budget _budget;
  bool _isRefreshing = false;
  bool _isDeleting = false;

  @override
  void initState() {
    super.initState();
    _budget = widget.budget;
    _refreshBudget();
  }

  Future<void> _refreshBudget() async {
    setState(() => _isRefreshing = true);

    final budgetProvider = Provider.of<BudgetProvider>(context, listen: false);

    // Ask the backend to recompute this budget's spent/remaining figures from
    // the latest transactions (POST /budgets/{id}/refresh) before pulling the
    // now-current record. This runs automatically on load and on pull-to-
    // refresh — there is no user-facing "refresh" button.
    // Family book: the server lets only admins ask for this (and not while
    // read-only); everyone else just reads the current record.
    if (canManageBudgetsGoals(context, listen: false)) await budgetProvider.refreshBudget(_budget.id);
    final updatedBudget = await budgetProvider.getBudget(_budget.id);
    // The user may have left the screen while the refresh was in flight.
    if (!mounted) return;

    setState(() {
      if (updatedBudget != null) _budget = updatedBudget;
      _isRefreshing = false;
    });
  }

  void _showDeleteConfirmation() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        return StatefulBuilder(
          builder: (sheetContext, setSheetState) {
            return Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 52,
                  height: 52,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: scheme.errorContainer,
                    shape: BoxShape.circle,
                  ),
                  child: Icon(Icons.delete_rounded, color: scheme.error, size: 26),
                ),
                const SizedBox(height: 14),
                Text(
                  '${localizations.deleteBudget}?',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 8),
                Text(
                  localizations.deleteBudgetAlert,
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w500,
                    color: scheme.onSurfaceVariant,
                    height: 1.5,
                  ),
                ),
                if (showsFamilyBook(context, listen: false)) ...[
                  const SizedBox(height: 8),
                  Text(
                    localizations.familyDeletedListedNote,
                    key: const ValueKey('family-deleted-note'),
                    style: TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w500,
                      color: scheme.onSurfaceVariant,
                      height: 1.5,
                    ),
                  ),
                ],
                const SizedBox(height: 20),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    style: AppTheme.errorButton(scheme),
                    onPressed: _isDeleting
                        ? null
                        : () async {
                            setSheetState(() {
                              _isDeleting = true;
                            });
                            setState(() {
                              _isDeleting = true;
                            });

                            await _deleteBudget(sheetContext);

                            if (mounted) {
                              setState(() {
                                _isDeleting = false;
                              });
                            }
                          },
                    child: _isDeleting
                        ? const SizedBox(
                            width: 20,
                            height: 20,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              valueColor: AlwaysStoppedAnimation<Color>(Colors.white),
                            ),
                          )
                        : Text(localizations.delete),
                  ),
                ),
                const SizedBox(height: 8),
                SizedBox(
                  width: double.infinity,
                  child: TextButton(
                    onPressed: _isDeleting ? null : () => Navigator.pop(sheetContext),
                    child: Text(localizations.dialogCancel),
                  ),
                ),
              ],
            );
          },
        );
      },
    );
  }

  /// Deletes the budget, then returns to the caller exactly once. Closes
  /// this confirmation sheet on its own route, and — only on success — pops
  /// this screen with [_deletedResultValue] so `budgets_screen.dart` (which
  /// awaits `Navigator.push(...)`) sees the result and shows its own
  /// confirmation. Previously this popped twice — once here with a result,
  /// then again unconditionally in the caller — which silently discarded
  /// the result (and the localized value used for it didn't match the
  /// literal the list screen checked for outside English anyway).
  static const String _deletedResultValue = 'deleted';

  Future<void> _deleteBudget(BuildContext sheetContext) async {
    final budgetProvider = Provider.of<BudgetProvider>(context, listen: false);
    final success = await budgetProvider.deleteBudget(_budget.id);
    if (sheetContext.mounted) Navigator.pop(sheetContext);
    if (!mounted) return;
    final localizations = AppLocalizations.of(context);

    if (success) {
      Navigator.pop(context, _deletedResultValue);
    } else {
      // Skipped when the app already said it (a Family-mode no_family).
      if (!budgetProvider.errorReported) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(budgetProvider.error ?? localizations.failedToDeleteBudget)),
        );
      }
    }
  }

  // Budget start/end are calendar dates (local midnight of the first and the
  // last day), compared with the local DateTime.now(). The budget runs
  // through the whole of its last day.
  String _calculateDaysRemaining() {
    final now = DateTime.now();
    final startDate = _budget.startDate;
    final localizations = AppLocalizations.of(context);

    if (now.isBefore(startDate)) {
      final daysUntilStart = startDate.difference(now).inDays;
      return '${localizations.startsInDaysPrefix} $daysUntilStart ${localizations.daysSuffix}';
    }

    if (_budget.hasEndedAt(now)) {
      final daysEnded = now.difference(_budget.endsAt).inDays;
      return '${localizations.endedDaysAgoPrefix} $daysEnded${localizations.daysAgoSuffix}';
    }

    return '${_budget.daysLeftOn(now)} ${localizations.daysRemainingSuffix}';
  }

  // Same three states as _calculateDaysRemaining(), but without repeating the
  // verb the info row's own label ("Starts In" / "Ended" / "Days Remaining")
  // already says — used only there, to avoid rows reading like "Days
  // Remaining: 20 days remaining".
  String _daysRemainingValueOnly() {
    final now = DateTime.now();
    final startDate = _budget.startDate;

    final localizations = AppLocalizations.of(context);

    if (now.isBefore(startDate)) {
      return localizations.daysCount(startDate.difference(now).inDays);
    }
    if (_budget.hasEndedAt(now)) {
      return localizations.daysAgoCount(now.difference(_budget.endsAt).inDays);
    }
    return localizations.daysCount(_budget.daysLeftOn(now));
  }

  String _getBudgetStatusLabel() {
    final now = DateTime.now();
    final startDate = _budget.startDate;
    final localizations = AppLocalizations.of(context);

    if (now.isBefore(startDate)) {
      return localizations.startsIn;
    } else if (_budget.hasEndedAt(now)) {
      return localizations.ended;
    } else {
      return localizations.daysRemaining;
    }
  }

  void _navigateToEditBudget() async {
    final result = await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => EditBudgetScreen(budget: _budget)),
    );

    if (result == true) {
      await _refreshBudget();
    }
  }

  Color _getStatusColor() {
    if (_budget.isUpcoming) {
      return AppTheme.infoFor(context);
    }

    final scheme = Theme.of(context).colorScheme;
    switch (_budget.displayStatus) {
      case BudgetStatus.exceeded:
        return scheme.error;
      case BudgetStatus.completed:
        return scheme.onSurfaceVariant;
      case BudgetStatus.upcoming:
        return AppTheme.infoFor(context);
      default:
        // Not scheme.primary: in dark that's a button fill, nearly the hero's
        // own colour, so the progress bar and icon vanished.
        return AppTheme.accentFor(context);
    }
  }

  String _getStatusLabel() {
    final localizations = AppLocalizations.of(context);
    if (_budget.isUpcoming) {
      return localizations.upcoming;
    }
    // Same wording as the Budgets list badge when only categories are over.
    if (_budget.onlyCategoriesOver) {
      return localizations.categoriesOverBadge(_budget.categoriesOver.length);
    }

    return localizations.budgetStatusBadge(_budget.displayStatus);
  }

  @override
  Widget build(BuildContext context) {
    final statusColor = _getStatusColor();
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    // Family mode: edit and delete are for admins (and nobody while read-only).
    final canManage = canManageBudgetsGoals(context);

    return Scaffold(
      appBar: AppBar(
        title: Text(localizations.budgetDetails),
        leading: IconButton(
          tooltip: localizations.goBack,
          icon: const Icon(Icons.arrow_back_rounded),
          onPressed: () => Navigator.pop(context),
        ),
        actions: [
          if (canManage)
          IconButton(
            tooltip: localizations.editBudget,
            icon: const Icon(Icons.edit_rounded),
            onPressed: _isDeleting ? null : () => _navigateToEditBudget(),
          ),
          if (canManage)
          IconButton(
            tooltip: localizations.deleteBudget,
            icon: _isDeleting
                ? SizedBox(
                    width: 20,
                    height: 20,
                    child: CircularProgressIndicator(
                      strokeWidth: 2,
                      valueColor: AlwaysStoppedAnimation<Color>(scheme.error),
                    ),
                  )
                : Icon(Icons.delete_rounded, color: scheme.error),
            onPressed: _isDeleting ? null : _showDeleteConfirmation,
          ),
        ],
      ),
      body: Column(
        children: [
          if (_isRefreshing) LinearProgressIndicator(minHeight: 2, color: AppTheme.accentFor(context)),
          Expanded(child: _buildBody(context, scheme, statusColor, localizations)),
        ],
      ),
    );
  }

  Widget _buildBody(
    BuildContext context,
    ColorScheme scheme,
    Color statusColor,
    AppLocalizations localizations,
  ) {
    return RefreshIndicator(
        onRefresh: _refreshBudget,
        color: AppTheme.accentFor(context),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 100),
          children: [
            // Hero overview card
            Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                color: scheme.primaryContainer,
                borderRadius: BorderRadius.circular(24),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 44,
                        height: 44,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(color: scheme.surface, shape: BoxShape.circle),
                        // Category icon, not a status icon — the StatusPill
                        // to the right of this row already says ACTIVE /
                        // EXCEEDED / etc., so an icon repeating that (e.g.
                        // the same trending-up glyph on every active budget)
                        // just looks identical across every budget's detail.
                        child: Icon(iconForCategoryName(_budget.name), color: statusColor, size: 24),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              _budget.name,
                              style: TextStyle(
                                fontSize: 18,
                                fontWeight: FontWeight.w700,
                                color: scheme.onPrimaryContainer,
                              ),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            const SizedBox(height: 2),
                            Text(
                              '${localizations.budgetPeriodLabel(_budget.period).toUpperCase()} · ${_calculateDaysRemaining()}',
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w600,
                                color: scheme.onPrimaryContainer.withValues(alpha: 0.82),
                              ),
                            ),
                          ],
                        ),
                      ),
                      StatusPill(
                        label: _getStatusLabel(),
                        background: scheme.surface,
                        foreground: statusColor,
                      ),
                    ],
                  ),
                  if (_budget.description != null) ...[
                    const SizedBox(height: 10),
                    Text(
                      _budget.description!,
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w500,
                        color: AppTheme.jadeLabelFor(context),
                      ),
                    ),
                  ],
                  const SizedBox(height: 18),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.baseline,
                    textBaseline: TextBaseline.alphabetic,
                    children: [
                      Text(
                        _budget.displayTotalSpent,
                        style: AppTheme.money(32, weight: FontWeight.w800, color: scheme.onPrimaryContainer),
                      ),
                      const SizedBox(width: 8),
                      // Flexible: large amounts (e.g. MMK) wrap instead of
                      // overflowing at phone widths.
                      Flexible(
                        child: Text(
                          localizations.ofAmount(_budget.displayTotalBudget),
                          style: TextStyle(
                            fontSize: 14,
                            fontWeight: FontWeight.w600,
                            color: scheme.onPrimaryContainer.withValues(alpha: 0.82),
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  ProgressMeter(
                    value: _budget.percentageUsed / 100,
                    height: 8,
                    onHero: true,
                    overrideColor: statusColor,
                  ),
                  const SizedBox(height: 8),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Flexible(
                        child: Text(
                          '${_budget.percentageUsed.toStringAsFixed(0)}% ${localizations.used}',
                          style: TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                            color: scheme.onPrimaryContainer.withValues(alpha: 0.82),
                          ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Flexible(
                        child: Text(
                          _budget.isTotalOver
                              ? localizations.overByAmount(
                                  formatMoney(_budget.totalSpent - _budget.totalBudget, _budget.currency))
                              : '${localizations.remaining}: ${_budget.displayRemainingBudget}',
                          style: TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                            color: _budget.isTotalOver ? scheme.error : scheme.onPrimaryContainer,
                          ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          textAlign: TextAlign.right,
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),

            // Over-limit / near-limit banners. "Exceeded" because of some
            // categories only (total within cap) names those categories.
            if (_budget.onlyCategoriesOver) ...[
              const SizedBox(height: 16),
              _buildBanner(
                icon: Icons.warning_rounded,
                iconColor: scheme.error,
                background: scheme.errorContainer,
                titleColor: scheme.onErrorContainer,
                title: localizations.categoriesOverTitle(_budget.categoriesOver.length),
                body: localizations.categoriesOverBody(
                  _budget.categoriesOver.length,
                  _budget.categoriesOver.map((c) => c.labelIn(AppLocalizations.of(context).locale.languageCode)).join(', '),
                ),
              ),
            ] else if (_budget.displayStatus == BudgetStatus.exceeded) ...[
              const SizedBox(height: 16),
              _buildBanner(
                icon: Icons.warning_rounded,
                iconColor: scheme.error,
                background: scheme.errorContainer,
                titleColor: scheme.onErrorContainer,
                title: localizations.budgetExceeded,
                body: localizations.budgetExceededAlert,
              ),
            ] else if (_budget.percentageUsed > 80) ...[
              const SizedBox(height: 16),
              _buildBanner(
                icon: Icons.info_rounded,
                iconColor: scheme.tertiary,
                background: scheme.tertiaryContainer,
                titleColor: scheme.onTertiaryContainer,
                title: localizations.approachingBudgetLimit,
                body: localizations.approachingBudgetBody(_budget.percentageUsed.toStringAsFixed(0)),
              ),
            ],

            // Auto-create explanations
            if (_budget.isAutoCreated) ...[
              const SizedBox(height: 16),
              _buildAutoRow(
                title: _budget.autoCreateWithAi
                    ? localizations.budgetWasAutomaticallyCreatedAi
                    : localizations.budgetWasAutomaticallyCreatedPrevious,
              ),
            ],

            if (_budget.autoCreateEnabled) ...[
              const SizedBox(height: 16),
              _buildAutoRow(
                title: localizations.autoCreateEnabled,
                subtitle: _budget.autoCreateWithAi
                    ? localizations.nextBudgetWillBeAiOptimized
                    : localizations.nextBudgetWillUseSameAmounts,
              ),
            ],

            // Upcoming / ended notices
            if (_budget.isUpcoming) ...[
              const SizedBox(height: 16),
              _buildBanner(
                icon: Icons.info_outline_rounded,
                iconColor: AppTheme.infoFor(context),
                background: AppTheme.infoContainerFor(context),
                titleColor: AppTheme.infoFor(context),
                title:
                    '${localizations.budgetWillStartOnPrefix} ${AppDates.full(context, _budget.startDate)}${localizations.noSpendingTrackedYetSuffix}',
                body: null,
              ),
            ] else if (!_budget.isActive &&
                _budget.hasEndedAt(DateTime.now())) ...[
              const SizedBox(height: 16),
              _buildBanner(
                icon: Icons.check_circle_rounded,
                iconColor: scheme.onSurfaceVariant,
                background: scheme.secondaryContainer,
                titleColor: scheme.onSurface,
                title: '${localizations.budgetEndedOnPrefix} ${AppDates.full(context, _budget.endDate)}',
                body: null,
              ),
            ],

            const SizedBox(height: 20),

            // Period info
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
                  _buildInfoRow(
                    Icons.event_available_rounded,
                    localizations.startDate,
                    AppDates.full(context, _budget.startDate),
                  ),
                  const Divider(height: 1, indent: 52),
                  _buildInfoRow(
                    Icons.event_busy_rounded,
                    localizations.endDateNoOp,
                    AppDates.full(context, _budget.endDate),
                  ),
                  const Divider(height: 1, indent: 52),
                  _buildInfoRow(
                    Icons.timelapse_rounded,
                    _getBudgetStatusLabel(),
                    _daysRemainingValueOnly(),
                  ),
                ],
              ),
            ),

            const SizedBox(height: 24),

            // Category caps
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Flexible(
                  child: Text(
                    localizations.categoryBudgets,
                    style: Theme.of(context).textTheme.titleMedium,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(width: 8),
                Flexible(
                  child: Text(
                    localizations.categoriesCount(_budget.categoryBudgets.length),
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    textAlign: TextAlign.right,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            ..._budget.categoryBudgets.map((catBudget) => _buildCategoryCard(catBudget, localizations)),
          ],
        ),
    );
  }

  Widget _buildBanner({
    required IconData icon,
    required Color iconColor,
    required Color background,
    required Color titleColor,
    required String title,
    String? body,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      decoration: BoxDecoration(color: background, borderRadius: BorderRadius.circular(16)),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: iconColor, size: 22),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: titleColor),
                ),
                if (body != null) ...[
                  const SizedBox(height: 3),
                  Text(
                    body,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: titleColor, height: 1.5),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildAutoRow({required String title, String? subtitle}) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      decoration: BoxDecoration(
        color: Theme.of(context).cardTheme.color,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [
          BoxShadow(color: Theme.of(context).cardTheme.shadowColor ?? const Color(0x14101815), blurRadius: 8, offset: Offset(0, 1)),
        ],
      ),
      child: Row(
        children: [
          Icon(Icons.autorenew_rounded, color: AppTheme.accentFor(context), size: 22),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onSurface)),
                if (subtitle != null) ...[
                  const SizedBox(height: 2),
                  Text(subtitle, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant)),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildInfoRow(IconData icon, String label, String value) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      child: Row(
        children: [
          Icon(icon, color: scheme.onSurfaceVariant, size: 22),
          const SizedBox(width: 14),
          Expanded(
            child: Text(label, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurface)),
          ),
          Flexible(
            child: Text(
              value,
              style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              textAlign: TextAlign.right,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildCategoryCard(CategoryBudget catBudget, AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    // Spent above the cap by an amount that shows (whole kyat for MMK):
    // "Over by $X" and EXCEEDED in the error colour instead of a negative
    // "Remaining", and never "Over by Ks0".
    final overCap = catBudget.isOverIn(_budget.currency);
    final statusColor = overCap
        ? scheme.error
        : catBudget.percentageUsed > 80
        ? scheme.tertiary
        // Not scheme.primary: in dark it's 1.8:1 on the icon's
        // secondaryContainer and 3.2:1 as text on the card.
        : AppTheme.accentFor(context);

    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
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
              Container(
                width: 32,
                height: 32,
                alignment: Alignment.center,
                decoration: BoxDecoration(color: Theme.of(context).colorScheme.secondaryContainer, shape: BoxShape.circle),
                child: Icon(CategoryIconDirectory.iconFor(catBudget.mainId, catBudget.label), color: statusColor, size: 18),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  catBudget.labelIn(AppLocalizations.of(context).locale.languageCode),
                  style: TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: Theme.of(context).colorScheme.onSurface,
                  ),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              if (overCap) ...[
                StatusPill(
                  label: localizations.exceeded.toUpperCase(),
                  background: scheme.errorContainer,
                  foreground: scheme.error,
                  dense: true,
                ),
                const SizedBox(width: 8),
              ],
              Text(
                '${catBudget.percentageUsed.toStringAsFixed(0)}%',
                style: AppTheme.money(13, weight: FontWeight.w700, color: statusColor),
              ),
            ],
          ),
          const SizedBox(height: 12),
          ProgressMeter(value: catBudget.percentageUsed / 100, overrideColor: statusColor),
          const SizedBox(height: 8),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Flexible(
                child: Text(
                  '${formatMoney(catBudget.spentAmount, _budget.currency)} / ${formatMoney(catBudget.allocatedAmount, _budget.currency)}',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w500,
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: Text(
                  overCap
                      ? localizations.overByAmount(
                          formatMoney(catBudget.spentAmount - catBudget.allocatedAmount, _budget.currency))
                      : '${localizations.remaining}: ${formatMoney(catBudget.allocatedAmount - catBudget.spentAmount, _budget.currency)}',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: overCap ? scheme.error : statusColor,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  textAlign: TextAlign.right,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
