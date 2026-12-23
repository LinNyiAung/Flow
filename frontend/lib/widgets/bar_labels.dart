import 'dart:math' as math;

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/money_axis.dart';

/// The names under the bars of a chart inside a card, at the person's text
/// size: the row is as high as they need, and where neighbours would run into
/// each other only every second (third…) bar is named.
class BarLabels {
  BarLabels(this._context, this.labels, {required this.normalHeight})
      : _style = TextStyle(fontSize: 10, color: Theme.of(_context).colorScheme.onSurfaceVariant);

  static const double _gapAbove = 8;

  /// The least space between two names.
  static const double _between = 1;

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
    final step = _step(plotWidth / labels.length);
    return AxisTitles(
      sideTitles: SideTitles(
        showTitles: true,
        reservedSize: height,
        getTitlesWidget: (value, meta) {
          final i = value.toInt();
          if (i < 0 || i >= labels.length || i % step != 0) return const SizedBox.shrink();
          return Padding(
            padding: const EdgeInsets.only(top: _gapAbove),
            child: Text(labels[i], style: _style, textAlign: TextAlign.center),
          );
        },
      ),
    );
  }

  /// Every how many bars, [slot] apart, a name fits.
  int _step(double slot) {
    for (var step = 1; step < labels.length; step++) {
      var fits = true;
      for (var i = 0; fits && i + step < labels.length; i += step) {
        fits = (_size(i).width + _size(i + step).width) / 2 + _between <= step * slot;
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
