import 'dart:math';

import 'package:flutter/material.dart';
import 'package:frontend/utils/line_breaks.dart';

/// A top-bar title that is never cut off with "…".
///
/// One line at the bar's own size when it fits, or a little smaller. Otherwise
/// (long Myanmar titles on a 360 px phone) two smaller lines, broken at a space or, when the
/// words are too long for that, between two Myanmar syllables; and if even that
/// is too big for the bar, the two lines are scaled down to fit.
class AppBarTitle extends StatelessWidget {
  const AppBarTitle(this.text, {super.key, this.style});

  final String text;

  /// Merged over the bar's title style.
  final TextStyle? style;

  /// Narrower than this, a title can't be read at any size; screens with a
  /// crowded bar (New entry, Edit transaction) drop it instead.
  static const double minWidth = 64;

  /// Size of the two-line form, relative to the bar's title size.
  static const double wrappedScale = 0.75;

  /// The room [text] needs to be shown at the two-line size with no word
  /// broken. From inside an app bar's title.
  static double wantedWidth(BuildContext context, String text) =>
      _TwoLines.of(context, text, const TextStyle()).width;

  /// The room [text] needs on one line at that smaller size. From inside an
  /// app bar's title.
  static double oneLineWidth(BuildContext context, String text) {
    final base = DefaultTextStyle.of(context).style;
    final painter = _painter(context, text, base.copyWith(fontSize: (base.fontSize ?? 22) * wrappedScale));
    final width = painter.width.ceilToDouble();
    painter.dispose();
    return width;
  }

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final oneLine = Text(text, style: style, maxLines: 1, softWrap: false);
        if (!constraints.hasBoundedWidth) return oneLine;
        // AppBar lets its title be as tall as it likes; keep it to the bar.
        final maxHeight = constraints.hasBoundedHeight
            ? constraints.maxHeight
            : (AppBarTheme.of(context).toolbarHeight ?? kToolbarHeight);

        final whole = _painter(context, text, DefaultTextStyle.of(context).style.merge(style));
        final fits = whole.width <= constraints.maxWidth && whole.height <= maxHeight;
        whole.dispose();
        if (fits) return oneLine;

        final lines = _TwoLines.of(context, text, style ?? const TextStyle(), maxWidth: constraints.maxWidth);
        // The lines are measured, so nothing may break them again.
        final twoLines = Text(
          lines.text,
          semanticsLabel: text,
          style: lines.style,
          softWrap: false,
          overflow: TextOverflow.visible,
        );
        if (lines.width <= constraints.maxWidth && lines.height <= maxHeight) return twoLines;
        return SizedBox(
          width: min(constraints.maxWidth, lines.width),
          height: min(maxHeight, lines.height),
          child: FittedBox(
            fit: BoxFit.scaleDown,
            alignment: AlignmentDirectional.centerStart,
            child: twoLines,
          ),
        );
      },
    );
  }
}

TextPainter _painter(BuildContext context, String text, TextStyle style) => TextPainter(
      text: TextSpan(text: text, style: style),
      textDirection: Directionality.of(context),
      textScaler: MediaQuery.textScalerOf(context),
    )..layout();

/// A title at the smaller size, on two lines (one when it fits or can't be
/// broken), and how much room that takes.
class _TwoLines {
  const _TwoLines._(this.text, this.style, this.width, this.height);

  final String text;

  /// To merge over the bar's title style.
  final TextStyle style;
  final double width;
  final double height;

  /// Broken where the two lines are the most alike in width: at a space, or
  /// between two syllables when there is none or the words are wider than
  /// [maxWidth].
  factory _TwoLines.of(BuildContext context, String text, TextStyle style, {double maxWidth = double.infinity}) {
    final base = DefaultTextStyle.of(context).style.merge(style);
    final smaller = style.copyWith(
      fontSize: (base.fontSize ?? 22) * AppBarTitle.wrappedScale,
      height: 1.25,
    );
    final drawn = base.merge(smaller);
    double widthOf(String part) {
      final painter = _painter(context, part, drawn);
      final width = painter.width;
      painter.dispose();
      return width;
    }

    (String, double)? best(List<int> offsets) {
      (String, double)? found;
      for (final at in offsets) {
        final first = text.substring(0, at).trimRight();
        final second = text.substring(at);
        final width = max(widthOf(first), widthOf(second));
        if (found == null || width < found.$2) found = ('$first\n$second', width);
      }
      return found;
    }

    String lines() {
      if (maxWidth.isFinite && widthOf(text) <= maxWidth) return text;
      final breaks = LineBreaks(text);
      final atSpace = best(breaks.spaces);
      if (atSpace != null && atSpace.$2 <= maxWidth) return atSpace.$1;
      return best([...breaks.spaces, ...breaks.syllables])?.$1 ?? text;
    }

    final shown = lines();
    final painter = _painter(context, shown, drawn);
    final size = painter.size;
    painter.dispose();
    // Whole pixels up, so that rounding never takes a line's last letter.
    return _TwoLines._(shown, smaller, size.width.ceilToDouble(), size.height);
  }
}
