import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';

/// The currency's sign at the front of an amount box, as its `prefixIcon`: it
/// shows with the box empty too, which `prefixText` doesn't.
class CurrencySign extends StatelessWidget {
  const CurrencySign(this.currency, {super.key});

  final Currency currency;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 14),
      child: Center(
        widthFactor: 1,
        heightFactor: 1,
        child: Text(
          currency.symbol,
          style: TextStyle(
            fontSize: 16,
            fontWeight: FontWeight.w600,
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
        ),
      ),
    );
  }
}
