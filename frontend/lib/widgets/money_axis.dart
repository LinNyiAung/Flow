import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/chart_scale.dart';
import 'package:frontend/utils/money.dart';

/// The size [text] is drawn at in a chart inside a card, at the person's text
/// size.
Size chartTextSize(BuildContext context, String text, TextStyle style) {
  // What a Text inside the card draws with.
  var drawn = Theme.of(context).textTheme.bodyMedium!.merge(style);
  if (MediaQuery.boldTextOf(context)) drawn = drawn.copyWith(fontWeight: FontWeight.bold);
  final painter = TextPainter(
    text: TextSpan(text: text, style: drawn),
    textDirection: TextDirection.ltr,
    textScaler: MediaQuery.textScalerOf(context),
  )..layout();
  final size = painter.size;
  painter.dispose();
  return size;
}

/// The value axis of a money bar chart inside a card: one short figure with
/// the currency's sign per gridline ("Ks936K"), as wide as the longest of
/// them needs at the person's text size, so none wraps or reaches the bars.
AxisTitles moneyAxisTitles(BuildContext context, ChartAxis axis, Currency currency, {double minY = 0}) {
  final style = AppTheme.money(10, weight: FontWeight.w600, color: Theme.of(context).colorScheme.onSurfaceVariant);
  var widest = 0.0;
  final steps = (axis.maxY / axis.interval).round();
  for (var i = (minY / axis.interval).round(); i <= steps; i++) {
    final width = chartTextSize(context, formatMoneyCompact(i * axis.interval, currency), style).width;
    if (width > widest) widest = width;
  }

  return AxisTitles(
    sideTitles: SideTitles(
      showTitles: true,
      // One label per gridline, up to a round top (see niceAxis), so labels
      // never crowd.
      interval: axis.interval,
      getTitlesWidget: (value, meta) =>
          Text(formatMoneyCompact(value, currency), maxLines: 1, softWrap: false, style: style),
      // The label is centred, so half of the extra is the gap to the bars.
      reservedSize: widest.ceilToDouble() + 8,
    ),
  );
}
