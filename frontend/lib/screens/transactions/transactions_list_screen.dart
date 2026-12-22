import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/utils/money.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/move_detail_view.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/utils/entry_account_note.dart';
import 'package:frontend/utils/move_route.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:provider/provider.dart';
import '../../models/transaction.dart';
import '../../services/api_service.dart';
import '../../widgets/app_drawer.dart';
import 'package:frontend/utils/category_names.dart';
import '../transactions/edit_transaction_screen.dart';
import '../transactions/add_transaction_screen.dart'; // Make sure to import this

/// The count line's net total ("+$29.50", "-Ks9,999") for the entries in
/// [currency]. An amount that rounds to zero shows no sign ("Ks0"). Transfers
/// between wallets are not income or spending, so they are left out.
String transactionsNetTotal(List<Transaction> transactions, Currency currency) {
  double net = 0;
  for (final t in transactions) {
    if (t.currency != currency || t.isMove) continue;
    net += t.type == TransactionType.inflow ? t.amount : -t.amount;
  }
  return formatMoney(net, currency, showPlus: true);
}

class TransactionsListScreen extends StatefulWidget {
  const TransactionsListScreen({
    super.key,
    this.initialType,
    this.initialStartDate,
    this.initialEndDate,
    this.initialCurrency,
    this.initialRepeatId,
    this.initialRepeatName,
  });

  /// Filters to start with (e.g. one day's spending from Home's Spending
  /// pace card); the user can change or clear them as usual.
  final TransactionType? initialType;
  final DateTime? initialStartDate;
  final DateTime? initialEndDate;
  final Currency? initialCurrency;

  /// Shows only the entries of this repeat; kept while paging, until the
  /// person removes the filter's chip.
  final String? initialRepeatId;

  /// What the chip calls the repeat.
  final String? initialRepeatName;

  @override
  _TransactionsListScreenState createState() => _TransactionsListScreenState();
}

class _TransactionsListScreenState extends State<TransactionsListScreen> with CategoryIconsRefresh {
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  final ScrollController _scrollController = ScrollController();

  // State variables for filters
  TransactionType? _selectedFilterType;
  DateTime? _selectedStartDate;
  DateTime? _selectedEndDate;

  // PAGINATION VARIABLES
  int _currentLimit = 50;
  bool _isLoadingMore = false;
  bool _hasMoreData = true;

  Currency? _selectedCurrency;
  String? _repeatId;

  // The (filtered) list is kept local to this screen: writing it into the
  // shared TransactionProvider made Home's Recent list / pace chart show
  // the filtered subset after coming back.
  List<Transaction> _transactions = [];
  bool _isLoading = false;

  /// Bumped for every new (filtered) load; older responses are dropped.
  int _requestId = 0;


  @override
  void initState() {
    super.initState();
    _selectedFilterType = widget.initialType;
    _selectedStartDate = widget.initialStartDate;
    _selectedEndDate = widget.initialEndDate;
    _selectedCurrency = widget.initialCurrency;
    _repeatId = widget.initialRepeatId;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _fetchTransactionsWithFilter();
    });
    _scrollController.addListener(_onScroll);
  }

  void _onScroll() {
    if (_scrollController.position.pixels >= _scrollController.position.maxScrollExtent - 200) {
      if (!_isLoadingMore && _hasMoreData) {
        _loadMoreTransactions();
      }
    }
  }

  Future<void> _loadMoreTransactions() async {
    if (_isLoadingMore) return;

    setState(() {
      _isLoadingMore = true;
    });

    final requestId = _requestId;
    final currentCount = _transactions.length;
    final limit = _currentLimit + 50;

    try {
      final result = await ApiService.getTransactions(
        type: _selectedFilterType,
        startDate: _apiStartDate,
        endDate: _apiEndDate,
        currency: _selectedCurrency,
        repeatId: _repeatId,
        limit: limit,
        skip: 0,
      );
      // Filters changed (new load started) while this page was in flight.
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _currentLimit = limit;
        if (result.length > currentCount) _transactions = result;
        _isLoadingMore = false;
        _hasMoreData = result.length > currentCount;
      });
    } catch (e) {
      if (!mounted || requestId != _requestId) return;
      setState(() => _isLoadingMore = false);
      _showLoadError(e);
    }
  }

  void _showLoadError(Object e) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(e.toString().replaceAll('Exception: ', ''))),
    );
  }

  // Transaction dates are local date-times, so the filter starts at the
  // picked first day's local midnight; the end is the picked last day, sent as
  // a day (ApiService.getTransactions) so all of it is included — the same
  // convention the analytics screens use.
  DateTime? get _apiStartDate => _selectedStartDate == null
      ? null
      : DateTime(_selectedStartDate!.year, _selectedStartDate!.month, _selectedStartDate!.day);
  DateTime? get _apiEndDate => _selectedEndDate == null
      ? null
      : DateTime(_selectedEndDate!.year, _selectedEndDate!.month, _selectedEndDate!.day);

  Future<void> _fetchTransactionsWithFilter() async {
    final requestId = ++_requestId;
    setState(() {
      _currentLimit = 50;
      _hasMoreData = true;
      _isLoadingMore = false;
      _isLoading = true;
    });

    try {
      final result = await ApiService.getTransactions(
        type: _selectedFilterType,
        startDate: _apiStartDate,
        endDate: _apiEndDate,
        currency: _selectedCurrency,
        repeatId: _repeatId,
        limit: _currentLimit,
        skip: 0,
      );
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _transactions = result;
        _isLoading = false;
        _hasMoreData = result.length >= _currentLimit;
      });
    } catch (e) {
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _isLoading = false;
        _hasMoreData = false;
      });
      _showLoadError(e);
    }
  }

  @override
  void dispose() {
    _scrollController.dispose();
    super.dispose();
  }

  Future<void> _refreshData() async {
    await _fetchTransactionsWithFilter();
  }

  Future<void> _presentDateRangePicker() async {
    final DateTimeRange? picked = await showDateRangePicker(
      context: context,
      initialDateRange: (_selectedStartDate != null && _selectedEndDate != null)
          ? DateTimeRange(start: _selectedStartDate!, end: _selectedEndDate!)
          : null,
      firstDate: DateTime(2020),
      lastDate: DateTime.now().add(Duration(days: 365)),
      builder: (BuildContext context, Widget? child) {
        return Theme(
          data: Theme.of(context),
          child: child!,
        );
      },
    );

    if (picked != null && mounted) {
      setState(() {
        _selectedStartDate = picked.start;
        _selectedEndDate = picked.end;
      });
      _fetchTransactionsWithFilter();
    }
  }

  void _clearDateFilter() {
    setState(() {
      _selectedStartDate = null;
      _selectedEndDate = null;
    });
    _fetchTransactionsWithFilter();
  }

  void _clearAllFilters() {
    setState(() {
      _selectedFilterType = null;
      _selectedStartDate = null;
      _selectedEndDate = null;
      _selectedCurrency = null;
      _repeatId = null;
    });
    _fetchTransactionsWithFilter();
  }

  void _clearRepeatFilter() {
    setState(() => _repeatId = null);
    _fetchTransactionsWithFilter();
  }

  // Function to handle navigation to AddTransactionScreen
  void _navigateToAddTransaction() {
    _showAddTransactionOptions();
  }

  void _showAddTransactionOptions() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    showAppBottomSheet(
      context: context,
      builder: (sheetContext) {
        return Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(localizations.addTransaction, style: Theme.of(context).textTheme.titleLarge),
            SizedBox(height: 16),
            AppListRow(
              icon: Icons.edit_rounded,
              iconBg: scheme.secondaryContainer,
              title: localizations.manualEntry,
              subtitle: localizations.typeTransactionDetails,
              onTap: () async {
                Navigator.pop(sheetContext);
                final result = await Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => AddTransactionScreen()),
                );
                if (result == true) {
                  _refreshData();
                  _showAddedSnackBar();
                }
              },
            ),
            _buildAiOptionRow(
              icon: Icons.mic_rounded,
              title: localizations.voiceInput,
              subtitle: localizations.speakYourTransaction,
              pausedKey: 'voice',
              onTap: () async {
                Navigator.pop(sheetContext);
                if (showIfPaused(context, 'voice')) return;
                final result = await Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => VoiceInputScreen()),
                );
                if (result == true) {
                  _refreshData();
                  _showAddedSnackBar();
                }
              },
            ),
            _buildAiOptionRow(
              icon: Icons.document_scanner_rounded,
              title: localizations.scanReceipt,
              subtitle: localizations.takeUploadPhoto,
              pausedKey: 'receipts',
              onTap: () async {
                Navigator.pop(sheetContext);
                if (showIfPaused(context, 'receipts')) return;
                final result = await Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => ImageInputScreen()),
                );
                if (result == true) {
                  _refreshData();
                  _showAddedSnackBar();
                }
              },
            ),
          ],
        );
      },
    );
  }

  void _showAddedSnackBar() {
    final localizations = AppLocalizations.of(context);
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(localizations.transactionAdded)),
    );
  }

  /// Voice / receipt entry: open to every plan with an allowance, locked
  /// (with a padlock) only when the owner left it out of the user's plan.
  Widget _buildAiOptionRow({
    required IconData icon,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
    String? pausedKey,
  }) {
    final isLocked = Provider.of<PlanProvider>(context, listen: false)
        .isLocked(PlanFeature.entry);
    final scheme = Theme.of(context).colorScheme;

    final row = AppListRow(
      icon: icon,
      iconBg: scheme.secondaryContainer,
      title: title,
      subtitle: subtitle,
      onTap: onTap,
      trailing: isLocked
          ? Padding(
              padding: const EdgeInsets.only(left: 8),
              child: Icon(Icons.lock_rounded, size: 18, color: scheme.onSurfaceVariant),
            )
          : null,
    );
    // Paused by the owner: greyed, still tappable (the tap shows the message).
    return pausedKey == null ? row : PausedLook(featureKey: pausedKey, child: row);
  }

  @override
  Widget build(BuildContext context) {
    final transactions = _transactions;
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final hasActiveFilters = _selectedFilterType != null || _selectedStartDate != null ||
        _selectedCurrency != null || _repeatId != null;

    return Scaffold(
      key: _scaffoldKey,
      drawer: AppDrawer(),
      drawerEnableOpenDragGesture: true,
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        title: BookAppBarTitle(localizations.allTransactionsTitle, routeName: '/transactions'),
        leading: IconButton(
          icon: Icon(Icons.menu_rounded),
          onPressed: () => _scaffoldKey.currentState?.openDrawer(),
        ),
        actions: [
          IconButton(
            key: const ValueKey('entries-repeats'),
            icon: Icon(Icons.repeat_rounded),
            tooltip: localizations.repeatsTitle,
            onPressed: () => Navigator.pushNamed(context, '/repeats'),
          ),
          Consumer<NotificationProvider>(
            builder: (context, notificationProvider, child) {
              return Stack(
                clipBehavior: Clip.none,
                children: [
                  IconButton(
                    icon: Icon(Icons.notifications_rounded),
                    onPressed: () {
                      Navigator.pushNamed(context, '/notifications').then((_) {
                        notificationProvider.fetchUnreadCount();
                      });
                    },
                  ),
                  if (notificationProvider.unreadCount > 0)
                    Positioned(
                      right: 6,
                      top: 6,
                      child: Container(
                        padding: EdgeInsets.all(3),
                        decoration: BoxDecoration(color: scheme.primary, shape: BoxShape.circle),
                        constraints: BoxConstraints(minWidth: 16, minHeight: 16),
                        child: Text(
                          notificationProvider.unreadCount > 9 ? '9+' : '${notificationProvider.unreadCount}',
                          style: TextStyle(color: Colors.white, fontSize: 9, fontWeight: FontWeight.w700),
                          textAlign: TextAlign.center,
                        ),
                      ),
                    ),
                ],
              );
            },
          ),
          SizedBox(width: 4),
        ],
      ),
      body: Column(
        children: [
          _buildFilterBar(hasActiveFilters),
          _buildCountRow(transactions, localizations, scheme),
          Expanded(
            child: RefreshIndicator(
              onRefresh: _refreshData,
              color: scheme.primary,
              child: _isLoading
                  ? Center(child: CircularProgressIndicator())
                  : transactions.isEmpty
                      ? _buildEmptyState(localizations, filtered: hasActiveFilters)
                      : ListView(
                          controller: _scrollController,
                          padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                          children: [
                            Container(
                              decoration: BoxDecoration(
                                color: Theme.of(context).cardTheme.color,
                                borderRadius: BorderRadius.circular(16),
                                boxShadow: [
                                  BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1)),
                                ],
                              ),
                              clipBehavior: Clip.antiAlias,
                              child: Column(
                                children: [
                                  for (final t in transactions) ...[
                                    _buildTransactionRow(t),
                                    if (t != transactions.last) Divider(height: 1),
                                  ],
                                ],
                              ),
                            ),
                            if (_hasMoreData)
                              Padding(
                                padding: const EdgeInsets.symmetric(vertical: 24),
                                child: Center(
                                  child: Column(
                                    children: [
                                      SizedBox(
                                        width: 24,
                                        height: 24,
                                        child: CircularProgressIndicator(strokeWidth: 2, color: scheme.primary),
                                      ),
                                      SizedBox(height: 12),
                                      Text(
                                        localizations.loadingMoreIndicator,
                                        style: Theme.of(context).textTheme.labelMedium,
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            SizedBox(height: 100),
                          ],
                        ),
            ),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton(
        onPressed: _navigateToAddTransaction,
        tooltip: localizations.addTransactionFabTooltip,
        child: Icon(Icons.add_rounded),
      ),
    );
  }

  Widget _buildFilterBar(bool hasActiveFilters) {
    final localizations = AppLocalizations.of(context);
    // Wraps onto a second line when the chips don't fit (e.g. Myanmar at
    // 360 px), so the currency filter is never off the edge.
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
      child: SizedBox(
        width: double.infinity,
        child: Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            if (_repeatId != null) _repeatFilterChip(),
            _typeFilterChip(),
            _dateChip(),
            _currencyFilterChip(),
            // Here rather than in the app bar, which has no room for it at
            // 360 wide next to full-size buttons.
            if (hasActiveFilters)
              IconButton(
                icon: Icon(Icons.filter_alt_off_rounded),
                tooltip: localizations.clearAllFiltersButton,
                onPressed: _clearAllFilters,
              ),
          ],
        ),
      ),
    );
  }

  /// Says that only one repeat's copies are listed. A long name is shortened,
  /// not cut off with the rest: in Myanmar the words that say so come after it.
  Widget _repeatFilterChip() {
    final localizations = AppLocalizations.of(context);
    final full = widget.initialRepeatName;
    final name = full == null || full.characters.length <= 20 ? full : '${full.characters.take(20)}\u2026';
    return InputChip(
      key: const ValueKey('entries-repeat-filter'),
      avatar: const Icon(Icons.repeat_rounded, size: 16),
      label: Text(
        name == null ? localizations.partOfRepeat : localizations.repeatCopiesOf(name),
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      onDeleted: _clearRepeatFilter,
      deleteButtonTooltipMessage: localizations.clear,
    );
  }

  // One dropdown chip for transaction type — matches _currencyFilterChip()'s
  // pattern — rather than three separate All/Inflow/Outflow choice chips.
  Widget _typeFilterChip() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final label = switch (_selectedFilterType) {
      null => localizations.filterChipAll,
      TransactionType.inflow => localizations.inflow,
      TransactionType.outflow => localizations.outflow,
    };

    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: _pickTypeFilter,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.swap_vert_rounded, size: 16, color: scheme.onSurfaceVariant),
            SizedBox(width: 6),
            // Flexible: a label longer than the row wraps inside the chip.
            Flexible(
              child: Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface)),
            ),
            SizedBox(width: 2),
            Icon(Icons.expand_more_rounded, size: 16, color: scheme.onSurfaceVariant),
          ],
        ),
      ),
    );
  }

  void _pickTypeFilter() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final options = <TransactionType?>[null, TransactionType.inflow, TransactionType.outflow];

    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(localizations.transactionTypeFilterLabel, style: Theme.of(context).textTheme.titleLarge),
          SizedBox(height: 12),
          for (final type in options)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(switch (type) {
                null => localizations.filterChipAll,
                TransactionType.inflow => localizations.inflow,
                TransactionType.outflow => localizations.outflow,
              }),
              trailing: _selectedFilterType == type
                  ? Icon(Icons.check_circle_rounded, color: scheme.primary)
                  : null,
              onTap: () {
                setState(() => _selectedFilterType = type);
                Navigator.pop(sheetContext);
                _fetchTransactionsWithFilter();
              },
            ),
        ],
      ),
    );
  }

  // One dropdown chip for currency — matches _dateChip()'s pattern — rather
  // than a whole second row of per-currency choice chips.
  Widget _currencyFilterChip() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final label = _selectedCurrency == null
        ? localizations.filterChipAll
        : '${_selectedCurrency!.symbol} ${_selectedCurrency!.displayCode}';

    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: _pickCurrencyFilter,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.currency_exchange_rounded, size: 16, color: scheme.onSurfaceVariant),
            SizedBox(width: 6),
            Flexible(
              child: Text(
                label,
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface),
              ),
            ),
            SizedBox(width: 2),
            Icon(Icons.expand_more_rounded, size: 16, color: scheme.onSurfaceVariant),
          ],
        ),
      ),
    );
  }

  void _pickCurrencyFilter() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final options = <Currency?>[null, ...CurrencyDirectory.all];

    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(localizations.currency, style: Theme.of(context).textTheme.titleLarge),
          SizedBox(height: 12),
          for (final currency in options)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(
                currency == null
                    ? localizations.filterChipAll
                    : '${currency.symbol} ${currency.displayCode} · ${currency.labelFor(Localizations.localeOf(context).languageCode)}',
              ),
              trailing: _selectedCurrency == currency
                  ? Icon(Icons.check_circle_rounded, color: scheme.primary)
                  : null,
              onTap: () {
                setState(() => _selectedCurrency = currency);
                Navigator.pop(sheetContext);
                _fetchTransactionsWithFilter();
              },
            ),
        ],
      ),
    );
  }

  Widget _dateChip() {
    final localizations = AppLocalizations.of(context);
    final hasDate = _selectedStartDate != null && _selectedEndDate != null;
    final label = hasDate
        ? '${AppDates.compactDay(context, _selectedStartDate!)} – ${AppDates.compactDay(context, _selectedEndDate!)}'
        : localizations.selectDateRangeButton;

    final scheme = Theme.of(context).colorScheme;
    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: _presentDateRangePicker,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.event_rounded, size: 16, color: scheme.onSurfaceVariant),
            SizedBox(width: 6),
            Flexible(
              child: Text(
                label,
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface),
              ),
            ),
            if (hasDate) ...[
              SizedBox(width: 4),
              GestureDetector(
                onTap: _clearDateFilter,
                child: Icon(Icons.close_rounded, size: 16, color: scheme.onSurfaceVariant),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildCountRow(List<Transaction> transactions, AppLocalizations localizations, ColorScheme scheme) {
    final count = transactions.length;
    final countLabel = count == 1
        ? localizations.oneTransactionLabel
        : '$count ${localizations.transactionsCountSuffix}';

    // A total is only meaningful in a single currency. If the user hasn't
    // filtered to one but every visible entry happens to share one anyway
    // (the common case), use that — only fall back to a placeholder when
    // the list is genuinely mixed-currency.
    final currencies = transactions.map((t) => t.currency).toSet();
    final totalCurrency = _selectedCurrency ?? (currencies.length == 1 ? currencies.first : null);

    String totalLabel;
    if (totalCurrency != null) {
      totalLabel = transactionsNetTotal(transactions, totalCurrency);
    } else {
      totalLabel = count == 0 ? '' : localizations.mixedCurrenciesLabel;
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(18, 10, 18, 8),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          // Wraps: "50 ငွေစာရင်းသွင်းမှုများ" is long next to a total.
          Expanded(
            child: Text(
              countLabel,
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
            ),
          ),
          SizedBox(width: 8),
          Text(totalLabel, style: AppTheme.money(13, weight: FontWeight.w700, color: scheme.onSurface)),
        ],
      ),
    );
  }

  /// With no filter on, the list is simply empty: say so like the dashboard
  /// does ("No transactions yet" · tap + to add). The "adjust your filters"
  /// wording is only for when a filter is on.
  /// Ko Toe Pwar only shows when the list is truly empty, not when a filter
  /// hides everything. Scrolls (and so still pulls to refresh) when the
  /// screen is too short for it.
  Widget _buildEmptyState(AppLocalizations localizations, {required bool filtered}) {
    final scheme = Theme.of(context).colorScheme;
    return LayoutBuilder(
      builder: (context, constraints) => SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        child: ConstrainedBox(
          constraints: BoxConstraints(minHeight: constraints.maxHeight),
          child: Center(child: _emptyStateContent(localizations, scheme, filtered: filtered)),
        ),
      ),
    );
  }

  Widget _emptyStateContent(AppLocalizations localizations, ColorScheme scheme, {required bool filtered}) {
    return Padding(
      padding: const EdgeInsets.all(32),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          if (filtered)
            Container(
              padding: const EdgeInsets.all(24),
              decoration: BoxDecoration(color: scheme.primaryContainer, borderRadius: BorderRadius.circular(20)),
              child: Icon(Icons.receipt_long_rounded, size: 48, color: AppTheme.accentFor(context)),
            )
          else
            const Mascot(MascotPose.quickaddJoy, size: 120),
          SizedBox(height: filtered ? 24 : 16),
          Text(
            filtered ? localizations.emptyStateTitle : localizations.noTransactions,
            style: Theme.of(context).textTheme.titleMedium,
            textAlign: TextAlign.center,
          ),
          SizedBox(height: 8),
          Text(
            filtered ? localizations.emptyStateSubtitle : localizations.tapToAddFirst,
            style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant),
            textAlign: TextAlign.center,
          ),
        ],
      ),
    );
  }

  Widget _buildTransactionRow(Transaction transaction) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final isInflow = transaction.type == TransactionType.inflow;
    final amountColor = isInflow ? scheme.primary : scheme.error;
    // Per the component spec: outflow amounts stay neutral onSurface, only
    // inflow is coloured — colouring both halves makes every row read like
    // an alert. The icon tint above still signals direction.
    final moneyColor = isInflow ? scheme.primary : scheme.onSurface;

    // A move leg: the move icon and "From → To", never its category; in the
    // family book, who moved the money.
    final isMove = transaction.isMove;
    final familyBook = showsFamilyBook(context);
    String? subtitle;
    if (isMove) {
      final by = transaction.addedBy;
      if (familyBook && by != null) {
        subtitle = localizations.addedByName(
            memberRefName(localizations, by, Provider.of<FamilyProvider?>(context, listen: false)));
      }
    } else {
      subtitle = categoryLabel(context, transaction.mainCategory, transaction.mainCategoryMy);
      if (transaction.repeatId != null) {
        subtitle += ' · ${localizations.partOfRepeat}';
      }
      // The account it is on (Personal), or "Paid by (name)" (Family).
      final account = entryAccountNote(context, localizations, transaction, familyBook: familyBook);
      if (account != null) subtitle += ' · $account';
    }

    return AppListRow(
      icon: isMove ? Icons.swap_horiz_rounded : CategoryIconDirectory.iconFor(transaction.mainCategoryId, transaction.mainCategory),
      iconBg: isMove
          ? scheme.secondaryContainer
          : (isInflow ? scheme.primaryContainer : scheme.errorContainer),
      iconColor: isMove ? scheme.onSecondaryContainer : amountColor,
      title: isMove
          ? moveRouteText(
              localizations,
              transaction,
              familyBook: familyBook,
              accounts: Provider.of<AccountProvider?>(context)?.accounts ?? const [],
              siblings: _transactions,
              family: Provider.of<FamilyProvider?>(context, listen: false),
            )
          : categoryLabel(context, transaction.subCategory, transaction.subCategoryMy),
      subtitle: subtitle,
      subtitleIcon: !isMove && transaction.repeatId != null ? Icons.repeat_rounded : null,
      onTap: () => _navigateToEditTransaction(transaction),
      trailing: Padding(
        padding: const EdgeInsets.only(left: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.end,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              '${isInflow ? '+' : '-'}${formatMoney(transaction.amount, transaction.currency)}',
              style: AppTheme.money(15, weight: FontWeight.w700, color: moneyColor),
            ),
            SizedBox(height: 2),
            Text(
              AppDates.compactDay(context, transaction.date),
              style: TextStyle(fontSize: 11, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
            ),
          ],
        ),
      ),
    );
  }

  void _navigateToEditTransaction(Transaction transaction) async {
    final result = await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => EditTransactionScreen(transaction: transaction, siblings: _transactions),
      ),
    );

    if (result == true || result == 'deleted' || result == MoveDetailView.undoneResult ||
        result == EditTransactionScreen.changedResult) {
      _refreshData();
    }
  }
}
