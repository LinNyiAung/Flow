import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/utils/money.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/category_groups.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/chart_buckets.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_locale.dart';
import 'package:frontend/widgets/bar_labels.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/chart_scale.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/widgets/account_filter.dart';
import 'package:frontend/widgets/account_narrowing.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/by_account_card.dart';
import 'package:frontend/widgets/by_person_card.dart';
import 'package:frontend/widgets/error_snack_bar.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/money_axis.dart';
import 'package:frontend/widgets/notification_bell.dart';
import 'package:frontend/widgets/stat_tile.dart';
import 'package:fl_chart/fl_chart.dart';
import '../../models/account.dart';
import '../../models/family.dart';
import '../../models/transaction.dart';
import '../../services/api_service.dart';
import '../../services/localization_service.dart';
import '../../widgets/app_drawer.dart';
import '../family/family_person_spending_screen.dart';
import 'package:frontend/utils/book_currency.dart';

enum TimePeriod { daily, monthly, yearly, custom }

class OutflowAnalyticsScreen extends StatefulWidget {
  const OutflowAnalyticsScreen({
    super.key,
    this.transactionLoader = ApiService.getTransactions,
    this.byPersonLoader = ApiService.getFamilyBreakdown,
    this.personLoader = ApiService.getFamilyPersonSpending,
  });

  /// Where the transactions come from; replaceable in tests.
  final TransactionLoader transactionLoader;

  /// The family book only: the amounts by person, and one person's month.
  final ByPersonLoader byPersonLoader;
  final PersonSpendingLoader personLoader;

  @override
  _OutflowAnalyticsScreenState createState() => _OutflowAnalyticsScreenState();
}

class _OutflowAnalyticsScreenState extends State<OutflowAnalyticsScreen>
    with AccountNarrowing {
  /// Below this card width the legend goes under the donut, so category
  /// names stay readable (e.g. 360 px phones).
  static const double _legendBesideMinWidth = 300;

  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  TimePeriod _selectedPeriod = TimePeriod.monthly;
  DateTime? _customStartDate;
  DateTime? _customEndDate;

  /// The entries shown: [allEntries], or those of the chosen account.
  List<Transaction> _filteredTransactions = [];

  int _touchedPieIndex = -1;
  int _touchedBarIndex = -1;
  bool _isLoading = false;

  /// The first and last day of the entries shown.
  DateTime _shownFrom = DateTime(2020);
  DateTime _shownTo = DateTime(2020);

  Currency? _selectedCurrency;

  // Derived from allEntries and accountId, but only recomputed when
  // one of those actually changes (see
  // _recomputeDerivedData) rather than on every
  // build() — build() used to call _getCategoryData/_getTimeSeriesData
  // directly, which re-walks every fetched transaction (up to 10,000) on
  // every rebuild, including the ones triggered just by tapping a donut
  // slice or bar to show its tooltip. That's what made the screen feel slow
  // while interacting with the charts.
  Map<String, double> _categoryData = {};
  Map<String, double> _timeSeriesData = {};

  /// The groups behind [_categoryData]'s keys, for display names.
  Map<String, MainCategoryTotal> _categoryGroups = {};

  /// The chosen-language name of the category group with [key].
  String _categoryNameOf(String key) {
    final group = _categoryGroups[key];
    return categoryLabel(context, group?.label ?? key, group?.labelMy);
  }
  ChartBucket _timeSeriesBucket = ChartBucket.monthOfYear;
  double _totalSpending = 0;

  void _recomputeDerivedData() {
    _filteredTransactions = narrowedEntries();
    _categoryData = _getCategoryData();
    // A custom period without both dates still shows the previous entries.
    if (_selectedPeriod != TimePeriod.custom || (_customStartDate != null && _customEndDate != null)) {
      _timeSeriesBucket = _bucketForPeriod;
    }
    _timeSeriesData = _getTimeSeriesData();
    _totalSpending = _categoryData.values.fold(0.0, (sum, amount) => sum + amount);
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      setState(() {
        _selectedCurrency = bookCurrency(context, listen: false);
      });
      _loadTransactions();
      loadFilterAccounts(context);
    });
  }

  @override
  Currency? get pageCurrency => _selectedCurrency;

  @override
  void recomputeShown() => _recomputeDerivedData();

  @override
  void clearTouches() {
    _touchedBarIndex = -1;
    _touchedPieIndex = -1;
  }

  Future<void> _refresh() => refreshWithAccounts(_loadTransactions);

  Future<void> _loadTransactions() async {
    holdOnlyEntriesOf(_selectedCurrency,
        custom: _selectedPeriod == TimePeriod.custom, from: _customStartDate, to: _customEndDate);
    final download = startDownload();
    setState(() => _isLoading = true);

    DateTime startDate;
    DateTime endDate = DateTime.now();

    switch (_selectedPeriod) {
      case TimePeriod.daily:
        startDate = DateTime(2020, 1, 1);
        break;
      case TimePeriod.monthly:
        startDate = DateTime(2020, 1, 1);
        break;
      case TimePeriod.yearly:
        startDate = DateTime(2020, 1, 1);
        break;
      case TimePeriod.custom:
        if (_customStartDate == null || _customEndDate == null) {
          setState(() => _isLoading = false);
          return;
        }
        startDate = _customStartDate!;
        endDate = _customEndDate!;
        break;
    }

    startDate = DateTime(startDate.year, startDate.month, startDate.day);
    endDate = DateTime(endDate.year, endDate.month, endDate.day); // the last day, all of it (sent as a day)

    try {
      // Fetched locally (not via TransactionProvider) so this 10k-row,
      // outflow-only list never replaces the shared list Home renders.
      final transactions = await widget.transactionLoader(
        type: TransactionType.outflow,
        startDate: startDate,
        endDate: endDate,
        currency: _selectedCurrency,
        limit: 10000,
      );
      if (!mounted || !isNewestDownload(download)) return;

      setState(() {
        allEntries = transactions.where((t) {
          // A move between accounts is not spending.
          if (t.isMove) return false;
          if (_selectedPeriod == TimePeriod.custom &&
              _customStartDate != null &&
              _customEndDate != null) {
            DateTime transDate = t.date.toLocal();
            DateTime customStart = DateTime(_customStartDate!.year, _customStartDate!.month, _customStartDate!.day);
            DateTime customEnd = DateTime(_customEndDate!.year, _customEndDate!.month, _customEndDate!.day, 23, 59, 59);
            return t.type == TransactionType.outflow &&
                transDate.isAfter(customStart.subtract(Duration(seconds: 1))) &&
                transDate.isBefore(customEnd.add(Duration(seconds: 1)));
          }
          return t.type == TransactionType.outflow;
        }).toList();
        _shownFrom = startDate;
        _shownTo = endDate;
        _recomputeDerivedData();
        _isLoading = false;
      });
      readUnknownAccounts();
    } catch (e) {
      if (!mounted || !isNewestDownload(download)) return;
      setState(() => _isLoading = false);

      {
        final localizations = AppLocalizations.of(context);
        ScaffoldMessenger.of(context).showSnackBar(
          errorSnackBar(Theme.of(context).colorScheme, '${localizations.errorLoadingTransactions} ${e.toString()}'),
        );
      }
    }
  }

  // Largest category first — donut slices, legend rows and the composition
  // insight all iterate this same map in insertion order, so sorting once
  // here keeps them all consistent with each other and with the mockup's
  // largest-first legend, instead of showing categories in whatever order
  // their first transaction happened to be fetched.
  Map<String, double> _getCategoryData() {
    Map<String, double> categoryTotals = {};

    // Grouped by the category's id, shown under its name.
    _categoryGroups = {};
    for (final group in groupByMainCategory(_filteredTransactions)) {
      _categoryGroups[group.key] = group;
      categoryTotals[group.key] = (categoryTotals[group.key] ?? 0) + group.amount;
    }

    final sortedEntries = categoryTotals.entries.toList()
      ..sort((a, b) => b.value.compareTo(a.value));
    return Map.fromEntries(sortedEntries);
  }

  /// Opens the page of a person, at the last month in which something shown
  /// here was spent on them.
  void _openPerson(BreakdownRow person) {
    final months = [
      for (final t in allEntries)
        if (person.isWholeFamily ? t.forWhom.isEmpty : t.forWhom.contains(person.memberId))
          DateTime(t.date.toLocal().year, t.date.toLocal().month),
    ]..sort();
    final now = DateTime.now();
    final allTime = _shownFrom == DateTime(2020);
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => FamilyPersonSpendingScreen(
          month: months.isEmpty ? DateTime(now.year, now.month) : months.last,
          // A custom period doesn't know what was spent before it.
          firstMonth: allTime && months.isNotEmpty ? months.first : DateTime(2020),
          currency: _selectedCurrency ?? Currency.mmk,
          memberId: person.memberId,
          displayName: person.displayName,
          loader: widget.personLoader,
        ),
      ),
    );
  }

  /// How the bar chart groups transactions for the selected period.
  ChartBucket get _bucketForPeriod {
    switch (_selectedPeriod) {
      case TimePeriod.daily:
        return ChartBucket.dayWithWeekday;
      case TimePeriod.monthly:
        return ChartBucket.monthOfYear;
      case TimePeriod.yearly:
        return ChartBucket.year;
      case TimePeriod.custom:
        if (_customStartDate == null || _customEndDate == null) return ChartBucket.day;
        final daysDiff = _customEndDate!.difference(_customStartDate!).inDays;
        if (daysDiff <= 7) return ChartBucket.dayWithWeekday;
        if (daysDiff <= 31) return ChartBucket.day;
        if (daysDiff <= 365) return ChartBucket.month;
        return ChartBucket.year;
    }
  }

  /// Keys are [ChartBuckets] keys (in time order); labels are made from them
  /// at display time, in the app's language.
  Map<String, double> _getTimeSeriesData() => ChartBuckets.group(
        _filteredTransactions,
        _timeSeriesBucket,
        dateOfItem: (t) => t.date.toLocal(),
        amountOf: (t) => t.amount,
      );

  @override
  Widget build(BuildContext context) {
    final categoryData = _categoryData;
    final timeSeriesData = _timeSeriesData;
    final totalSpending = _totalSpending;
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final accounts = filterAccounts(context, _selectedCurrency);
    final accountRows =
        accountId == null ? accountAmounts(context, accounts, amountByAccount) : const <AccountAmount>[];
    final barLabels = BarLabels(
      context,
      [
        for (final key in timeSeriesData.keys)
          ChartBuckets.axisLabel(key, _timeSeriesBucket, locale: dateLocaleOf(context))
      ],
      normalHeight: _timeSeriesBucket == ChartBucket.dayWithWeekday ? 40 : 30,
    );

    return Scaffold(
      key: _scaffoldKey,
      drawer: AppDrawer(),
      drawerEnableOpenDragGesture: true,
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        title: BookAppBarTitle(localizations.outflowAnalytics, routeName: '/outflow-analytics'),
        leading: IconButton(
          tooltip: localizations.openMenu,
          icon: const Icon(Icons.menu_rounded),
          onPressed: () => _scaffoldKey.currentState?.openDrawer(),
        ),
        actions: [
          const NotificationBell(),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        color: AppTheme.accentFor(context),
        child: SingleChildScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 130),
          // See inflow_analytics_screen.dart for why — isolates the chart's
          // custom painting into its own cached GPU layer so opening the
          // drawer (an overlay animation on top of this body) doesn't force
          // a re-raster of everything behind it every frame.
          child: RepaintBoundary(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _buildPeriodSelector(accounts),
              if (_selectedPeriod == TimePeriod.custom) ...[
                const SizedBox(height: 16),
                Row(
                  children: [
                    Expanded(
                      child: _buildDateSelector(localizations.startDate, _customStartDate, (date) {
                        setState(() => _customStartDate = date);
                        if (_customEndDate != null) _loadTransactions();
                      }),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: _buildDateSelector(localizations.endDateNoOp, _customEndDate, (date) {
                        setState(() => _customEndDate = date);
                        if (_customStartDate != null) _loadTransactions();
                      }),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 20),
              if (_isLoading)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 80),
                  child: Center(child: CircularProgressIndicator()),
                )
              else ...[
                HeroCard(
                  label: '${localizations.moneyOutLabel} ${_getPeriodLabel()}',
                  value: formatMoney(totalSpending, _selectedCurrency ?? Currency.mmk),
                  stats: [
                    StatTile(
                      icon: Icons.receipt_long_rounded,
                      label: localizations.transactions,
                      value: '${_filteredTransactions.length}',
                    ),
                    StatTile(
                      icon: Icons.calculate_rounded,
                      label: localizations.avgPerEntry,
                      value:
                          formatMoney(_filteredTransactions.isEmpty ? 0 : totalSpending / _filteredTransactions.length, _selectedCurrency ?? Currency.mmk),
                    ),
                  ],
                ),
                const SizedBox(height: 20),
                if (categoryData.isNotEmpty) ...[
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          // The period goes under the title when both don't
                          // fit on a line.
                          SizedBox(
                            width: double.infinity,
                            child: Wrap(
                              alignment: WrapAlignment.spaceBetween,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              spacing: 8,
                              runSpacing: 4,
                              children: [
                                Text(localizations.spendingByCategory, style: Theme.of(context).textTheme.titleMedium),
                                Text(
                                  _getPeriodLabel(),
                                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.accentFor(context)),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(height: 18),
                          // Legend beside the donut when there's room for
                          // readable names; under it on narrow phones.
                          LayoutBuilder(builder: (context, constraints) {
                            final donut = SizedBox(
                                width: 130,
                                height: 130,
                                child: Stack(
                                  alignment: Alignment.center,
                                  children: [
                                    PieChart(
                                      // See BarChart below — PieChartData is
                                      // rebuilt fresh every build(), so the
                                      // default implicit animation re-runs a
                                      // tween on every touch/rebuild for a
                                      // chart that never needs to animate.
                                      swapAnimationDuration: Duration.zero,
                                      PieChartData(
                                        pieTouchData: PieTouchData(
                                          touchCallback: (FlTouchEvent event, pieTouchResponse) {
                                            setState(() {
                                              if (!event.isInterestedForInteractions ||
                                                  pieTouchResponse == null ||
                                                  pieTouchResponse.touchedSection == null) {
                                                _touchedPieIndex = -1;
                                                return;
                                              }
                                              _touchedPieIndex =
                                                  pieTouchResponse.touchedSection!.touchedSectionIndex;
                                            });
                                          },
                                        ),
                                        sectionsSpace: 2,
                                        // centerSpaceRadius (40) + slice
                                        // radius (up to 58 touched) drew a
                                        // donut up to 196dp across inside a
                                        // 130x130 box — it overflowed the
                                        // box and bled into the title above.
                                        // Shrunk to fit: max outer radius 65
                                        // (touched) still fits the 130 box.
                                        centerSpaceRadius: 34,
                                        sections: _buildPieChartSections(categoryData, totalSpending),
                                      ),
                                    ),
                                    // Scaled down when needed, to stay inside
                                    // the round hole (68 across).
                                    ConstrainedBox(
                                      constraints: const BoxConstraints(maxWidth: 54, maxHeight: 40),
                                      child: FittedBox(
                                        fit: BoxFit.scaleDown,
                                        child: Column(
                                          mainAxisSize: MainAxisSize.min,
                                          children: [
                                            Text(
                                              formatMoneyCompact(totalSpending, _selectedCurrency ?? Currency.mmk),
                                              style: AppTheme.money(15, weight: FontWeight.w800, color: scheme.onSurface),
                                            ),
                                            Text(
                                              localizations.spentLabel,
                                              style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                                            ),
                                          ],
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                              );
                            final legend = _buildLegend(categoryData, totalSpending);
                            if (constraints.maxWidth < _legendBesideMinWidth) {
                              return Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [Center(child: donut), const SizedBox(height: 16), legend],
                              );
                            }
                            return Row(
                              crossAxisAlignment: CrossAxisAlignment.center,
                              children: [donut, const SizedBox(width: 18), Expanded(child: legend)],
                            );
                          }),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 16),
                  _buildCompositionInsight(categoryData, totalSpending),
                  const SizedBox(height: 16),
                  if (isFamilyBook(context))
                    ByPersonCard(
                      start: _shownFrom,
                      end: _shownTo,
                      currency: _selectedCurrency ?? Currency.mmk,
                      loader: widget.byPersonLoader,
                      onSelected: _openPerson,
                    ),
                ],
                if (accountRows.length >= 2) ...[
                  ByAccountCard(
                    title: localizations.accountPaidFrom,
                    rows: accountRows,
                    currency: _selectedCurrency ?? Currency.mmk,
                    color: scheme.error,
                    spokenShare: localizations.accountShareOfSpending,
                    onSelected: chooseAccount,
                  ),
                  const SizedBox(height: 16),
                ],
                if (timeSeriesData.isNotEmpty)
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(_getBarChartTitle(), style: Theme.of(context).textTheme.titleMedium),
                          const SizedBox(height: 16),
                          SizedBox(
                            // Names higher than usual don't cost the bars any height.
                            height: 220 + barLabels.height - barLabels.normalHeight,
                            child: LayoutBuilder(builder: (context, constraints) {
                              final leftTitles = moneyAxisTitles(
                                  context, _chartAxis(timeSeriesData), _selectedCurrency ?? Currency.mmk);
                              final plotWidth = constraints.maxWidth - leftTitles.sideTitles.reservedSize;
                              return BarChart(
                                swapAnimationDuration: Duration.zero,
                                BarChartData(
                                  alignment: BarChartAlignment.spaceAround,
                                  maxY: _chartAxis(timeSeriesData).maxY,
                                  barTouchData: BarTouchData(
                                    touchCallback: (FlTouchEvent event, barTouchResponse) {
                                      setState(() {
                                        if (!event.isInterestedForInteractions ||
                                            barTouchResponse == null ||
                                            barTouchResponse.spot == null) {
                                          _touchedBarIndex = -1;
                                          return;
                                        }
                                        _touchedBarIndex = barTouchResponse.spot!.touchedBarGroupIndex;
                                      });
                                    },
                                    touchTooltipData: barBubble(
                                      context,
                                      chartWidth: constraints.maxWidth,
                                      values: timeSeriesData.values,
                                      currency: _selectedCurrency ?? Currency.mmk,
                                      nameOf: (bar) => ChartBuckets.tooltipLabel(
                                          timeSeriesData.keys.elementAt(bar), _timeSeriesBucket,
                                          locale: dateLocaleOf(context)),
                                    ),
                                  ),
                                  titlesData: FlTitlesData(
                                    show: true,
                                    bottomTitles: barLabels.titles(plotWidth),
                                    leftTitles: leftTitles,
                                    topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                                    rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                                  ),
                                  gridData: FlGridData(
                                    show: true,
                                    drawVerticalLine: false,
                                    // Was a flat `50` — fine for values in the
                                    // tens/hundreds, catastrophic for money
                                    // values in the hundreds of thousands
                                    // (fl_chart tried to draw one gridline
                                    // every 50 units across a range like
                                    // 0–1,100,000: tens of thousands of
                                    // gridlines, every frame). Scaled to the
                                    // actual axis range instead, targeting
                                    // ~5 gridlines regardless of magnitude.
                                    horizontalInterval: _chartAxis(timeSeriesData).interval,
                                    getDrawingHorizontalLine: (value) {
                                      return FlLine(color: scheme.outlineVariant, strokeWidth: 1);
                                    },
                                  ),
                                  borderData: FlBorderData(show: false),
                                  barGroups: _buildBarChartGroups(timeSeriesData, plotWidth),
                                ),
                              );
                            }),
                          ),
                        ],
                      ),
                    ),
                  ),
                if (categoryData.isEmpty && timeSeriesData.isEmpty) _buildEmptyState(),
              ],
            ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildCompositionInsight(Map<String, double> data, double total) {
    if (data.isEmpty || total <= 0) return const SizedBox.shrink();
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final sorted = data.entries.toList()..sort((a, b) => b.value.compareTo(a.value));
    final top = sorted.first;
    final pct = (top.value / total) * 100;

    return Card(
      color: scheme.tertiaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            Icon(Icons.lightbulb_rounded, size: 20, color: scheme.tertiary),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                '${_categoryNameOf(top.key)} ${localizations.biggestOutflowCategoryMiddle} ${pct.toStringAsFixed(0)}% ${localizations.biggestOutflowCategorySuffix}',
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onTertiaryContainer, height: 1.5),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEmptyState() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 60),
      child: Center(
        child: Column(
          children: [
            Container(
              width: 88,
              height: 88,
              decoration: BoxDecoration(color: scheme.primaryContainer, shape: BoxShape.circle),
              child: Icon(Icons.analytics_rounded, size: 40, color: scheme.onPrimaryContainer),
            ),
            const SizedBox(height: 20),
            Text(
              localizations.noDataAvailable,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            Text(
              localizations.addTransactionsSeeSpendingAnalytics,
              style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant),
              textAlign: TextAlign.center,
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildPeriodSelector(List<Account> accounts) {
    final localizations = AppLocalizations.of(context);
    // The period buttons stay one row (scrolling sideways when a language's
    // labels don't fit); the currency menu has its own line below, rather
    // than sharing the row and pushing "Custom" onto a second line.
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _segmentedRow([
            _Segment(localizations.daily, TimePeriod.daily == _selectedPeriod, () => _selectPeriod(TimePeriod.daily)),
            _Segment(localizations.monthly, TimePeriod.monthly == _selectedPeriod, () => _selectPeriod(TimePeriod.monthly)),
            _Segment(localizations.yearly, TimePeriod.yearly == _selectedPeriod, () => _selectPeriod(TimePeriod.yearly)),
            _Segment(localizations.custom, TimePeriod.custom == _selectedPeriod, () => _selectPeriod(TimePeriod.custom)),
        ]),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            _currencyFilterChip(),
            if (accounts.isNotEmpty)
              AccountFilterButton(accounts: accounts, selectedId: accountId, onSelected: chooseAccount),
          ],
        ),
      ],
    );
  }

  // One dropdown chip for currency, rather than a whole separate labeled row
  // of per-currency choice chips underneath the period selector.
  Widget _currencyFilterChip() {
    final scheme = Theme.of(context).colorScheme;
    final currency = _selectedCurrency ?? Currency.mmk;
    final label = '${currency.symbol} ${currency.displayCode}';

    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: _pickCurrencyFilter,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.currency_exchange_rounded, size: 16, color: scheme.onSurfaceVariant),
            const SizedBox(width: 6),
            Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface)),
            const SizedBox(width: 2),
            Icon(Icons.expand_more_rounded, size: 16, color: scheme.onSurfaceVariant),
          ],
        ),
      ),
    );
  }

  void _pickCurrencyFilter() {
    final localizations = AppLocalizations.of(context);

    showAppBottomSheet<void>(
      context: context,
      // Scrolls when large text or a long list is higher than the screen.
      builder: (sheetContext) => SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(localizations.currency, style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 12),
            for (final currency in CurrencyDirectory.all)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('${currency.symbol} ${currency.displayCode} · ${currency.labelFor(Localizations.localeOf(context).languageCode)}'),
                trailing: _selectedCurrency == currency
                    ? Icon(Icons.check_circle_rounded, color: AppTheme.accentFor(sheetContext))
                    : null,
                onTap: () {
                  setState(() {
                    if (currency != _selectedCurrency) accountId = null;
                    _selectedCurrency = currency;
                  });
                  Navigator.pop(sheetContext);
                  _loadTransactions();
                },
              ),
          ],
        ),
      ),
    );
  }

  void _selectPeriod(TimePeriod period) {
    final previousPeriod = _selectedPeriod;
    setState(() => _selectedPeriod = period);
    if (period == TimePeriod.custom) {
      // Without both dates, wait for them to be picked.
      if (_customStartDate != null && _customEndDate != null) _loadTransactions();
      return;
    }

    // Daily, Monthly and Yearly all fetch the exact same 2020-to-now range
    // (see _loadTransactions), so switching between them was re-fetching up
    // to 10,000 transactions from the network for data already sitting in
    // memory — that round trip on every tab tap is what made the screen
    // feel slow. Only Custom uses a different range, so only refetch when
    // there's no data yet or we're arriving from Custom; otherwise just
    // re-bucket the transactions already loaded.
    if ((allEntries.isEmpty && !_isLoading) || previousPeriod == TimePeriod.custom) {
      _loadTransactions();
    } else {
      setState(_recomputeDerivedData);
    }
  }

  // Mockup renders period/currency filters as a row of discrete pills —
  // filled primary when selected, outlined otherwise (see "Outflow
  // analytics" markup, lines 407-411 of the prototype) — not a single
  // grouped, equal-width segmented track. One row that scrolls sideways
  // (with room after the last pill) when longer localized labels don't fit.
  Widget _segmentedRow(List<_Segment> segments) {
    final scheme = Theme.of(context).colorScheme;
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsetsDirectional.only(end: 8),
      child: Row(
        children: [
          for (final (i, s) in segments.indexed) ...[
            if (i > 0) const SizedBox(width: 8),
            GestureDetector(
              onTap: s.selected ? null : s.onTap,
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 150),
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
                decoration: BoxDecoration(
                  color: s.selected ? scheme.primary : Colors.transparent,
                  border: s.selected ? null : Border.all(color: scheme.outline),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  s.label,
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: s.selected ? FontWeight.w600 : FontWeight.w500,
                    color: s.selected ? scheme.onPrimary : scheme.onSurfaceVariant,
                  ),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildDateSelector(String label, DateTime? date, Function(DateTime) onDateSelected) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: () async {
        // A preset range can end after today (e.g. end of this month).
        final bounds = DatePickerBounds.clamped(
          initialDate: date ?? DateTime.now(),
          firstDate: DateTime(2020),
          lastDate: DateTime.now(),
        );
        final picked = await showDatePicker(
          context: context,
          initialDate: bounds.initialDate,
          firstDate: bounds.firstDate,
          lastDate: bounds.lastDate,
        );
        if (picked != null) onDateSelected(picked);
      },
      child: Card(
        margin: EdgeInsets.zero,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: TextStyle(fontSize: 10, color: scheme.onSurfaceVariant)),
              const SizedBox(height: 4),
              Text(
                date != null ? AppDates.full(context, date) : localizations.select,
                style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w500),
              ),
            ],
          ),
        ),
      ),
    );
  }

  List<PieChartSectionData> _buildPieChartSections(Map<String, double> data, double total) {
    final categories = data.keys.toList();
    final colors = AppTheme.chartCategoricalFor(context);

    return List.generate(categories.length, (i) {
      final isTouched = i == _touchedPieIndex;
      // Paired with centerSpaceRadius: 34 above — outer radius tops out at
      // 65 (34+31) even touched, fitting the 130x130 box exactly.
      final double radius = isTouched ? 31.0 : 28.0;

      return PieChartSectionData(
        color: colors[i % colors.length],
        value: data[categories[i]],
        title: '',
        radius: radius,
      );
    });
  }

  Widget _buildLegend(Map<String, double> data, double total) {
    final categories = data.keys.toList();
    final colors = AppTheme.chartCategoricalFor(context);
    final scheme = Theme.of(context).colorScheme;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: List.generate(categories.length, (i) {
        final percentage = total <= 0 ? 0.0 : (data[categories[i]]! / total) * 100;
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 4.5),
          child: Row(
            children: [
              Container(width: 10, height: 10, decoration: BoxDecoration(color: colors[i % colors.length], borderRadius: BorderRadius.circular(3))),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  _categoryNameOf(categories[i]),
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurface),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              Text(
                '${percentage.toStringAsFixed(0)}%',
                style: AppTheme.money(13, weight: FontWeight.w700, color: scheme.onSurface),
              ),
            ],
          ),
        );
      }),
    );
  }

  ChartAxis _chartAxis(Map<String, double> data) =>
      niceAxis(data.isEmpty ? 0 : data.values.reduce((a, b) => a > b ? a : b));

  List<BarChartGroupData> _buildBarChartGroups(Map<String, double> data, double plotWidth) {
    final scheme = Theme.of(context).colorScheme;
    List<String> keys = data.keys.toList();
    // Mockup's "Daily spend" bars are muted (var(--s-container)) except the
    // single peak day, which is highlighted in var(--accent).
    final peakValue = data.values.isEmpty ? 0.0 : data.values.reduce((a, b) => a > b ? a : b);

    return List.generate(keys.length, (i) {
      final isTouched = i == _touchedBarIndex;
      final isPeak = data[keys[i]] == peakValue;

      return BarChartGroupData(
        x: i,
        barRods: [
          BarChartRodData(
            toY: data[keys[i]]!,
            color: isPeak ? AppTheme.accentFor(context) : scheme.secondaryContainer,
            width: barWidth(plotWidth, keys.length, touched: isTouched),
            borderRadius: BorderRadius.circular(4),
          ),
        ],
      );
    });
  }

  String _getPeriodLabel() {
    final localizations = AppLocalizations.of(context);
    switch (_selectedPeriod) {
      case TimePeriod.daily:
        return localizations.byDayOfWeek;
      case TimePeriod.monthly:
        return localizations.byMonth;
      case TimePeriod.yearly:
        return localizations.byYear;
      case TimePeriod.custom:
        if (_customStartDate != null && _customEndDate != null) {
          return AppDates.range(context, _customStartDate!, _customEndDate!);
        }
        return localizations.customPeriod;
    }
  }

  String _getBarChartTitle() {
    final localizations = AppLocalizations.of(context);
    switch (_selectedPeriod) {
      case TimePeriod.daily:
        return localizations.spendingDayOfWeek;
      case TimePeriod.monthly:
        return localizations.spendingMonth;
      case TimePeriod.yearly:
        return localizations.spendingYear;
      case TimePeriod.custom:
        return localizations.spendingOverTime;
    }
  }
}

class _Segment {
  final String label;
  final bool selected;
  final VoidCallback onTap;
  _Segment(this.label, this.selected, this.onTap);
}
