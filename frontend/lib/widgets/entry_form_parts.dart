import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';

/// "Outflow | Inflow" at the top of an entry form.
class EntryTypeToggle extends StatelessWidget {
  const EntryTypeToggle({super.key, required this.selected, required this.onChanged, this.height = 44});

  final TransactionType selected;

  /// Called with the other type only, not when the chosen one is tapped.
  final ValueChanged<TransactionType> onChanged;
  final double height;

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return Container(
      height: height,
      decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(14)),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(child: _segment(context, l.outflow, TransactionType.outflow, const EdgeInsets.fromLTRB(3, 3, 0, 3))),
          Expanded(child: _segment(context, l.inflow, TransactionType.inflow, const EdgeInsets.fromLTRB(0, 3, 3, 3))),
        ],
      ),
    );
  }

  /// [edge], beside what is painted, can be tapped too.
  Widget _segment(BuildContext context, String label, TransactionType type, EdgeInsets edge) {
    final isSelected = selected == type;
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      button: true,
      selected: isSelected,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: () {
          if (!isSelected) onChanged(type);
        },
        child: Container(
          margin: edge,
          alignment: Alignment.center,
          padding: const EdgeInsets.symmetric(horizontal: 4),
          decoration: BoxDecoration(
            color: isSelected ? Theme.of(context).cardTheme.color : Colors.transparent,
            borderRadius: BorderRadius.circular(11),
          ),
          child: FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(
              label,
              maxLines: 1,
              style: TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.w700,
                color: isSelected ? scheme.onSurface : scheme.onSurfaceVariant,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
