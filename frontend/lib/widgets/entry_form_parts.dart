import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';

/// "Spent | Received" at the top of an entry form.
class EntryTypeToggle extends StatelessWidget {
  const EntryTypeToggle({super.key, required this.selected, required this.onChanged});

  final TransactionType selected;

  /// Called with the other type only, not when the chosen one is tapped.
  final ValueChanged<TransactionType> onChanged;

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return Container(
      padding: const EdgeInsets.all(4),
      decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(12)),
      child: Row(
        children: [
          Expanded(child: _segment(context, l.outflow, TransactionType.outflow)),
          Expanded(child: _segment(context, l.inflow, TransactionType.inflow)),
        ],
      ),
    );
  }

  Widget _segment(BuildContext context, String label, TransactionType type) {
    final isSelected = selected == type;
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: () {
        if (!isSelected) onChanged(type);
      },
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 10),
        decoration: BoxDecoration(
          color: isSelected ? Theme.of(context).cardTheme.color : Colors.transparent,
          borderRadius: BorderRadius.circular(9),
          boxShadow: isSelected ? [BoxShadow(color: const Color(0x14101815), blurRadius: 2)] : null,
        ),
        child: Text(
          label,
          textAlign: TextAlign.center,
          style: TextStyle(
            fontSize: 14,
            fontWeight: FontWeight.w600,
            color: isSelected ? scheme.onSurface : scheme.onSurfaceVariant,
          ),
        ),
      ),
    );
  }
}

/// One currency to choose in an entry form ("Ks MMK").
class CurrencyPill extends StatelessWidget {
  const CurrencyPill({super.key, required this.currency, required this.selected, required this.onTap});

  final Currency currency;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(8),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
        decoration: BoxDecoration(
          color: selected ? scheme.primaryContainer : Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(8),
          border: selected ? null : Border.all(color: scheme.outline),
        ),
        child: Text(
          '${currency.symbol} ${currency.displayCode}',
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w600,
            color: selected ? scheme.onPrimaryContainer : scheme.onSurface,
          ),
        ),
      ),
    );
  }
}
