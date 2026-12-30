import 'package:frontend/utils/money.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/utils/safe_markdown.dart';
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/screens/transactions/move_detail_view.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/utils/entry_account_note.dart';
import 'package:frontend/utils/move_route.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/budgets/budget_detail_screen.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/services/notification_event_bus.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/widgets/amount_placeholder.dart';
import 'package:frontend/widgets/announcement_banner.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/widgets/app_logo.dart';
import 'package:frontend/widgets/blocking_progress.dart';
import 'package:frontend/widgets/book_switch.dart';
import 'package:frontend/widgets/read_only_banner.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:frontend/widgets/error_snack_bar.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/notification_bell.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:frontend/widgets/spending_pace_card.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:frontend/widgets/stat_tile.dart';
import 'package:lottie/lottie.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../../providers/auth_provider.dart';
import '../../providers/transaction_provider.dart';
import '../../providers/budget_provider.dart';
import '../../models/transaction.dart';
import '../../models/budget.dart';
import '../../models/goal.dart';
import '../transactions/add_transaction_screen.dart';
import '../transactions/edit_transaction_screen.dart'; // Import for editing
import '../../widgets/app_drawer.dart'; // Import the drawer widget
import 'package:frontend/services/responsive_helper.dart';
import 'package:frontend/utils/book_currency.dart';


class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  _HomeScreenState createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> with CategoryIconsRefresh {
  StreamSubscription? _notificationSubscription;
  final GlobalKey<ScaffoldState> _scaffoldKey =
      GlobalKey<ScaffoldState>(); // Key for the Scaffold to open the drawer

  // Currency the hero balance was last loaded in; see didChangeDependencies.
  Currency? _balanceCurrency;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    // Reload the balance when the book's currency changes (the default
    // currency in Settings, or the family's once it is known), so Home
    // doesn't keep showing the old currency until a pull-to-refresh.
    final currency = bookCurrency(context);
    if (_balanceCurrency != null && currency != _balanceCurrency) {
      Provider.of<TransactionProvider>(context, listen: false).fetchBalance(currency: currency);
    }
    _balanceCurrency = currency;
  }

  @override
  void initState() {
    super.initState();
    // Fetch initial data when the screen loads
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _refreshData(); // Fetch transactions and balance

      // NEW: Listen for notification events
      final notificationProvider = Provider.of<NotificationProvider>(
        context,
        listen: false,
      );
      _notificationSubscription = NotificationEventBus().onNotificationReceived
          .listen((_) {
            if (mounted) notificationProvider.fetchUnreadCount();
          });
    });
  }

  // ADD THIS METHOD
  @override
  void dispose() {
    _notificationSubscription?.cancel();
    super.dispose();
  }

  // Function to refresh data (pull-to-refresh and initial load)
  Future<void> _refreshData() async {
    final transactionProvider = Provider.of<TransactionProvider>(
      context,
      listen: false,
    );
    final goalProvider = Provider.of<GoalProvider>(context, listen: false);
    final notificationProvider = Provider.of<NotificationProvider>(
      context,
      listen: false,
    );
    final budgetProvider = Provider.of<BudgetProvider>(context, listen: false);
    final chatProvider = Provider.of<ChatProvider>(context, listen: false);
    // Their names are on the personal book's Recent rows (a family row never
    // carries one).
    final accounts =
        showsFamilyBook(context, listen: false) ? null : Provider.of<AccountProvider?>(context, listen: false);

    // The book's currency (a family book's is the family's)
    final defaultCurrency = bookCurrency(context, listen: false);

    await Future.wait([
      // Fetch a bit more than the 3 rows the "Recent" list shows so the
      // Spending pace chart below has real last-7-days data to bucket —
      // the recent-transactions list still only ever renders the first 3.
      transactionProvider.fetchTransactions(limit: 30),
      transactionProvider.fetchWeekSpending(),
      transactionProvider.fetchBalance(
        currency: defaultCurrency,
      ), // Pass default currency
      goalProvider.fetchSummary(),
      goalProvider.fetchGoals(statusFilter: GoalStatus.active),
      notificationProvider.fetchUnreadCount(),
      budgetProvider.fetchBudgets(activeOnly: true),
      // Just a history GET, not a generation call — safe to prefetch for
      // the "continue chatting" preview below. (Unlike insights: never
      // call InsightProvider.fetchInsights() from here, since that can
      // trigger a real AI generation on the backend when nothing is
      // cached yet — the insight teaser only ever reads whatever's
      // already in InsightProvider from a prior visit this session.)
      chatProvider.loadChatHistory(),
      if (accounts != null && !accounts.loaded && !accounts.isLoading) accounts.load(),
    ]);
  }

  /// Pull-to-refresh: the book's data, and the family too when it couldn't be
  /// loaded yet (a failed request is retried, never taken as "no family").
  Future<void> _pullToRefresh() {
    final family = Provider.of<FamilyProvider?>(context, listen: false);
    if (family != null && !family.loaded && !family.isLoading) {
      unawaited(family.refresh());
    }
    return _refreshData();
  }

  // Function to navigate to the TransactionsListScreen
  Future<void> _navigateToTransactionsList() =>
      _openTransactionsList(const TransactionsListScreen());

  // From the Spending pace card: that day's spending in that currency.
  Future<void> _openDayTransactions(DateTime day, Currency currency) =>
      _openTransactionsList(TransactionsListScreen(
        initialType: TransactionType.outflow,
        initialStartDate: day,
        initialEndDate: day,
        initialCurrency: currency,
      ));

  /// A form was left after a save without an answer: the entries may be there.
  void _readIfMaybeStored(Object? result) {
    if (result != maybeStoredResult || !mounted) return;
    // Before the rest, which reads the accounts only when nothing else does.
    Provider.of<AccountProvider?>(context, listen: false)?.load();
    Provider.of<ChatProvider>(context, listen: false).refreshAiData();
    _refreshData();
  }

  Future<void> _openTransactionsList(TransactionsListScreen screen) async {
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => screen),
    );
    if (!mounted) return;
    // The list screen keeps its filtered results local, but edits / deletes
    // made there can change Home's recent set, pace chart and balance —
    // reload them.
    final transactionProvider =
        Provider.of<TransactionProvider>(context, listen: false);
    final currency = bookCurrency(context, listen: false);
    await Future.wait([
      transactionProvider.fetchTransactions(limit: 30),
      transactionProvider.fetchWeekSpending(),
      transactionProvider.fetchBalance(currency: currency),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    // Listen to AuthProvider for user details and TransactionProvider for data
    final authProvider = Provider.of<AuthProvider>(context);
    final transactionProvider = Provider.of<TransactionProvider>(context);
    final localizations = AppLocalizations.of(context);
    final responsive = ResponsiveHelper(context);
    final scheme = Theme.of(context).colorScheme;
    // Null where the family providers aren't in the tree (no family).
    final inFamily = Provider.of<FamilyProvider?>(context)?.inFamily ?? false;
    final readOnly = isFamilyReadOnly(context);
    // The list is empty because it could not be read, not for want of entries.
    final entriesUnknown = !transactionProvider.isLoading &&
        transactionProvider.listFailed &&
        transactionProvider.transactions.isEmpty;

    return Scaffold(
      key: _scaffoldKey, // Assign the scaffold key to the Scaffold
      drawer: AppDrawer(), // Add the navigation drawer to the scaffold
      drawerEnableOpenDragGesture: true,
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        leading: IconButton(
          tooltip: localizations.openMenu,
          icon: Icon(Icons.menu_rounded),
          onPressed: () => _scaffoldKey.currentState
              ?.openDrawer(), // Use the key to open the drawer
        ),
        title: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const AppLogo(size: 28),
            const SizedBox(width: 10),
            Flexible(
              child: Text(localizations.toePwar, overflow: TextOverflow.ellipsis),
            ),
          ],
        ),
        actions: [
          const NotificationBell(),
          Tooltip(
            message: localizations.settings,
            child: GestureDetector(
              onTap: () => Navigator.pushNamed(context, '/settings'),
              child: Container(
                width: responsive.iconSize(mobile: 40),
                height: responsive.iconSize(mobile: 40),
                margin: EdgeInsets.only(right: responsive.sp12),
                decoration: BoxDecoration(
                  color: scheme.primaryContainer,
                  shape: BoxShape.circle,
                ),
                alignment: Alignment.center,
                child: ExcludeSemantics(
                  child: Text(
                    authProvider.user?.name != null &&
                            authProvider.user!.name.isNotEmpty
                        ? authProvider.user!.name[0].toUpperCase()
                        : 'U',
                    style: TextStyle(
                      fontSize: responsive.fontSize(mobile: 15),
                      fontWeight: FontWeight.w700,
                      color: scheme.onPrimaryContainer,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
      body: SafeArea(
        // RefreshIndicator allows pull-to-refresh functionality
        child: RefreshIndicator(
          onRefresh: _pullToRefresh,
          color: AppTheme.accentFor(context),
          child: CustomScrollView(
            // Use CustomScrollView for flexible layouts with slivers
            slivers: [
              // The owner's announcement (admin panel), when there is one.
              SliverToBoxAdapter(
                child: AnnouncementBanner(
                  padding: responsive.padding(left: 16, right: 16, top: 8),
                ),
              ),

              // Family members only: the Personal / Family switch, and under
              // it the read-only notice (Family mode, owner's plan lapsed).
              // Nobody else gets this sliver, so their Home is unchanged.
              if (inFamily)
                SliverToBoxAdapter(
                  child: Padding(
                    padding: responsive.padding(left: 16, right: 16, top: 8),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        const BookSwitch(),
                        if (readOnly) ...[
                          SizedBox(height: responsive.sp8),
                          const ReadOnlyBanner(),
                        ],
                      ],
                    ),
                  ),
                ),

              // Hero: available-to-spend balance
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16, vertical: 8),
                  child: _buildHero(
                    context,
                    authProvider,
                    transactionProvider,
                    responsive,
                  ),
                ),
              ),

              // Said once for all the figures below and above that are missing.
              // A button too: a mouse can't pull the page down.
              if (transactionProvider.balanceFailed || transactionProvider.weekFailed || entriesUnknown)
                SliverToBoxAdapter(
                  child: Padding(
                    padding: responsive.padding(left: 20, right: 8),
                    // The button goes below the text where the two don't fit.
                    child: Wrap(
                      alignment: WrapAlignment.spaceBetween,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          localizations.homeLoadFailed,
                          style: TextStyle(fontSize: responsive.fs14, color: scheme.onSurfaceVariant),
                        ),
                        TextButton(onPressed: _pullToRefresh, child: Text(localizations.tryAgain)),
                      ],
                    ),
                  ),
                ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp16)),

              // Spending pace: last-7-days outflow per day, one currency at a
              // time; tap or drag to pick a day (see mockup lines 97-116).
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16),
                  child: SpendingPaceCard(
                    outflows: transactionProvider.weekOutflows,
                    loading: !transactionProvider.weekKnown && !transactionProvider.weekFailed,
                    failed: transactionProvider.weekFailed,
                    defaultCurrency: bookCurrency(context),
                    onSeeTransactions: _openDayTransactions,
                  ),
                ),
              ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp16)),

              // Recent Transactions Header with "See all" action
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16),
                  child: GestureDetector(
                    onTap: _navigateToTransactionsList,
                    child: Row(
                      children: [
                        Flexible(
                          child: Text(
                            localizations.recentTransactions,
                            style: Theme.of(context).textTheme.titleMedium
                                ?.copyWith(fontSize: responsive.fs16),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        SizedBox(width: responsive.sp8),
                        Text(
                          localizations.seeMore,
                          style: TextStyle(
                            fontSize: responsive.fs13,
                            fontWeight: FontWeight.w600,
                            color: AppTheme.accentFor(context),
                          ),
                        ),
                        Icon(
                          Icons.chevron_right_rounded,
                          size: responsive.icon18,
                          color: AppTheme.accentFor(context),
                        ),
                      ],
                    ),
                  ),
                ),
              ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp12)),

              // Transactions List (only showing recent ones on Home screen)
              if (transactionProvider.isLoading) // Show loader while fetching
                SliverToBoxAdapter(
                  child: Container(
                    height: 200, // Placeholder height
                    child: Center(child: CircularProgressIndicator()),
                  ),
                )
              else if (entriesUnknown)
                SliverToBoxAdapter(
                  child: Padding(
                    padding: responsive.padding(horizontal: 24, vertical: 8),
                    child: Text(
                      unknownAmount,
                      textAlign: TextAlign.center,
                      style: TextStyle(fontSize: responsive.fs18, color: scheme.onSurfaceVariant),
                    ),
                  ),
                )
              else if (transactionProvider
                  .transactions
                  .isEmpty) // Show empty state
                SliverToBoxAdapter(
                  child: Padding(
                    // Grows with the text (it wraps in Myanmar), no fixed height.
                    padding: responsive.padding(horizontal: 24, vertical: 8),
                    child: Column(
                      children: [
                        const Mascot(MascotPose.quickaddJoy, size: 112),
                        SizedBox(height: responsive.sp12),
                        Text(
                          localizations.noTransactions,
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyLarge
                              ?.copyWith(
                                fontSize: responsive.fs18,
                                color: scheme.onSurfaceVariant,
                              ),
                        ),
                        Text(
                          localizations.tapToAddFirst,
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                fontSize: responsive.fs14,
                                color: scheme.onSurfaceVariant,
                              ),
                        ),
                      ],
                    ),
                  ),
                )
              else // Display the list of recent transactions
                SliverToBoxAdapter(
                  child: Padding(
                    padding: responsive.padding(horizontal: 16),
                    child: Card(
                      child: Column(
                        children: List.generate(
                          transactionProvider.transactions.length > 3
                              ? 3
                              : transactionProvider.transactions.length,
                          (index) {
                            final transaction =
                                transactionProvider.transactions[index];
                            final isFirst = index == 0;
                            return Column(
                              children: [
                                if (!isFirst) Divider(indent: 70),
                                _buildTransactionRow(transaction, responsive),
                              ],
                            );
                          },
                        ),
                      ),
                    ),
                  ),
                ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp24)),

              // Budgets preview: first two active budgets, worst-off first —
              // a real "over cap" preview backed by BudgetProvider.
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16),
                  child: Consumer<BudgetProvider>(
                    builder: (context, budgetProvider, child) =>
                        _buildBudgetsPreview(context, budgetProvider, responsive),
                  ),
                ),
              ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp16)),

              // Goals preview: first two active goals, worst-off (lowest
              // progress) first — mirrors the Budgets preview above, backed
              // by GoalProvider's active goals.
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16),
                  child: Consumer<GoalProvider>(
                    builder: (context, goalProvider, child) =>
                        _buildGoalsPreview(context, goalProvider, responsive),
                  ),
                ),
              ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp24)),

              // Quick links to the screens with no live preview data of
              // their own (Analytics, Reports) — navigation-only, so they
              // don't need a fetch the way Budgets/Goals do above.
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16),
                  child: _buildQuickLinks(context, responsive),
                ),
              ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp24)),

              // AI Assistant teaser — "continue chatting" with the last
              // message when there's history (fetched cheaply above, no AI
              // call), otherwise a generic prompt into the chat.
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16),
                  child: Consumer<ChatProvider>(
                    builder: (context, chatProvider, child) =>
                        _buildChatTeaser(context, chatProvider, responsive),
                  ),
                ),
              ),

              SliverToBoxAdapter(child: SizedBox(height: responsive.sp16)),

              // Insight teaser
              SliverToBoxAdapter(
                child: Padding(
                  padding: responsive.padding(horizontal: 16),
                  child: Consumer2<BudgetProvider, InsightProvider>(
                    builder: (context, budgetProvider, insightProvider, child) =>
                        _buildInsightTeaser(context, budgetProvider, insightProvider, responsive),
                  ),
                ),
              ),

              SliverToBoxAdapter(child: SizedBox(height: 100)), // Space for FAB
            ],
          ),
        ),
      ),
      // Floating Action Button to add new transactions. Greyed out in a
      // read-only family: a tap says why instead of opening the add sheet.
      floatingActionButton: readOnly
          ? FloatingActionButton(
              onPressed: _showReadOnlyReason,
              tooltip: localizations.familyReadOnlyBanner,
              backgroundColor: scheme.surfaceContainerHighest,
              foregroundColor: scheme.onSurface.withValues(alpha: 0.38),
              elevation: 0,
              highlightElevation: 0,
              child: Icon(Icons.add_rounded),
            )
          : FloatingActionButton(
              onPressed: () => _navigateToAddTransaction(),
              tooltip: localizations.addTransactionFabTooltip,
              child: Icon(Icons.add_rounded),
            ),
    );
  }

  void _showReadOnlyReason() {
    final messenger = ScaffoldMessenger.of(context);
    messenger.hideCurrentSnackBar();
    messenger.showSnackBar(
      SnackBar(content: Text(AppLocalizations.of(context).familyReadOnlyBanner)),
    );
  }

  // "Available to spend" hero with inflow/outflow stat tiles.
  Widget _buildHero(
    BuildContext context,
    AuthProvider authProvider,
    TransactionProvider transactionProvider,
    ResponsiveHelper responsive,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final balance = transactionProvider.balance;
    final currency = balance?.currency ?? bookCurrency(context);
    // Without a balance the figures are not zero: they are still loading, or
    // could not be loaded.
    final loading = balance == null && !transactionProvider.balanceFailed;
    String figure(double? amount) => amount == null ? unknownAmount : formatMoney(amount, currency);

    final localizations = AppLocalizations.of(context);
    String? supporting;
    if (balance != null) {
      final totalText = localizations.amountTotal.replaceAll('{amount}', figure(balance.balance));
      supporting = balance.allocatedToGoals > 0
          ? '${localizations.amountSetAsideForGoals.replaceAll('{amount}', figure(balance.allocatedToGoals))} · $totalText'
          : totalText;
    }

    // In the personal book the balance opens the accounts it is made of.
    final opensAccounts = !showsFamilyBook(context);
    final hero = HeroCard(
      onTap: opensAccounts
          ? () async {
              await Navigator.pushNamed(context, '/accounts');
              // A move made there changed balances and entries.
              if (mounted) _refreshData();
            }
          : null,
      label: localizations.availableToSpend,
      loading: loading,
      value: figure(balance?.availableBalance),
      supporting: supporting,
      labelTrailing: Container(
        padding: EdgeInsets.symmetric(horizontal: 9, vertical: 5),
        decoration: BoxDecoration(
          color: scheme.surface,
          borderRadius: BorderRadius.circular(8),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              currency.displayCode,
              style: TextStyle(
                fontSize: responsive.fs12,
                fontWeight: FontWeight.w600,
                color: scheme.onSurface,
              ),
            ),
            Icon(
              Icons.expand_more_rounded,
              size: responsive.icon16,
              color: scheme.onSurface,
            ),
          ],
        ),
      ),
      onLabelTap: _showMultiCurrencyBottomSheet,
      // Says that the card opens something. Not read out: the card's own
      // screen reader label already says "Accounts".
      footer: opensAccounts
          ? ExcludeSemantics(
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Flexible(
                    child: Text(
                      localizations.accountsTitle,
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: scheme.onPrimaryContainer,
                      ),
                    ),
                  ),
                  Icon(Icons.chevron_right_rounded, size: 18, color: scheme.onPrimaryContainer),
                ],
              ),
            )
          : null,
      stats: [
        StatTile(
          icon: Icons.arrow_upward_rounded,
          label: AppLocalizations.of(context).inflow,
          loading: loading,
          value: figure(balance?.totalInflow),
          iconColor: AppTheme.accentFor(context),
        ),
        StatTile(
          icon: Icons.arrow_downward_rounded,
          label: AppLocalizations.of(context).outflow,
          loading: loading,
          value: figure(balance?.totalOutflow),
          iconColor: scheme.error,
        ),
      ],
    );
    if (!opensAccounts) return hero;
    return Semantics(button: true, label: AppLocalizations.of(context).accountsTitle, child: hero);
  }

  // Budgets preview: the two active budgets closest to (or over) their cap,
  // linking to the full Budgets screen — mockup lines 118-136. Hidden
  // entirely when there are no active budgets, rather than showing an empty
  // or fabricated card.
  Widget _buildBudgetsPreview(
    BuildContext context,
    BudgetProvider budgetProvider,
    ResponsiveHelper responsive,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    final preview = [...budgetProvider.activeBudgets]
      ..sort((a, b) => b.percentageUsed.compareTo(a.percentageUsed));
    if (preview.isEmpty) return const SizedBox.shrink();
    final shown = preview.take(2).toList();

    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => Navigator.pushNamed(context, '/budgets'),
        child: Padding(
          padding: EdgeInsets.symmetric(vertical: responsive.sp6),
          child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: responsive.padding(left: 14, right: 14, top: 10, bottom: 6),
              child: Row(
                children: [
                  Flexible(
                    child: Text(
                      localizations.budgets,
                      style: TextStyle(
                        fontSize: responsive.fs16,
                        fontWeight: FontWeight.w700,
                        color: scheme.onSurface,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  SizedBox(width: responsive.sp8),
                  Text(
                    localizations.seeMore,
                    style: TextStyle(
                      fontSize: responsive.fs13,
                      fontWeight: FontWeight.w600,
                      color: AppTheme.accentFor(context),
                    ),
                  ),
                  Icon(
                    Icons.chevron_right_rounded,
                    size: responsive.icon18,
                    color: AppTheme.accentFor(context),
                  ),
                ],
              ),
            ),
            for (final budget in shown)
              Padding(
                padding: responsive.padding(left: 14, right: 14, top: 10, bottom: 10),
                child: _buildBudgetPreviewRow(context, budget, responsive),
              ),
          ],
          ),
        ),
      ),
    );
  }

  Widget _buildBudgetPreviewRow(
    BuildContext context,
    Budget budget,
    ResponsiveHelper responsive,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final over = budget.percentageUsed > 100;
    final tint = over ? scheme.errorContainer : scheme.secondaryContainer;
    final ink = over ? scheme.error : AppTheme.accentFor(context);
    final daysRemaining = budget.daysLeftOn(DateTime.now());

    return Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Container(
          width: 40,
          height: 40,
          alignment: Alignment.center,
          decoration: BoxDecoration(color: tint, shape: BoxShape.circle),
          child: Icon(
            iconForCategoryName(budget.name),
            size: responsive.iconSize(mobile: 22),
            color: ink,
          ),
        ),
        SizedBox(width: responsive.spacing(mobile: 14)),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Text(
                      budget.name,
                      style: TextStyle(
                        fontSize: responsive.fs14,
                        fontWeight: FontWeight.w600,
                        color: scheme.onSurface,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  SizedBox(width: responsive.sp8),
                  Text(
                    '${budget.percentageUsed.toStringAsFixed(0)}%',
                    style: TextStyle(
                      fontSize: responsive.fs13,
                      fontWeight: FontWeight.w700,
                      color: ink,
                    ),
                  ),
                ],
              ),
              SizedBox(height: responsive.sp6),
              ProgressMeter(value: budget.percentageUsed / 100, overrideColor: ink),
              SizedBox(height: responsive.sp4),
              // Wraps: "…" would cut the amounts on a narrow phone.
              Text(
                '${localizations.amountOfTotal(budget.displayTotalSpent, budget.displayTotalBudget)}'
                '${daysRemaining >= 0 ? ' · ${localizations.daysRemainingCount(daysRemaining)}' : ''}',
                style: TextStyle(
                  fontSize: responsive.fs12,
                  fontWeight: FontWeight.w500,
                  color: scheme.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildGoalsPreview(
    BuildContext context,
    GoalProvider goalProvider,
    ResponsiveHelper responsive,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    final preview = [...goalProvider.activeGoals]
      ..sort((a, b) => a.progressPercentage.compareTo(b.progressPercentage));
    if (preview.isEmpty) return const SizedBox.shrink();
    final shown = preview.take(2).toList();

    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => Navigator.pushNamed(context, '/goals'),
        child: Padding(
          padding: EdgeInsets.symmetric(vertical: responsive.sp6),
          child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: responsive.padding(left: 14, right: 14, top: 10, bottom: 6),
              child: Row(
                children: [
                  Flexible(
                    child: Text(
                      localizations.goals,
                      style: TextStyle(
                        fontSize: responsive.fs16,
                        fontWeight: FontWeight.w700,
                        color: scheme.onSurface,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  SizedBox(width: responsive.sp8),
                  Text(
                    localizations.seeMore,
                    style: TextStyle(
                      fontSize: responsive.fs13,
                      fontWeight: FontWeight.w600,
                      color: AppTheme.accentFor(context),
                    ),
                  ),
                  Icon(
                    Icons.chevron_right_rounded,
                    size: responsive.icon18,
                    color: AppTheme.accentFor(context),
                  ),
                ],
              ),
            ),
            for (final goal in shown)
              Padding(
                padding: responsive.padding(left: 14, right: 14, top: 10, bottom: 10),
                child: _buildGoalPreviewRow(context, goal, responsive),
              ),
          ],
          ),
        ),
      ),
    );
  }

  Widget _buildGoalPreviewRow(
    BuildContext context,
    Goal goal,
    ResponsiveHelper responsive,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final accent = AppTheme.accentFor(context);

    final IconData goalIcon;
    switch (goal.goalType) {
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

    return Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Container(
          width: 40,
          height: 40,
          alignment: Alignment.center,
          decoration: BoxDecoration(color: scheme.secondaryContainer, shape: BoxShape.circle),
          child: Icon(
            goalIcon,
            size: responsive.iconSize(mobile: 22),
            color: accent,
          ),
        ),
        SizedBox(width: responsive.spacing(mobile: 14)),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Text(
                      goal.name,
                      style: TextStyle(
                        fontSize: responsive.fs14,
                        fontWeight: FontWeight.w600,
                        color: scheme.onSurface,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  SizedBox(width: responsive.sp8),
                  Text(
                    goal.progressLabel,
                    style: TextStyle(
                      fontSize: responsive.fs13,
                      fontWeight: FontWeight.w700,
                      color: accent,
                    ),
                  ),
                ],
              ),
              SizedBox(height: responsive.sp6),
              ProgressMeter(value: goal.progressPercentage / 100, overrideColor: accent),
              SizedBox(height: responsive.sp4),
              Text(
                AppLocalizations.of(context).amountOfTotal(goal.displayCurrentAmount, goal.displayTargetAmount),
                style: TextStyle(
                  fontSize: responsive.fs12,
                  fontWeight: FontWeight.w500,
                  color: scheme.onSurfaceVariant,
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildQuickLinks(BuildContext context, ResponsiveHelper responsive) {
    final localizations = AppLocalizations.of(context);

    return Card(
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: EdgeInsets.symmetric(vertical: responsive.spacing(mobile: 10), horizontal: responsive.sp6),
        child: Row(
          children: [
            Expanded(
              child: _buildQuickLinkTile(
                context,
                icon: Icons.trending_up_rounded,
                label: localizations.inflowAnalytics,
                onTap: () => Navigator.pushNamed(context, '/inflow-analytics'),
                responsive: responsive,
              ),
            ),
            Expanded(
              child: _buildQuickLinkTile(
                context,
                icon: Icons.pie_chart_rounded,
                label: localizations.outflowAnalytics,
                onTap: () => Navigator.pushNamed(context, '/outflow-analytics'),
                responsive: responsive,
              ),
            ),
            Expanded(
              child: _buildQuickLinkTile(
                context,
                icon: Icons.assessment_rounded,
                label: localizations.financialReports,
                onTap: () => Navigator.pushNamed(context, '/reports'),
                responsive: responsive,
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildQuickLinkTile(
    BuildContext context, {
    required IconData icon,
    required String label,
    required VoidCallback onTap,
    required ResponsiveHelper responsive,
  }) {
    final scheme = Theme.of(context).colorScheme;

    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Padding(
        padding: responsive.padding(vertical: 8, horizontal: 2),
        child: Column(
          children: [
            Container(
              width: 44,
              height: 44,
              alignment: Alignment.center,
              decoration: BoxDecoration(color: scheme.secondaryContainer, shape: BoxShape.circle),
              child: Icon(icon, size: responsive.iconSize(mobile: 22), color: scheme.onSecondaryContainer),
            ),
            SizedBox(height: responsive.sp6),
            // Up to three lines: a long Myanmar word that doesn't fit one
            // line breaks onto the next instead of ending in "…".
            Text(
              label,
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: responsive.fs11,
                fontWeight: FontWeight.w600,
                color: scheme.onSurface,
              ),
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    );
  }

  // Tonal callout, in priority order: (1) an insight already read this
  // session ("continue reading" — InsightProvider is never fetched from
  // here, only read, since fetching can trigger a real AI generation call
  // on the backend when nothing is cached yet), (2) a real, computed
  // observation when one exists (an over-cap budget, from data already
  // fetched for the Budgets preview above), (3) the generic AI-insights
  // teaser. The mockup's own example ("Food & Daily Living is 9% over its
  // cap with 22 days to go") is budget arithmetic, not an AI call, so (2)
  // doesn't require an AI request to show something real either.
  Widget _buildInsightTeaser(
    BuildContext context,
    BudgetProvider budgetProvider,
    InsightProvider insightProvider,
    ResponsiveHelper responsive,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    final overCap = [...budgetProvider.activeBudgets]
      ..sort((a, b) => b.percentageUsed.compareTo(a.percentageUsed));
    // Over by an amount that shows: never "0% over its cap".
    final worst = overCap.isNotEmpty && (overCap.first.percentageUsed - 100).round() > 0 ? overCap.first : null;
    final cachedInsight = insightProvider.insight;

    final String headline;
    final String body;
    final VoidCallback onTap;
    if (cachedInsight != null) {
      headline = localizations.continueReading;
      body = _firstInsightLine(cachedInsight.content);
      onTap = () => Navigator.pushNamed(context, '/insights');
    } else if (worst != null) {
      final over = (worst.percentageUsed - 100).toStringAsFixed(0);
      final daysLeft = worst.daysLeftOn(DateTime.now());
      // On the last days the days are left out: never "1 days to go".
      headline = daysLeft > 1
          ? localizations.budgetOverCapWithDays
              .replaceAll('{name}', worst.name)
              .replaceAll('{percent}', over)
              .replaceAll('{days}', '$daysLeft')
          : localizations.budgetOverCap
              .replaceAll('{name}', worst.name)
              .replaceAll('{percent}', over);
      body = localizations.tapToSeeWhatToCut;
      onTap = () => Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => BudgetDetailScreen(budget: worst)),
      );
    } else {
      headline = localizations.aiInsights;
      body = localizations.viewComprehensiveAnalysis;
      onTap = () => Navigator.pushNamed(context, '/insights');
    }

    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: double.infinity,
        padding: responsive.padding(all: 18),
        decoration: BoxDecoration(
          color: scheme.tertiaryContainer,
          borderRadius: BorderRadius.circular(16),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.lightbulb_rounded, size: responsive.icon20, color: scheme.tertiary),
                SizedBox(width: responsive.sp8),
                Flexible(
                  child: Text(
                    localizations.insight,
                    style: TextStyle(
                      fontSize: responsive.fs13,
                      fontWeight: FontWeight.w700,
                      color: scheme.tertiary,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
            ),
            SizedBox(height: responsive.sp8),
            Text(
              headline,
              style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                fontSize: responsive.fontSize(mobile: 15),
                color: scheme.onTertiaryContainer,
              ),
            ),
            SizedBox(height: responsive.sp6),
            Text(
              body,
              style: TextStyle(
                fontSize: responsive.fs13,
                fontWeight: FontWeight.w500,
                color: scheme.onTertiaryContainer,
              ),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    );
  }

  // The first line of an AI report, without its Markdown signs.
  String _firstInsightLine(String content) {
    final firstBlock = markdownPreview(content).split('\n').first;
    return firstBlock.length > 120 ? '${firstBlock.substring(0, 120)}…' : firstBlock;
  }

  // Same tonal-callout treatment as the Insight teaser below, for the
  // Assistant — "continue chatting" with the last message when there's
  // history, otherwise a generic prompt into the chat. Chat history is
  // safe to prefetch unconditionally (just a GET, no AI generation), so
  // this doesn't need the "only read what's already cached" caveat that
  // applies to the Insight teaser.
  Widget _buildChatTeaser(
    BuildContext context,
    ChatProvider chatProvider,
    ResponsiveHelper responsive,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    final lastMessage = chatProvider.messages.isNotEmpty ? chatProvider.messages.last : null;

    final String headline;
    final String body;
    if (lastMessage != null) {
      headline = localizations.continueChatting;
      // His answers are Markdown; the person's own words stay as typed.
      body = lastMessage.role == MessageRole.assistant ? markdownPreview(lastMessage.content) : lastMessage.content;
    } else {
      // No chat yet: he introduces himself.
      headline = localizations.helloAi;
      body = localizations.askAboutYourFinances;
    }
    // He greets in person only once it is known that nothing was asked yet.
    final greets = chatProvider.isKnownEmpty;

    // Wraps rather than "…": "ကိုတိုးပွားကို မေးပါ" at 360 px.
    final askHim = Text(
      localizations.askAi,
      style: TextStyle(
        fontSize: responsive.fs13,
        fontWeight: FontWeight.w700,
        color: scheme.tertiary,
      ),
    );
    final words = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (greets)
          askHim
        else
          Row(
            children: [
              const Mascot.face(size: 32),
              SizedBox(width: responsive.sp8),
              Flexible(child: askHim),
            ],
          ),
        SizedBox(height: responsive.sp8),
        Text(
          headline,
          style: Theme.of(context).textTheme.bodyLarge?.copyWith(
            fontSize: responsive.fontSize(mobile: 15),
            color: scheme.onTertiaryContainer,
          ),
        ),
        SizedBox(height: responsive.sp6),
        Text(
          body,
          style: TextStyle(
            fontSize: responsive.fs13,
            fontWeight: FontWeight.w500,
            color: scheme.onTertiaryContainer,
          ),
          // Beside him there is less room: his own short line is never cut.
          maxLines: greets ? null : 2,
          overflow: greets ? null : TextOverflow.ellipsis,
        ),
      ],
    );

    return GestureDetector(
      onTap: () => Navigator.pushNamed(context, '/ai-chat'),
      child: Container(
        width: double.infinity,
        padding: responsive.padding(all: 18),
        decoration: BoxDecoration(
          color: scheme.tertiaryContainer,
          borderRadius: BorderRadius.circular(16),
        ),
        child: greets
            ? Row(
                children: [
                  Expanded(child: words),
                  SizedBox(width: responsive.sp8),
                  const _GreetingMascot(),
                ],
              )
            : words,
      ),
    );
  }

  // Row for a single recent transaction — kept custom (rather than the
  // generic AppListRow) so the recurrence / auto-created / description
  // detail lines from the original design keep showing.
  Widget _buildTransactionRow(
    Transaction transaction,
    ResponsiveHelper responsive,
  ) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final isInflow = transaction.type == TransactionType.inflow;
    final tint = isInflow ? scheme.primaryContainer : scheme.errorContainer;
    final ink = isInflow ? AppTheme.accentFor(context) : scheme.error;
    // Per the component spec: outflow amounts stay neutral onSurface, only
    // inflow is coloured — the icon tint above still signals direction.
    final moneyColor = isInflow ? AppTheme.accentFor(context) : scheme.onSurface;
    // A move leg: the move icon and "From → To", never its category; in the
    // family book, who moved the money. An entry: its category, and the account
    // it is on (Personal) or "Paid by (name)" (Family).
    final isMove = transaction.isMove;
    final familyBook = showsFamilyBook(context);
    final accountNote = isMove ? null : entryAccountNote(context, localizations, transaction, familyBook: familyBook);
    final secondLine = isMove
        ? (familyBook && transaction.addedBy != null
            ? localizations.addedByName(memberRefName(
                localizations, transaction.addedBy!, Provider.of<FamilyProvider?>(context, listen: false)))
            : null)
        : [
            categoryLabel(context, transaction.mainCategory, transaction.mainCategoryMy),
            if (accountNote != null) accountNote,
          ].join(' · ');

    return InkWell(
      onTap: () => _navigateToEditTransaction(transaction),
      child: Padding(
        padding: responsive.padding(horizontal: 16, vertical: 13),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(
                color: isMove ? scheme.secondaryContainer : tint,
                shape: BoxShape.circle,
              ),
              child: Icon(
                isMove ? Icons.swap_horiz_rounded : CategoryIconDirectory.iconFor(transaction.mainCategoryId, transaction.mainCategory),
                color: isMove ? scheme.onSecondaryContainer : ink,
              ),
            ),
            SizedBox(width: responsive.sp16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    isMove
                        ? moveRouteText(
                            localizations,
                            transaction,
                            familyBook: familyBook,
                            accounts: Provider.of<AccountProvider?>(context)?.accounts ?? const [],
                            siblings: Provider.of<TransactionProvider>(context, listen: false).transactions,
                            family: Provider.of<FamilyProvider?>(context, listen: false),
                          )
                        : categoryLabel(context, transaction.subCategory, transaction.subCategoryMy),
                    style: TextStyle(
                      fontSize: responsive.fontSize(mobile: 15),
                      fontWeight: FontWeight.w600,
                      color: scheme.onSurface,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  if (transaction.repeatId != null) ...[
                    SizedBox(height: responsive.sp4),
                    Row(
                      children: [
                        Icon(
                          Icons.repeat_rounded,
                          size: responsive.icon16,
                          color: AppTheme.accentFor(context),
                        ),
                        SizedBox(width: 4),
                        Flexible(
                          child: Text(
                            localizations.partOfRepeat,
                            style: TextStyle(
                              fontSize: responsive.fs11,
                              color: AppTheme.accentFor(context),
                              fontWeight: FontWeight.w500,
                            ),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                      ],
                    ),
                  ],
                  if (secondLine != null)
                    Text(
                      secondLine,
                      style: TextStyle(
                        fontSize: responsive.fs12,
                        color: scheme.onSurfaceVariant,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  if (transaction.description != null &&
                      transaction.description!.isNotEmpty) ...[
                    SizedBox(height: 2),
                    Text(
                      transaction.description!,
                      style: TextStyle(
                        fontSize: responsive.fs12,
                        color: scheme.onSurfaceVariant,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ],
                ],
              ),
            ),
            SizedBox(width: responsive.sp8),
            // The amount takes the width it needs (the category text on the
            // left gives way); only a huge amount on a narrow phone scales
            // down, so it is never cut short.
            ConstrainedBox(
              constraints: BoxConstraints(maxWidth: responsive.widthPercent(50)),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  FittedBox(
                    fit: BoxFit.scaleDown,
                    alignment: AlignmentDirectional.centerEnd,
                    child: Text(
                      '${isInflow ? '+' : '-'}${formatMoney(transaction.amount, transaction.currency)}',
                      style: AppTheme.money(15, weight: FontWeight.w700, color: moneyColor),
                      maxLines: 1,
                      softWrap: false,
                    ),
                  ),
                  SizedBox(height: 4),
                  Text(
                    AppDates.compactDay(context, transaction.date),
                    style: TextStyle(
                      fontSize: responsive.fs12,
                      color: scheme.onSurfaceVariant,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  // ADD this new method to show multi-currency bottom sheet
  void _showMultiCurrencyBottomSheet() async {
    final localizations = AppLocalizations.of(context);
    final responsive = ResponsiveHelper(context);

    // Fetch all balances
    final closeProgress = showBlockingProgress(context);

    try {
      final multiBalances = await ApiService.getAllBalances();
      closeProgress();
      if (!mounted) return;

      final defaultCurrency = bookCurrency(context, listen: false);

      showAppBottomSheet<void>(
        context: context,
        builder: (context) {
          final scheme = Theme.of(context).colorScheme;
          // Scrollable: three or more currencies are taller than a small phone.
          return SingleChildScrollView(
            child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                localizations.allCurrencyBalances,
                style: Theme.of(context).textTheme.titleLarge,
              ),
              SizedBox(height: responsive.sp4),
              Text(
                localizations.eachCurrencyOwnBalanceNote,
                style: TextStyle(
                  fontSize: responsive.fs13,
                  fontWeight: FontWeight.w500,
                  color: scheme.onSurfaceVariant,
                  height: 1.4,
                ),
              ),
              SizedBox(height: responsive.sp20),
              ...multiBalances.currencies.map((currency) {
                final balance = multiBalances.getBalanceForCurrency(currency);
                if (balance == null) return SizedBox.shrink();
                final isDefault = currency == defaultCurrency;
                final heldText = balance.allocatedToGoals > 0
                    ? localizations.heldForGoals(formatMoney(balance.allocatedToGoals, currency))
                    : localizations.nothingHeld;

                return Container(
                  margin: EdgeInsets.only(bottom: responsive.sp16),
                  padding: responsive.padding(all: 18),
                  decoration: BoxDecoration(
                    color: scheme.surface,
                    borderRadius: BorderRadius.circular(16),
                    border: Border.all(color: scheme.outlineVariant),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Expanded(
                            child: Row(
                              children: [
                                Container(
                                  width: 32,
                                  height: 32,
                                  padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 4),
                                  alignment: Alignment.center,
                                  decoration: BoxDecoration(
                                    color: scheme.primaryContainer,
                                    shape: BoxShape.circle,
                                  ),
                                  // Large text shrinks to stay inside the circle.
                                  child: FittedBox(
                                    fit: BoxFit.scaleDown,
                                    child: Text(
                                      currency.symbol,
                                      maxLines: 1,
                                      style: TextStyle(
                                        fontSize: responsive.fs14,
                                        fontWeight: FontWeight.w700,
                                        color: scheme.onPrimaryContainer,
                                      ),
                                    ),
                                  ),
                                ),
                                SizedBox(width: responsive.sp12),
                                Flexible(
                                  child: Text(
                                    currency.labelFor(Localizations.localeOf(context).languageCode),
                                    style: TextStyle(
                                      fontSize: responsive.fontSize(mobile: 15),
                                      fontWeight: FontWeight.w700,
                                      color: scheme.onSurface,
                                    ),
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          if (isDefault) ...[
                            SizedBox(width: responsive.sp8),
                            StatusPill(
                              label: localizations.defaultBalance.toUpperCase(),
                              background: scheme.secondaryContainer,
                              foreground: scheme.onPrimaryContainer,
                              dense: true,
                            ),
                          ],
                        ],
                      ),
                      SizedBox(height: responsive.sp4),
                      Padding(
                        padding: EdgeInsets.only(left: 44),
                        child: Text(
                          heldText,
                          style: TextStyle(
                            fontSize: responsive.fs12,
                            fontWeight: FontWeight.w500,
                            color: scheme.onSurfaceVariant,
                          ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      SizedBox(height: responsive.sp16),
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.end,
                        children: [
                          Flexible(
                            child: Text(
                              balance.displayBalance,
                              style: AppTheme.money(24, weight: FontWeight.w800, color: scheme.onSurface),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          SizedBox(width: responsive.sp6),
                          Padding(
                            padding: const EdgeInsets.only(bottom: 3),
                            child: Text(
                              currency.displayCode,
                              style: TextStyle(
                                fontSize: responsive.fs11,
                                fontWeight: FontWeight.w600,
                                color: scheme.onSurfaceVariant,
                              ),
                            ),
                          ),
                        ],
                      ),
                      SizedBox(height: responsive.sp8),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          // Flexible halves: labels and amounts wrap instead
                          // of overflowing at large font sizes / in Myanmar.
                          Flexible(
                            child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                localizations.available,
                                style: TextStyle(
                                  fontSize: responsive.fs12,
                                  color: scheme.onSurfaceVariant,
                                ),
                              ),
                              Text(
                                formatMoney(balance.availableBalance, currency),
                                style: AppTheme.money(15, weight: FontWeight.w600, color: scheme.onSurface),
                              ),
                            ],
                            ),
                          ),
                          SizedBox(width: responsive.sp12),
                          Flexible(
                            child: Column(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              Text(
                                localizations.allocatedToGoals,
                                textAlign: TextAlign.end,
                                style: TextStyle(
                                  fontSize: responsive.fs12,
                                  color: scheme.onSurfaceVariant,
                                ),
                              ),
                              Text(
                                formatMoney(balance.allocatedToGoals, currency),
                                style: AppTheme.money(
                                  15,
                                  weight: FontWeight.w600,
                                  color: scheme.tertiary,
                                ),
                              ),
                            ],
                            ),
                          ),
                        ],
                      ),
                      SizedBox(height: responsive.sp12),
                      Divider(),
                      SizedBox(height: responsive.sp8),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Row(
                            children: [
                              Icon(
                                Icons.arrow_upward_rounded,
                                size: responsive.icon16,
                                color: AppTheme.accentFor(context),
                              ),
                              SizedBox(width: 4),
                              Text(
                                formatMoney(balance.totalInflow, currency),
                                style: TextStyle(
                                  fontSize: responsive.fs13,
                                  color: AppTheme.accentFor(context),
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ],
                          ),
                          Row(
                            children: [
                              Icon(
                                Icons.arrow_downward_rounded,
                                size: responsive.icon16,
                                color: scheme.error,
                              ),
                              SizedBox(width: 4),
                              Text(
                                formatMoney(balance.totalOutflow, currency),
                                style: TextStyle(
                                  fontSize: responsive.fs13,
                                  color: scheme.error,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ],
                  ),
                );
              }).toList(),
            ],
            ),
          );
        },
      );
    } catch (e) {
      closeProgress();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        errorSnackBar(
          Theme.of(context).colorScheme,
          '${localizations.errorLoadCurrencyBalances} ${e.toString().replaceAll('Exception: ', '')}',
        ),
      );
    }
  }

  // Navigate to the AddTransactionScreen and handle results
  void _navigateToAddTransaction() {
    _showAddTransactionOptions();
  }

  void _showAddTransactionOptions() {
    final localizations = AppLocalizations.of(context);
    final responsive = ResponsiveHelper(context);
    showAppBottomSheet<void>(
      context: context,
      builder: (context) {
        // Scrolls where the options are higher than the phone (large text).
        return SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                localizations.addTransaction,
                style: Theme.of(context).textTheme.titleLarge,
              ),
              SizedBox(height: responsive.sp20),
              _buildAddOption(
                icon: Icons.edit_rounded,
                title: localizations.manualEntry,
                subtitle: localizations.typeTransactionDetails,
                onTap: () async {
                  Navigator.pop(context);
                  final result = await Navigator.push(
                    context,
                    MaterialPageRoute(builder: (_) => AddTransactionScreen()),
                  );
                  if (result == true) {
                    _refreshData();
                    _showSuccessSnackBar(localizations.transactionAdded);
                  }
                  _readIfMaybeStored(result);
                },
              ),
              SizedBox(height: responsive.sp12),
              _buildAddOption(
                icon: Icons.mic_rounded,
                title: localizations.voiceInput,
                subtitle: localizations.speakYourTransaction,
                feature: PlanFeature.entry,
                pausedKey: 'voice',
                onTap: () async {
                  Navigator.pop(context);
                  if (showIfPaused(this.context, 'voice')) return;
                  final result = await Navigator.push(
                    context,
                    MaterialPageRoute(builder: (_) => VoiceInputScreen()),
                  );
                  if (result == true) {
                    _refreshData();
                    _showSuccessSnackBar(localizations.transactionAdded);
                  }
                  _readIfMaybeStored(result);
                },
              ),
              SizedBox(height: responsive.sp12),
              _buildAddOption(
                icon: Icons.document_scanner_rounded,
                title: localizations.scanReceipt,
                subtitle: localizations.takeUploadPhoto,
                feature: PlanFeature.entry,
                pausedKey: 'receipts',
                onTap: () async {
                  Navigator.pop(context);
                  if (showIfPaused(this.context, 'receipts')) return;
                  final result = await Navigator.push(
                    context,
                    MaterialPageRoute(builder: (_) => ImageInputScreen()),
                  );
                  if (result == true) {
                    _refreshData();
                    _showSuccessSnackBar(localizations.transactionAdded);
                  }
                  _readIfMaybeStored(result);
                },
              ),
              SizedBox(height: responsive.sp12),
              _buildAddOption(
                icon: Icons.swap_horiz_rounded,
                title: localizations.transferMoveButton,
                subtitle: localizations.moveMoneyHint,
                onTap: () async {
                  Navigator.pop(context);
                  final moved = await Navigator.push<bool>(
                    this.context,
                    MaterialPageRoute(builder: (_) => const MoveMoneyScreen()),
                  );
                  if (moved == true && mounted) {
                    _refreshData();
                    _showSuccessSnackBar(localizations.transferDone);
                  }
                },
              ),
            ],
          ),
        );
      },
    );
  }

  Widget _buildAddOption({
    required IconData icon,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
    String? feature,
    String? pausedKey,
  }) {
    // An AI option shows a padlock when the owner left it out of the user's
    // plan (its screen then offers Upgrade); otherwise it is open and its
    // screen shows the allowance left.
    final isLocked = feature != null &&
        Provider.of<PlanProvider>(context, listen: false).isLocked(feature);
    final scheme = Theme.of(context).colorScheme;

    final card = Card(
      child: AppListRow(
        icon: icon,
        title: title,
        subtitle: subtitle,
        subtitleLines: 2,
        onTap: onTap,
        trailing: Icon(
          isLocked ? Icons.lock_rounded : Icons.chevron_right_rounded,
          color: scheme.onSurfaceVariant,
        ),
      ),
    );
    // Paused by the owner: greyed, still tappable (the tap shows the message).
    return pausedKey == null ? card : PausedLook(featureKey: pausedKey, child: card);
  }

  // Uniform dark "snack" toast (mockup lines 2106-2111) — background, text
  // colour, shape and behaviour all come from the theme's SnackBarThemeData
  // (already brightness-aware), so nothing here is overridden per-call.
  void _showSuccessSnackBar(String message) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Row(
          children: [
            Icon(Icons.check_circle_rounded, color: AppTheme.snackAccent, size: 20),
            SizedBox(width: 12),
            Expanded(child: Text(message)),
          ],
        ),
      ),
    );
  }

  // Navigate to the EditTransactionScreen and handle results
  void _navigateToEditTransaction(Transaction transaction) async {
    final localizations = AppLocalizations.of(context);
    final result = await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => EditTransactionScreen(
          transaction: transaction,
          siblings: Provider.of<TransactionProvider>(context, listen: false).transactions,
        ), // Pass transaction data
      ),
    );

    if (result == true) {
      // Transaction updated
      _refreshData(); // Refresh data
      _showSuccessSnackBar(localizations.transactionUpdated);
    } else if (result == 'deleted') {
      // Transaction deleted
      _refreshData(); // Refresh data
      _showSuccessSnackBar(localizations.transactionDeleted);
    } else if (result == MoveDetailView.undoneResult) {
      _refreshData();
      _showSuccessSnackBar(localizations.transferUndone);
    } else if (result == EditTransactionScreen.changedResult) {
      // Changed meanwhile: the screen already showed why. Just reload.
      _refreshData();
    }
  }
}

/// Ko Toe Pwar on the greeting card. The first time each day that he is in
/// sight (the card is far down the page) he waves, once; otherwise he stands
/// still.
class _GreetingMascot extends StatefulWidget {
  const _GreetingMascot();

  @override
  State<_GreetingMascot> createState() => _GreetingMascotState();
}

class _GreetingMascotState extends State<_GreetingMascot> {
  /// The day of his last wave, on this device.
  static const _wavedOnKey = 'mascot_waved_on';

  ScrollPosition? _scroll;

  /// This page is the one shown, and animations are on.
  bool _canWave = false;

  /// The day it was last looked up whether he waved.
  String? _checkedOn;
  bool _checking = false;
  bool _looking = false;

  /// The day he waves for; null while he stands still.
  String? _waveOf;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final scroll = Scrollable.maybeOf(context)?.position;
    if (scroll != _scroll) {
      _scroll?.removeListener(_look);
      _scroll = scroll?..addListener(_look);
    }
    _canWave = (ModalRoute.of(context)?.isCurrent ?? true) && !MediaQuery.disableAnimationsOf(context);
    _look();
  }

  @override
  void dispose() {
    _scroll?.removeListener(_look);
    super.dispose();
  }

  /// After the layout: until then he is where he was before the page moved.
  void _look() {
    if (_looking) return;
    _looking = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _looking = false;
      _waveIfDue();
    });
  }

  /// His middle is on the page.
  bool get _inSight {
    final him = context.findRenderObject();
    final page = _scroll?.context.storageContext.findRenderObject();
    if (him is! RenderBox || page is! RenderBox || !him.hasSize) return false;
    final middle = him.localToGlobal(him.size.center(Offset.zero), ancestor: page).dy;
    return middle > 0 && middle < page.size.height;
  }

  Future<void> _waveIfDue() async {
    if (!mounted || !_canWave || _checking) return;
    final today = toCalendarDateString(DateTime.now());
    if (_checkedOn == today || !_inSight) return;
    _checking = true;
    try {
      final prefs = await SharedPreferences.getInstance();
      if (prefs.getString(_wavedOnKey) != today) {
        // Loaded first, so that he doesn't vanish for a moment before it.
        await AssetLottie(MascotMotion.wave.asset).load();
        if (!mounted) return;
        setState(() => _waveOf = today);
        await prefs.setString(_wavedOnKey, today);
      }
    } catch (e) {
      debugPrint('Ko Toe Pwar could not wave: $e');
    } finally {
      _checkedOn = today;
      _checking = false;
    }
  }

  @override
  Widget build(BuildContext context) => Mascot(
        MascotPose.aibuddyHappy,
        key: ValueKey(_waveOf),
        motion: _waveOf == null ? null : MascotMotion.wave,
        size: mascotSizeFor(context, 120),
      );
}
