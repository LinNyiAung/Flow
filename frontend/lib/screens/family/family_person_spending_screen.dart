import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/bar_labels.dart';
import 'package:frontend/widgets/hero_card.dart';

/// Fetches one person's month (memberId null: Whole family).
typedef PersonSpendingLoader = Future<FamilyPersonSpending> Function(DateTime month,
    {String? memberId, Currency? currency});

/// [amount] in [month] against [previous] the month before ("▲ 40% vs Oct");
/// null when there is nothing in either.
String? spendingComparison(AppLocalizations l, DateTime month, double amount, double previous) {
  if (amount == 0 && previous == 0) return null;
  final percent = previous == 0 ? null : ((amount - previous) / previous * 100).round();
  return l.familySpendingAgainst(percent, DateTime(month.year, month.month - 1));
}

/// One person of the family book, a month at a time, opened from Outflow
/// Analytics ([memberId] null: Whole family): what was spent on them by
/// category, their last 6 months, their biggest entries (their share of each)
/// and who added them. Read only: the entries don't open.
class FamilyPersonSpendingScreen extends StatefulWidget {
  const FamilyPersonSpendingScreen({
    super.key,
    required this.month,
    required this.firstMonth,
    required this.currency,
    this.memberId,
    required this.displayName,
    required this.loader,
    this.now,
  });

  /// The 1st of the month shown first.
  final DateTime month;

  /// The 1st of the earliest month the arrows go back to.
  final DateTime firstMonth;
  final Currency currency;
  final String? memberId;

  /// Shown in the title while loading (the app's own string for Whole family).
  final String displayName;
  final PersonSpendingLoader loader;

  /// The clock (tests fix it); the arrows go no further than this month.
  final DateTime Function()? now;

  @override
  State<FamilyPersonSpendingScreen> createState() => _FamilyPersonSpendingScreenState();
}

class _FamilyPersonSpendingScreenState extends State<FamilyPersonSpendingScreen> {
  FamilyPersonSpending? _data;
  String? _error;
  bool _loading = true;
  final Set<String> _open = {};
  late DateTime _month = widget.month;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  /// Never one month's figures under another's name while it loads.
  void _go(int months) {
    _month = DateTime(_month.year, _month.month + months);
    _data = null;
    _open.clear();
    _load();
  }

  Future<void> _load() async {
    final request = ++_request;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await widget.loader(_month, memberId: widget.memberId, currency: widget.currency);
      if (!mounted || request != _request) return;
      setState(() {
        _data = data;
        _loading = false;
      });
    } catch (e) {
      if (!mounted || request != _request) return;
      setState(() {
        _error = e is ApiException ? e.message : AppLocalizations.of(context).genericErrorOccurred;
        _loading = false;
      });
    }
  }

  String _name(AppLocalizations l) {
    final data = _data;
    if (widget.memberId == null) return l.wholeFamily;
    if (data != null && data.isFormer) return l.familyFormerName(data.displayName);
    return data?.displayName ?? widget.displayName;
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(_name(l))),
      body: RefreshIndicator(
        onRefresh: _load,
        color: AppTheme.accentFor(context),
        child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 32), children: [
          _monthBar(l),
          const SizedBox(height: 12),
          ..._body(l),
        ]),
      ),
    );
  }

  Widget _monthBar(AppLocalizations l) {
    final now = (widget.now ?? DateTime.now)();
    return Row(
      children: [
        IconButton(
          key: const Key('family-person-prev'),
          tooltip: l.previousMonth,
          icon: const Icon(Icons.chevron_left_rounded),
          onPressed: _month.isAfter(widget.firstMonth) ? () => _go(-1) : null,
        ),
        Expanded(
          child: Text(
            l.formatMonthYear(_month),
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.titleMedium,
          ),
        ),
        IconButton(
          key: const Key('family-person-next'),
          tooltip: l.nextMonth,
          icon: const Icon(Icons.chevron_right_rounded),
          onPressed: _month.isBefore(DateTime(now.year, now.month)) ? () => _go(1) : null,
        ),
      ],
    );
  }

  List<Widget> _body(AppLocalizations l) {
    final data = _data;
    if (_loading && data == null) {
      return const [Padding(padding: EdgeInsets.all(48), child: Center(child: CircularProgressIndicator()))];
    }
    if (_error != null) {
      return [
        Padding(
          padding: const EdgeInsets.all(32),
          child: Column(children: [
            Text(_error!, textAlign: TextAlign.center),
            const SizedBox(height: 12),
            FilledButton(key: const Key('family-person-retry'), onPressed: _load, child: Text(l.tryAgain)),
          ]),
        ),
      ];
    }
    if (data == null) return const [];
    return [
      HeroCard(
        label: l.accountSpent,
        value: formatMoney(data.amount, data.currency),
        supporting: spendingComparison(l, data.month, data.amount, data.previousAmount),
      ),
      if (data.addedBy.isNotEmpty) ...[
        const SizedBox(height: 8),
        Text(
          l.familySpendingAddedBy(data.addedBy
              .map((a) => '${a.isFormer ? l.familyFormerName(a.displayName) : a.displayName} (${a.count})')
              .join(', ')),
          style: TextStyle(fontSize: 12, color: Theme.of(context).colorScheme.onSurfaceVariant),
        ),
      ],
      if (data.categories.isNotEmpty) ...[
        _heading(l.familySpendingByCategory),
        for (final c in data.categories) ..._category(c, data.currency),
      ],
      _heading(l.familySpendingTrend),
      _trend(l, data),
      if (data.topEntries.isNotEmpty) ...[
        _heading(l.familySpendingBiggest),
        for (final e in data.topEntries) _entry(l, e, data.currency),
      ],
    ];
  }

  Widget _heading(String text) => Padding(
        padding: const EdgeInsets.only(top: 24, bottom: 8),
        child: Text(text, style: Theme.of(context).textTheme.titleMedium),
      );

  List<Widget> _category(CategorySpending c, Currency currency) {
    final scheme = Theme.of(context).colorScheme;
    final open = _open.contains(c.rowKey);
    return [
      InkWell(
        key: Key('family-person-category-${c.rowKey}'),
        borderRadius: BorderRadius.circular(8),
        onTap: c.subCategories.isEmpty
            ? null
            : () => setState(() => open ? _open.remove(c.rowKey) : _open.add(c.rowKey)),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Row(children: [
            Expanded(child: Text(categoryLabel(context, c.mainCategory, c.mainCategoryMy), style: const TextStyle(fontWeight: FontWeight.w600))),
            Text(formatMoney(c.amount, currency),
                style: AppTheme.money(13, weight: FontWeight.w700, color: scheme.onSurface)),
            if (c.subCategories.isNotEmpty)
              Icon(open ? Icons.expand_less_rounded : Icons.expand_more_rounded, size: 18, color: scheme.onSurfaceVariant),
          ]),
        ),
      ),
      if (open)
        for (final s in c.subCategories)
          Padding(
            key: Key('family-person-sub-${s.rowKey}'),
            padding: const EdgeInsets.only(left: 16, right: 18, bottom: 6),
            child: Row(children: [
              Expanded(child: Text(categoryLabel(context, s.subCategory, s.subCategoryMy), style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant))),
              Text(formatMoney(s.amount, currency), style: AppTheme.money(12, color: scheme.onSurfaceVariant)),
            ]),
          ),
    ];
  }

  Widget _trend(AppLocalizations l, FamilyPersonSpending data) {
    final scheme = Theme.of(context).colorScheme;
    final months = BarLabels(context, [for (final t in data.trend) l.formatShortMonth(t.month)], normalHeight: 28);
    final top = data.trend.fold<double>(0, (m, t) => t.amount > m ? t.amount : m);
    return SizedBox(
      height: 180,
      child: LayoutBuilder(
        builder: (context, constraints) => BarChart(
        swapAnimationDuration: Duration.zero,
        BarChartData(
          alignment: BarChartAlignment.spaceAround,
          maxY: top > 0 ? top * 1.15 : 1,
          gridData: const FlGridData(show: false),
          borderData: FlBorderData(show: false),
          barTouchData: BarTouchData(
            touchTooltipData: BarTouchTooltipData(
              getTooltipColor: (group) => scheme.primary,
              getTooltipItem: (group, groupIndex, rod, rodIndex) => BarTooltipItem(
                formatMoney(rod.toY, data.currency),
                AppTheme.money(12, weight: FontWeight.w700, color: scheme.onPrimary),
              ),
            ),
          ),
          titlesData: FlTitlesData(
            leftTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            bottomTitles: months.titles(constraints.maxWidth),
          ),
          barGroups: [
            for (var i = 0; i < data.trend.length; i++)
              BarChartGroupData(x: i, barRods: [
                BarChartRodData(
                  toY: data.trend[i].amount,
                  width: 18,
                  borderRadius: BorderRadius.circular(4),
                  color: i == data.trend.length - 1 ? AppTheme.accentFor(context) : AppTheme.accentFor(context).withValues(alpha: 0.45),
                ),
              ]),
          ],
        ),
      ),
      ),
    );
  }

  Widget _entry(AppLocalizations l, SpendingEntry e, Currency currency) {
    final scheme = Theme.of(context).colorScheme;
    final title = (e.description ?? '').trim().isEmpty ? categoryLabel(context, e.subCategory, e.subCategoryMy) : e.description!.trim();
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
            const SizedBox(height: 2),
            Text('${AppDates.full(context, e.date)} · ${categoryLabel(context, e.subCategory, e.subCategoryMy)}',
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant)),
            if (e.splitBetween > 1)
              Text(l.familySpendingSharedWith(e.splitBetween - 1),
                  style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant)),
          ]),
        ),
        const SizedBox(width: 8),
        Text(formatMoney(e.share, currency),
            style: AppTheme.money(13, weight: FontWeight.w700, color: scheme.onSurface)),
      ]),
    );
  }
}
