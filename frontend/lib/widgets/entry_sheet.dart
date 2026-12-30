import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';

/// A panel of an entry form: [title] with a close button, and what [builder]
/// gives under it. That scrolls when it is higher than the room there is;
/// [scrolls] false: it does so itself, and fills [heightFactor] of the page.
/// [footer] stays under what scrolls. With the keyboard open the panel may take
/// all the room over it. [draggable] false: a swipe down doesn't close it, so
/// that what was typed in it isn't lost that way.
Future<T?> showEntrySheet<T>(
  BuildContext context, {
  required String title,
  required WidgetBuilder builder,
  bool scrolls = true,
  double heightFactor = 0.86,
  WidgetBuilder? footer,
  bool draggable = true,
}) =>
    showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      showDragHandle: false,
      useSafeArea: true,
      enableDrag: draggable,
      builder: (context) {
        final media = MediaQuery.of(context);
        final keyboard = media.viewInsets.bottom;
        final height = (media.size.height - keyboard) * (keyboard > 0 ? 1 : heightFactor);
        final header = Padding(
          padding: const EdgeInsets.fromLTRB(20, 12, 8, 8),
          child: Row(
            children: [
              Expanded(
                child: Semantics(
                  header: true,
                  // As in an app bar, the title grows less than the rest: the
                  // room is for the panel.
                  child: MediaQuery.withClampedTextScaling(
                    maxScaleFactor: 1.34,
                    child: Text(
                      title,
                      maxLines: height < 360 ? 1 : 2,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(fontSize: 20, fontWeight: FontWeight.w700),
                    ),
                  ),
                ),
              ),
              IconButton(
                tooltip: AppLocalizations.of(context).close,
                icon: const Icon(Icons.close_rounded, size: 22),
                color: Theme.of(context).colorScheme.onSurfaceVariant,
                onPressed: () => Navigator.pop(context),
              ),
            ],
          ),
        );
        return Padding(
          padding: EdgeInsets.only(bottom: media.viewInsets.bottom),
          child: SafeArea(
            top: false,
            child: ConstrainedBox(
              constraints: BoxConstraints(maxHeight: height),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  header,
                  if (scrolls)
                    Flexible(
                      child: SingleChildScrollView(
                        padding: EdgeInsets.fromLTRB(16, 0, 16, footer == null ? 20 : 16),
                        child: builder(context),
                      ),
                    )
                  else
                    Expanded(child: builder(context)),
                  if (footer != null)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                      child: footer(context),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    );

/// The rows of a panel, on one card.
class SheetOptions extends StatelessWidget {
  const SheetOptions({super.key, required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Material(
        color: Theme.of(context).cardTheme.color,
        borderRadius: BorderRadius.circular(16),
        clipBehavior: Clip.antiAlias,
        child: Column(
          children: [
            for (final (i, child) in children.indexed) ...[
              if (i > 0) const Divider(height: 1),
              child,
            ],
          ],
        ),
      );
}

/// One row of [SheetOptions]; ticked when it is the [selected] one.
class SheetOption extends StatelessWidget {
  const SheetOption({
    super.key,
    required this.icon,
    required this.label,
    this.value,
    this.selected = false,
    required this.onTap,
  });

  final IconData icon;
  final String label;

  /// What the row holds now, at its end (under the label when there is no room).
  final String? value;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return MergeSemantics(
      child: Semantics(
        button: true,
        selected: selected,
        child: InkWell(
          onTap: onTap,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 54),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Row(
                children: [
                  Icon(icon, size: 22, color: scheme.onSurfaceVariant),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Wrap(
                      alignment: WrapAlignment.spaceBetween,
                      spacing: 12,
                      children: [
                        Text(label, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                        if (value != null) Text(value!, style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant)),
                      ],
                    ),
                  ),
                  if (selected) ...[
                    const SizedBox(width: 14),
                    Icon(Icons.check_circle_rounded, size: 22, color: AppTheme.accentFor(context)),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// One of several choices of a panel that stand side by side; solid when it is
/// the [selected] one.
class SheetChip extends StatelessWidget {
  const SheetChip({
    super.key,
    required this.label,
    this.icon,
    this.semanticLabel,
    this.selected = false,
    this.padding = const EdgeInsets.symmetric(horizontal: 13, vertical: 6),
    this.fontSize = 14,
    required this.onTap,
  });

  final String label;
  final IconData? icon;

  /// What a screen reader says instead of a short [label].
  final String? semanticLabel;
  final bool selected;
  final EdgeInsets padding;
  final double fontSize;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final ink = selected ? scheme.onPrimary : scheme.onSurface;
    return MergeSemantics(
      child: Semantics(
        button: true,
        selected: selected,
        child: Material(
          color: selected ? scheme.primary : Theme.of(context).cardTheme.color,
          elevation: 1,
          shadowColor: const Color(0x40101815),
          borderRadius: BorderRadius.circular(12),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: onTap,
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 44, minWidth: 44),
              child: Padding(
                padding: padding,
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    if (icon != null) ...[
                      Icon(icon, size: 20, color: selected ? scheme.onPrimary : AppTheme.accentFor(context)),
                      const SizedBox(width: 8),
                    ],
                    Flexible(
                      child: Text(
                        label,
                        semanticsLabel: semanticLabel,
                        style: TextStyle(fontSize: fontSize, fontWeight: FontWeight.w600, color: ink),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// The button under a panel, at least 52 high; larger text makes it higher.
class SheetButton extends StatelessWidget {
  const SheetButton({super.key, required this.label, required this.onPressed});

  final String label;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) => SizedBox(
        width: double.infinity,
        child: FilledButton(
          style: FilledButton.styleFrom(
            minimumSize: const Size(64, 52),
            padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 8),
          ),
          onPressed: onPressed,
          child: Text(label, textAlign: TextAlign.center),
        ),
      );
}

/// The button that closes a panel in which every choice counts at once.
class SheetDoneButton extends StatelessWidget {
  const SheetDoneButton({super.key});

  @override
  Widget build(BuildContext context) =>
      SheetButton(label: AppLocalizations.of(context).doneLabel, onPressed: () => Navigator.pop(context));
}
