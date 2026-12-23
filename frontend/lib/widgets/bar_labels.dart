import 'dart:math' as math;

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/money_axis.dart';

/// The names under the bars of a chart inside a card, at the person's text
/// size: the row is as high as they need, and where neighbours would run into
/// each other only every second (third…) bar is named, counted from the last:
/// the newest is always named.
class BarLabels {
  BarLabels(this._context, this.labels, {required this.normalHeight})
      : _style = TextStyle(fontSize: 10, color: Theme.of(_context).colorScheme.onSurfaceVariant);

  static const double _gapAbove = 8;

  /// The least space between two names: with less they read as one word.
  static const double _between = 4;

  /// How far the last name may reach past the plot, into the card's padding.
  static const double _overhang = 12;

  final BuildContext _context;
  final List<String> labels;

  /// The row's height at the usual text size.
  final double normalHeight;

  /// The row's height, never less than [normalHeight]. The names of one chart
  /// all have as many lines, so a year of them tells.
  late final double height = [for (var i = 0; i < math.min(12, labels.length); i++) _size(i).height]
      .fold(normalHeight, (highest, height) => math.max(highest, _gapAbove + height.ceilToDouble()));

  final TextStyle _style;

  /// Measured only when needed: there can be a bar for every day of years.
  final Map<int, Size> _sizes = {};
  Size _size(int i) => _sizes[i] ??= chartTextSize(_context, labels[i], _style);

  /// The axis under a plot [plotWidth] wide, its bars evenly spread.
  AxisTitles titles(double plotWidth) {
    final step = _step(plotWidth);
    return AxisTitles(
      sideTitles: SideTitles(
        showTitles: true,
        reservedSize: height,
        getTitlesWidget: (value, meta) {
          final i = value.toInt();
          if (i < 0 || i >= labels.length || (labels.length - 1 - i) % step != 0) return const SizedBox.shrink();
          final name = Padding(
            padding: const EdgeInsets.only(top: _gapAbove),
            child: Text(labels[i], style: _style, textAlign: TextAlign.center),
          );
          final aside = _middle(i, plotWidth) - _barMiddle(i, plotWidth);
          return aside == 0 ? name : Transform.translate(offset: Offset(aside, 0), child: name);
        },
      ),
    );
  }

  double _barMiddle(int i, double plotWidth) => plotWidth * (i + 0.5) / labels.length;

  /// The middle of name [i]: under its bar, unless it would leave the card.
  double _middle(int i, double plotWidth) =>
      math.min(_barMiddle(i, plotWidth), plotWidth + _overhang - _size(i).width / 2);

  /// Every how many bars a name fits.
  int _step(double plotWidth) {
    for (var step = 1; step < labels.length; step++) {
      var fits = true;
      for (var i = labels.length - 1; fits && i >= step; i -= step) {
        fits = (_size(i).width + _size(i - step).width) / 2 + _between <=
            _middle(i, plotWidth) - _middle(i - step, plotWidth);
      }
      if (fits) return step;
    }
    return math.max(1, labels.length);
  }
}

/// The bubble over a touched bar: its name and its money figure. It stays
/// inside the chart, [chartWidth] wide with its axis, and the figure on one
/// line (smaller if it has to be).
BarTouchTooltipData barBubble(
  BuildContext context, {
  required double chartWidth,
  required Iterable<double> values,
  required Currency currency,
  required String Function(int bar) nameOf,
}) {
  const padding = EdgeInsets.symmetric(horizontal: 16, vertical: 8);
  const usualWidth = 120.0;
  final scheme = Theme.of(context).colorScheme;
  final style = AppTheme.money(12, weight: FontWeight.w700, color: scheme.onPrimary);
  // Digits are all as wide as each other, so the longest figure is the widest.
  final longest = values
      .map((value) => formatMoney(value, currency))
      .fold('', (longest, figure) => figure.length > longest.length ? figure : longest);
  final widest = chartTextSize(context, longest, style).width;
  final room = math.max(usualWidth, chartWidth - padding.horizontal);
  final figureStyle = widest <= room ? style : style.copyWith(fontSize: 12 * room / widest * 0.98);

  return BarTouchTooltipData(
    getTooltipColor: (group) => scheme.primary,
    tooltipPadding: padding,
    maxContentWidth: widest.ceilToDouble().clamp(usualWidth, room),
    fitInsideHorizontally: true,
    getTooltipItem: (group, groupIndex, rod, rodIndex) => BarTooltipItem(
      '${nameOf(group.x)}\n',
      style,
      children: [TextSpan(text: formatMoney(rod.toY, currency), style: figureStyle)],
    ),
  );
}
