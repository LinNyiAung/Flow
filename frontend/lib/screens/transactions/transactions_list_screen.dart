import 'dart:async';

import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/utils/money.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/utils/entry_account_note.dart';
import 'package:frontend/utils/move_route.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/read_again.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/notification_bell.dart';
import 'package:frontend/widgets/read_only_banner.dart';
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

/// [transactions] by the day they are dated, in the order they come.
Map<DateTime, List<Transaction>> transactionsByDay(List<Transaction> transactions) {
  final days = <DateTime, List<Transaction>>{};
  for (final t in transactions) {
    days.putIfAbsent(DateUtils.dateOnly(t.date), () => []).add(t);
  }
  return days;
}

/// A day's net total; null when it has none: several currencies can't be
/// added, and moves alone are not income or spending.
String? transactionsDayTotal(List<Transaction> day) {
  final currencies = {for (final t in day) if (!t.isMove) t.currency};
  return currencies.length == 1 ? transactionsNetTotal(day, currencies.first) : null;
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

  static const Key searchKey = ValueKey('entries-search');
  static const Key clearSearchKey = ValueKey('entries-search-clear');

  /// How long the typing rests before it is searched.
  static const Duration searchPause = Duration(milliseconds: 400);

  /// The longest text the server searches for, in its own count (code points).
  static const int maxSearchLength = 100;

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
  bool _isLoading = true; // the first load starts right after the first frame

  /// What [_transactions] answers (the filters and the search); null until a
  /// load worked, and after one that failed: then nothing is known.
  Object? _shown;

  /// Bumped for every new (filtered) load; older responses are dropped.
  int _requestId = 0;

  final TextEditingController _searchController = TextEditingController();

  /// The text the list was last asked for; empty: no search.
  String _search = '';

  /// Runs while the person types, until the text is searched.
  Timer? _searchTimer;

  String get _typedSearch => _searchController.text.trim();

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

  /// Searches once the typing rests. From here on an answer to the older text
  /// is dropped, also when it is still on its way.
  void _onSearchChanged(String _) {
    if (_searchTimer == null && _typedSearch == _search) return;
    _searchTimer?.cancel();
    _requestId++;
    _isLoadingMore = false;
    _searchTimer = Timer(TransactionsListScreen.searchPause, _fetchTransactionsWithFilter);
  }

  void _clearSearch() {
    _searchController.clear();
    _fetchTransactionsWithFilter();
  }

  Object get _query => (_selectedFilterType, _apiStartDate, _apiEndDate, _selectedCurrency, _repeatId, _search);

  void _onScroll() {
    if (_scrollController.position.pixels >= _scrollController.position.maxScrollExtent - 200) {
      // Not while a new text waits to be searched: that starts a new list.
      if (!_isLoadingMore && _hasMoreData && _searchTimer == null) {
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
        search: _search,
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

  /// The first page for the filters and the text as they are now.
  Future<void> _fetchTransactionsWithFilter() async {
    _searchTimer?.cancel();
    _searchTimer = null;
    final requestId = ++_requestId;
    setState(() {
      _search = _typedSearch;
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
        search: _search,
        limit: _currentLimit,
        skip: 0,
      );
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _transactions = result;
        _shown = _query;
        _isLoading = false;
        _hasMoreData = result.length >= _currentLimit;
      });
    } catch (e) {
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _isLoading = false;
        _hasMoreData = false;
        // What was listed for the same question stays.
        if (_shown == _query) return;
        _shown = null;
        _transactions = [];
      });
      _showLoadError(e);
    }
  }

  @override
  void dispose() {
    _searchTimer?.cancel();
    _searchController.dispose();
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
        // Scrolls where the options are higher than the phone (large text).
        return SingleChildScrollView(
          child: Column(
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
                  _readIfMaybeStored(result);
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
                  _readIfMaybeStored(result);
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
                  _readIfMaybeStored(result);
                },
              ),
            ],
          ),
        );
      },
    );
  }

  /// A form was left after a save without an answer: the entries may be there.
  void _readIfMaybeStored(Object? result) {
    if (result != maybeStoredResult || !mounted) return;
    readEntriesAgain(context);
    _refreshData();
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
      subtitleLines: 2,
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
    final days = transactionsByDay(transactions);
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
        // With two buttons in the bar the book chip needs the bar's empty space
        // after the title too, or "Personal" is cut on a 390 px phone.
        titleSpacing: 0,
        title: Padding(
          padding: const EdgeInsetsDirectional.only(start: NavigationToolbar.kMiddleSpacing),
          child: BookAppBarTitle(localizations.transactions, routeName: '/transactions'),
        ),
        leading: IconButton(
          tooltip: localizations.openMenu,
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
          const NotificationBell(),
        ],
      ),
      body: LayoutBuilder(
        builder: (context, constraints) => Column(
          children: [
            // Scrolls when it would leave no room for the entries (a small phone
            // with the keyboard open, large text).
            ConstrainedBox(
              constraints: BoxConstraints(maxHeight: constraints.maxHeight * 0.6),
              child: SingleChildScrollView(
                child: Column(
                  children: [
                    _buildSearchField(localizations),
                    _buildFilterBar(hasActiveFilters),
                    _buildCountRow(transactions, localizations, scheme),
                  ],
                ),
              ),
            ),
            Expanded(
              child: RefreshIndicator(
                onRefresh: _refreshData,
                color: AppTheme.accentFor(context),
                child: _isLoading
                    ? Center(child: CircularProgressIndicator(semanticsLabel: localizations.loadingFigures))
                    : transactions.isEmpty
                        ? _buildEmptyState(localizations, filtered: hasActiveFilters)
                        : ListView(
                            controller: _scrollController,
                            // A short list can be pulled down too.
                            physics: const AlwaysScrollableScrollPhysics(),
                            keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
                            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                            children: [
                              for (final (i, day) in days.entries.indexed) ...[
                                // The last day may go on in what is not loaded yet.
                                _buildDayHeading(day.key, day.value,
                                    whole: !_hasMoreData || i < days.length - 1, first: i == 0),
                                _buildDayCard(day.value),
                              ],
                              if (_hasMoreData)
                                Padding(
                                  padding: const EdgeInsets.symmetric(vertical: 24),
                                  child: Center(
                                    child: Column(
                                      children: [
                                        SizedBox(
                                          width: 24,
                                          height: 24,
                                          child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.accentFor(context)),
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
      ),
      // Nothing can be added to a read-only family (as on Home).
      floatingActionButton: isFamilyReadOnly(context)
          ? null
          : FloatingActionButton(
              onPressed: _navigateToAddTransaction,
              tooltip: localizations.addTransactionFabTooltip,
              child: Icon(Icons.add_rounded),
            ),
    );
  }

  /// Finds entries by their note, category, account or amount (the server
  /// looks), together with the filters below it.
  Widget _buildSearchField(AppLocalizations localizations) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
      child: ListenableBuilder(
        listenable: _searchController,
        // The hint is the field's name; a text in the field hides it.
        builder: (context, _) => Semantics(
          label: _searchController.text.isEmpty ? null : localizations.searchEntries,
          child: TextField(
            key: TransactionsListScreen.searchKey,
            controller: _searchController,
            onChanged: _onSearchChanged,
            onSubmitted: (_) {
              if (_searchTimer != null) _fetchTransactionsWithFilter();
            },
            textInputAction: TextInputAction.search,
            inputFormatters: [_SearchLength()],
            decoration: InputDecoration(
              hintText: localizations.searchEntries,
              hintMaxLines: 1,
              isDense: true,
              prefixIcon: const Icon(Icons.search_rounded),
              suffixIcon: _searchController.text.isEmpty
                  ? null
                  : IconButton(
                      key: TransactionsListScreen.clearSearchKey,
                      tooltip: localizations.clearSearch,
                      icon: const Icon(Icons.close_rounded),
                      onPressed: _clearSearch,
                    ),
            ),
          ),
        ),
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
                  ? Icon(Icons.check_circle_rounded, color: AppTheme.accentFor(sheetContext))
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
                  ? Icon(Icons.check_circle_rounded, color: AppTheme.accentFor(sheetContext))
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
                child: Icon(
                  Icons.close_rounded,
                  size: 16,
                  color: scheme.onSurfaceVariant,
                  semanticLabel: AppLocalizations.of(context).clearDates,
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }

  /// How many are listed, and their net total. Empty (and as high) while they
  /// are not known: before the first answer, while another list is read and
  /// after a load that failed.
  Widget _buildCountRow(List<Transaction> transactions, AppLocalizations localizations, ColorScheme scheme) {
    final known = _shown != null && !_isLoading;
    final count = transactions.length;
    final countLabel = !known
        ? ''
        : count == 1
            ? localizations.oneTransactionLabel
            : '$count ${localizations.transactionsCountSuffix}';

    // A total is only meaningful in a single currency. If the user hasn't
    // filtered to one but every visible entry happens to share one anyway
    // (the common case), use that — only fall back to a placeholder when
    // the list is genuinely mixed-currency.
    final currencies = transactions.map((t) => t.currency).toSet();
    final totalCurrency = _selectedCurrency ?? (currencies.length == 1 ? currencies.first : null);

    String totalLabel;
    if (!known) {
      totalLabel = '';
    } else if (totalCurrency != null) {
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
          // Drawn smaller when large text makes it wider than its half.
          ConstrainedBox(
            constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * 0.5),
            child: FittedBox(
              fit: BoxFit.scaleDown,
              child: Text(totalLabel, style: AppTheme.money(13, weight: FontWeight.w700, color: scheme.onSurface)),
            ),
          ),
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
          child: Center(
            child: _shown == null
                ? _loadFailed(localizations)
                : _search.isNotEmpty
                    ? _noMatch(localizations, scheme, filtered: filtered)
                    : _emptyStateContent(localizations, scheme, filtered: filtered),
          ),
        ),
      ),
    );
  }

  /// The list could not be read: that says nothing about what there is.
  Widget _loadFailed(AppLocalizations localizations) => Padding(
        padding: const EdgeInsets.all(32),
        child: Column(
          children: [
            Text(
              localizations.entriesLoadFailed,
              style: Theme.of(context).textTheme.titleMedium,
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: _refreshData,
              child: Text(localizations.tryAgain, textAlign: TextAlign.center),
            ),
          ],
        ),
      );

  Widget _noMatch(AppLocalizations localizations, ColorScheme scheme, {required bool filtered}) => Padding(
        padding: const EdgeInsets.all(32),
        child: Column(
          children: [
            Icon(Icons.search_off_rounded, size: 48, color: scheme.onSurfaceVariant),
            const SizedBox(height: 16),
            Text(
              localizations.searchNoMatch(_search),
              style: Theme.of(context).textTheme.titleMedium,
              textAlign: TextAlign.center,
            ),
            if (filtered) ...[
              const SizedBox(height: 8),
              Text(
                localizations.searchNoMatchFiltered,
                style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant),
                textAlign: TextAlign.center,
              ),
            ],
            const SizedBox(height: 16),
            OutlinedButton(
              onPressed: _clearSearch,
              child: Text(localizations.clearSearch, textAlign: TextAlign.center),
            ),
          ],
        ),
      );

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

  /// "Today", "Yesterday" or the date, and what the day comes to ([whole]:
  /// all of its entries are here).
  Widget _buildDayHeading(DateTime day, List<Transaction> entries, {required bool whole, required bool first}) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final now = DateTime.now();
    final name = day == DateUtils.dateOnly(now)
        ? localizations.todayLabel
        : day == DateTime(now.year, now.month, now.day - 1)
            ? localizations.yesterdayLabel
            : AppDates.weekdayCompact(context, day, now: now);
    final total = whole ? transactionsDayTotal(entries) : null;
    return Padding(
      key: ValueKey('day-heading-${toCalendarDateString(day)}'),
      padding: EdgeInsets.fromLTRB(2, first ? 10 : 20, 2, 8),
      // The total goes under the name when both don't fit on a line.
      child: Wrap(
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 12,
        children: [
          Semantics(
            header: true,
            child: Text(name, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onSurface)),
          ),
          if (total != null)
            FittedBox(
              fit: BoxFit.scaleDown,
              child: Text(total, style: AppTheme.money(13, weight: FontWeight.w600, color: scheme.onSurfaceVariant)),
            ),
        ],
      ),
    );
  }

  Widget _buildDayCard(List<Transaction> entries) => Container(
        decoration: BoxDecoration(
          color: Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(16),
          boxShadow: const [BoxShadow(color: Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
        ),
        clipBehavior: Clip.antiAlias,
        child: Column(
          children: [
            for (final (i, t) in entries.indexed) ...[
              if (i > 0) const Divider(height: 1),
              _buildTransactionRow(t),
            ],
          ],
        ),
      );

  Widget _buildTransactionRow(Transaction transaction) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final isInflow = transaction.type == TransactionType.inflow;
    final amountColor = isInflow ? AppTheme.accentFor(context) : scheme.error;
    // Per the component spec: outflow amounts stay neutral onSurface, only
    // inflow is coloured — colouring both halves makes every row read like
    // an alert. The icon tint above still signals direction.
    final moneyColor = isInflow ? AppTheme.accentFor(context) : scheme.onSurface;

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
      // The search looks in the note too: it shows why the entry is here.
      note: _search.isEmpty ? null : transaction.description?.trim(),
      subtitleIcon: !isMove && transaction.repeatId != null ? Icons.repeat_rounded : null,
      onTap: () => _navigateToEditTransaction(transaction),
      trailing: Container(
        // With large text on a small phone a long amount is drawn smaller,
        // so that there is room for what the entry is.
        constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * 0.42),
        padding: const EdgeInsets.only(left: 8),
        child: FittedBox(
          fit: BoxFit.scaleDown,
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
      ),
    );
  }

  void _navigateToEditTransaction(Transaction transaction) async {
    // Else the keyboard comes back with the list.
    FocusManager.instance.primaryFocus?.unfocus();
    if (await EditTransactionScreen.open(context, transaction, siblings: _transactions)) _refreshData();
  }
}

/// Cuts what the server would refuse as too long.
class _SearchLength extends TextInputFormatter {
  @override
  TextEditingValue formatEditUpdate(TextEditingValue oldValue, TextEditingValue newValue) {
    if (newValue.text.runes.length <= TransactionsListScreen.maxSearchLength) return newValue;
    final kept = StringBuffer();
    var length = 0;
    for (final character in newValue.text.characters) {
      length += character.runes.length;
      if (length > TransactionsListScreen.maxSearchLength) break;
      kept.write(character);
    }
    return TextEditingValue(text: '$kept', selection: TextSelection.collapsed(offset: kept.length));
  }
}
