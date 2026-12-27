import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';

/// Shown for an amount that could not be loaded: it is not zero, it is unknown.
const unknownAmount = '—';

/// A soft bar where an amount will be, while it is loading. As high as a line
/// of [style], so nothing moves when the amount comes, and as wide as [sample].
class AmountPlaceholder extends StatelessWidget {
  const AmountPlaceholder({super.key, required this.style, this.sample = '000,000', this.spoken = false});

  final TextStyle style;
  final String sample;

  /// Read out as "Loading"; for one of several bars on a card.
  final bool spoken;

  @override
  Widget build(BuildContext context) {
    final color = (style.color ?? Theme.of(context).colorScheme.onSurface).withValues(alpha: 0.16);
    return Semantics(
      label: spoken ? AppLocalizations.of(context).loadingFigures : null,
      child: ExcludeSemantics(
        child: Stack(
          children: [
            Text(sample, maxLines: 1, style: style.copyWith(color: Colors.transparent)),
            Positioned.fill(
              child: FractionallySizedBox(
                heightFactor: 0.62,
                child: DecoratedBox(
                  decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(6)),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
