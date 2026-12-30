import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';

/// A panel of an entry form: [title] with a close button, and what [builder]
/// gives under it. That scrolls when it is higher than the room there is;
/// [scrolls] false: it does so itself, and fills [heightFactor] of the page.
Future<T?> showEntrySheet<T>(
  BuildContext context, {
  required String title,
  required WidgetBuilder builder,
  bool scrolls = true,
  double heightFactor = 0.86,
}) =>
    showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      showDragHandle: false,
      builder: (context) {
        final media = MediaQuery.of(context);
        final height = (media.size.height - media.viewInsets.bottom) * heightFactor;
        final header = Padding(
          padding: const EdgeInsets.fromLTRB(20, 12, 8, 8),
          child: Row(
            children: [
              Expanded(
                child: Semantics(
                  header: true,
                  child: Text(
                    title,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(fontSize: 20, fontWeight: FontWeight.w700),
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
                        padding: const EdgeInsets.fromLTRB(16, 0, 16, 20),
                        child: builder(context),
                      ),
                    )
                  else
                    Expanded(child: builder(context)),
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
  const SheetOption({super.key, required this.icon, required this.label, this.selected = false, required this.onTap});

  final IconData icon;
  final String label;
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
                  Expanded(child: Text(label, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600))),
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

/// The button that closes a panel in which every choice counts at once.
class SheetDoneButton extends StatelessWidget {
  const SheetDoneButton({super.key});

  @override
  Widget build(BuildContext context) => SizedBox(
        width: double.infinity,
        height: 52,
        child: FilledButton(
          onPressed: () => Navigator.pop(context),
          child: Text(AppLocalizations.of(context).doneLabel),
        ),
      );
}
