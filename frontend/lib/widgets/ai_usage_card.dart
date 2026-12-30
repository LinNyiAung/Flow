import 'package:flutter/material.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/progress_meter.dart';

/// Every AI feature of the person's plan in one place: what is left of the
/// counted ones and when they start again, "Included" for those without a
/// count, and one line naming those that are not in the plan. Shows nothing
/// when the server named no AI feature.
class AiUsageCard extends StatelessWidget {
  const AiUsageCard({super.key, required this.features});

  final Map<String, FeatureAllowance> features;

  /// The features Ko Toe Pwar works on: a PDF or Excel report is not one.
  static final List<String> _keys = [
    for (final key in PlanFeature.all)
      if (key != PlanFeature.reports) key,
  ];

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final known = [
      for (final key in _keys)
        if (features[key] case final allowance?) (key, allowance),
    ];
    if (known.isEmpty) return const SizedBox.shrink();

    final counted = known.where((f) => planUsageText(l, f.$2) != null);
    final locked = known.where((f) => f.$2.isLocked);
    final included = known.where((f) => !f.$2.isLocked && planUsageText(l, f.$2) == null);
    final rows = <Widget>[
      for (final (key, allowance) in counted) _CountedRow(feature: key, allowance: allowance),
      for (final (key, _) in included) _IncludedRow(feature: key),
      if (locked.isNotEmpty)
        Text(
          '${l.planFeatureLockedTitle}: ${[for (final (key, _) in locked) l.planFeatureName(key)].join(', ')}',
          key: const Key('ai-usage-locked'),
          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, height: 1.5, color: scheme.onSurfaceVariant),
        ),
    ];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          child: Text(l.aiUsageTitle, style: theme.textTheme.titleMedium?.copyWith(color: scheme.onSurface)),
        ),
        const SizedBox(height: 12),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: theme.cardTheme.color,
            borderRadius: BorderRadius.circular(16),
            boxShadow: [
              BoxShadow(color: theme.cardTheme.shadowColor ?? Colors.black12, blurRadius: 3, offset: const Offset(0, 1)),
            ],
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final (i, row) in rows.indexed) ...[
                if (i > 0) const SizedBox(height: 18),
                row,
              ],
            ],
          ),
        ),
      ],
    );
  }
}

Text _name(BuildContext context, String feature) => Text(
      AppLocalizations.of(context).planFeatureName(feature),
      style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: Theme.of(context).colorScheme.onSurface),
    );

/// "Ko Toe Pwar chat", a bar that fills as it is used, "3 of 5 left this week"
/// and the day it starts again.
class _CountedRow extends StatelessWidget {
  const _CountedRow({required this.feature, required this.allowance});

  final String feature;
  final FeatureAllowance allowance;

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final limit = allowance.limit ?? 0;
    final left = allowance.remaining ?? limit;
    final exhausted = allowance.isExhausted;
    final resetsAt = allowance.resetsAt;
    return MergeSemantics(
      key: Key('ai-usage-$feature'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _name(context, feature),
          const SizedBox(height: 8),
          ExcludeSemantics(
            child: ProgressMeter(
              value: exhausted || limit <= 0 ? 1 : 1 - left / limit,
              overrideColor: exhausted ? scheme.error : null,
            ),
          ),
          const SizedBox(height: 6),
          // Side by side where both fit, else under each other.
          SizedBox(
            width: double.infinity,
            child: Wrap(
              alignment: WrapAlignment.spaceBetween,
              spacing: 12,
              runSpacing: 2,
              children: [
                Text(
                  planUsageText(l, allowance)!,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: exhausted ? scheme.error : scheme.onSurface,
                  ),
                ),
                if (resetsAt != null)
                  Text(
                    l.aiUsageStartsAgain(l.formatPlanDay(resetsAt)),
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _IncludedRow extends StatelessWidget {
  const _IncludedRow({required this.feature});

  final String feature;

  @override
  Widget build(BuildContext context) {
    final accent = AppTheme.accentFor(context);
    return MergeSemantics(
      key: Key('ai-usage-$feature'),
      child: SizedBox(
        width: double.infinity,
        child: Wrap(
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 12,
          runSpacing: 2,
          children: [
            _name(context, feature),
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.check_rounded, size: 16, color: accent),
                const SizedBox(width: 4),
                Flexible(
                  child: Text(
                    AppLocalizations.of(context).planIncluded,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: accent),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
