import 'package:flutter/material.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/money_axis.dart';

/// A row like [AppListRow] for lists whose figures must be read in full: the
/// title with its [figure] at the right, the subtitle with its [note] at the
/// right. What doesn't fit beside goes under it (a narrow phone, large text,
/// a big amount) instead of being cut or squeezing the text.
class FigureRow extends StatelessWidget {
  const FigureRow({
    super.key,
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.figure,
    this.figureColor,
    this.note,
    this.noteColor,
    this.noteSemantics,
    this.iconBg,
    this.iconColor,
    this.wholeTitle = false,
    this.footer,
    this.trailing,
    this.onTap,
  });

  final IconData icon;
  final Color? iconBg;
  final Color? iconColor;
  final String title;
  final String subtitle;
  final String figure;
  final Color? figureColor;

  /// A second figure, beside the subtitle.
  final String? note;
  final Color? noteColor;

  /// What a screen reader says for [note].
  final String? noteSemantics;

  /// The figure goes under a title it would cut. Otherwise a title keeps at
  /// least half of the row beside it.
  final bool wholeTitle;

  /// Drawn under the texts, as wide as they are.
  final Widget? footer;

  /// At the end of the row; it takes [trailingWidth].
  final Widget? trailing;
  final VoidCallback? onTap;

  static const double trailingWidth = 48;
  static const double _gap = 12;

  static TextStyle titleStyle(BuildContext context) => Theme.of(context)
      .textTheme
      .bodyMedium!
      .copyWith(fontSize: 15, fontWeight: FontWeight.w600, color: Theme.of(context).colorScheme.onSurface);

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final small = Theme.of(context).textTheme.bodyMedium!.copyWith(fontSize: 12, color: scheme.onSurfaceVariant);
    return InkWell(
      onTap: onTap,
      child: Padding(
        // The menu or handle brings its own space.
        padding: EdgeInsets.fromLTRB(16, 13, trailing == null ? 16 : 4, 13),
        child: Row(
          children: [
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(color: iconBg ?? scheme.secondaryContainer, shape: BoxShape.circle),
              child: Icon(icon, size: 22, color: iconColor ?? AppTheme.accentFor(context)),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _titleLine(context),
                  const SizedBox(height: 2),
                  Wrap(
                    alignment: WrapAlignment.spaceBetween,
                    spacing: _gap,
                    children: [
                      Text(subtitle, style: small),
                      if (note != null)
                        Text(note!,
                            semanticsLabel: noteSemantics,
                            style: small.copyWith(fontWeight: FontWeight.w600, color: noteColor)),
                    ],
                  ),
                  if (footer != null) ...[const SizedBox(height: 7), footer!],
                ],
              ),
            ),
            if (trailing != null) SizedBox(width: trailingWidth, child: trailing),
          ],
        ),
      ),
    );
  }

  Widget _titleLine(BuildContext context) {
    final style = titleStyle(context);
    final money = AppTheme.money(15, color: figureColor ?? Theme.of(context).colorScheme.onSurface);
    final name = Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: style);
    final amount = Text(figure, maxLines: 1, style: money);
    return LayoutBuilder(builder: (context, box) {
      final room = box.maxWidth;
      final natural = chartTextSize(context, title, style).width.ceilToDouble();
      final needed = natural > room || !wholeTitle && natural > room / 2 ? room / 2 : natural;
      if (needed + _gap + chartTextSize(context, figure, money).width.ceilToDouble() <= room) {
        return Row(
          crossAxisAlignment: CrossAxisAlignment.baseline,
          textBaseline: TextBaseline.alphabetic,
          children: [Expanded(child: name), const SizedBox(width: _gap), amount],
        );
      }
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [name, FittedBox(fit: BoxFit.scaleDown, child: amount)],
      );
    });
  }
}
