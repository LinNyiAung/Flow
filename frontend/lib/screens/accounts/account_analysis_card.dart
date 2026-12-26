import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/chart_scale.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/money_axis.dart';
import 'package:frontend/widgets/progress_meter.dart';

typedef AccountAnalysisLoader = Future<AccountAnalysis> Function(String accountId,
    {required DateTime startDate, required DateTime endDate});

/// One account's figures for a month or a year: what came in, went out and
/// moved, its balance over that time, and what it was spent on. It loads on its
/// own, so a failure here leaves the rest of the page alone.
class AccountAnalysisCard extends StatefulWidget {
  final String accountId;
  final String currency;
  final AccountAnalysisLoader loader;

  /// A new number reads the figures again (an entry changed); the old ones
  /// stay until the new are here.
  final int revision;

  const AccountAnalysisCard({
    super.key,
    required this.accountId,
    required this.currency,
    this.loader = ApiService.getAccountAnalysis,
    this.revision = 0,
  });

  @override
  State<AccountAnalysisCard> createState() => _AccountAnalysisCardState();
}

// Kept alive: the page is a lazy list, and scrolling down the entries must not
// forget the chosen period.
class _AccountAnalysisCardState extends State<AccountAnalysisCard> with AutomaticKeepAliveClientMixin {
  bool _yearly = false;

  /// The first day of the chosen month; the year view shows its year.
  DateTime _month = DateTime(DateTime.now().year, DateTime.now().month);

  AccountAnalysis? _figures;
  String? _error;

  /// Only the latest request's answer is shown.
  int _request = 0;

  @override
  bool get wantKeepAlive => true;

  DateTime get _start => _yearly ? DateTime(_month.year) : _month;
  DateTime get _end => _yearly ? DateTime(_month.year, 12, 31) : DateTime(_month.year, _month.month + 1, 0);
  bool get _isCurrent => !_end.isBefore(DateUtils.dateOnly(DateTime.now()));

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(AccountAnalysisCard old) {
    super.didUpdateWidget(old);
    if (old.revision != widget.revision) _load(keep: true);
  }

  /// [keep]: the figures shown stay until the new ones are here.
  Future<void> _load({bool keep = false}) async {
    final request = ++_request;
    setState(() {
      if (!keep) _figures = null;
      _error = null;
    });
    try {
      final figures = await widget.loader(widget.accountId, startDate: _start, endDate: _end);
      if (!mounted || request != _request) return;
      setState(() => _figures = figures);
    } catch (e) {
      if (!mounted || request != _request) return;
      setState(() {
        _figures = null;
        _error = e.toString().replaceAll('Exception: ', '');
      });
    }
  }

  void _step(int direction) {
    final now = DateTime.now();
    var month = DateTime(_month.year, _month.month + direction * (_yearly ? 12 : 1));
    if (month.isAfter(now)) month = DateTime(now.year, now.month);
    _month = month;
    _load();
  }

  void _show({required bool yearly}) {
    if (yearly == _yearly) return;
    _yearly = yearly;
    _load();
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final figures = _figures;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Wrap(spacing: 8, runSpacing: 8, children: [
              _pill(l.month, selected: !_yearly, onTap: () => _show(yearly: false)),
              _pill(l.year, selected: _yearly, onTap: () => _show(yearly: true)),
            ]),
            Row(children: [
              IconButton(
                key: const ValueKey('analysis-previous'),
                tooltip: l.accountPreviousPeriod,
                icon: const Icon(Icons.chevron_left_rounded),
                onPressed: () => _step(-1),
              ),
              Expanded(
                child: Text(
                  _yearly ? l.formatYear(_month) : l.formatMonthYear(_month),
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
              ),
              IconButton(
                key: const ValueKey('analysis-next'),
                tooltip: l.accountNextPeriod,
                icon: const Icon(Icons.chevron_right_rounded),
                onPressed: _isCurrent ? null : () => _step(1),
              ),
            ]),
            if (figures != null)
              ..._content(l, figures)
            else if (_error != null)
              Column(children: [
                Text(_error!, style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
                TextButton(onPressed: _load, child: Text(l.tryAgain)),
              ])
            else
              const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())),
          ],
        ),
      ),
    );
  }

  Widget _pill(String label, {required bool selected, required VoidCallback onTap}) {
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      button: true,
      selected: selected,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
          decoration: BoxDecoration(
            color: selected ? scheme.primary : Colors.transparent,
            border: Border.all(color: selected ? scheme.primary : scheme.outline),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 13,
              fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
              color: selected ? scheme.onPrimary : scheme.onSurfaceVariant,
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _content(AppLocalizations l, AccountAnalysis figures) {
    final scheme = Theme.of(context).colorScheme;
    final currency = Currency.fromString(widget.currency);

    Widget amount(double value, Color color) => FittedBox(
          fit: BoxFit.scaleDown,
          child: Text(
            formatMoney(value, currency),
            maxLines: 1,
            style: AppTheme.money(14, weight: FontWeight.w700, color: color),
          ),
        );
    // The amount drops to its own line when both don't fit on one.
    Widget line(String label, double value, Color color) => Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            children: [Text(label), amount(value, color)],
          ),
        );
    Widget balance(String label, double value) => line(
        label, value, value < 0 && !roundsToZero(value, currency) ? scheme.error : scheme.onSurface);

    return [
      line(l.accountMoneyIn, figures.income, AppTheme.accentFor(context)),
      line(l.accountSpent, figures.spending, scheme.error),
      for (final (label, value) in [
        (l.accountMovedIn, figures.movedIn),
        (l.accountMovedOut, figures.movedOut),
        (l.accountPaidForFamily, figures.paidForFamily),
      ])
        if (!roundsToZero(value, currency)) line(label, value, scheme.onSurface),
      // Not the theme's indent, which is for lists with icons.
      const Divider(height: 24, indent: 0, endIndent: 0),
      balance(l.accountStartBalance, figures.startBalance),
      balance(l.accountEndBalance, figures.endBalance),
      if (figures.balancePoints.length >= 2) _chart(l, figures, currency),
      if (figures.spendingByCategory.isNotEmpty) ...[
        const SizedBox(height: 20),
        Text(l.accountMostSpentOn, style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 4),
        for (final category in figures.spendingByCategory) ...[
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 12,
              children: [
                Text(reportCategoryLabel(context, category),
                    style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                amount(category.amount, scheme.error),
              ],
            ),
          ),
          const SizedBox(height: 7),
          ExcludeSemantics(child: ProgressMeter(value: category.percentage / 100, overrideColor: scheme.error)),
          const SizedBox(height: 5),
          Text(
            '${shareLabel(category.percentage / 100)} ${l.ofTotal}',
            style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
          ),
        ],
      ],
    ];
  }

  /// The balance over the period. The start and end figures say what it shows,
  /// so a screen reader gets one sentence instead of the axis and dates.
  Widget _chart(AppLocalizations l, AccountAnalysis figures, Currency currency) {
    final scheme = Theme.of(context).colorScheme;
    final points = figures.balancePoints;
    final balances = [for (final p in points) p.balance];
    final axis = signedAxis(
      balances.reduce((a, b) => a < b ? a : b),
      balances.reduce((a, b) => a > b ? a : b),
    );
    String day(DateTime date) => _yearly ? l.formatShortMonth(date) : AppDates.compactDay(context, date);
    final dateStyle = TextStyle(fontSize: 10, color: scheme.onSurfaceVariant);
    return Padding(
      padding: const EdgeInsets.only(top: 20),
      child: Semantics(
        container: true,
        label: l.accountBalanceTrend(
            formatMoney(figures.startBalance, currency), formatMoney(figures.endBalance, currency)),
        child: ExcludeSemantics(
          child: Column(children: [
            SizedBox(
              height: 180,
              child: LineChart(LineChartData(
                minX: 0,
                maxX: points.length - 1,
                minY: axis.minY,
                maxY: axis.maxY,
                lineTouchData: const LineTouchData(enabled: false),
                titlesData: FlTitlesData(
                  leftTitles: moneyAxisTitles(context, (maxY: axis.maxY, interval: axis.interval), currency,
                      minY: axis.minY),
                  bottomTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                  topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                  rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                ),
                gridData: FlGridData(
                  drawVerticalLine: false,
                  horizontalInterval: axis.interval,
                  getDrawingHorizontalLine: (value) => FlLine(color: scheme.outlineVariant, strokeWidth: 1),
                ),
                borderData: FlBorderData(show: false),
                lineBarsData: [
                  LineChartBarData(
                    spots: [for (var i = 0; i < points.length; i++) FlSpot(i.toDouble(), points[i].balance)],
                    color: AppTheme.accentFor(context),
                    barWidth: 2,
                    dotData: const FlDotData(show: false),
                  ),
                ],
              )),
            ),
            const SizedBox(height: 8),
            Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
              Flexible(child: Text(day(points.first.date), style: dateStyle)),
              const SizedBox(width: 8),
              Flexible(child: Text(day(points.last.date), style: dateStyle, textAlign: TextAlign.end)),
            ]),
          ]),
        ),
      ),
    );
  }
}
